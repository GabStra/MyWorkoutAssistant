"""Cache exact MediaPipe observations independently of contact classification."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
from typing import Any
from urllib.request import urlopen

from ..contracts.foot_pose_binding import POLICY_VERSION


MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task"
# Classification changes reuse the exact same expensive landmark observations.
OBSERVATION_CACHE_VERSION = 3
LANDMARKS = {"left_shoulder": 11, "right_shoulder": 12,
             "left_elbow": 13, "right_elbow": 14, "left_wrist": 15, "right_wrist": 16,
             "left_hip": 23, "right_hip": 24, "left_knee": 25, "right_knee": 26,
             "left_ankle": 27, "right_ankle": 28, "left_heel": 29, "right_heel": 30,
             "left_toe": 31, "right_toe": 32}
_RUNTIME_WARNING_EMITTED = False

def _model_asset_path() -> Path:
    configured = os.environ.get("EXERCISE_MOTION_FOOT_LANDMARK_MODEL")
    return Path(configured) if configured else Path.home() / ".cache/myworkoutassistant/pose_models/pose_landmarker_full.task"


def _model_path() -> Path:
    path = _model_asset_path()
    if path.is_file():
        return path
    if os.environ.get("EXERCISE_MOTION_FOOT_LANDMARK_MODEL"):
        raise FileNotFoundError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".download") as stream:
        temporary = Path(stream.name)
        try:
            with urlopen(MODEL_URL, timeout=60) as response:
                while block := response.read(1024 * 1024):
                    stream.write(block)
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    except PermissionError:
        if not path.is_file():
            raise
        temporary.unlink(missing_ok=True)
    return path


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            hasher.update(block)
    return hasher.hexdigest()


def _observation_cache_path(cache_dir: Path, video_sha256: str, model_sha256: str) -> Path:
    return cache_dir / f"{video_sha256}.{model_sha256[:16]}.v{OBSERVATION_CACHE_VERSION}.json"


def _valid_observation_cache(payload: Any, video_sha256: str, model_sha256: str) -> bool:
    return bool(
        isinstance(payload, dict)
        and payload.get("available") is True
        and payload.get("observationCacheVersion") == OBSERVATION_CACHE_VERSION
        and payload.get("sourceVideoSha256") == video_sha256
        and payload.get("modelSha256") == model_sha256
    )


def copy_foot_landmark_cache(source_video_path: Path, target_video_path: Path) -> bool:
    """Copy verified observations only when both videos and model bytes match."""
    if not source_video_path.is_file() or not target_video_path.is_file():
        return False
    temporary: Path | None = None
    try:
        source_sha256 = _sha256_file(source_video_path)
        if source_sha256 != _sha256_file(target_video_path):
            return False
        model_path = _model_asset_path()
        if not model_path.is_file():
            return False
        model_sha256 = _sha256_file(model_path)
        source_cache = _observation_cache_path(
            source_video_path.parent / "foot_landmarks", source_sha256, model_sha256
        )
        payload = json.loads(source_cache.read_text(encoding="utf-8"))
        if not _valid_observation_cache(payload, source_sha256, model_sha256):
            return False
        target_cache = _observation_cache_path(
            target_video_path.parent / "foot_landmarks", source_sha256, model_sha256
        )
        if source_cache.resolve() == target_cache.resolve():
            return True
        target_cache.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="wb", dir=target_cache.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(source_cache.read_bytes())
        temporary.replace(target_cache)
        temporary = None
        return True
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def observe_foot_landmarks(video_path: Path, *, cache_dir: Path | None = None) -> dict[str, Any]:
    """Local tracked inference; cache identity includes exact video bytes."""
    digest = _sha256_file(video_path)
    cache_dir = cache_dir or video_path.parent / "foot_landmarks"
    configured_model = os.environ.get("EXERCISE_MOTION_FOOT_LANDMARK_MODEL")
    model_path = _model_asset_path()
    if configured_model and not model_path.is_file():
        raise FileNotFoundError(model_path)
    model_sha256 = _sha256_file(model_path) if model_path.is_file() else None
    cache = _observation_cache_path(cache_dir, digest, model_sha256) if model_sha256 else None
    if cache is not None and cache.is_file():
        try:
            payload = json.loads(cache.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = None
        if _valid_observation_cache(payload, digest, model_sha256):
            return payload
    try:
        import cv2
        import mediapipe as mp
    except ImportError as error:
        global _RUNTIME_WARNING_EMITTED
        if not _RUNTIME_WARNING_EMITTED:
            logging.getLogger(__name__).warning(
                "Heel/toe observation unavailable: install the motion extra in the active Python environment. "
                "Using legacy contact evidence, not observed foot-patch detection."
            )
            _RUNTIME_WARNING_EMITTED = True
        return {"available": False, "reason": f"foot_landmark_runtime_unavailable: {error}"}
    model_path = _model_path()
    model_sha256 = _sha256_file(model_path)
    cache = _observation_cache_path(cache_dir, digest, model_sha256)
    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path)),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        num_poses=1,
    )
    capture = cv2.VideoCapture(str(video_path))
    frames = []
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        if not capture.isOpened() or fps <= 0:
            raise ValueError(f"Cannot decode foot landmark source: {video_path}")
        image_width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        image_height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        with mp.tasks.vision.PoseLandmarker.create_from_options(options) as detector:
            index = 0
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                result = detector.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)),
                    round(index * 1000 / fps),
                )
                joints = {}
                if result.pose_landmarks and result.pose_world_landmarks:
                    for name, landmark_index in LANDMARKS.items():
                        point = result.pose_landmarks[0][landmark_index]
                        world = result.pose_world_landmarks[0][landmark_index]
                        joints[name] = {"image": [point.x, point.y], "world": [world.x, world.y, world.z],
                                        "confidence": min(point.visibility, point.presence)}
                frames.append({"timeSeconds": index / fps, "joints": joints})
                index += 1
    finally:
        capture.release()
    payload = {"available": True, "policyVersion": POLICY_VERSION,
               "observationCacheVersion": OBSERVATION_CACHE_VERSION,
               "sourceVideoSha256": digest, "modelSha256": model_sha256,
               "source": "mediapipe_full_heel_forefoot", "fps": fps, "frames": frames,
               "imageWidth": image_width, "imageHeight": image_height}
    cache_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache_dir, delete=False) as stream:
        json.dump(payload, stream)
        temporary = Path(stream.name)
    temporary.replace(cache)
    return payload


def load_cached_foot_landmarks(video_path: Path, *, cache_dir: Path | None = None) -> dict[str, Any] | None:
    """Load hash-bound landmark observations without downloading or running a model."""
    if not video_path.is_file():
        return None
    try:
        digest = _sha256_file(video_path)
        cache_dir = cache_dir or video_path.parent / "foot_landmarks"
        configured_model = os.environ.get("EXERCISE_MOTION_FOOT_LANDMARK_MODEL")
        model_path = _model_asset_path()
        required_model_hash = (
            _sha256_file(model_path)
            if (configured_model and model_path.is_file())
            else None
        )
        if configured_model and required_model_hash is None:
            return None
        matching: list[dict[str, Any]] = []
        for cache in cache_dir.glob(f"{digest}.*.v{OBSERVATION_CACHE_VERSION}.json"):
            try:
                payload = json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                continue
            model_sha256 = payload.get("modelSha256") if isinstance(payload, dict) else None
            if (isinstance(model_sha256, str) and len(model_sha256) == 64
                    and _observation_cache_path(cache_dir, digest, model_sha256).name == cache.name
                    and _valid_observation_cache(payload, digest, model_sha256)):
                if required_model_hash is not None and model_sha256 != required_model_hash:
                    continue
                matching.append(payload)
        model_hashes = {payload["modelSha256"] for payload in matching}
        return matching[0] if len(model_hashes) == 1 and matching else None
    except OSError:
        return None
