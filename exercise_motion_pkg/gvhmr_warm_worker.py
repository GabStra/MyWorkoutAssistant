"""Warm GVHMR worker for repeated motion extraction jobs.

Runs inside the GVHMR Docker image and uses the supervised warm-worker file
protocol (jobs/running/results/job_logs + ready/heartbeat/stop markers). The
one-shot runner pays the full container lifecycle per job: Python imports,
ViTPose/HMR2 checkpoint loads, and CUDA context setup dominate the attempt
wall time while the GPU itself computes only a small fraction of it. This
worker loads Tracker/VitPoseExtractor/Extractor/DemoPL once and keeps them
resident across jobs, so each job costs only its preprocessing execution,
prediction, and in-process pkl export.
"""

from __future__ import annotations

import argparse
import contextlib
from functools import lru_cache
import gc
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

if __package__:
    from .warm_worker_retention import prune_terminal_warm_worker_artifacts
else:
    from warm_worker_retention import prune_terminal_warm_worker_artifacts


RESULT_PREFIX = "__GVHMR_WARM_WORKER__"
HEARTBEAT_INTERVAL_SECONDS = 2.0
INTERRUPTED_AMBIGUOUS_STATUS = "interrupted_ambiguous"
TERMINAL_JOB_STATUSES = {
    "completed",
    "failed",
    INTERRUPTED_AMBIGUOUS_STATUS,
}
GVHMR_ROOT = Path("/opt/gvhmr")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Warm GVHMR worker for repeated motion extraction jobs.")
    parser.add_argument("--state-dir", required=True, help="Mounted worker state directory.")
    parser.add_argument("--stage-mode", choices=("combined", "preprocess", "predict"), default="combined")
    parser.add_argument("--gpu-device", default="0", help="Host physical GPU index selected by the supervisor.")
    parser.add_argument("--poll-seconds", type=float, default=0.5)
    return parser.parse_args()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def recover_interrupted_running_jobs(state_dir: Path) -> list[dict[str, Any]]:
    """Archive claimed requests after a restart without replaying partial work."""
    state_dir = Path(state_dir)
    running_dir = state_dir / "running"
    results_dir = state_dir / "results"
    ambiguous_dir = state_dir / "ambiguous"
    for directory in (running_dir, results_dir, ambiguous_dir):
        directory.mkdir(parents=True, exist_ok=True)

    recovered: list[dict[str, Any]] = []
    for claimed_path in sorted(running_dir.glob("*.json")):
        job_id = claimed_path.stem
        result_path = results_dir / f"{job_id}.json"
        try:
            request_payload = json.loads(claimed_path.read_text(encoding="utf-8"))
            if not isinstance(request_payload, dict):
                request_payload = {}
                request_error = "Claimed request was not a JSON object."
            else:
                request_error = None
        except (OSError, ValueError) as exc:
            request_payload = {}
            request_error = f"Claimed request could not be read: {type(exc).__name__}: {exc}"

        stage_identity = request_payload.get("stageIdentity")
        if not isinstance(stage_identity, dict):
            stage_identity = None
        recorded_job_id = str(request_payload.get("jobId") or "")
        archive_path = ambiguous_dir / claimed_path.name
        if archive_path.exists():
            archive_path = ambiguous_dir / f"{job_id}-{time.time_ns()}.json"

        existing_result: dict[str, Any] | None = None
        try:
            decoded_result = json.loads(result_path.read_text(encoding="utf-8"))
            if isinstance(decoded_result, dict):
                existing_result = decoded_result
        except (OSError, ValueError):
            pass
        existing_result_matches = (
            existing_result is not None
            and str(existing_result.get("jobId") or "") == job_id
            and existing_result.get("stageIdentity") == stage_identity
            and existing_result.get("status") in TERMINAL_JOB_STATUSES
        )

        if not existing_result_matches:
            recovery_error = (
                "The GVHMR worker stopped after claiming this request. Output completeness is "
                "unknown, so the request was archived and will not be replayed."
            )
            if request_error:
                recovery_error += f" {request_error}"
            elif recorded_job_id and recorded_job_id != job_id:
                recovery_error += (
                    f" The request payload jobId {recorded_job_id!r} did not match its queue filename."
                )
            write_json(
                result_path,
                {
                    "jobId": job_id,
                    "stageIdentity": stage_identity,
                    "status": INTERRUPTED_AMBIGUOUS_STATUS,
                    "terminal": True,
                    "retryable": False,
                    "error": recovery_error,
                    "recovery": {
                        "classification": INTERRUPTED_AMBIGUOUS_STATUS,
                        "partialOutputPossible": True,
                        "automaticReplay": False,
                        "claimedRequestPath": f"running/{claimed_path.name}",
                        "archivedRequestPath": f"ambiguous/{archive_path.name}",
                        "requestPayloadJobId": recorded_job_id or None,
                    },
                },
            )

        claimed_path.replace(archive_path)
        recovered.append(
            {
                "jobId": job_id,
                "status": (
                    existing_result.get("status")
                    if existing_result_matches and existing_result is not None
                    else INTERRUPTED_AMBIGUOUS_STATUS
                ),
                "resultPath": str(result_path),
                "archivePath": str(archive_path),
            }
        )
    return recovered


