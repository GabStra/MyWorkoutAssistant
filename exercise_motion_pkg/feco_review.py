"""Shared bilateral FECO predictions for source review and physical fitting."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np

CHECKPOINT = "2849ee70fb7bfbe1748080dfff92f6140ece7e78ca44451d724460e03366e84c"
SEGMENTS = "e03f73cc0b67c1a37aa2fc8426ac5996063317de32daf150b801d35e6e4d8d98"
RUNNER = Path(__file__).with_name("feco_inference.py")
LOCAL_HOME = Path(__file__).resolve().parents[1] / "models" / "feco-home.txt"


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
    if result["regionSizes"] != {"heel": 30, "sole": 35, "toes": 91} or result["threshold"] != .5:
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
            request, output = Path(temp)/"request.json", Path(temp)/"result.json"
            request.write_text(json.dumps({"pose": pose, "video": str(Path(video).resolve()),
                                           "checkpoint": CHECKPOINT}), encoding="utf-8")
            python = root / ("env/Scripts/python.exe" if os.name == "nt" else "env/bin/python")
            from .gpu_lock import exclusive_gpu_device, small_gpu_stage_lock
            env = {**os.environ, "HF_HUB_OFFLINE": "1"}
            # Measured 10.6 GiB peak. Don't evict or wait on the resident reviewer.
            with small_gpu_stage_lock("feco", min_free_mib=11000) as lease:
                if not lease.granted:
                    env.update(CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="6")
                else:
                    gpu_lane = exclusive_gpu_device()
                    if gpu_lane is not None:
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
