#!/usr/bin/env python3
"""Direct Linux launcher for exercise_motion_pkg bake-and-rank.

Bypasses PowerShell 7 Start-Job / CLIXML stalls while keeping all production
validation gates, contracts, caches, and dual-GPU settings intact.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

DEFAULT_GVHMR_DOCKER_IMAGE = "myworkoutassistant/gvhmr:torch2.3-cu121"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _default_python(root: Path) -> Path:
    venv = root / ".venv-linux" / "bin" / "python"
    return venv if venv.is_file() else Path(sys.executable)


def _docker_container_status(container_name: str) -> str:
    try:
        res = subprocess.run(
            ["docker", "inspect", "--format={{.State.Status}}", container_name],
            capture_output=True, text=True, timeout=10.0, check=False,
        )
        if res.returncode != 0:
            return "not_found"
        return (res.stdout or "").strip().lower() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "inspect_error"


def _start_gvhmr_warm_worker(
    *,
    root: Path,
    session_dir: Path,
    mount_root: Path,
    docker_image: str,
    gpu_device: str,
    startup_timeout_seconds: float,
    vitpose_gpu_device: str | None = None,
) -> tuple[str, Path]:
    """Start a persistent combined-mode GVHMR worker pinned to ``gpu_device`` via direct device mounts."""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    pose_gpu = (vitpose_gpu_device if vitpose_gpu_device is not None else
                os.environ.get("EXERCISE_MOTION_VITPOSE_GPU_DEVICE", "")).strip()
    if pose_gpu and (not pose_gpu.isdecimal() or not gpu_device.isdecimal() or pose_gpu == gpu_device):
        raise ValueError("ViTPose needs a distinct physical GPU index.")
    old_exclusive = os.environ.get("EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE")
    old_nvidia_mode = os.environ.get("EXERCISE_MOTION_DOCKER_NVIDIA_MODE")
    os.environ["EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE"] = gpu_device
    os.environ["EXERCISE_MOTION_DOCKER_NVIDIA_MODE"] = "devices"
    try:
        from exercise_motion_pkg.docker_nvidia_passthrough import docker_gpu_args
        from exercise_motion_pkg.gpu_lock import resolve_docker_gpu_selection

        # Ordered UUIDs keep the original worker on cuda:0 and ViTPose on cuda:1.
        selection = f"device={gpu_device},{pose_gpu}" if pose_gpu else resolve_docker_gpu_selection("all")
        gpu_args = docker_gpu_args(selection)
        if pose_gpu:
            gpu_args.extend(["--env", f"GVHMR_VITPOSE_HOST_GPU={pose_gpu}"])
    finally:
        if old_exclusive is None:
            os.environ.pop("EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE", None)
        else:
            os.environ["EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE"] = old_exclusive
        if old_nvidia_mode is None:
            os.environ.pop("EXERCISE_MOTION_DOCKER_NVIDIA_MODE", None)
        else:
            os.environ["EXERCISE_MOTION_DOCKER_NVIDIA_MODE"] = old_nvidia_mode

    inspect = subprocess.run(
        ["docker", "image", "inspect", "--format={{.Id}}", docker_image],
        capture_output=True, text=True, timeout=15.0, check=False,
    )
    if inspect.returncode != 0 or not inspect.stdout.strip():
        raise RuntimeError(f"Could not resolve GVHMR Docker image ID for {docker_image!r}")
    image_id = inspect.stdout.strip()

    session_dir = session_dir.resolve()
    mount_root = mount_root.resolve()
    for child in ("jobs", "running", "results", "job_logs", "ambiguous"):
        (session_dir / child).mkdir(parents=True, exist_ok=True)
    for stale in ("ready.json", "heartbeat.json", "startup_error.json", "stop", "stopped.json"):
        (session_dir / stale).unlink(missing_ok=True)

    pkg_dir = root / "exercise_motion_pkg"
    container_name = f"mwa-gvhmr-worker-{uuid.uuid4().hex[:12]}"
    memory = os.environ.get("EXERCISE_MOTION_WORKER_MEMORY")
    docker_cmd = [
        "docker", "run", "-d", "--rm", "--name", container_name,
        *(["--label", os.environ["EXERCISE_MOTION_WORKER_LABEL"],
           "--memory", memory, "--memory-swap", memory] if memory else []),
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=2g",
        "--env", "HOME=/tmp",
        "--env", "XDG_CACHE_HOME=/tmp/.cache",
        "--env", "MPLCONFIGDIR=/tmp/matplotlib",
        "--env", f"GVHMR_IMAGE_IDENTITY={image_id}",
        *gpu_args,
        "--shm-size", "8g",
        "-v", f"{pkg_dir / 'gvhmr_inference.py'}:/worker/gvhmr_inference.py:ro",
        "-v", f"{pkg_dir / 'gvhmr_pkl_export.py'}:/worker/gvhmr_pkl_export.py:ro",
        "-v", f"{mount_root}:/workspace",
        "-v", f"{session_dir}:/worker_state",
        "-v", f"{pkg_dir / 'gvhmr_warm_worker.py'}:/worker/gvhmr_warm_worker.py:ro",
        "-v", f"{pkg_dir / 'warm_worker_retention.py'}:/worker/warm_worker_retention.py:ro",
        "-w", "/opt/gvhmr",
        image_id,
        "python", "-u", "/worker/gvhmr_warm_worker.py",
        "--state-dir", "/worker_state",
        "--stage-mode", "combined",
        "--gpu-device", str(gpu_device),
    ]
    started = time.monotonic()
    print(f"[GVHMR] Starting warm worker {container_name} on GPU {gpu_device} (mode=combined, devices)...", flush=True)
    res = subprocess.run(docker_cmd, capture_output=True, text=True, timeout=60.0, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to start warm GVHMR worker: {(res.stderr or res.stdout).strip()}")

    ready_path = session_dir / "ready.json"
    startup_error_path = session_dir / "startup_error.json"
    deadline = started + startup_timeout_seconds
    while time.monotonic() < deadline:
        if startup_error_path.is_file():
            detail = startup_error_path.read_text(encoding="utf-8", errors="replace")
            _stop_gvhmr_warm_worker(container_name, session_dir)
            raise RuntimeError(f"Warm GVHMR worker failed during startup: {detail}")
        if ready_path.is_file():
            try:
                ready = json.loads(ready_path.read_text(encoding="utf-8"))
                if ready.get("status") == "ready":
                    elapsed = round(time.monotonic() - started, 1)
                    print(
                        f"[GVHMR] Warm worker ready in {elapsed}s "
                        f"(load={ready.get('loadSeconds')}s, gpu={ready.get('gpuName')})",
                        flush=True,
                    )
                    return container_name, session_dir
            except (OSError, json.JSONDecodeError):
                pass
        status = _docker_container_status(container_name)
        if status in {"exited", "dead", "not_found"}:
            logs = subprocess.run(
                ["docker", "logs", "--tail", "80", container_name],
                capture_output=True, text=True, timeout=15.0, check=False,
            )
            _stop_gvhmr_warm_worker(container_name, session_dir)
            raise RuntimeError(
                f"Warm GVHMR worker exited before ready (status={status}): "
                f"{(logs.stderr or logs.stdout).strip()}"
            )
        time.sleep(1.0)
    _stop_gvhmr_warm_worker(container_name, session_dir)
    raise TimeoutError(f"Timed out waiting for warm GVHMR worker {container_name} after {startup_timeout_seconds:.0f}s")


def _stop_gvhmr_warm_worker(container_name: str, session_dir: Path, timeout_seconds: float = 20.0) -> None:
    try:
        (session_dir / "stop").write_text("stop\n", encoding="utf-8")
    except OSError:
        pass
    deadline = time.monotonic() + timeout_seconds
    stopped_path = session_dir / "stopped.json"
    while time.monotonic() < deadline:
        if stopped_path.is_file() or _docker_container_status(container_name) in {"not_found", "exited", "dead"}:
            print(f"[GVHMR] Warm worker {container_name} stopped.", flush=True)
            return
        time.sleep(0.5)
    subprocess.run(["docker", "rm", "-f", container_name], capture_output=True, timeout=15.0, check=False)
    print(f"[GVHMR] Warm worker {container_name} force-removed after timeout.", flush=True)


def _readiness_priority(workspace: Path, slug: str) -> tuple[int, int, str]:
    """Order exercises by closest-to-done first (Point 4):
    0 = SA=verified baked skeleton, 1 = has fit receipt, 2 = has baked skeleton, 3 = cold.
    Tie-break by fewest failed checks, then slug.
    """
    bake_dir = workspace / slug / "bake"
    if not bake_dir.is_dir():
        return (3, 999, slug)
    best_tier = 3
    best_failed = 999
    for skel in bake_dir.glob("*/wear/skeleton.baked.source-1.json"):
        best_tier = min(best_tier, 2)
        try:
            data = json.loads(skel.read_text(encoding="utf-8"))
            cmf = data.get("controlledMotionFit") or {}
            sa = cmf.get("sourceSupportAuthority") or {}
            if sa.get("status") == "verified":
                best_tier = 0
                checks = cmf.get("checks") or {}
                failed = sum(1 for v in checks.values() if v is False) if checks else 50
                best_failed = min(best_failed, failed)
        except (OSError, json.JSONDecodeError):
            pass
    if best_tier > 1 and any(bake_dir.glob("*/fit-*.json")):
        best_tier = 1
    return (best_tier, best_failed, slug)


def _default_llm_backend() -> str:
    basalt_bin = Path("/home/gabriele/.local/bin/basalt")
    basalt_model = Path("/home/gabriele/.local/share/basalt-ada/models/Qwen4-35B-A3B-NVFP4.basalt")
    return "basalt" if basalt_bin.is_file() and basalt_model.is_file() else "llama-cpp"


def _server_healthy(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _llama_server_healthy(url: str = "http://127.0.0.1:8090/health", timeout: float = 2.0) -> bool:
    return _server_healthy(url, timeout=timeout)


def _discover_ready_slugs(workspace: Path, only: set[str] | None) -> list[str]:
    slugs: list[str] = []
    for entry in sorted(workspace.iterdir()):
        if not entry.is_dir():
            continue
        if only and entry.name not in only:
            continue
        if (entry / "youtube_candidates.json").is_file() and (entry / "exercise_plan.json").is_file():
            slugs.append(entry.name)
    return sorted(slugs, key=lambda slug: _readiness_priority(workspace, slug))


def _already_selected(exercise_dir: Path) -> bool:
    # _run_exercise writes and reads the manifest under bake/; older workspaces
    # kept it under selected/.  Accept either so reuse-existing-selected can
    # actually skip a completed exercise.
    for manifest in (
        exercise_dir / "selected" / "selection_manifest.json",
        exercise_dir / "bake" / "selection_manifest.json",
    ):
        if not manifest.is_file():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("selectedResults"):
            return True
    return False


_FORWARDED_LOG_MARKERS = (
    "[bake-and-rank] candidate",
    "[bake-and-rank]   failure:",
    "[bake-and-rank] INTERNAL ERROR",
    "[bake-and-rank] source family blocked",
    "Traceback (most recent call last)",
    "Error:",
    "Selected Wear skeleton",
    "  candidate failure:",
)
_HEARTBEAT_SECONDS = 120.0
_LAST_LINE_MAX_CHARS = 200


def _emit(message: str) -> None:
    """Print a timestamped console line; safe to call from worker threads."""
    print(f"{time.strftime('%H:%M:%S')} {message}", flush=True)


def _rotate_previous_log(log_path: Path) -> None:
    """Keep the previous run's log instead of silently overwriting it."""
    if log_path.is_file() and log_path.stat().st_size > 0:
        log_path.replace(log_path.with_name(log_path.stem + ".prev" + log_path.suffix))