@lru_cache(maxsize=64)
def _sha256_file_cached(path: str, size: int, modified_ns: int) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_file(path: Path) -> str:
    resolved = Path(path).resolve()
    stat = resolved.stat()
    return _sha256_file_cached(str(resolved), stat.st_size, stat.st_mtime_ns)


def _tree_file_manifest(root: Path) -> list[dict[str, Any]]:
    return [
        {"path": path.relative_to(root).as_posix(), "size": path.stat().st_size, "sha256": _sha256_file(path)}
        for path in sorted(root.rglob("*")) if path.is_file()
    ]


def _required_preprocess_paths(cfg: Any) -> list[Path]:
    paths = [Path(cfg.paths.bbx), Path(cfg.paths.vitpose), Path(cfg.paths.vit_features)]
    if not bool(cfg.static_cam):
        paths.append(Path(cfg.paths.slam))
    return paths


def _preprocess_artifacts(cfg: Any) -> list[dict[str, Any]]:
    root = Path(cfg.preprocess_dir).resolve()
    for path in _required_preprocess_paths(cfg):
        if not path.is_file() or not path.resolve().is_relative_to(root):
            raise RuntimeError(f"GVHMR preprocessing is incomplete or escaped its cache directory: {path}")
    artifacts = _tree_file_manifest(root)
    artifact_paths = {entry["path"] for entry in artifacts}
    required = {path.resolve().relative_to(root).as_posix() for path in _required_preprocess_paths(cfg)}
    if not required.issubset(artifact_paths):
        raise RuntimeError("GVHMR preprocessing handoff is missing required artifacts")
    return artifacts


def _preprocess_manifest_path(cfg: Any) -> Path:
    return Path(cfg.output_dir) / "preprocess_manifest.json"


def _clear_preprocess_cache(cfg: Any) -> None:
    preprocess_root = Path(cfg.preprocess_dir).resolve()
    output_dir = Path(cfg.output_dir).resolve()
    if not preprocess_root.is_relative_to(output_dir):
        raise RuntimeError(f"GVHMR preprocessing path escaped the configured output directory: {preprocess_root}")
    if preprocess_root.exists():
        shutil.rmtree(preprocess_root)
    preprocess_root.mkdir(parents=True, exist_ok=True)


