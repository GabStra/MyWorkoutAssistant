"""Shared bilateral FECO predictions for source review and physical fitting."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time

import numpy as np

REGION_SIZES = {"heel": 30, "sole": 35, "toes": 91}
CHECKPOINT = "2849ee70fb7bfbe1748080dfff92f6140ece7e78ca44451d724460e03366e84c"
SEGMENTS = "e03f73cc0b67c1a37aa2fc8426ac5996063317de32daf150b801d35e6e4d8d98"
RUNNER = Path(__file__).with_name("feco_inference.py")
LOCAL_HOME = Path(__file__).resolve().parents[1] / "models" / "feco-home.txt"
_SOCKET_HEADER = struct.Struct("<Q")


def _worker_socket_path(root: Path, gpu_lane: str) -> Path:
    # Keep the Unix domain socket path short (sun_path <= 108 bytes on Linux).
    runner_hash = hashlib.sha256(RUNNER.read_bytes()).hexdigest()
    key = hashlib.sha256(f"{root.resolve()}:{CHECKPOINT}:{gpu_lane}:{runner_hash}".encode("utf-8")).hexdigest()[:12]
    return Path(tempfile.gettempdir()) / f"mwa-feco-{key}.sock"


def _feco_rpc(socket_path: Path, payload: dict, *, timeout: float = 300.0) -> dict:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(socket_path))
        data = json.dumps(payload).encode("utf-8")
        sock.sendall(_SOCKET_HEADER.pack(len(data)))
        sock.sendall(data)
        chunks = []
        remaining = _SOCKET_HEADER.size
        while remaining > 0:
            chunk = sock.recv(remaining)
            if not chunk:
                raise EOFError("FECO warm worker closed connection")
            chunks.append(chunk)
            remaining -= len(chunk)
        (size,) = _SOCKET_HEADER.unpack(b"".join(chunks))
        chunks = []
        remaining = size
        while remaining > 0:
            chunk = sock.recv(remaining)
            if not chunk:
                raise EOFError("FECO warm worker closed connection")
            chunks.append(chunk)
            remaining -= len(chunk)
        return json.loads(b"".join(chunks).decode("utf-8"))
    finally:
        sock.close()


def _ensure_feco_warm_worker(root: Path, python: Path, gpu_lane: str, *, startup_timeout: float = 180.0) -> Path:
    from .process_lock import InterProcessFileLock

    sock_path = _worker_socket_path(root, gpu_lane)
    try:
        resp = _feco_rpc(sock_path, {"ping": True}, timeout=2.0)
        if resp.get("ok") and resp.get("checkpoint") == CHECKPOINT:
            return sock_path
    except (OSError, EOFError, ValueError):
        pass

    lock_path = sock_path.with_suffix(".start.oslock")
    with InterProcessFileLock(
        lock_path, stage="feco_warm_worker_start",
        timeout_seconds=startup_timeout, stale_after_seconds=startup_timeout,
    ):
        try:
            resp = _feco_rpc(sock_path, {"ping": True}, timeout=2.0)
            if resp.get("ok") and resp.get("checkpoint") == CHECKPOINT:
                return sock_path
        except (OSError, EOFError, ValueError):
            pass
        sock_path.unlink(missing_ok=True)
        cache = root / "review-cache"
        cache.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "CUDA_VISIBLE_DEVICES": str(gpu_lane)}
        log_path = sock_path.with_suffix(".log")
        with log_path.open("ab") as log_file:
            proc = subprocess.Popen(
                [
                    str(python), "-I", str(RUNNER.resolve()),
                    "--worker",
                    "--socket", str(sock_path),
                    "--checkpoint", CHECKPOINT,
                    "--exp-dir", str(cache),
                    "--require-cuda",
                ],
                cwd=root,
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        deadline = time.monotonic() + startup_timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                tail = ""
                try:
                    tail = log_path.read_text(encoding="utf-8", errors="replace")[-1000:]
                except OSError:
                    pass
                raise RuntimeError(f"FECO warm worker exited (rc={proc.returncode}): {tail}")
            if sock_path.exists():
                try:
                    resp = _feco_rpc(sock_path, {"ping": True}, timeout=5.0)
                    if resp.get("ok") and resp.get("checkpoint") == CHECKPOINT:
                        return sock_path
                except (OSError, EOFError, ValueError):
                    pass
            time.sleep(0.5)
        proc.terminate()
        raise TimeoutError(f"Timed out waiting for FECO warm worker on GPU {gpu_lane}")


def stop_feco_warm_worker(*, home: str | Path | None = None, gpu_lane: str | None = None) -> None:
    """Stop any running persistent warm FECO worker for the configured home/GPU."""
    if os.name == "nt":
        return
    resolved_home = str(home) if home is not None else configured_home()
    if not resolved_home:
        return
    from .gpu_lock import exclusive_gpu_device

    lane = gpu_lane if gpu_lane is not None else exclusive_gpu_device()
    if lane is None:
        return
    sock_path = _worker_socket_path(Path(resolved_home).resolve(), lane)
    if not sock_path.exists():
        return
    try:
        _feco_rpc(sock_path, {"stop": True}, timeout=5.0)
    except (OSError, EOFError, ValueError):
        pass


def configured_home():
    """Local opt-in; an explicit empty override disables it for a run."""
    if "MWA_FECO_HOME" in os.environ:
        return os.environ["MWA_FECO_HOME"].strip()
    try:
        return LOCAL_HOME.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return ""


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _validate(result, count):
    if result["regionSizes"] != REGION_SIZES or result["threshold"] != .5:
        raise ValueError("Unexpected FECO contact layout")
    for side in ("left", "right"):
        rows = result["feet"][side]
        if len(rows) != count:
            raise ValueError("Incomplete FECO source clock")
        for row in rows:
            if row is None:
                continue
            if len(bytes.fromhex(row["mask"])) != 34 or not all(
                type(row[k]) is int and 0 <= row[k] <= n for k,n in result["regionSizes"].items()
            ):
                raise ValueError("Malformed FECO region evidence")


def require_feco_runtime():
    """Probe the isolated runtime, its actual model and data without reserving the GPU."""
    home = configured_home()
    if not home:
        raise RuntimeError("Set MWA_FECO_HOME or models/feco-home.txt to the FECO checkout")
    root = Path(home).resolve()
    python = root / ("env/Scripts/python.exe" if os.name == "nt" else "env/bin/python")
    data = root / "data/base_data/foot_data"
    layout = data / "foot_vert_segmentation.json"
    for path in (python, root / "b.ckpt", layout, data / "J_regressor_foot.npy",
                 data / "J_regressor_foot_openpose.npy"):
        if not path.is_file():
            raise FileNotFoundError(path)
    if hashlib.sha256(layout.read_bytes()).hexdigest() != SEGMENTS:
        raise ValueError(f"FECO segmentation mismatch: {layout}")
    cache = root / "review-cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        request, output = Path(temp)/"request.json", Path(temp)/"result.json"
        request.write_text(json.dumps({"preflight": True, "checkpoint": CHECKPOINT}))
        probe = subprocess.run([python, "-I", RUNNER.resolve(), request, output], cwd=root,
                               env={**os.environ, "HF_HUB_OFFLINE": "1", "CUDA_VISIBLE_DEVICES": "",
                                    "OMP_NUM_THREADS": "4"}, capture_output=True, timeout=120)
        if probe.returncode or not output.is_file() or not json.loads(output.read_text()).get("ready"):
            raise RuntimeError(f"{python}: {probe.stderr.decode(errors='replace')[-1000:]}")
    return CHECKPOINT[:12]


def dense_review_evidence(video, pose, digest, steps):
    home = configured_home()
    if not home:
        return None
    if pose.get("sourceVideoSha256") != digest or pose.get("coordinateSpace") != "normalized_image_xy":
        steps.append("feco_unbound_pose")
        return None
    root = Path(home).resolve()
    cache = root / "review-cache"
    try:
        identity = {"sourceVideoSha256": digest, "pose": _digest(pose), "checkpoint": CHECKPOINT,
                    "segments": SEGMENTS, "runner": hashlib.sha256(RUNNER.read_bytes()).hexdigest()}
    except (OSError, ValueError, TypeError):
        steps.append("feco_unavailable")
        return None
    path = cache / (_digest(identity) + ".json")
    count = len(pose["frames"])
    errors = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)
    if path.exists():
        try:
            receipt = json.loads(path.read_text())
            if receipt["identity"] == identity and receipt["sha256"] == _digest(receipt["result"]):
                _validate(receipt["result"], count)
                steps.append("feco_dense_cache_hit")
                return receipt["result"]
        except errors:
            logging.warning("Invalid FECO receipt: %s", path)
    try:
        cache.mkdir(exist_ok=True)
        layout = root / "data/base_data/foot_data/foot_vert_segmentation.json"
        if hashlib.sha256(layout.read_bytes()).hexdigest() != SEGMENTS:
            raise ValueError("FECO segmentation mismatch")
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            python = root / ("env/Scripts/python.exe" if os.name == "nt" else "env/bin/python")
            from .gpu_lock import exclusive_gpu_device, gpu_stage_lock, small_gpu_stage_lock
            gpu_lane = exclusive_gpu_device()
            if gpu_lane is not None and os.name != "nt":
                # Dedicated secondary GPU lane (e.g. 24 GiB Tesla P40): serialize
                # with the cross-process GPU lane lock and run on the persistent
                # warm FECO worker without touching GPU 0 or falling back to CPU.
                with gpu_stage_lock(stage="feco", device=gpu_lane):
                    sock_path = _ensure_feco_warm_worker(root, python, gpu_lane)
                    job = {
                        "pose": pose,
                        "video": str(Path(video).resolve()),
                        "checkpoint": CHECKPOINT,
                    }
                    try:
                        response = _feco_rpc(sock_path, job, timeout=300.0)
                    except (OSError, EOFError, ValueError):
                        sock_path = _ensure_feco_warm_worker(root, python, gpu_lane)
                        response = _feco_rpc(sock_path, job, timeout=300.0)
                    if not response.get("ok"):
                        raise RuntimeError(response.get("error") or "FECO warm worker failed")
                    result = response["result"]
                output = Path(temp) / "result.json"
            else:
                request, output = Path(temp) / "request.json", Path(temp) / "result.json"
                request.write_text(json.dumps({"pose": pose, "video": str(Path(video).resolve()),
                                               "checkpoint": CHECKPOINT}), encoding="utf-8")
                env = {**os.environ, "HF_HUB_OFFLINE": "1"}
                # Measured 10.6 GiB peak. Don't evict or wait on the resident reviewer.
                with small_gpu_stage_lock("feco", min_free_mib=11000) as lease:
                    if not lease.granted:
                        env.update(CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="6")
                    elif gpu_lane is not None:
                        env["CUDA_VISIBLE_DEVICES"] = gpu_lane
                    subprocess.run([python, "-I", RUNNER.resolve(), request, output], cwd=root,
                                   env=env, check=True, timeout=300)
                result = json.loads(output.read_text())
            _validate(result, count)
            output.write_text(json.dumps({"identity": identity, "sha256": _digest(result),
                                          "result": result}))
            output.replace(path)
        steps.append("feco_dense_inference")
        return result
    except errors as exc:
        logging.warning("FECO unavailable; retaining baseline visual checks: %s", exc)
        steps.append("feco_unavailable")
        return None


def regional_review_time(pose, patch, side, dense):
    """Propose one review-only instant, never a support state or anchor."""
    rows = dense["feet"][side]
    states = patch["feet"][side]["states"]
    times = patch["sourceTimesSec"]
    sizes = dense["regionSizes"]
    strongest, selected = 0., None
    prior = {}
    previous_index = None
    clock = np.asarray(times, dtype=float)
    for i, frame in enumerate(pose["frames"]):
        t = frame["sourceTimeSec"]
        j = int(np.searchsorted(clock, t))
        if j and (j == len(times) or abs(times[j-1] - t) < abs(times[j] - t)):
            j -= 1
        if (j >= len(states) or abs(times[j] - t) > 1e-6 or not rows[i]
                or states[j] not in {"full_sole", "toe_only", "heel_only"}):
            prior = {}
            continue
        # A regional minority is a review heuristic, not a calibrated probability.
        # Only challenge a region expected to touch, not an unconstrained one.
        regions = {"full_sole": ("heel", "sole", "toes"), "toe_only": ("toes",),
                   "heel_only": ("heel",)}[states[j]]
        current = {k: .5 - rows[i][k] / sizes[k] for k in regions}
        if previous_index != j - 1:
            prior = {}
        previous_index = j
        for k in current:
            if k not in prior:
                continue
            strength = min(current[k], prior[k])
            if strength > strongest:
                strongest = strength
                selected = t if current[k] >= prior[k] else pose["frames"][i-1]["sourceTimeSec"]
        prior = current
    return selected