def _follow_exercise_log(
    slug: str,
    log_path: Path,
    stop: threading.Event,
    started: float,
) -> None:
    """Forward key progress lines of one exercise log and emit a heartbeat when quiet."""
    last_activity = time.monotonic()
    last_line = ""
    position = 0
    while True:
        finished = stop.is_set()
        try:
            with log_path.open("r", encoding="utf-8", errors="replace") as handle:
                handle.seek(position)
                chunk = handle.read()
                position = handle.tell()
        except OSError:
            chunk = ""
        for line in chunk.splitlines():
            if not line.strip():
                continue
            last_line = line.strip()[:_LAST_LINE_MAX_CHARS]
            last_activity = time.monotonic()
            if any(marker in line for marker in _FORWARDED_LOG_MARKERS):
                _emit(f"[{slug}] {line.strip()[:400]}")
        if finished:
            return
        quiet = time.monotonic() - last_activity
        if quiet >= _HEARTBEAT_SECONDS:
            _emit(
                f"[HEARTBEAT] {slug}: running {time.monotonic() - started:.0f}s, "
                f"no log output for {quiet:.0f}s; last line: {last_line or '(none yet)'}"
            )
            last_activity = time.monotonic()
        stop.wait(2.0)


def _run_exercise(
    *,
    root: Path,
    python_bin: Path,
    workspace: Path,
    slug: str,
    args: argparse.Namespace,
) -> dict[str, object]:
    exercise_dir = workspace / slug
    if args.reuse_existing_selected and _already_selected(exercise_dir):
        _emit(f"[SKIP] {slug}: already selected")
        return {"slug": slug, "status": "reused", "returncode": 0, "elapsedSeconds": 0.0}

    bake_dir = exercise_dir / "bake"
    bake_dir.mkdir(parents=True, exist_ok=True)
    log_path = exercise_dir / "linux_bake.log"
    _rotate_previous_log(log_path)
    use_basalt = args.llm_backend == "basalt"
    base_url = args.llama_cpp_base_url or ("http://127.0.0.1:8095" if use_basalt else "http://127.0.0.1:8090")
    parallel = args.llama_cpp_parallel if args.llama_cpp_parallel is not None else 4
    ctx_size = args.llama_cpp_ctx_size if args.llama_cpp_ctx_size is not None else 65536
    if use_basalt:
        model_path: str | Path = args.basalt_model_alias
        llama_server = Path("/home/gabriele/.local/bin/basalt")
        mmproj_args: list[str] = []
    else:
        model_path = root / "models" / "Qwen3.5-9B-Q6_K" / "Qwen3.5-9B-Q6_K.gguf"
        mmproj_path = root / "models" / "Qwen3.5-9B-Q6_K" / "mmproj-BF16.gguf"
        llama_server = root / "tools" / "llama.cpp" / "llama-server"
        mmproj_args = ["--llama-cpp-mmproj", str(mmproj_path)]
    body_model_root = root / "third_party" / "GVHMR" / "inputs" / "checkpoints" / "body_models"

    cmd = [
        str(python_bin),
        "-m",
        "exercise_motion_pkg.cli",
        "bake-and-rank",
        "--candidates-json", str(exercise_dir / "youtube_candidates.json"),
        "--exercise-plan-json", str(exercise_dir / "exercise_plan.json"),
        "--exercise-motion-contract-cache-dir", str(workspace / "exercise-motion-contract-cache"),
        "--workspace", str(bake_dir),
        "--body-model-root", str(body_model_root),
        "--youtube-preview-cache-dir", str(args.preview_cache_dir),
        "--youtube-source-cache-dir", str(args.source_cache_dir),
        "--use-reconstruction-docker",
        "--pre-reconstruction-source-validation",
        "--candidate-workers", str(args.candidate_workers),
        "--llama-cpp-base-url", base_url,
        "--llama-cpp-server-command", str(llama_server),
        "--llama-cpp-model", str(model_path),
        *mmproj_args,
        "--llama-cpp-parallel", str(parallel),
        "--llama-cpp-ctx-size", str(ctx_size),
        "--llama-cpp-request-timeout-seconds", str(args.request_timeout_seconds),
        "--source-review-timeout-seconds", str(args.source_review_timeout_seconds),
        "--final-review-timeout-seconds", str(args.final_review_timeout_seconds),
        "--candidate-timeout-seconds", str(args.candidate_timeout_seconds),
        "--exercise-timeout-seconds", str(args.exercise_timeout_seconds),
        "--keep-llama-cpp-server",
    ]
    health_url = base_url.rstrip("/") + "/health"
    if use_basalt or args.no_llama_auto_start or _server_healthy(health_url):
        cmd.append("--no-llama-cpp-auto-start-server")
    if args.warm_gvhmr_worker:
        cmd.extend([
            "--warm-gvhmr-worker",
            "--gvhmr-worker-session-dir", str(args.gvhmr_worker_session_dir),
            "--gvhmr-worker-mount-root", str(args.gvhmr_worker_mount_root),
        ])

    env = os.environ.copy()
    env.setdefault("EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE", "1")
    env.setdefault("EXERCISE_MOTION_DOCKER_NVIDIA_MODE", "devices")
    env.setdefault("EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND", str(llama_server))
    if "EXERCISE_MOTION_PROBE_WORKERS" not in env:
        cpu_total = os.cpu_count() or 28
        concurrent_slots = max(1, args.workers * max(1, args.candidate_workers))
        env["EXERCISE_MOTION_PROBE_WORKERS"] = str(max(2, min(12, cpu_total // concurrent_slots)))

    started = time.monotonic()
    _emit(f"[START] {slug} (log: {log_path})")
    follower_stop = threading.Event()
    follower: threading.Thread | None = None
    with log_path.open("w", encoding="utf-8") as log_file:
        proc = subprocess.Popen(
            cmd,
            cwd=str(root),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        follower = threading.Thread(
            target=_follow_exercise_log,
            args=(slug, log_path, follower_stop, started),
            name=f"log-follower-{slug}",
            daemon=True,
        )
        follower.start()
        try:
            rc = proc.wait(timeout=args.hard_wall_timeout_seconds)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=10)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
            elapsed = round(time.monotonic() - started, 1)
            follower_stop.set()
            follower.join(timeout=5.0)
            _emit(f"[TIMEOUT] {slug} after {elapsed}s (hard wall {args.hard_wall_timeout_seconds:.0f}s); log: {log_path}")
            return {
                "slug": slug, "status": "timeout", "returncode": 124,
                "elapsedSeconds": elapsed, "logPath": str(log_path),
            }
        finally:
            follower_stop.set()
            follower.join(timeout=5.0)

    elapsed = round(time.monotonic() - started, 1)
    selected_count = 0
    failure_lines: list[str] = []
    manifest_path = bake_dir / "selection_manifest.json"
    if not manifest_path.is_file():
        _emit(f"[WARN] {slug}: no selection manifest at {manifest_path}; log: {log_path}")
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            selected_count = len(manifest.get("selectedResults") or [])
            failure_lines = _manifest_failure_lines(manifest)
        except (OSError, json.JSONDecodeError) as exc:
            _emit(f"[WARN] {slug}: could not read {manifest_path}: {exc}")
    status = "selected" if selected_count > 0 else ("ok" if rc == 0 else "no_selection")
    _emit(f"[DONE] {slug}: status={status} rc={rc} selected={selected_count} elapsed={elapsed}s")
    if status == "no_selection" and not failure_lines:
        _emit(f"[FAIL] {slug}: rc={rc} but no candidate failure recorded; see {log_path}")
    for line in failure_lines:
        _emit(f"[FAIL] {slug}: {line}")
    return {
        "slug": slug,
        "status": status,
        "returncode": rc,
        "selectedCount": selected_count,
        "failureSummaries": failure_lines,
        "elapsedSeconds": elapsed,
        "logPath": str(log_path),
    }


def _manifest_failure_lines(manifest: dict) -> list[str]:
    from exercise_motion_pkg.bake_and_rank import selection_manifest_failure_summary

    return selection_manifest_failure_summary(manifest)


def main() -> int:
    root = _repo_root()
    parser = argparse.ArgumentParser(description="Direct Linux bake-and-rank launcher.")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--preview-cache-dir", type=Path, default=root / "build/exercise_motion/youtube-preview-cache")
    parser.add_argument("--source-cache-dir", type=Path, default=root / "build/exercise_motion/youtube-source-cache")
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--candidate-workers", type=int, default=1)
    parser.add_argument(
        "--llm-backend",
        choices=("basalt", "llama-cpp"),
        default=_default_llm_backend(),
        help="LLM/VLM server backend (default: basalt when installed with Qwen4-35B-A3B-NVFP4.basalt).",
    )
    parser.add_argument("--llama-cpp-base-url", type=str, default=None)
    parser.add_argument("--basalt-model-alias", type=str, default="qwen4-35b-a3b-nvfp4")
    parser.add_argument("--llama-cpp-parallel", type=int, default=None)
    parser.add_argument("--llama-cpp-ctx-size", type=int, default=None)
    parser.add_argument("--request-timeout-seconds", type=float, default=120.0)
    parser.add_argument("--source-review-timeout-seconds", type=float, default=180.0)
    parser.add_argument("--final-review-timeout-seconds", type=float, default=120.0)
    parser.add_argument("--candidate-timeout-seconds", type=float, default=600.0)
    parser.add_argument("--exercise-timeout-seconds", type=float, default=1200.0)
    parser.add_argument("--hard-wall-timeout-seconds", type=float, default=1320.0)
    parser.add_argument("--reuse-existing-selected", action="store_true")
    parser.add_argument("--no-llama-auto-start", action="store_true")
    parser.add_argument(
        "--no-warm-gvhmr-worker",
        action="store_true",
        help="Disable the persistent combined-mode warm GVHMR worker on the exclusive GPU.",
    )
    parser.add_argument(
        "--vitpose-gpu-device",
        help="Physical GPU index for ViTPose alongside HMR2 on the warm worker GPU. "
             "Reserve space on both cards before starting the wave.",
    )
    parser.add_argument("--gvhmr-worker-session-dir", type=Path, default=None)
    parser.add_argument("--gvhmr-worker-mount-root", type=Path, default=None)
    parser.add_argument("--gvhmr-docker-image", type=str, default=DEFAULT_GVHMR_DOCKER_IMAGE)
    parser.add_argument("--gvhmr-worker-startup-timeout-seconds", type=float, default=600.0)
    args = parser.parse_args()

    workspace = args.workspace.resolve()
    args.warm_gvhmr_worker = not args.no_warm_gvhmr_worker
    if args.vitpose_gpu_device is not None and not args.warm_gvhmr_worker:
        parser.error("--vitpose-gpu-device requires the warm GVHMR worker")
    args.gvhmr_worker_session_dir = (
        args.gvhmr_worker_session_dir.resolve()
        if args.gvhmr_worker_session_dir is not None
        else workspace / ".gvhmr-warm-worker"
    )
    args.gvhmr_worker_mount_root = (
        args.gvhmr_worker_mount_root.resolve()
        if args.gvhmr_worker_mount_root is not None
        else workspace
    )
    python_bin = _default_python(root)
    only = {s.strip() for s in args.only if s.strip()} or None
    slugs = _discover_ready_slugs(workspace, only)
    if not slugs:
        print("No ready exercises found.", file=sys.stderr)
        return 1

    if args.llm_backend == "basalt":
        base_url = args.llama_cpp_base_url or "http://127.0.0.1:8095"
        health_url = base_url.rstrip("/") + "/health"
        if not _server_healthy(health_url):
            print(
                f"basalt server is not healthy at {health_url}. "
                "Start 'basalt-serve standalone' first or pass --llm-backend llama-cpp.",
                file=sys.stderr,
            )
            return 2

    worker_handle: tuple[str, Path] | None = None
    if args.warm_gvhmr_worker:
        gpu_device = os.environ.get("EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE", "1").strip() or "1"
        worker_handle = _start_gvhmr_warm_worker(
            root=root,
            session_dir=args.gvhmr_worker_session_dir,
            mount_root=args.gvhmr_worker_mount_root,
            docker_image=args.gvhmr_docker_image,
            gpu_device=gpu_device,
            vitpose_gpu_device=args.vitpose_gpu_device,
            startup_timeout_seconds=args.gvhmr_worker_startup_timeout_seconds,
        )

    _emit(
        f"Launching {len(slugs)} exercise(s): workers={args.workers} "
        f"candidate_workers={args.candidate_workers} backend={args.llm_backend} "
        f"candidate_timeout={args.candidate_timeout_seconds:.0f}s "
        f"exercise_timeout={args.exercise_timeout_seconds:.0f}s "
        f"hard_wall={args.hard_wall_timeout_seconds:.0f}s"
    )
    _emit(f"Exercises: {', '.join(slugs)}")
    results: list[dict[str, object]] = []
    try:
        if args.workers <= 1:
            for slug in slugs:
                results.append(_run_exercise(root=root, python_bin=python_bin, workspace=workspace, slug=slug, args=args))
        else:
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = {
                    pool.submit(_run_exercise, root=root, python_bin=python_bin, workspace=workspace, slug=slug, args=args): slug
                    for slug in slugs
                }
                for fut in as_completed(futures):
                    try:
                        results.append(fut.result())
                    except Exception as exc:
                        slug = futures[fut]
                        _emit(f"[CRASH] {slug}: {type(exc).__name__}: {exc}")
                        results.append({
                            "slug": slug, "status": "launcher_error", "returncode": -1,
                            "failureSummaries": [f"{type(exc).__name__}: {exc}"],
                        })
    finally:
        if worker_handle is not None:
            _stop_gvhmr_warm_worker(worker_handle[0], worker_handle[1])
        try:
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from exercise_motion_pkg.feco_review import stop_feco_warm_worker

            stop_feco_warm_worker()
        except Exception as exc:
            _emit(f"[WARN] FECO warm worker shutdown failed: {type(exc).__name__}: {exc}")

    summary_path = workspace / "linux_direct_summary.json"
    summary_path.write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")
    selected_total = sum(1 for r in results if r.get("status") in {"selected", "reused"})
    _emit(f"Summary written to {summary_path} | selected/reused: {selected_total}/{len(results)}")
    _emit("Results:")
    for result in sorted(results, key=lambda item: str(item.get("slug"))):
        reasons = result.get("failureSummaries") or []
        detail = f" | {reasons[0]}" if reasons else ""
        more = f" (+{len(reasons) - 1} more)" if len(reasons) > 1 else ""
        _emit(
            f"  {str(result.get('slug')):<36} {str(result.get('status')):<14} "
            f"{result.get('elapsedSeconds', 0)}s{detail}{more}"
        )
    unsuccessful = [r for r in results if r.get("status") not in {"selected", "reused", "ok"}]
    if unsuccessful:
        _emit(f"{len(unsuccessful)} of {len(results)} exercise(s) produced no selection.")
        return 1
    return 0


if __name__ == "__main__":
    from motion_memory_scope import launch

    if (Path(os.environ.get("XDG_RUNTIME_DIR", "/run")) / "systemd/private").exists() and (
        "/mwa-motion-" not in Path("/proc/self/cgroup").read_text()
    ):
        raise SystemExit(launch([sys.executable, *sys.argv]))
    raise SystemExit(main())