def _source_copy_needs_refresh(
    *, source_video: Path, copied_video: Path, source_receipt: Path,
    source_frame_count: int, copied_frame_count: int | None,
) -> bool:
    try:
        receipt = json.loads(source_receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        receipt = None
    return (
        not copied_video.is_file()
        or copied_frame_count != source_frame_count
        or not isinstance(receipt, dict)
        or receipt.get("sha256") != _sha256_file(source_video)
        or receipt.get("copiedSha256") != _sha256_file(copied_video)
    )


def _preprocess_identity(
    *, cfg: Any, video_path: Path, static_cam: bool, image_identity: str,
    inference_script: Path,
) -> dict[str, Any]:
    checkpoint = Path(str(cfg.ckpt_path))
    if not checkpoint.is_file():
        raise RuntimeError(f"GVHMR checkpoint identity is unavailable: {checkpoint}")
    worker_script = Path(__file__).resolve()
    return {
        "inputVideoSha256": _sha256_file(video_path),
        "staticCamera": bool(static_cam),
        "checkpointPath": checkpoint.name,
        "checkpointSha256": _sha256_file(checkpoint),
        "imageIdentity": image_identity,
        "workerSha256": _sha256_file(worker_script),
        "inferenceBridgeSha256": _sha256_file(inference_script),
        "config": {
            "fMm": float(cfg.f_mm) if cfg.f_mm is not None else None,
            "useDpvo": bool(cfg.use_dpvo),
            "staticCamera": bool(cfg.static_cam),
        },
    }


def _verify_preprocess_manifest(
    *, cfg: Any, video_path: Path, static_cam: bool, image_identity: str,
    inference_script: Path,
) -> bool:
    manifest_path = _preprocess_manifest_path(cfg)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("version") != 1 or manifest.get("identity") != _preprocess_identity(
            cfg=cfg, video_path=video_path, static_cam=static_cam,
            image_identity=image_identity, inference_script=inference_script,
        ):
            return False
        artifacts = manifest.get("artifacts")
        if not isinstance(artifacts, list) or not artifacts:
            return False
        current = _preprocess_artifacts(cfg)
        if not current or current != artifacts:
            return False
        return True
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
        return False


def _process_resources() -> dict[str, float]:
    """CPU seconds, major faults and bytes read by this process so far (Linux /proc; {} elsewhere)."""
    resources: dict[str, float] = {}
    try:
        stat = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()
        ticks = os.sysconf("SC_CLK_TCK")
        resources["majorFaults"] = float(stat[9])
        resources["cpuSeconds"] = (float(stat[11]) + float(stat[12])) / ticks
        for line in Path("/proc/self/io").read_text().splitlines():
            if line.startswith("read_bytes:"):
                resources["readBytes"] = float(line.split()[1])
    except (OSError, ValueError, IndexError, AttributeError):
        pass
    return resources


def load_gvhmr_once(stage_mode: str = "combined") -> dict[str, Any]:
    started = time.perf_counter()
    resources_before = _process_resources()
    for path in (str(GVHMR_ROOT), str(Path(__file__).resolve().parent)):
        if path not in sys.path:
            sys.path.insert(0, path)

    timings: dict[str, float] = {}
    from tools.demo import demo as demo_module
    from gvhmr_inference import _instrument_preprocessing, _memoize_preprocess_get_batch

    import torch

    if os.environ.get("GVHMR_VITPOSE_HOST_GPU"):
        if stage_mode != "combined" or torch.cuda.device_count() != 2:
            raise RuntimeError("Dedicated ViTPose requires two ordered GPUs in the combined worker.")

        # The upstream extractor uses implicit .cuda() in both methods.
        # Scope the device switch so tracking, HMR2 and prediction stay on cuda:0.
        class DedicatedVitPose(demo_module.VitPoseExtractor):
            def __init__(self, *args, **kwargs):
                with torch.cuda.device(1):
                    super().__init__(*args, **kwargs)

            def extract(self, *args, **kwargs):
                with torch.cuda.device(1), torch.no_grad():
                    return super().extract(*args, **kwargs)

        demo_module.VitPoseExtractor = DedicatedVitPose

    _instrument_preprocessing(demo_module, timings)
    timings["demoImportsSeconds"] = time.perf_counter() - started

    import hydra
    from hydra import initialize_config_module, compose

    from hmr4d.configs import register_store_gvhmr

    # The one-shot path sets no TF32/cuDNN toggles; keep warm-worker numerics equal.

    # Cache preprocessing models in both combined and preprocess modes so split
    # workers reuse them across jobs instead of reloading each time; the
    # predictor retains only the small HMR4D model.
    preprocessing_models: dict[str, Any] = {}
    preprocessing_load_seconds = 0.0

    def cached_constructor(name: str, original: Any):
        def constructor(*args: Any, **kwargs: Any):
            model = preprocessing_models.get(name)
            if model is None:
                load_started = time.perf_counter()
                model = original(*args, **kwargs)
                preprocessing_models[name] = model
                nonlocal preprocessing_load_seconds
                preprocessing_load_seconds += time.perf_counter() - load_started
            return model

        return constructor

    if stage_mode in {"combined", "preprocess"}:
        for class_name in ("Tracker", "VitPoseExtractor", "Extractor"):
            original = getattr(demo_module, class_name)
            setattr(demo_module, class_name, cached_constructor(class_name, original))
            getattr(demo_module, class_name)()

    model_cfg_started = time.perf_counter()
    with initialize_config_module(version_base="1.3", config_module="hmr4d.configs"):
        register_store_gvhmr()
        startup_cfg = compose(config_name="demo", overrides=["video_name=warm_worker_startup"])
    model: Any = None
    if stage_mode != "preprocess":
        model = hydra.utils.instantiate(startup_cfg.model, _recursive_=False)
        model.load_pretrained_model(startup_cfg.ckpt_path)
        model = model.eval().cuda()
    timings[
        "preprocessWorkerConfigSeconds" if stage_mode == "preprocess" else "modelSetupSeconds"
    ] = time.perf_counter() - model_cfg_started

    gpu_name = None
    try:
        gpu_name = torch.cuda.get_device_name()
    except Exception:
        gpu_name = None
    return {
        "demo": demo_module,
        "parallelFeatures": bool(os.environ.get("GVHMR_VITPOSE_HOST_GPU")),
        "memoizePreprocessGetBatch": _memoize_preprocess_get_batch,
        "model": model,
        "stageMode": stage_mode,
        "imageIdentity": os.environ.get("GVHMR_IMAGE_IDENTITY", "unknown"),
        "inferenceScript": Path(__file__).resolve().with_name("gvhmr_inference.py"),
        "ckptPath": str(startup_cfg.ckpt_path),
        "timings": timings,
        "startupTimings": dict(timings),
        "startupResources": {
            name: round(value - resources_before.get(name, 0.0), 3)
            for name, value in _process_resources().items()
        },
        "composeCfg": compose,
        "initializeConfigModule": initialize_config_module,
        "registerStoreGvhmr": register_store_gvhmr,
        "loadSeconds": round(time.perf_counter() - started, 3),
        "gpuName": gpu_name,
        "preprocessingLoadSeconds": lambda: preprocessing_load_seconds,
    }


def release_gvhmr_state(state: dict[str, Any]) -> None:
    """Release CUDA allocations before advertising that the worker stopped."""
    state.clear()
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.synchronize()
    except Exception:
        # Process exit remains the final release boundary even if CUDA cleanup
        # itself cannot run during shutdown.
        pass


def compose_job_cfg(state: dict[str, Any], video_path: Path, output_root: Path, static_cam: bool) -> Any:
    """Replicate tools.demo.parse_args_to_cfg without argv: same overrides and
    raw-input-video copy, so cached preprocessing results stay path-compatible
    with the one-shot runner."""
    from hmr4d.utils.pylogger import Log
    from hmr4d.utils.video_io_utils import get_video_lwh, get_video_reader, get_writer
    from tqdm import tqdm

    video_path = video_path.resolve()
    if not video_path.exists():
        raise FileNotFoundError(f"Video not found at {video_path}")
    length, width, height = get_video_lwh(video_path)
    Log.info(f"[Input]: {video_path}")
    Log.info(f"(L, W, H) = ({length}, {width}, {height})")

    with state["initializeConfigModule"](version_base="1.3", config_module="hmr4d.configs"):
        overrides = [
            f"video_name={video_path.stem}",
            f"static_cam={bool(static_cam)}",
            "verbose=False",
            "use_dpvo=False",
            f"output_root={output_root.resolve() / 'demo'}",
        ]
        state["registerStoreGvhmr"]()
        cfg = state["composeCfg"](config_name="demo", overrides=overrides)

    if str(cfg.ckpt_path) != state["ckptPath"]:
        # The prediction model is instantiated once at startup and reused, and
        # this function never overrides the model group — only video_name,
        # static_cam, verbose, use_dpvo, and output_root, none of which feed
        # cfg.model. Comparing the resolved model node instead proved unstable:
        # its "${pipeline}" interpolation resolves differently depending on
        # import/compose history within one process, so it cannot serve as a
        # reuse guard. The checkpoint path is the stable identity here.
        raise RuntimeError("Warm GVHMR worker received a job with a different checkpoint than startup")

    Log.info(f"[Output Dir]: {cfg.output_dir}")
    Path(cfg.output_dir).mkdir(parents=True, exist_ok=True)
    Path(cfg.preprocess_dir).mkdir(parents=True, exist_ok=True)

    Log.info(f"[Copy Video] {video_path} -> {cfg.video_path}")
    source_video_hash = _sha256_file(video_path)
    copied_video = Path(cfg.video_path)
    source_receipt = copied_video.with_suffix(copied_video.suffix + ".source.json")
    copied_frame_count = get_video_lwh(copied_video)[0] if copied_video.exists() else None
    refresh_source = _source_copy_needs_refresh(
        source_video=video_path, copied_video=copied_video, source_receipt=source_receipt,
        source_frame_count=length, copied_frame_count=copied_frame_count,
    )
    if refresh_source:
        _clear_preprocess_cache(cfg)
        cached_prediction = Path(str(cfg.paths.hmr4d_results)).resolve()
        if not cached_prediction.is_relative_to(Path(cfg.output_dir).resolve()):
            raise RuntimeError(f"GVHMR prediction path escaped the configured output directory: {cached_prediction}")
        cached_prediction.unlink(missing_ok=True)
        old_export = output_root.resolve() / video_path.stem / "reconstruction_output.pkl"
        if old_export.exists():
            old_export.unlink()
        reader = get_video_reader(video_path)
        writer = get_writer(cfg.video_path, fps=30, crf=state["demo"].CRF)
        for img in tqdm(reader, total=get_video_lwh(video_path)[0], desc="Copy"):
            writer.write_frame(img)
        writer.close()
        reader.close()
        write_json(source_receipt, {
            "sha256": source_video_hash,
            "copiedSha256": _sha256_file(copied_video),
            "frameCount": length,
        })
    return cfg


def _save_tensor(value: Any, destination: str | Path) -> None:
    import torch

    path = Path(destination)
    temporary = path.with_suffix(path.suffix + ".tmp")
    torch.save(value, temporary)
    temporary.replace(path)


def _preprocess(state: dict[str, Any], cfg: Any, timings: dict[str, float]) -> None:
    demo = state["demo"]
    paths = cfg.paths
    if (not state["parallelFeatures"] or not cfg.static_cam or cfg.verbose
            or any(Path(path).exists() for path in (paths.bbx, paths.vitpose, paths.vit_features))):
        with state["memoizePreprocessGetBatch"]():
            if state["parallelFeatures"]:
                import torch
                with torch.backends.cudnn.flags(enabled=True, benchmark=False, deterministic=False, allow_tf32=False):
                    demo.run_preprocess(cfg)
            else:
                demo.run_preprocess(cfg)
        return

    from concurrent.futures import ThreadPoolExecutor

    import torch
    from hmr4d.utils.preproc.vitfeat_extractor import get_batch

    # Match the static-camera demo's full track and crop. Both extractors
    # consume the same read-only CPU tensors and return CPU results.
    with torch.no_grad():
        xyxy = demo.Tracker().get_one_track(cfg.video_path).float()
        boxes = demo.get_bbx_xys_from_xyxy(xyxy, base_enlarge=1.2).float()
        started = time.perf_counter()
        images, centers = get_batch(cfg.video_path, boxes)
        timings["sharedCropSeconds"] = time.perf_counter() - started
        if not len(boxes) or len(images) != len(boxes) or len(centers) != len(boxes):
            raise ValueError("GVHMR crop count differs from the tracking frame count")
        # cuDNN flags are process-wide. Set them before launching either
        # branch and restore them only after the executor joins on every exit.
        with torch.backends.cudnn.flags(enabled=True, benchmark=False, deterministic=False, allow_tf32=False):
            with ThreadPoolExecutor(max_workers=1) as pool:
                pose = pool.submit(demo.VitPoseExtractor().extract, images, centers)
                features = demo.Extractor().extract_video_features(images, centers)
                keypoints = pose.result()
        for output in (keypoints, features):
            if len(output) != len(boxes) or not torch.isfinite(output).all():
                raise ValueError("GVHMR returned incomplete or non-finite frame data")
        timings["parallelFeatures"] = 1.0
        _save_tensor({"bbx_xyxy": xyxy, "bbx_xys": boxes}, paths.bbx)
        _save_tensor(keypoints, paths.vitpose)
        _save_tensor(features, paths.vit_features)


def process_job(job_path: Path, result_dir: Path, job_logs_dir: Path, state: dict[str, Any]) -> None:
    import importlib
    import gvhmr_pkl_export

    # Export is stateless; its mounted code can change while inference models stay warm.
    export_gvhmr_results_pkl = importlib.reload(gvhmr_pkl_export).export_gvhmr_results_pkl

    job = json.loads(job_path.read_text(encoding="utf-8"))
    job_id = str(job.get("jobId") or job_path.stem)
    result_path = result_dir / f"{job_id}.json"
    stdout_log = job_logs_dir / f"{job_id}.stdout.log"
    stderr_log = job_logs_dir / f"{job_id}.stderr.log"
    started = time.perf_counter()
    payload: dict[str, Any] = {
        "jobId": job_id,
        "stageIdentity": job.get("stageIdentity"),
        "status": "failed",
        "stdoutLog": str(stdout_log),
        "stderrLog": str(stderr_log),
    }
    try:
        video_path = Path(str(job["video"]))
        output_root = Path(str(job["outputRoot"]))
        static_cam = bool(job.get("staticCam", True))
        keep_source_betas = bool(job.get("keepSourceBetas", False))
        timing_snapshot = dict(state["timings"])
        timings: dict[str, float] = {}
        with stdout_log.open("w", encoding="utf-8") as stdout_handle, stderr_log.open(
            "w", encoding="utf-8"
        ) as stderr_handle:
            with contextlib.redirect_stdout(stdout_handle), contextlib.redirect_stderr(stderr_handle):
                phase_started = time.perf_counter()
                cfg = compose_job_cfg(state, video_path, output_root, static_cam)
                timings["configSeconds"] = time.perf_counter() - phase_started

                stage_mode = state["stageMode"]
                image_identity = str(job.get("imageIdentity") or state["imageIdentity"])
                if stage_mode in {"combined", "preprocess"}:
                    preprocess_cache_valid = stage_mode == "preprocess" and _verify_preprocess_manifest(
                        cfg=cfg, video_path=video_path, static_cam=static_cam,
                        image_identity=image_identity, inference_script=state["inferenceScript"],
                    )
                    if preprocess_cache_valid:
                        timings["preprocessCacheHit"] = 1.0
                    else:
                        if stage_mode == "preprocess":
                            _clear_preprocess_cache(cfg)
                        phase_started = time.perf_counter()
                        _preprocess(state, cfg, timings)
                        timings["preprocessSeconds"] = time.perf_counter() - phase_started
                        if stage_mode == "preprocess":
                            artifacts = _preprocess_artifacts(cfg)
                            identity = _preprocess_identity(
                                cfg=cfg, video_path=video_path, static_cam=static_cam,
                                image_identity=image_identity, inference_script=state["inferenceScript"],
                            )
                            write_json(_preprocess_manifest_path(cfg), {
                                "version": 1,
                                "identity": identity,
                                "artifacts": artifacts,
                            })
                elif not _verify_preprocess_manifest(
                    cfg=cfg, video_path=video_path, static_cam=static_cam,
                    image_identity=image_identity, inference_script=state["inferenceScript"],
                ):
                    raise RuntimeError("GVHMR preprocessing handoff is missing, stale, or modified")

                if stage_mode == "preprocess":
                    output_pkl = None
                    export_summary = None
                    preprocess_manifest = _preprocess_manifest_path(cfg)
                else:
                    phase_started = time.perf_counter()
                    data = state["demo"].load_data_dict(cfg)
                    timings["loadDataSeconds"] = time.perf_counter() - phase_started

                    results_path = Path(cfg.paths.hmr4d_results)
                    if results_path.exists() and stage_mode == "combined":
                        from hmr4d.utils.pylogger import Log

                        Log.info(f"[HMR4D] Results already exist at {results_path}")
                        timings["predictionSeconds"] = 0.0
                        timings["savePredictionSeconds"] = 0.0
                    else:
                        import torch

                        from hmr4d.utils.net_utils import detach_to_cpu
                        from hmr4d.utils.pylogger import Log

                        Log.info("[HMR4D] Predicting")
                        phase_started = time.perf_counter()
                        prediction = detach_to_cpu(state["model"].predict(data, static_cam=cfg.static_cam))
                        timings["predictionSeconds"] = time.perf_counter() - phase_started
                        phase_started = time.perf_counter()
                        results_path.parent.mkdir(parents=True, exist_ok=True)
                        _save_tensor(prediction, results_path)
                        timings["savePredictionSeconds"] = time.perf_counter() - phase_started

                    phase_started = time.perf_counter()
                    output_pkl = output_root.resolve() / video_path.stem / "reconstruction_output.pkl"
                    export_summary = export_gvhmr_results_pkl(
                        results_path, output_pkl, keep_source_betas=keep_source_betas
                    )
                    timings["exportSeconds"] = time.perf_counter() - phase_started
                    preprocess_manifest = _preprocess_manifest_path(cfg) if stage_mode == "predict" else None
        if output_pkl is not None and not output_pkl.exists():
            raise RuntimeError(f"GVHMR worker finished without writing {output_pkl}")
        for key, value in state["timings"].items():
            if key not in state["startupTimings"]:
                timings[key] = max(0.0, value - timing_snapshot.get(key, 0.0))
        payload.update({
            "status": "completed",
            "outputDir": str(output_root / video_path.stem),
            "resultsPkl": str(output_pkl) if output_pkl is not None else None,
            "preprocessManifest": str(preprocess_manifest) if preprocess_manifest else None,
            "exportSummary": export_summary,
            "elapsedSeconds": round(time.perf_counter() - started, 3),
            "timings": {key: round(value, 3) for key, value in timings.items()},
            "startupTimings": {key: round(value, 3) for key, value in state["startupTimings"].items()},
        })
    except BaseException as exc:
        payload.update(
            {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
                "elapsedSeconds": round(time.perf_counter() - started, 3),
            }
        )
    write_json(result_path, payload)
    print(f"{RESULT_PREFIX} {json.dumps({'jobId': job_id, 'status': payload['status']})}", flush=True)
    # Keep the loaded models resident; only release per-job activation caches.
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.synchronize()
    except Exception:
        pass


def start_heartbeat(state_dir: Path) -> tuple[threading.Event, threading.Thread]:
    stop_event = threading.Event()
    heartbeat_path = state_dir / "heartbeat.json"

    def heartbeat_loop() -> None:
        while not stop_event.is_set():
            try:
                write_json(
                    heartbeat_path,
                    {
                        "status": "alive",
                        "pid": os.getpid(),
                        "updatedAtUnixSeconds": time.time(),
                    },
                )
            except OSError:
                pass
            stop_event.wait(HEARTBEAT_INTERVAL_SECONDS)

    thread = threading.Thread(target=heartbeat_loop, name="gvhmr-worker-heartbeat", daemon=True)
    thread.start()
    return stop_event, thread


def main() -> int:
    args = parse_args()
    state_dir = Path(args.state_dir)
    jobs_dir = state_dir / "jobs"
    running_dir = state_dir / "running"
    result_dir = state_dir / "results"
    job_logs_dir = state_dir / "job_logs"
    ambiguous_dir = state_dir / "ambiguous"
    for path in (jobs_dir, running_dir, result_dir, job_logs_dir, ambiguous_dir):
        path.mkdir(parents=True, exist_ok=True)

    recovered_jobs = recover_interrupted_running_jobs(state_dir)
    if recovered_jobs:
        print(
            f"Recovered {len(recovered_jobs)} interrupted GVHMR job(s) as terminal ambiguous results.",
            flush=True,
        )
    pruned_jobs = prune_terminal_warm_worker_artifacts(state_dir)
    if pruned_jobs:
        print(f"Pruned {pruned_jobs} retained terminal GVHMR job record(s).", flush=True)

    try:
        state = load_gvhmr_once(args.stage_mode)
    except Exception as exc:
        write_json(
            state_dir / "startup_error.json",
            {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
            },
        )
        return 1

    heartbeat_stop, heartbeat_thread = start_heartbeat(state_dir)
    write_json(
        state_dir / "ready.json",
        {
            "status": "ready",
            "pid": os.getpid(),
            "loadSeconds": state["loadSeconds"],
            "gpuName": state["gpuName"],
            "gpuDevice": args.gpu_device,
            "vitPoseGpuDevice": os.environ.get("GVHMR_VITPOSE_HOST_GPU", args.gpu_device),
            "stageMode": state["stageMode"],
            "imageIdentity": state["imageIdentity"],
            # Load-phase wall seconds and resources, kept apart from per-job timings.
            "startupTimings": {key: round(value, 3) for key, value in state.get("startupTimings", {}).items()},
            "startupResources": state.get("startupResources", {}),
        },
    )
    print(f"{RESULT_PREFIX} {json.dumps({'status': 'ready', 'loadSeconds': state['loadSeconds']})}", flush=True)

    stop_path = state_dir / "stop"
    poll_seconds = max(0.05, float(args.poll_seconds))
    try:
        while not stop_path.exists():
            job_paths = sorted(jobs_dir.glob("*.json"))
            if not job_paths:
                time.sleep(poll_seconds)
                continue
            for job_path in job_paths:
                running_path = running_dir / job_path.name
                try:
                    job_path.replace(running_path)
                except FileNotFoundError:
                    continue
                process_job(running_path, result_dir, job_logs_dir, state)
                try:
                    running_path.unlink()
                except FileNotFoundError:
                    pass
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=HEARTBEAT_INTERVAL_SECONDS * 2.0)
        release_gvhmr_state(state)
        write_json(state_dir / "stopped.json", {"status": "stopped", "pid": os.getpid()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
