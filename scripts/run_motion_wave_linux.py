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
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _default_python(root: Path) -> Path:
    venv = root / ".venv-linux" / "bin" / "python"
    return venv if venv.is_file() else Path(sys.executable)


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
    manifest = exercise_dir / "selected" / "selection_manifest.json"
    if not manifest.is_file():
        return False
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        return bool(data.get("selectedResults"))
    except (OSError, json.JSONDecodeError):
        return False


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
        print(f"[SKIP] {slug}: already selected", flush=True)
        return {"slug": slug, "status": "reused", "returncode": 0, "elapsedSeconds": 0.0}

    bake_dir = exercise_dir / "bake"
    bake_dir.mkdir(parents=True, exist_ok=True)
    log_path = exercise_dir / "linux_bake.log"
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

    env = os.environ.copy()
    env.setdefault("EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE", "1")
    env.setdefault("EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND", str(llama_server))

    started = time.monotonic()
    print(f"[START] {slug} (log: {log_path})", flush=True)
    with log_path.open("w", encoding="utf-8") as log_file:
        proc = subprocess.Popen(
            cmd,
            cwd=str(root),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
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
            print(f"[TIMEOUT] {slug} after {elapsed}s", flush=True)
            return {"slug": slug, "status": "timeout", "returncode": 124, "elapsedSeconds": elapsed}

    elapsed = round(time.monotonic() - started, 1)
    selected_count = 0
    manifest_path = bake_dir / "selection_manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            selected_count = len(manifest.get("selectedResults") or [])
        except (OSError, json.JSONDecodeError):
            pass
    status = "selected" if selected_count > 0 else ("ok" if rc == 0 else "no_selection")
    print(f"[DONE] {slug}: status={status} rc={rc} selected={selected_count} elapsed={elapsed}s", flush=True)
    return {
        "slug": slug,
        "status": status,
        "returncode": rc,
        "selectedCount": selected_count,
        "elapsedSeconds": elapsed,
        "logPath": str(log_path),
    }


def main() -> int:
    root = _repo_root()
    parser = argparse.ArgumentParser(description="Direct Linux bake-and-rank launcher.")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--preview-cache-dir", type=Path, default=root / "build/exercise_motion/youtube-preview-cache")
    parser.add_argument("--source-cache-dir", type=Path, default=root / "build/exercise_motion/youtube-source-cache")
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--candidate-workers", type=int, default=4)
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
    args = parser.parse_args()

    workspace = args.workspace.resolve()
    python_bin = _default_python(root)
    only = {s.strip() for s in args.only if s.strip()} or None
    slugs = _discover_ready_slugs(workspace, only)
    if not slugs:
        print("No ready exercises found.", file=sys.stderr)
        return 1

    print(f"Launching {len(slugs)} exercise(s) with workers={args.workers}: {', '.join(slugs)}", flush=True)
    results: list[dict[str, object]] = []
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
                results.append(fut.result())

    summary_path = workspace / "linux_direct_summary.json"
    summary_path.write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")
    selected_total = sum(1 for r in results if r.get("status") in {"selected", "reused"})
    print(f"Summary written to {summary_path} | selected/reused: {selected_total}/{len(results)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
