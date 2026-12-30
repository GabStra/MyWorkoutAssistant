"""Optional floor evidence from monocular depth (UniDepth v2), checked against the reconstruction's gravity.

The v2 track is already gravity aligned, so nothing is rotated: a measured floor that agrees with that
gravity is recorded as the camera ground plane, and one that disagrees is reported. Without the runtime
or its locally cached weights the result says why and reconstruction is unaffected. Nothing is downloaded.
Disable with ``EXERCISE_MOTION_UNIDEPTH_ENABLED=0``.
"""
from __future__ import annotations

from contextlib import nullcontext as _nullcontext
import gc
import hashlib
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import numpy as np

from .. import cache
from ..resources import current_card, on_release, run_on_card, torch_device
from .align import UP

ROOT = Path(__file__).resolve().parents[2] / "third_party" / "UniDepth"
MODEL_ID = "lpiccinelli/unidepth-v2-vits14"
SAMPLES, NEED_MIB = 5, 2048
FLOOR_ROWS = 0.30                       # the floor is looked for in this bottom share of the frame
PLANE_ITERATIONS, PLANE_BAND_M, MIN_INLIERS = 128, 0.04, 40
MAX_TILT_DEG = 10.0                     # a planar patch further from gravity is not the floor
_MODELS: dict[int, object] = {}


def unavailable() -> str | None:
    """Why depth cannot run here, or None."""
    if os.environ.get("EXERCISE_MOTION_UNIDEPTH_ENABLED", "1").strip().lower() in {"0", "false", "no", "off"}:
        return "unidepth_disabled"
    if not ROOT.is_dir() or any(importlib.util.find_spec(name) is None for name in ("torch", "einops", "timm")):
        return "unidepth_runtime_unavailable"
    return None


def _release(card: int) -> None:
    if _MODELS.pop(card, None) is not None:
        import torch
        gc.collect()
        torch.cuda.empty_cache()


def _frames(video: Path) -> tuple[list[np.ndarray], list[float]]:
    """``SAMPLES`` evenly spaced RGB frames and their times."""
    import cv2
    capture = cv2.VideoCapture(str(video))
    try:
        count, fps = int(capture.get(cv2.CAP_PROP_FRAME_COUNT)), capture.get(cv2.CAP_PROP_FPS)
        images, times = [], []
        for index in dict.fromkeys(int(count * (i + 1) / (SAMPLES + 1)) for i in range(SAMPLES)):
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            if ok and fps > 0:
                images.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                times.append(index / fps)
        return images, times
    finally:
        capture.release()


def predict_points(images: list[np.ndarray]) -> list[np.ndarray]:
    """(H,W,3) camera-space points (OpenCV axes, metres) per image."""
    def job():
        import torch
        card = current_card()
        model = _MODELS.get(card)
        if model is None:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            if "wandb" not in sys.modules and importlib.util.find_spec("wandb") is None:  # imported for training logs only
                sys.modules.setdefault("wandb", types.ModuleType("wandb"))
            from unidepth.models.unidepthv2.unidepthv2 import UniDepthV2
            device = torch_device(card) or ("cuda" if torch.cuda.is_available() else "cpu")
            model = UniDepthV2.from_pretrained(MODEL_ID, local_files_only=True).eval().to(device)
            _MODELS[card] = model
            on_release("unidepth", _release)
        use_fp16 = card == 0 and str(model.device).startswith("cuda")
        same_shape = len(images) > 1 and len({img.shape for img in images}) == 1
        with torch.inference_mode(), (torch.autocast("cuda", dtype=torch.float16) if use_fp16
                                      else _nullcontext()):
            if same_shape:
                batch = torch.stack([torch.from_numpy(img).permute(2, 0, 1) for img in images]).to(model.device)
                pts = model.infer(batch)["points"].permute(0, 2, 3, 1).cpu().numpy()
                return [pts[i] for i in range(len(images))]
            return [model.infer(torch.from_numpy(image).permute(2, 0, 1).to(model.device))["points"]
                    .squeeze(0).permute(1, 2, 0).cpu().numpy() for image in images]
    return run_on_card("unidepth", job, NEED_MIB)


