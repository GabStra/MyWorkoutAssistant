"""Check the actual motion interpreter before spending a source-review budget."""
from __future__ import annotations

import argparse
import importlib.metadata
import os
import sys
from pathlib import Path


class MotionRuntimeError(RuntimeError):
    """Missing capabilities are infrastructure failures, never source verdicts."""


def scene_backend():
    try:
        from scenedetect import AdaptiveDetector, SceneManager, ThresholdDetector, open_video
        from exercise_motion_pkg.source_dissolve import DissolveDetector
    except (ImportError, OSError, AttributeError) as exc:
        raise MotionRuntimeError(
            f"Scene detection unavailable in {sys.executable}: {exc}. "
            "Install the project's motion dependencies in this interpreter before retrying."
        ) from exc
    return AdaptiveDetector, SceneManager, ThresholdDetector, open_video, DissolveDetector


def _pose():
    from ultralytics import YOLO
    from torchvision.ops import nms
    import torch

    # Import alone succeeds with some incompatible torch/torchvision wheels.
    nms(torch.empty((0, 4)), torch.empty(0), 0.5)
    return YOLO


def _renderer():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as driver:
        if not Path(driver.chromium.executable_path).is_file():
            raise MotionRuntimeError("Chromium missing; run python -m playwright install chromium")


def _body_model():
    # The licensed SMPL pickle contains Chumpy objects. Its older imports need
    # the same compatibility shims used by the conversion and preview stages.
    from exercise_motion_pkg.legacy_smpl_compat import ensure_legacy_smpl_runtime_compat
    ensure_legacy_smpl_runtime_compat()
    import chumpy
    import smplx
    return chumpy, smplx.create


def _landmarks():
    import mediapipe as mp
    return mp.tasks.vision.PoseLandmarker


def check_runtime(*, scene=True, pose=True, youtube=True, bake=True, docker_image=None):
    """Check declared versions and import the actual interfaces for enabled stages."""
    if docker_image:
        from exercise_motion_pkg.docker_health import require_reconstruction_engine
        require_reconstruction_engine(docker_image)
    from packaging.requirements import Requirement
    if sys.version_info >= (3, 11):
        import tomllib
    else:
        import tomli as tomllib

    project = Path(__file__).resolve().parents[2] / "pyproject.toml"
    with project.open("rb") as stream:
        motion = tomllib.load(stream)["project"]["optional-dependencies"]["motion"]
    probes = {"opencv-python": lambda: __import__("cv2").VideoCapture}
    if scene:
        probes["scenedetect"] = scene_backend
    if pose:
        probes["ultralytics"] = _pose
    if youtube:
        probes["yt-dlp"] = lambda: __import__("yt_dlp").YoutubeDL
    if bake:
        probes.update({"playwright": _renderer, "mediapipe": _landmarks,
                       "joblib": lambda: __import__("joblib").load,
                       "smplx": _body_model, "chumpy": _body_model,
                       "imageio-ffmpeg": lambda: __import__("imageio_ffmpeg").get_ffmpeg_exe()})
    errors = []
    versions = {}
    for requirement in map(Requirement, motion):
        name = requirement.name
        if name not in probes:
            continue
        try:
            version = importlib.metadata.version(name)
            if not requirement.specifier.contains(version):
                errors.append(f"{requirement} required, found {version}")
            probes[name]()
            versions[name] = version
        except Exception as exc:
            errors.append(f"{requirement}: {type(exc).__name__}: {exc}")
    if errors:
        raise MotionRuntimeError(
            f"Motion preflight failed in {sys.executable}:\n" + "\n".join(errors)
            + f'\nRepair this environment: & "{sys.executable}" -m pip install "{project.parent}[motion]"'
        )
    if bake:
        from exercise_motion_pkg.infrastructure.feco_runtime import require_feco_runtime
        try:
            versions["FECO"] = require_feco_runtime()
        except Exception as exc:
            raise MotionRuntimeError(f"Bilateral FECO preflight failed: {exc}") from exc
    return versions



def _run_as_script():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-image")
    for stage in ("pose", "scene", "youtube", "bake"):
        parser.add_argument("--skip-" + stage, action="store_false", dest=stage)
    try:
        versions = check_runtime(**vars(parser.parse_args()))
    except Exception as exc:
        print(str(exc), file=sys.stderr, flush=True)
        # A detached MCP worker cannot rely on its stderr reaching the client.
        diagnostic = os.environ.get("EXERCISE_MOTION_PREFLIGHT_ERROR")
        if diagnostic:
            Path(diagnostic).write_text(str(exc), encoding="utf-8")
        sys.exit(1)
    print(f"Motion runtime ready: {sys.executable} | {versions}")


if __name__ == "__main__":
    _run_as_script()