def floor_plane(points: np.ndarray) -> tuple[np.ndarray, float] | None:
    """(unit normal towards camera-up, offset) of the dominant plane low in one (H,W,3) point map."""
    height, width = points.shape[:2]
    step = max(4, width // 48)
    pool = points[int(height * (1 - FLOOR_ROWS))::step, ::step].reshape(-1, 3)
    pool = pool[np.isfinite(pool).all(axis=1) & (pool[:, 2] > 0.05) & (pool[:, 2] < 12)]
    if len(pool) < MIN_INLIERS:
        return None
    rng, best = np.random.default_rng(0), None
    for _ in range(PLANE_ITERATIONS):
        a, b, c = pool[rng.choice(len(pool), 3, replace=False)]
        normal = np.cross(b - a, c - a)
        length = np.linalg.norm(normal)
        if length < 1e-8:
            continue
        inliers = np.abs((pool - a) @ (normal / length)) <= PLANE_BAND_M
        if best is None or inliers.sum() > best.sum():
            best = inliers
    if best is None or best.sum() < MIN_INLIERS:
        return None
    centre = pool[best].mean(axis=0)
    normal = np.linalg.svd(pool[best] - centre, full_matrices=False)[2][-1]
    normal = -normal if normal[1] > 0 else normal  # OpenCV y points down
    return normal, -float(normal @ centre)


def measure_floor(video: Path, video_sha: str) -> dict:
    """``{normal, offset, framesUsed, sampleFrameSeconds}`` or ``{reason}``; measurements are cached."""
    if reason := unavailable():
        return {"reason": reason}
    kept = cache.entry("depth", "floor.json", video_sha, MODEL_ID, SAMPLES,
                       hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    if kept.is_file():
        return json.loads(kept.read_text())
    try:
        images, times = _frames(video)
        planes = [plane for plane in map(floor_plane, predict_points(images) if images else []) if plane]
    except (OSError, ImportError, RuntimeError, ValueError, KeyError) as exc:  # optional evidence only
        print(f"unidepth failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return {"reason": "unidepth_inference_failed"}
    if not planes:
        return {"reason": "camera_floor_plane_unavailable"}
    normal = np.median([n for n, _ in planes], axis=0)
    result = {"normal": (normal / np.linalg.norm(normal)).tolist(),
              "offset": float(np.median([offset for _, offset in planes])),
              "framesUsed": len(planes), "sampleFrameSeconds": times}
    kept.parent.mkdir(parents=True, exist_ok=True)
    partial = kept.with_name(f"{kept.name}.{os.getpid()}.part")
    partial.write_text(json.dumps(result))
    partial.replace(kept)
    return result


def floor_evidence(video: Path, video_sha: str, camera: dict | None) -> tuple[dict | None, dict]:
    """(alignment for ``ground_metadata`` or None, diagnostic record).

    ``camera`` is the reconstruction's ``cameraRegistration``: it says where gravity is in camera space.
    """
    if camera is None:
        return None, {"applied": False, "reason": "camera_registration_missing"}
    floor = measure_floor(video, video_sha)
    if "reason" in floor:
        return None, {"applied": False, **floor}
    up = np.asarray(camera["rotationWorldToCamera"]) @ UP
    tilt = float(np.degrees(np.arccos(np.clip(np.dot(floor["normal"], up), -1, 1))))
    record = {"applied": tilt <= MAX_TILT_DEG, "tiltFromGravityDegrees": tilt, "modelName": MODEL_ID, **floor}
    if not record["applied"]:
        return None, {**record, "reason": "camera_floor_disagrees_with_gravity"}
    return {"modelName": MODEL_ID, "framesUsed": floor["framesUsed"],
            "sampleFrameSeconds": floor["sampleFrameSeconds"],
            "cameraGroundPlane": {"space": "camera", "normal": floor["normal"], "offset": floor["offset"]}}, record
