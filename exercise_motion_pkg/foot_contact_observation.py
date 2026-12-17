"""Observe heel/forefoot contact from the exact source, independently of RECONSTRUCTION."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any
from urllib.request import urlopen

import numpy as np
from .contact_constraints import contact_frame_bounds, is_stationary_contact

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task"
POLICY_VERSION = 24
# Classification changes reuse the exact same expensive landmark observations.
OBSERVATION_CACHE_VERSION = 3
LANDMARKS = {"left_shoulder": 11, "right_shoulder": 12,
             "left_elbow": 13, "right_elbow": 14, "left_wrist": 15, "right_wrist": 16,
             "left_hip": 23, "right_hip": 24, "left_knee": 25, "right_knee": 26,
             "left_ankle": 27, "right_ankle": 28, "left_heel": 29, "right_heel": 30,
             "left_toe": 31, "right_toe": 32}
_RUNTIME_WARNING_EMITTED = False

_SOURCE_POSE_ANKLE_MAX_NORMALIZED_DISTANCE = 0.08
_SOURCE_POSE_ANKLE_MAX_PIXEL_FOOT_RATIO = 0.5
_SOURCE_POSE_ANKLE_MAX_PIXEL_IMAGE_RATIO = 0.003
# A frame may resolve to the nearest pose sample only inside that sample's
# actual observation cell (half of the measured sampling interval). A wider
# query would invent support across a genuinely uncovered source gap.
_SOURCE_POSE_SAMPLE_BOUNDARY_MAX_TOLERANCE_SECONDS = 0.5
_SOURCE_POSE_SAMPLE_CLOCK_MIN_SAMPLE_COUNT = 5
_SOURCE_POSE_SAMPLE_TOLERANCE_SOURCE_ACTUAL = "actual_sample_interval"
_SOURCE_POSE_SAMPLE_TOLERANCE_SOURCE_EXPLICIT = "explicit_contract"


def _source_pose_digest(source_pose: dict[str, Any]) -> str:
    from .pose_fidelity import _canonical_source_pose_sha256

    return _canonical_source_pose_sha256(source_pose)


def _source_pose_frame_times(source_pose: dict[str, Any]) -> list[float]:
    """Return the ordered finite source-pose sample clock from its own frames."""
    times = []
    for frame in source_pose.get('frames') or []:
        if not isinstance(frame, dict):
            continue
        try:
            frame_time = float(frame.get('sourceTimeSec', frame.get('timeSec')))
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(frame_time):
            times.append(frame_time)
    times.sort()
    return times


def source_pose_sample_interval_seconds(sample_times: Any):
    """Median observed spacing of an actual source-pose clock, if measurable."""
    times = []
    for value in sample_times or []:
        try:
            time_value = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(time_value):
            times.append(time_value)
    times.sort()
    if len(times) < _SOURCE_POSE_SAMPLE_CLOCK_MIN_SAMPLE_COUNT:
        return None
    gaps = np.diff(np.asarray(times, dtype=float))
    positive = gaps[gaps > 1e-9]
    if not len(positive):
        return None
    return float(np.median(positive))


def source_pose_representative_sample_interval_seconds(source_pose: dict[str, Any]):
    """Median observed spacing of the payload's own frame clock."""
    return source_pose_sample_interval_seconds(
        _source_pose_frame_times(source_pose) if isinstance(source_pose, dict) else [])


def source_pose_sample_boundary_tolerance_details(source_pose: dict[str, Any]):
    """Resolve the time-match bound from the actual sample clock.

    The stored field is producer metadata. Older payloads derived it from the
    *requested* FPS (for example 0.5 / 8 Hz) even when the decoder could only
    deliver every fourth 29.97 fps frame (7.49 Hz). That nominal half-step is
    smaller than the real half-cell and turns legitimate in-cell frames into
    "unknown". Prefer the measured interval; honor an explicit contract limit;
    fall back to the stored value only when the clock cannot be measured.
    """
    if not isinstance(source_pose, dict):
        return None, None
    try:
        stored = float(source_pose.get('sourcePoseSampleBoundaryToleranceSeconds'))
    except (TypeError, ValueError, OverflowError):
        stored = None
    if stored is not None and (not np.isfinite(stored) or stored < 0.):
        stored = None
    declared_source = str(
        source_pose.get('sourcePoseSampleBoundaryToleranceSource') or ''
    ).casefold()
    if declared_source == _SOURCE_POSE_SAMPLE_TOLERANCE_SOURCE_EXPLICIT and stored is not None:
        return stored, _SOURCE_POSE_SAMPLE_TOLERANCE_SOURCE_EXPLICIT
    interval = source_pose_representative_sample_interval_seconds(source_pose)
    if interval is not None:
        return (
            min(_SOURCE_POSE_SAMPLE_BOUNDARY_MAX_TOLERANCE_SECONDS, interval * .5),
            _SOURCE_POSE_SAMPLE_TOLERANCE_SOURCE_ACTUAL,
        )
    return stored, ("stored" if stored is not None else None)


def source_pose_sample_boundary_tolerance_seconds(source_pose: dict[str, Any]):
    return source_pose_sample_boundary_tolerance_details(source_pose)[0]


def _source_pose_frame_at_time(source_pose: dict[str, Any], source_time: float):
    frames = source_pose.get('frames') or []
    timed = []
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            continue
        try:
            frame_time = float(frame.get('sourceTimeSec', frame.get('timeSec')))
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(frame_time):
            timed.append((frame_time, index, frame))
    if not timed:
        return None
    timed.sort(key=lambda row: (row[0], row[1]))
    nearest = min(timed, key=lambda row: (abs(row[0] - source_time), row[1]))
    tolerance = source_pose_sample_boundary_tolerance_seconds(source_pose)
    if tolerance is None:
        if len(timed) < 2:
            return None
        times = np.asarray([row[0] for row in timed], dtype=float)
        gaps = np.diff(times)
        positive = gaps[gaps > 1e-9]
        if not len(positive):
            return None
        tolerance = float(np.median(positive) * .5)
    if abs(nearest[0] - source_time) > tolerance + 1e-7:
        return None
    return {'frameIndex': nearest[1], 'sourceTimeSec': nearest[0], 'frame': nearest[2]}


def _source_pose_ankle_association(ankle_image, toe_image, reference_ankle, image_axes):
    if reference_ankle is None or len(reference_ankle) < 2:
        return None
    ankle = np.asarray(ankle_image, dtype=float)
    toe = np.asarray(toe_image, dtype=float)
    reference = np.asarray(reference_ankle[:2], dtype=float)
    if (ankle.shape != (2,) or toe.shape != (2,) or reference.shape != (2,)
            or not np.isfinite(ankle).all() or not np.isfinite(toe).all()
            or not np.isfinite(reference).all()):
        return None
    pixel_distance = float(np.linalg.norm((ankle - reference) * image_axes))
    normalized_distance = float(np.linalg.norm(ankle - reference))
    ray_pixel_length = float(np.linalg.norm((toe - ankle) * image_axes))
    max_pixel_distance = max(
        _SOURCE_POSE_ANKLE_MAX_PIXEL_IMAGE_RATIO * float(np.min(image_axes)),
        _SOURCE_POSE_ANKLE_MAX_PIXEL_FOOT_RATIO * ray_pixel_length,
    )
    return {
        'normalizedDistance': normalized_distance,
        'pixelDistance': pixel_distance,
        'maximumPixelDistance': max_pixel_distance,
        'passed': (normalized_distance <= _SOURCE_POSE_ANKLE_MAX_NORMALIZED_DISTANCE
                   and pixel_distance <= max_pixel_distance),
    }


def foot_patch_classification_policy_stale(patch):
    """Classification freshness is independent of the landmark/pose identity."""
    return bool(
        isinstance(patch, dict)
        and patch.get('available') is True
        and patch.get('source') == 'mediapipe_full_heel_forefoot'
        and patch.get('policyVersion') != POLICY_VERSION
    )


def foot_patch_pose_binding_failure(patch, source_pose):
    """Compatibility readiness gate for fitting and shoe-calibration consumers.

    Keep existing consumers fail-closed on stale classification, but distinguish
    it from invalid identity. Identity-only audits use the dedicated validator.
    """
    failure = foot_patch_source_pose_identity_failure(patch, source_pose)
    if failure:
        return failure
    if foot_patch_classification_policy_stale(patch):
        return 'foot_patch_classification_stale'
    return None


def foot_patch_source_pose_identity_failure(patch, source_pose):
    """Validate MediaPipe foot rays against the exact source-pose payload they used."""
    if not isinstance(patch, dict) or patch.get('available') is not True:
        return None
    if patch.get('source') != 'mediapipe_full_heel_forefoot':
        return None
    if not isinstance(source_pose, dict) or not isinstance(source_pose.get('frames'), list):
        return 'foot_patch_source_pose_missing'
    try:
        pose_digest = _source_pose_digest(source_pose)
    except (TypeError, ValueError, OverflowError):
        return 'foot_patch_source_pose_digest_invalid'
    if patch.get('sourcePosePayloadSha256') != pose_digest:
        return 'foot_patch_source_pose_digest_mismatch'
    pose_frames = source_pose.get('frames') or []
    if patch.get('sourcePoseFrameCount') != len(pose_frames):
        return 'foot_patch_source_pose_frame_count_mismatch'
    expected_tolerance = source_pose_sample_boundary_tolerance_seconds(source_pose)
    patch_tolerance = patch.get('sourcePoseSampleBoundaryToleranceSeconds')
    try:
        patch_tolerance = float(patch_tolerance)
    except (TypeError, ValueError, OverflowError):
        return 'foot_patch_source_pose_sampling_tolerance_mismatch'
    if (expected_tolerance is None
            or not np.isfinite(patch_tolerance)
            or abs(patch_tolerance - expected_tolerance) > 1e-9):
        return 'foot_patch_source_pose_sampling_tolerance_mismatch'
    patch_video = str(patch.get('sourceVideoSha256') or '').casefold()
    pose_video = str(patch.get('sourcePoseVideoSha256') or '').casefold()
    embedded_pose_video = str(source_pose.get('sourceVideoSha256') or '').casefold()
    if not patch_video or pose_video != patch_video or (embedded_pose_video and embedded_pose_video != patch_video):
        return 'foot_patch_source_video_binding_mismatch'
    if patch.get('sourceTimeBasis') != 'absolute_source_video':
        return 'foot_patch_source_clock_basis_missing'
    try:
        patch_origin = float(patch.get('sourceTimeOriginSec'))
        pose_origin = float(source_pose.get('sourceTimeOriginSec', 0.))
        source_times = np.asarray(patch.get('sourceTimesSec'), dtype=float)
    except (TypeError, ValueError, OverflowError):
        return 'foot_patch_source_clock_invalid'
    if (not np.isfinite(patch_origin) or not np.isfinite(pose_origin)
            or abs(patch_origin - pose_origin) > 1e-7
            or source_times.shape != (int(patch.get('sourceFrameCount') or -1),)
            or not np.isfinite(source_times).all()
            or (len(source_times) > 1 and np.any(np.diff(source_times) <= 0.))):
        return 'foot_patch_source_clock_mismatch'
    try:
        image_width = float(patch.get('imageWidth'))
        image_height = float(patch.get('imageHeight'))
    except (TypeError, ValueError, OverflowError):
        return 'foot_patch_image_dimensions_missing'
    axes = np.asarray([image_width, image_height], dtype=float)
    if not np.isfinite(axes).all() or np.any(axes <= 0.):
        return 'foot_patch_image_dimensions_invalid'
    try:
        pose_axes = np.asarray([source_pose.get('imageWidth'), source_pose.get('imageHeight')], dtype=float)
    except (TypeError, ValueError, OverflowError):
        pose_axes = np.asarray([], dtype=float)
    if (pose_axes.shape == (2,) and np.isfinite(pose_axes).all()
            and not np.allclose(axes, pose_axes, atol=1e-7, rtol=0.)):
        return 'foot_patch_image_dimensions_mismatch'
    for side in ('left', 'right'):
        foot = (patch.get('feet') or {}).get(side) or {}
        states = foot.get('states') or []
        rays = foot.get('rayObservations') or []
        rays_by_time = {}
        for row in rays:
            if not isinstance(row, dict):
                return 'foot_patch_ray_binding_malformed'
            try:
                sample_time = float(row.get('sourceTimeSec'))
                observation_index = int(row.get('sourceFrameIndex'))
                frame_index = int(row.get('referenceFrameIndex'))
                ref_time = float(row.get('referenceFrameSourceTimeSec'))
                ankle_image = row.get('sourceAnkleImagePoint')
                toe_image = row.get('sourceToeImagePoint')
                reference_receipt = np.asarray(row.get('referenceAnkleImagePoint'), dtype=float)
                stored_distance = float(row.get('ankleAssociationDistanceNormalized'))
                stored_pixel_distance = float(row.get('ankleAssociationDistancePixels'))
            except (TypeError, ValueError, OverflowError):
                return 'foot_patch_ray_binding_missing'
            if (observation_index < 0 or observation_index >= len(source_times)
                    or abs(float(source_times[observation_index]) - sample_time) > 1e-7):
                return 'foot_patch_ray_observation_clock_mismatch'
            frame_match = _source_pose_frame_at_time(source_pose, sample_time)
            if frame_match is None:
                return 'foot_patch_ray_source_time_unmatched'
            if (frame_match['frameIndex'] != frame_index
                    or abs(frame_match['sourceTimeSec'] - ref_time) > 1e-7):
                return 'foot_patch_ray_source_frame_mismatch'
            reference = (frame_match['frame'].get('joints') or {}).get(f'{side}_ankle')
            try:
                reference = np.asarray(reference, dtype=float)
            except (TypeError, ValueError, OverflowError):
                return 'foot_patch_ray_source_ankle_missing'
            if (reference_receipt.shape != (2,) or not np.isfinite(reference_receipt).all()
                    or not np.allclose(reference_receipt, reference[:2], atol=1e-7, rtol=0.)):
                return 'foot_patch_ray_source_ankle_receipt_mismatch'
            measured = _source_pose_ankle_association(ankle_image, toe_image, reference, axes)
            if measured is None:
                return 'foot_patch_ray_source_ankle_missing'
            if (abs(measured['normalizedDistance'] - stored_distance) > 1e-6
                    or abs(measured['pixelDistance'] - stored_pixel_distance) > 1e-4):
                return 'foot_patch_ray_source_ankle_receipt_mismatch'
            if not measured['passed']:
                return 'foot_patch_ray_source_ankle_disagreement'
            if sample_time in rays_by_time:
                return 'foot_patch_ray_duplicate_source_time'
            rays_by_time[sample_time] = row
        for index, state in enumerate(states):
            if str(state).casefold() != 'full_sole':
                continue
            if index >= len(source_times):
                return 'foot_patch_full_sole_clock_missing'
            if not any(abs(sample_time - float(source_times[index])) <= 1e-7 for sample_time in rays_by_time):
                return 'foot_patch_full_sole_without_pose_bound_ray'
    return None


def _patch_source_timing_metadata(frames, source_origin, source_fps=None):
    """Persist the same absolute source clock used by heel observations."""
    source_times = [float(source_origin) + float(frame['timeSeconds']) for frame in frames]
    result = {
        'sourceTimeBasis': 'absolute_source_video',
        'sourceTimeOriginSec': float(source_origin),
        'sourceTimesSec': source_times,
        'sourceStartTimeSec': source_times[0],
        'sourceEndTimeSec': source_times[-1],
    }
    if source_fps is not None:
        fps = float(source_fps)
        if np.isfinite(fps) and fps > 0.:
            # Duration is relative to the source origin; callers add the
            # origin only when comparing absolute source-video timestamps.
            result['sourceVideoDurationSec'] = len(source_times) / fps
    return result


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


def _materialize_foot_patch_contacts(
    *, side, states, valid, toe_valid, heel_points, toe_points, foot_sizes, image_pitch,
    world_pitch, image_only_toe, unresolved_heel_recontact, references,
    tolerances, uncalibrated_toe, uncalibrated_surface_kind, support_contacts,
    observed_ground_full_sole=None,
    observed_ground_measurement="image_heel_toe_ground_line_tracking",
    observed_toe_grounded=None,
    independent_surface_kind=None,
):
    def run_has_stationary_ankle_support(run_start, run_end):
        """Whether an independently observed stationary ankle spans this run.

        The source-pose support observation owns ankle stationarity only. Its
        contact covers whole source-sampling cells, so a correct source clock
        joins adjacent cells into one stance. That still cannot establish a
        fixed toe material point: an ankle may stay in place while the toe
        rotates or slides. The local toe spread remains the sole authority for
        a horizontal toe anchor; ankle support can only retain contact presence
        as the existing height-only representation.
        """
        for candidate in support_contacts or ():
            if not isinstance(candidate, dict) or not is_stationary_contact(candidate):
                continue
            if candidate.get('jointName') != f'{side}_ankle':
                continue
            first, last = contact_frame_bounds(candidate, count)
            if first <= run_start and run_end - 1 <= last:
                return True
        return False

    contacts = []
    count = len(states)
    start = 0
    while start < count:
        end = start + 1
        while end < count and states[end] == states[start]:
            end += 1
        state = states[start]
        if end - start < 3:
            states[start:end] = ["unknown"] * (end - start)
        elif state not in {"unknown", "airborne"}:
            anchor_points = heel_points[start:end] if state == "heel_only" else toe_points[start:end]
            scale = float(np.median(foot_sizes[start:end]))
            chunks = np.array_split(anchor_points, min(3, len(anchor_points)))
            centers = np.array([np.median(chunk, axis=0) for chunk in chunks])
            spread = float(np.linalg.norm(np.ptp(centers, axis=0)))
            stationary = spread <= max(0.005, scale * 0.15)
            ankle_height_support = False
            if state == 'toe_only' and np.any(image_only_toe[start:end]) and not stationary:
                states[start:end] = ['unknown'] * (end - start)
                start = end
                continue
            # An uncalibrated forefoot needs the same robust stationarity test
            # used above: per-frame peak-to-peak extrema include landmark
            # jitter and can accumulate across a long episode even when the
            # visible toe never leaves the ground. Reject only when the
            # chunk-median anchor actually moves.
            observed_ground_run = bool(
                state == 'full_sole' and observed_ground_full_sole is not None
                and np.all(np.asarray(observed_ground_full_sole, dtype=bool)[start:end]))
            observed_forefoot_height_support = False
            if uncalibrated_toe and not stationary and not observed_ground_run:
                # A stationary ankle proves support presence, not a stationary
                # toe. Keep the observed contact as height-only and leave the
                # horizontal motion unresolved instead of fabricating a toe
                # anchor from ankle evidence. A full sole whose flatness is
                # grounded on the observed image ground line is a different
                # claim: its horizontal anchor is corroborated by whole-shoe
                # material tracking, not by the single toe landmark, so it is
                # retained for that corroboration instead of being discarded
                # here.
                ankle_height_support = (state == 'toe_only'
                                        and run_has_stationary_ankle_support(start, end))
                if (not ankle_height_support and state == 'toe_only'
                        and observed_toe_grounded is not None):
                    grounded = np.asarray(observed_toe_grounded, dtype=bool)[start:end]
                    if (grounded.size == (end - start)
                            and (end - start) >= OBSERVED_GROUND_MIN_RUN_FRAMES
                            and bool(grounded.all())):
                        # The observed toe endpoint sits on the calibrated image
                        # ground line for the whole run, so the forefoot is on
                        # the ground even though its horizontal position and the
                        # ankle are not stationary. Represent that observed
                        # forefoot support as height-only (vertical) contact
                        # instead of discarding the plant or inventing a
                        # horizontal anchor that the source does not prove.
                        observed_forefoot_height_support = True
                if not (ankle_height_support or observed_forefoot_height_support):
                    states[start:end] = ['unknown'] * (end - start)
                    start = end
                    continue
            lift_ratio = 0.0
            if state in {"toe_only", "heel_only"} and not uncalibrated_toe:
                lift_angle = min(
                    max(0.0, float(np.median(np.abs(track[start:end] - center))) - tolerance)
                    for track, center, tolerance in zip(
                        (image_pitch, world_pitch), references, tolerances
                    )
                )
                lift_ratio = float(np.sin(min(lift_angle, np.pi / 2)))
            contact = {
                "jointName": f"{side}_foot", "supportKind": "observed_foot_patch",
                "contactState": state,
                "contactMotion": ("stationary" if (stationary or ankle_height_support)
                                  else "unknown"),
                "verticalOnly": (state == "heel_only" or ankle_height_support
                                 or observed_forefoot_height_support),
                "startRatio": start / max(1, count - 1),
                "endRatio": (end - 1) / max(1, count - 1), "confidence": 0.8,
                "source": "observed_heel_and_forefoot", "anchorImageSpread": spread,
                "minimumLiftRatio": lift_ratio,
            }
            if state == 'toe_only' and np.any(image_only_toe[start:end]):
                contact['heelPhaseEvidence'] = {
                    'source': 'image_only_toe_pitch', 'worldHeightResolved': False,
                }
            elif state == 'toe_only' and np.any(unresolved_heel_recontact[start:end]):
                contact['heelPhaseEvidence'] = {
                    'source': 'heel_recontact_unresolved', 'worldHeightResolved': False,
                }
            if observed_forefoot_height_support:
                # The measured image ground line only proves the observed toe
                # endpoint is *compatible* with continuous ground over this run;
                # it does not independently prove contact, a toe-only (versus
                # flat-sole) heel state, stationarity, or the surface identity.
                # Keep the legitimate height-only binding, but leave horizontal
                # motion, world support and the support surface unresolved
                # unless a separate observation supplies them. Never promote the
                # whole run from this mask alone.
                contact['source'] = 'observed_image_ground_line_forefoot_height_only'
                contact['observedGroundEvidence'] = {
                    'source': observed_ground_measurement,
                    'contactState': 'toe_only',
                    'independentSupport': False,
                    'heelState': 'unresolved',
                    'soleFlatness': 'unresolved',
                    'worldSupport': 'height_only',
                    'horizontalMotion': 'unresolved',
                }
                if independent_surface_kind is not None:
                    contact['surfaceKind'] = independent_surface_kind
                else:
                    # No independent surface: keep one unresolved height-only
                    # row (presence/clearance) instead of resolving a world
                    # floor from the image mask. This is the legitimate
                    # vertical-only capability without a fabricated world pin.
                    contact['worldHeightResolved'] = False
            elif uncalibrated_toe and uncalibrated_surface_kind is not None:
                contact['surfaceKind'] = uncalibrated_surface_kind
                contact['source'] = (
                    'exact_visual_contact_and_independent_stationary_toe' if stationary
                    else 'exact_visual_contact_and_independent_stationary_ankle_height_only'
                )
            if (state == 'full_sole' and observed_ground_full_sole is not None
                    and uncalibrated_surface_kind != 'observed_raised_support_surface'
                    and np.all(np.asarray(observed_ground_full_sole, dtype=bool)[start:end])):
                # Observed-image ground line proves this run is a level sole on
                # the floor even when the reconstructed ankle was not
                # independently stationary. Keep the geometry provenance so a
                # floor-anchored material target can be attributed to the
                # measured heel-toe ground line, not to a detector confidence.
                contact['surfaceKind'] = 'ground'
                contact['source'] = (
                    'observed_calibrated_ground_sole_pitch'
                    if observed_ground_measurement == 'calibrated_ground_pitch'
                    else 'observed_image_ground_line_level_sole')
                contact['observedGroundEvidence'] = {
                    'source': observed_ground_measurement,
                    'contactState': 'full_sole',
                }
            if ankle_height_support:
                # The current non-calibrated forefoot observation cannot resolve
                # its world height. The height-only consumer must not invent it.
                contact['worldHeightResolved'] = False
            if state == 'full_sole' and stationary:
                for candidate_index, candidate in enumerate(support_contacts):
                    first, last = contact_frame_bounds(candidate, count)
                    if (candidate.get('jointName') == f'{side}_ankle'
                            and is_stationary_contact(candidate)
                            and first <= start and end - 1 <= last):
                        # Missing heel observations split patches, not an
                        # independently observed stationary stance.
                        contact['ankleAnchorGroupId'] = f'{side}:ankle:{candidate_index}'
                        break
            contacts.append(contact)
        start = end
    assign_stationary_anchor_groups(
        contacts, side=side, valid=valid, toe_valid=toe_valid, toe_points=toe_points,
        foot_sizes=foot_sizes, states=states,
    )
    return contacts


def recover_missing_heel_vectors(patch, pose, video):
    """Retry missing heel landmarks on a person crop without inferring contact."""
    feet = patch.get('feet') or {}
    missing = [side for side, data in feet.items()
               if side in ('left', 'right') and isinstance(data, dict) and data.get('rayObservations')
               and data.get('states') and len(data['states']) == len(patch.get('sourceTimesSec') or ())
               and not data.get('heelImageObservations')
               and data.get('reason') == 'no_observed_stance_calibration']
    if (not missing or not video or not pose or not _model_asset_path().is_file()
            or patch.get('sourceTimeOriginSec') != 0
            or foot_patch_pose_binding_failure(patch, pose)
            or _sha256_file(video) != patch.get('sourceVideoSha256')):
        return patch
    width, height = patch['imageWidth'], patch['imageHeight']
    xs = [joint[0] for frame in pose['frames'] for joint in frame['joints'].values()
          if joint and np.isfinite(joint[0])]
    if not xs or width <= height:
        return patch
    import copy
    import cv2
    import mediapipe as mp
    left = max(0, min(round(width * (min(xs) + max(xs)) / 2 - height / 2), width - height))
    model = _model_asset_path()
    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
        running_mode=mp.tasks.vision.RunningMode.IMAGE, num_poses=1)
    times = patch['sourceTimesSec']
    needed = {row['sourceFrameIndex'] for side in missing for row in feet[side]['rayObservations']}
    frames = [{'timeSeconds': t, 'joints': {}} for t in times]
    capture = cv2.VideoCapture(str(video))
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if fps <= 0 or not np.allclose(times, np.arange(len(times)) / fps, rtol=0, atol=1e-6):
            return patch
        with mp.tasks.vision.PoseLandmarker.create_from_options(options) as detector:
            for index in range(len(times)):
                ok, image = capture.read()
                if not ok or image.shape[:2] != (height, width):
                    return patch
                if index not in needed:
                    continue
                rgb = cv2.cvtColor(image[:, left:left + height], cv2.COLOR_BGR2RGB)
                result = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
                if result.pose_landmarks:
                    for name, landmark in LANDMARKS.items():
                        point = result.pose_landmarks[0][landmark]
                        frames[index]['joints'][name] = {
                            'image': [(left + height * point.x) / width, point.y],
                            'confidence': min(point.visibility, point.presence)}
    finally:
        capture.release()
    recovered = copy.deepcopy(patch)
    model_digest = _sha256_file(model)
    for side in missing:
        rays = {row['sourceFrameIndex']: row for row in feet[side]['rayObservations']}
        rows = _heel_image_observations(frames=frames, side=side, source_origin=0.,
            image_width=width, image_height=height, states=feet[side]['states'])
        for row in rows:
            index = row['sourceFrameIndex']
            ray = rays.get(index)
            joints = frames[index]['joints']
            ankle, toe = joints[side + '_ankle'], joints[side + '_toe']
            if (not ray or ankle['confidence'] < .8
                    or abs(ray['sourceTimeSec'] - times[index]) > 1e-6):
                continue
            axes = np.array([width, height])
            matches = [_source_pose_ankle_association(
                ankle['image'], toe['image'], ray.get(key), axes)
                for key in ('referenceAnkleImagePoint', 'sourceAnkleImagePoint')]
            matches.append(_source_pose_ankle_association(
                toe['image'], ankle['image'], ray.get('sourceToeImagePoint'), axes))
            if not all(match and match['passed'] for match in matches):
                continue
            row['measurementBasis'] = 'mediapipe_person_crop'
            row['cropPixels'] = [left, 0, height, height]
            row['modelSha256'] = model_digest
            recovered['feet'][side].setdefault('heelImageObservations', []).append(row)
    return recovered


def _heel_image_observations(
    *, frames, side, source_origin, image_width, image_height, states,
    stationary_groups_by_frame=None,
    neutral_forefoot_only=None,
):
    rows = []
    for index, frame in enumerate(frames):
        heel = frame['joints'].get(f'{side}_heel')
        toe = frame['joints'].get(f'{side}_toe')
        if (not heel or not toe or heel['confidence'] < .8 or toe['confidence'] < .8
                or any(not np.isfinite(point['image']).all()
                       or any(value < 0.0 or value > 1.0 for value in point['image'])
                       for point in (heel, toe))):
            continue
        row = {
            'sourceTimeSec': source_origin + float(frame['timeSeconds']),
            'sourceFrameIndex': int(index),
            'sourceFeature': 'anatomical_heel_to_toe',
            'heelImagePoint': [float(heel['image'][0] * image_width / image_height),
                               float(heel['image'][1])],
            'toeImagePoint': [float(toe['image'][0] * image_width / image_height),
                              float(toe['image'][1])],
            'heelConfidence': float(heel['confidence']),
            'toeConfidence': float(toe['confidence']),
            'state': states[index],
            'stationaryAnchorGroupId': (stationary_groups_by_frame or {}).get(index),
        }
        if (states[index] == 'toe_only' and neutral_forefoot_only is not None
                and bool(neutral_forefoot_only[index])):
            row['heelStateEvidence'] = {
                'state': 'unknown',
                'reason': 'neutral_pitch_with_reviewed_forefoot_contact',
                'sourceFrameIndex': int(index),
                'sourceTimeSec': row['sourceTimeSec'],
            }
        rows.append(row)
    return rows


def _preserve_heel_release_until_recontact(
    *, side, states, contacts, valid, toe_valid, heel_points, toe_points, foot_sizes,
    heel_toe_confidence, image_axes, unresolved_heel_recontact,
):
    """Keep a toe-pivot state until heel position returns to its stance track.

    Neutral sole pitch is not positive heel-contact evidence. A recontact must
    return the heel to the same observed stationary-toe anchor within the
    high-confidence pre-release measurement envelope for three frames.
    """
    count = len(states)
    indexed_contacts = []
    for contact in contacts:
        if contact.get('jointName') != f'{side}_foot':
            continue
        start, end = contact_frame_bounds(contact, count)
        indexed_contacts.append((start, end, contact))
    indexed_contacts.sort(key=lambda row: (row[0], row[1]))

    trusted_fullsole: dict[str, list[int]] = {}
    pending_release: dict[str, dict[str, Any]] = {}
    previous_end = -1
    for start, end, contact in indexed_contacts:
        if any(state == 'airborne' for state in states[previous_end + 1:start]):
            # A flight separates ground episodes. A later landing must establish
            # its own stance track instead of inheriting the pre-flight toe pivot.
            pending_release.clear()
            trusted_fullsole.clear()
        contact_state = contact.get('contactState')
        group = contact.get('anchorGroupId')
        indexes = list(range(start, end + 1))
        reliable = [
            index for index in indexes
            if valid[index] and heel_toe_confidence[index] >= .8
        ]
        if contact_state == 'airborne':
            pending_release.clear()
            trusted_fullsole.clear()
            previous_end = end
            continue
        if contact_state == 'toe_only':
            if group is not None:
                pending_release[group] = {
                    'lastToeOnlyEnd': end,
                    'baselineIndexes': list(trusted_fullsole.get(group, [])),
                }
            previous_end = end
            continue
        if contact_state != 'full_sole':
            previous_end = end
            continue

        if not pending_release:
            if group is not None:
                trusted_fullsole.setdefault(group, []).extend(reliable)
            previous_end = end
            continue

        release = pending_release.get(group) if group is not None else None
        if release is None:
            # A different or unlinked anchor after a pivot is a new, unresolved
            # ground pose until its heel contact is independently established.
            states[start:end + 1] = ['unknown'] * (end - start + 1)
            previous_end = end
            continue

        baseline_indexes = [
            index for index in release['baselineIndexes']
            if index < start and valid[index] and heel_toe_confidence[index] >= .8
        ]
        returned = np.zeros(count, dtype=bool)
        if len(baseline_indexes) >= 3:
            toe_anchor = np.median(toe_points[baseline_indexes], axis=0)
            baseline_heel_offsets = (heel_points[baseline_indexes] - toe_anchor) * image_axes
            stance_center = np.median(baseline_heel_offsets, axis=0)
            baseline_residuals = np.linalg.norm(
                baseline_heel_offsets - stance_center, axis=1,
            )
            noise_radius = float(np.quantile(baseline_residuals, .95, method='higher'))
            for index in reliable:
                heel_offset = (heel_points[index] - toe_anchor) * image_axes
                returned[index] = np.linalg.norm(heel_offset - stance_center) <= noise_radius

        recontact_start = None
        run = 0
        for index in indexes:
            run = run + 1 if returned[index] else 0
            if run >= 3:
                recontact_start = index - 2
                break

        toe_supported_start = release['lastToeOnlyEnd'] + 1
        toe_supported_end = release['lastToeOnlyEnd']
        if group is not None and len(baseline_indexes) >= 3:
            toe_anchor = np.median(toe_points[baseline_indexes], axis=0)
            baseline_size = float(np.median(foot_sizes[baseline_indexes]))
            toe_tolerance_pixels = max(.005 * min(image_axes), baseline_size * .15 * min(image_axes))
            for index in range(toe_supported_start, end + 1):
                if not toe_valid[index]:
                    break
                if np.linalg.norm((toe_points[index] - toe_anchor) * image_axes) > toe_tolerance_pixels:
                    break
                toe_supported_end = index
        contiguous_toe_support = toe_supported_end >= toe_supported_start
        if recontact_start is None:
            states[start:end + 1] = ['unknown'] * (end - start + 1)
            if contiguous_toe_support:
                states[toe_supported_start:toe_supported_end + 1] = ['toe_only'] * (
                    toe_supported_end - toe_supported_start + 1
                )
                unresolved_heel_recontact[toe_supported_start:toe_supported_end + 1] = True
            previous_end = end
            continue

        if recontact_start > start:
            states[start:recontact_start] = ['unknown'] * (recontact_start - start)
        if contiguous_toe_support:
            prefix_end = min(toe_supported_end, recontact_start - 1)
            if prefix_end >= toe_supported_start:
                states[toe_supported_start:prefix_end + 1] = ['toe_only'] * (
                    prefix_end - toe_supported_start + 1
                )
                unresolved_heel_recontact[toe_supported_start:prefix_end + 1] = True
        for index in range(recontact_start, end + 1):
            states[index] = 'full_sole' if returned[index] else 'unknown'
        pending_release.pop(group, None)
        trusted_fullsole.setdefault(group, []).extend(
            index for index in indexes if returned[index]
        )
        previous_end = end


def _reviewed_sole_mode_masks(evidence, observations, side, source_pose=None, *,
                            conflicts=None, authoritative_forefoot=None):
    """Use exact-video visual sole facts, never reconstructed support candidates."""
    from .body_support_observation import _CONTACT_TIMELINE_FOOT_BATCH_SIZE
    frames = observations.get('frames') or []
    neutral = np.zeros(len(frames), dtype=bool)
    contact = np.zeros(len(frames), dtype=bool)
    forefoot_only = np.zeros(len(frames), dtype=bool)
    heel_only = np.zeros(len(frames), dtype=bool)
    stationary = np.zeros(len(frames), dtype=bool)
    exact_fullsole = np.zeros(len(frames), dtype=bool)
    exact_heel_only = np.zeros(len(frames), dtype=bool)
    # Which sole mode each frame-specific atlas row asserted. Kept separately
    # from the coarse chunk decisions and from the exact_fullsole bit so a
    # contradictory exact body row can contest (rather than silently inherit)
    # the atlas classification.
    atlas_sole_modes = {}
    digest = observations.get('sourceVideoSha256')
    if not isinstance(digest, str) or not digest or evidence.get('sourceVideoSha256') != digest:
        return (neutral, contact, forefoot_only, heel_only, stationary,
                exact_fullsole, exact_heel_only)
    review = evidence.get('stationarySoleIntervalReview') or {}
    finding = (review.get('feet') or {}).get(side) or {}
    decisions = finding.get('decisions')
    frames_per_chunk = review.get('framesPerChunk')
    allowed = {'stationary_full_sole_ground', 'stationary_forefoot_ground',
               'stationary_heel_ground',
               'moving_or_releasing', 'insufficient_evidence'}
    if (review.get('sourceVideoSha256') == digest
            and review.get('sourceFrameCount') == len(frames)
            and finding.get('reviewedFrameCount') == len(frames)
            and type(frames_per_chunk) is int and frames_per_chunk == _CONTACT_TIMELINE_FOOT_BATCH_SIZE
            and isinstance(decisions, list)
            and len(decisions) == (len(frames) + frames_per_chunk - 1) // frames_per_chunk
            and all(decision in allowed for decision in decisions)):
        for chunk, decision in enumerate(decisions):
            rows = slice(chunk * frames_per_chunk, min((chunk + 1) * frames_per_chunk, len(frames)))
            neutral[rows] = decision == 'stationary_full_sole_ground'
            contact[rows] = decision in {
                'stationary_full_sole_ground', 'stationary_forefoot_ground',
                'stationary_heel_ground'}
            forefoot_only[rows] = decision == 'stationary_forefoot_ground'
            heel_only[rows] = decision == 'stationary_heel_ground'
            if authoritative_forefoot is not None and decision == 'stationary_forefoot_ground':
                authoritative_forefoot[rows] = True
            stationary[rows] = contact[rows]
        # Chunk decisions are coarse. A source-frame-bound observation from
        # the same review is more precise and must win over its containing
        # chunk, after validating the saved clock/video/pose mapping.
        clock_proof = review.get('sourceFrameClockProof') or {}
        pose_frames = (source_pose.get('frames') or []) if isinstance(source_pose, dict) else []
        pose_video = (source_pose.get('sourceVideoSha256')
                      if isinstance(source_pose, dict) else None)
        try:
            source_origin = float((source_pose or {}).get('sourceTimeOriginSec', 0.))
        except (TypeError, ValueError, OverflowError):
            source_origin = float('nan')
        finding_pose = finding.get('sourcePoseTrackProof') or {}
        try:
            proof_fps = float(clock_proof.get('outputFps', 0.))
            observed_fps = float(observations.get('fps', 0.))
        except (TypeError, ValueError, OverflowError):
            proof_fps = observed_fps = 0.
        clock_bound = (
            clock_proof.get('outputVideoSha256') == digest
            and clock_proof.get('outputFrameCount') == len(frames)
            and isinstance(clock_proof.get('receiptSha256'), str)
            and len(clock_proof['receiptSha256']) == 64
            and np.isfinite([proof_fps, observed_fps]).all()
            and proof_fps > 0. and abs(proof_fps - observed_fps) <= .02
            and pose_video == digest and len(pose_frames) == len(frames)
            and finding_pose.get('sourceVideoSha256') == digest
            and finding_pose.get('sourcePoseFrameCount') == len(pose_frames)
            and finding_pose.get('stationary') is True
        )
        if clock_bound:
            for row in finding.get('frameObservations') or []:
                if not isinstance(row, dict):
                    continue
                index = row.get('outputFrameIndex')
                try:
                    row_time = float(row.get('sourceTimeSec'))
                    pose_time = float(pose_frames[index].get('sourceTimeSec')) if (
                        type(index) is int and 0 <= index < len(pose_frames)) else float('nan')
                except (TypeError, ValueError, OverflowError):
                    continue
                if (type(index) is not int or not 0 <= index < len(frames)
                        or row.get('sourcePoseFrameIndex') != index
                        or row.get('sourceFrameClockSha256') != clock_proof.get('receiptSha256')
                        or not np.isfinite([row_time, pose_time]).all()
                        or not np.isfinite(source_origin)
                        or abs(row_time - pose_time) > 1e-6
                        or abs(row_time - (source_origin + float(frames[index]['timeSeconds'])))
                        > 1e-6):
                    continue
                state = row.get('contactState')
                if (state == 'full_sole_ground' and row.get('heelMotion') == 'stationary'
                        and row.get('forefootMotion') == 'stationary'):
                    neutral[index], contact[index], forefoot_only[index], heel_only[index], stationary[index] = (
                        True, True, False, False, True)
                    exact_fullsole[index] = True
                    atlas_sole_modes[index] = 'full_sole'
                elif state == 'forefoot_ground' and row.get('forefootMotion') == 'stationary':
                    neutral[index], contact[index], forefoot_only[index], heel_only[index], stationary[index] = (
                        False, True, True, False, True)
                    atlas_sole_modes[index] = 'forefoot'
                elif (state == 'heel_only_ground' and row.get('heelMotion') == 'stationary'
                      and row.get('forefootMotion') == 'stationary'):
                    neutral[index], contact[index], forefoot_only[index], heel_only[index], stationary[index] = (
                        False, False, False, True, True)
                    exact_heel_only[index] = True
                    atlas_sole_modes[index] = 'heel_only'
    from .body_support_observation import validated_body_support_contact_timeline
    timeline = validated_body_support_contact_timeline(
        evidence.get('bodySupportObservation'), expected_video_sha256=digest)
    for row in timeline or []:
        index = row['sourceFrameIndex']
        if (row['side'] != side or index >= len(frames)
                or row['surface'] not in {'ground', 'raised_surface'}
                or row['visible'] is not True
                or abs(float(frames[index]['timeSeconds']) - row['sourceTimeSec']) > 1e-6):
            continue
        review_only = row.get('reviewOnly') is True
        if (authoritative_forefoot is not None and not review_only
                and row.get('contactState') == 'forefoot'):
            authoritative_forefoot[index] = True
        atlas_mode = atlas_sole_modes.get(index)
        # A review-only row is not an independent physical claim. It may inform
        # an otherwise unresolved frame, but it must never override the exact
        # frame-specific atlas classification for the same exposure.
        if review_only and atlas_mode is not None:
            if conflicts is not None:
                conflicts.append({
                    'side': side, 'frameIndex': index,
                    'sourceTimeSec': float(row['sourceTimeSec']),
                    'atlasContactState': atlas_mode,
                    'bodyContactState': row['contactState'],
                    'bodyReviewOnly': True,
                    'reason': 'review_only_row_does_not_override_exact_sole_review',
                })
            continue
        timeline_mode = row['contactState']
        if (atlas_mode is not None and row['surface'] == 'ground'
                and timeline_mode in {'full_sole', 'forefoot', 'heel_only'}
                and timeline_mode != atlas_mode):
            # Two exact, same-clock reviews disagree about heel/sole mode.
            # Do not promote either winner. Retain their shared positive
            # forefoot support and leave the contested heel/sole mode unknown.
            exact_fullsole[index] = False
            exact_heel_only[index] = False
            neutral[index] = False
            contact[index] = True
            forefoot_only[index] = 'forefoot' in {atlas_mode, timeline_mode}
            heel_only[index] = 'heel_only' in {atlas_mode, timeline_mode}
            stationary[index] = row.get('sourceTrackStationary') is True
            if conflicts is not None:
                conflicts.append({
                    'side': side, 'frameIndex': index,
                    'sourceTimeSec': float(row['sourceTimeSec']),
                    'atlasContactState': atlas_mode,
                    'bodyContactState': timeline_mode,
                    'bodyReviewOnly': False,
                    'reason': 'conflicting_exact_sole_reviews',
                })
            continue
        # Sole articulation and support-surface geometry are separate facts.
        # An exact visible full-sole row on a raised surface can resolve a
        # neutral-pitch classifier label, but it is not a ground calibration
        # sample and must not add a ground contact or calibration mask.
        if row['contactState'] == 'full_sole':
            exact_fullsole[index] = True
        if row['surface'] != 'ground':
            continue
        neutral[index] = row['contactState'] == 'full_sole'
        contact[index] = row['contactState'] in {'full_sole', 'forefoot', 'heel_only'}
        forefoot_only[index] = row['contactState'] == 'forefoot'
        heel_only[index] = row['contactState'] == 'heel_only'
        stationary[index] = row.get('sourceTrackStationary') is True and contact[index]
    return (neutral, contact, forefoot_only, heel_only, stationary,
            exact_fullsole, exact_heel_only)


HEEL_RAISE_WITHIN_CONTACT_DEGREES = 15.0


def _heel_raised_within_contact(image_pitch, valid, possible_contact):
    """Whether the heel visibly lifts while the foot stays in contact.

    Without a ground-referenced calibration, per-frame sole modes come from a
    neutral pitch reference. When the observed pitch itself spans more than the
    pitch tolerance inside the contact span (a heel raise on a planted
    forefoot), no single neutral stance exists, so the number of reviewed
    frames must not decide the path: contact confirms the forefoot anchor and
    sole-flat or heel-lift state stays unresolved.
    """
    span = np.asarray(valid, dtype=bool) & np.asarray(possible_contact, dtype=bool)
    if np.count_nonzero(span) < 4:
        return False
    low, high = np.percentile(np.asarray(image_pitch, dtype=float)[span], (5, 95))
    return bool(high - low > np.deg2rad(HEEL_RAISE_WITHIN_CONTACT_DEGREES))


def _contiguous_frame_ranges(frame_indices):
    indices = np.unique(np.asarray(frame_indices, dtype=int))
    if not len(indices):
        return []
    split_at = np.flatnonzero(np.diff(indices) > 1) + 1
    return [
        {'startFrame': int(group[0]), 'endFrame': int(group[-1])}
        for group in np.split(indices, split_at)
    ]


def _relative_neutral_conflicts(
    *, neutral, contact, forefoot_only, heel_only, stationary, valid, image_pitch, world_pitch,
    ankle_image_pitch, ankle_world_pitch, image_heel_points, image_toe_points,
    image_ankle_points, world_heel_points, world_toe_points, world_ankle_points, image_axes,
):
    """Find stationary spans whose full-sole and raised-heel facts share one pose.

    The neutral samples define the same robust pitch tolerance used by the
    classifier. Both heel-to-toe and ankle-to-toe image/world vectors must also
    agree, including their full vector directions and lengths, so camera roll
    or a changed foot orientation cannot masquerade as a calibration conflict.
    """
    conflict = np.zeros(len(neutral), dtype=bool)
    diagnostics = []
    stationary = np.asarray(stationary, dtype=bool) & np.asarray(contact, dtype=bool)
    boundaries = np.diff(np.r_[False, stationary, False].astype(np.int8))
    spans = zip(np.flatnonzero(boundaries == 1), np.flatnonzero(boundaries == -1))
    angle_channels = {
        'heelToeImagePitch': np.asarray(image_pitch),
        'heelToeWorldPitch': np.asarray(world_pitch),
        'ankleToeImagePitch': np.asarray(ankle_image_pitch),
        'ankleToeWorldPitch': np.asarray(ankle_world_pitch),
    }
    axes = np.asarray(image_axes, dtype=float)
    vector_pairs = {
        'heelToeImage': (np.asarray(image_toe_points) - np.asarray(image_heel_points)) * axes[None, :],
        'ankleToeImage': (np.asarray(image_toe_points) - np.asarray(image_ankle_points)) * axes[None, :],
        'heelToeWorld': np.asarray(world_toe_points) - np.asarray(world_heel_points),
        'ankleToeWorld': np.asarray(world_toe_points) - np.asarray(world_ankle_points),
    }
    for start, end in spans:
        neutral_indices = np.flatnonzero(neutral[start:end] & valid[start:end]) + start
        # Reuse the existing minimums for calibration and independently
        # observed foot identity rather than fitting a new sample threshold.
        if len(neutral_indices) < 4:
            continue
        neutral_vectors = {name: vectors[neutral_indices] for name, vectors in vector_pairs.items()}
        neutral_lengths = {name: np.linalg.norm(vectors, axis=1)
                           for name, vectors in neutral_vectors.items()}
        neutral_directions = {
            name: vectors / np.maximum(neutral_lengths[name][:, None], 1e-12)
            for name, vectors in neutral_vectors.items()
        }
        angle_tolerances = {}
        for name, values in angle_channels.items():
            neutral_values = values[neutral_indices]
            center = float(np.median(neutral_values))
            angle_tolerances[name] = max(
                np.deg2rad(8.),
                3. * 1.4826 * float(np.median(np.abs(neutral_values - center))),
            )
        for mode, mode_mask in (('forefoot', forefoot_only),):
            positive_indices = np.flatnonzero(mode_mask[start:end] & valid[start:end]) + start
            if len(positive_indices) < 3:
                continue
            channel_results = {}
            matched = np.ones(len(neutral_indices), dtype=bool)
            for name, values in angle_channels.items():
                neutral_values = values[neutral_indices]
                positive_values = values[positive_indices]
                neutral_center = float(np.median(neutral_values))
                positive_center = float(np.median(positive_values))
                tolerance = angle_tolerances[name]
                positive_noise = 3. * 1.4826 * float(
                    np.median(np.abs(positive_values - positive_center)))
                stable = positive_noise <= tolerance
                matched &= np.abs(neutral_values - positive_center) <= tolerance
                channel_results[name] = {
                    'neutralMedianRadians': neutral_center,
                    'positiveMedianRadians': positive_center,
                    'medianDifferenceRadians': positive_center - neutral_center,
                    'toleranceRadians': float(tolerance),
                    'positiveRobustSpreadRadians': float(positive_noise),
                    'positiveClusterStable': bool(stable),
                }
            for name, vectors in vector_pairs.items():
                positive_vectors = vectors[positive_indices]
                positive_lengths = np.linalg.norm(positive_vectors, axis=1)
                positive_directions = positive_vectors / np.maximum(positive_lengths[:, None], 1e-12)
                positive_length = float(np.median(positive_lengths))
                positive_direction = np.median(positive_directions, axis=0)
                positive_direction /= max(float(np.linalg.norm(positive_direction)), 1e-12)
                neutral_length_values = neutral_lengths[name]
                length_tolerance = 3. * 1.4826 * float(
                    np.median(np.abs(neutral_length_values - np.median(neutral_length_values))))
                angle_name = ('heelToeImagePitch' if name == 'heelToeImage' else
                              'ankleToeImagePitch' if name == 'ankleToeImage' else
                              'heelToeWorldPitch' if name == 'heelToeWorld' else
                              'ankleToeWorldPitch')
                angle_tolerance = angle_tolerances[angle_name]
                neutral_direction_angles = np.arccos(np.clip(
                    neutral_directions[name] @ positive_direction, -1., 1.))
                positive_direction_angles = np.arccos(np.clip(
                    positive_directions @ positive_direction, -1., 1.))
                positive_direction_spread = 3. * 1.4826 * float(
                    np.median(np.abs(positive_direction_angles - np.median(positive_direction_angles))))
                direction_stable = positive_direction_spread <= angle_tolerance
                positive_length_spread = 3. * 1.4826 * float(
                    np.median(np.abs(positive_lengths - positive_length)))
                length_stable = positive_length_spread <= max(length_tolerance, 1e-12)
                matched &= (np.abs(neutral_length_values - positive_length)
                            <= max(length_tolerance, 1e-12))
                matched &= neutral_direction_angles <= angle_tolerance
                channel_results[name] = {
                    'neutralMedianLength': float(np.median(neutral_length_values)),
                    'positiveMedianLength': positive_length,
                    'lengthNoiseTolerance': float(length_tolerance),
                    'positiveLengthRobustSpread': float(positive_length_spread),
                    'maximumNeutralDirectionDifferenceRadians': float(np.max(neutral_direction_angles)),
                    'positiveDirectionRobustSpreadRadians': float(positive_direction_spread),
                    'directionToleranceRadians': float(angle_tolerance),
                    'positiveClusterStable': bool(direction_stable and length_stable),
                }
            conflicted_indices = neutral_indices[matched]
            if not len(conflicted_indices):
                continue
            conflict[conflicted_indices] = True
            diagnostics.append({
                'stationarySpanStartFrame': int(start), 'stationarySpanEndFrame': int(end - 1),
                'conflictingNeutralFrameRanges': _contiguous_frame_ranges(conflicted_indices),
                'neutralSampleCount': int(len(neutral_indices)),
                'positiveRaisedHeelSampleCount': int(len(positive_indices)),
                'positiveMode': mode,
                'indistinguishable': True,
                'reason': 'stationary_full_sole_and_forefoot_geometry_indistinguishable',
                'geometry': channel_results,
            })
    return conflict, diagnostics


OBSERVED_GROUND_FLAT_ELEVATION_RATIO = 0.30
OBSERVED_GROUND_MIN_RUN_FRAMES = 3
# A temporarily hidden heel may still rest on the observed toe ground line, but
# only across a short, support-bracketed gap. Beyond this many frames the gap is
# no longer temporally anchored to the surrounding stance and must stay
# unresolved instead of being inferred.
OBSERVED_GROUND_MAX_OCCLUDED_RUN_FRAMES = 20
OBSERVED_GROUND_OCCLUDED_TOE_EXCURSION_RATIO = 0.20
# A calibrated ground reference measures sole pitch against the ground
# plane, so foot azimuth no longer reads as heel lift. Flat and heel-up
# thresholds are absolute angles with a fail-closed band between them.
OBSERVED_GROUND_FLAT_MAX_ABS_PITCH_RADIANS = np.deg2rad(8.0)
OBSERVED_GROUND_HEEL_UP_MIN_PITCH_RADIANS = np.deg2rad(12.0)
# A degenerate inferred 3D heel-to-toe length cannot establish pitch.
OBSERVED_GROUND_MIN_GROUND_FOOT_LENGTH_METERS = 0.03
OCCLUDED_TOE_SUPPORT_SOURCE = "occluded_heel_toe_ground_line_continuity"


def _mask_minimum_runs(mask, minimum):
    """Keep only contiguous True runs of at least ``minimum`` frames."""
    out = np.zeros_like(np.asarray(mask, dtype=bool))
    for run in _contiguous_frame_ranges(np.flatnonzero(mask)):
        first, last = run['startFrame'], run['endFrame']
        if last - first + 1 >= minimum:
            out[first:last + 1] = True
    return out


def _finite_image_point(value):
    """True for a finite normalized image point inside the source frame."""
    try:
        image = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        return False
    return bool(image.shape == (2,) and np.isfinite(image).all()
                and 0. <= image[0] <= 1. and 0. <= image[1] <= 1.)


def _observed_ground_geometry(
    *, frames, side, count, toe_valid, toe_points, heel_points,
    possible_contact, image_axes,
):
    """Measure the per-side image ground line and visibility facts.

    Returns ``None`` when the cache has no pixel axes, no independently
    confirmed contact, or no measurable heel-to-toe length. Callers must then
    refuse to infer support instead of guessing from missing evidence.
    """
    count = int(count)
    if count < OBSERVED_GROUND_MIN_RUN_FRAMES:
        return None
    try:
        axes = np.asarray(image_axes, dtype=float)
    except (TypeError, ValueError):
        return None
    if (axes.shape != (2,) or not np.isfinite(axes).all() or np.any(axes <= 1.0)):
        # Unit axis lengths mean a legacy landmark cache without image size; the
        # pixel ground line cannot be measured, so do not infer support.
        return None
    toe_valid = np.asarray(toe_valid, dtype=bool)
    possible_contact = np.asarray(possible_contact, dtype=bool)
    toe_px = np.asarray(toe_points, dtype=float) * axes
    heel_px = np.asarray(heel_points, dtype=float) * axes
    heel_visible = np.zeros(count, dtype=bool)
    heel_confidence = np.zeros(count, dtype=float)
    for index, frame in enumerate(frames):
        joints = frame.get('joints') if isinstance(frame, dict) else None
        point = joints.get(f'{side}_heel') if isinstance(joints, dict) else None
        if isinstance(point, dict):
            heel_confidence[index] = float(point.get('confidence') or 0.)
        if (isinstance(point, dict) and heel_confidence[index] >= .8
                and _finite_image_point(point.get('image'))):
            heel_visible[index] = True

    # The ground line must come from an independently confirmed contact on this
    # same side; without one there is no evidence this side ever touched down.
    anchor = possible_contact & toe_valid
    if np.count_nonzero(anchor) < OBSERVED_GROUND_MIN_RUN_FRAMES:
        return None
    ground_y = float(np.median(toe_px[anchor, 1]))

    foot_lengths = np.linalg.norm(toe_px - heel_px, axis=1)
    measured = foot_lengths[heel_visible & toe_valid & (foot_lengths > 1e-6)]
    if measured.size == 0:
        return None
    median_length = float(np.median(measured))
    # A visible lift is at least a couple of pixels and scales with the resolved
    # foot so distant subjects are not judged by an absolute image size.
    lift_tolerance = max(2.5, .20 * median_length, .02 * float(axes[1]))

    toe_grounded = toe_valid & (np.abs(toe_px[:, 1] - ground_y) <= lift_tolerance)
    return {'axes': axes, 'toe_valid': toe_valid, 'toe_px': toe_px,
            'heel_px': heel_px, 'heel_visible': heel_visible,
            'heel_confidence': heel_confidence, 'ground_y': ground_y,
            'foot_lengths': foot_lengths, 'median_length': median_length,
            'lift_tolerance': lift_tolerance, 'toe_grounded': toe_grounded}


def _observed_ground_full_sole(
    *, frames, side, count, toe_valid, toe_points, heel_points,
    possible_contact, image_axes, ground_heel_up=None, ground_heel_up_valid=None,
    allow_legacy_image=True,
):
    """Track the observed sole against the ground line it rests on.

    Two measurement bases are supported. When a calibrated ground reference is
    available, the sole pitch is the signed heel-above-toe angle measured
    against the ground normal (``ground_heel_up``); that is invariant to foot
    azimuth and camera tilt, so two feet performing the same motion classify
    consistently even when their raw image heel-minus-toe separation differs.
    When no calibrated reference is available the legacy image measure is used
    only for sides with an independent contact anchor; a side seeded from a
    coarse observation fails closed instead of being promoted by the ambiguous
    image measure.

    A hidden or low-confidence heel can never satisfy the level-sole test, so
    this never fabricates a full sole from a missing joint. Returns
    ``(full_sole, reject_full_sole)`` boolean masks; ``reject_full_sole`` marks
    reliable, visibly heel-up frames that another (e.g. coarse review) source
    must not promote to a full sole.
    """
    count = int(count)
    full = np.zeros(count, dtype=bool)
    reject = np.zeros(count, dtype=bool)
    geometry = _observed_ground_geometry(
        frames=frames, side=side, count=count, toe_valid=toe_valid,
        toe_points=toe_points, heel_points=heel_points,
        possible_contact=possible_contact, image_axes=image_axes,
    )
    if geometry is None:
        return full, reject
    toe_grounded = geometry["toe_grounded"]
    heel_visible = geometry["heel_visible"]
    flat = np.zeros(count, dtype=bool)
    if ground_heel_up is not None:
        heel_up = np.asarray(ground_heel_up, dtype=float)
        if heel_up.shape != (count,):
            return full, reject
        valid = (np.ones(count, dtype=bool) if ground_heel_up_valid is None
                 else np.asarray(ground_heel_up_valid, dtype=bool))
        if valid.shape != (count,):
            return full, reject
        for index in range(count):
            # A lifted toe is not ground contact and a hidden heel is never a
            # full sole, regardless of how calibrated the pitch is.
            if (not (toe_grounded[index] and heel_visible[index])
                    or not valid[index] or not np.isfinite(heel_up[index])):
                continue
            if abs(heel_up[index]) <= OBSERVED_GROUND_FLAT_MAX_ABS_PITCH_RADIANS:
                flat[index] = True
            elif heel_up[index] >= OBSERVED_GROUND_HEEL_UP_MIN_PITCH_RADIANS:
                reject[index] = True
            # Between the two thresholds is unresolved, so it stays neither.
        full[:] = _mask_minimum_runs(flat, OBSERVED_GROUND_MIN_RUN_FRAMES)
        reject &= toe_grounded
        return full, reject
    if not allow_legacy_image:
        # Raw image heel-toe separation confounds foot azimuth with heel
        # height. A side with no independent contact anchor and no calibrated
        # ground reference must fail closed rather than invent a ground sole.
        return full, reject
    foot_lengths = geometry["foot_lengths"]
    toe_px = geometry["toe_px"]
    heel_px = geometry["heel_px"]
    for index in range(count):
        if not toe_grounded[index] or not heel_visible[index]:
            # Toe support with no visible heel is forefoot-only, never a full
            # sole, and a lifted toe is not a ground contact at all.
            continue
        length = float(foot_lengths[index])
        if length <= 1e-6:
            continue
        elevation = max(0., float(toe_px[index, 1] - heel_px[index, 1])) / length
        if elevation <= OBSERVED_GROUND_FLAT_ELEVATION_RATIO:
            flat[index] = True
        else:
            reject[index] = True
    # Only contiguous grounded support carries temporal authority; an isolated
    # detection is landmark noise, not a stance.
    full[:] = _mask_minimum_runs(flat, OBSERVED_GROUND_MIN_RUN_FRAMES)
    reject &= toe_grounded
    return full, reject


def _calibrated_ground_heel_up(
    *, world_pitch, world_foot_lengths, normal, hip_world, ankle_world,
):
    """Signed heel-above-toe fraction against a calibrated ground normal.

    ``world_pitch`` is ``arcsin((toe - heel) . normal / |toe - heel|)`` in the
    same frame as ``normal``. The normal up/down sense is resolved from the
    independent hip-above-ankle posture, so the result is positive when the
    heel is above the toe (heel-up) regardless of how the ground normal was
    oriented. Degenerate 3D foot lengths are invalid rather than flat.
    """
    pitch = np.asarray(world_pitch, dtype=float)
    lengths = np.asarray(world_foot_lengths, dtype=float)
    if pitch.shape != lengths.shape:
        raise ValueError("calibrated ground pitch/length shape mismatch")
    normal = np.asarray(normal, dtype=float)
    hips = np.asarray(hip_world, dtype=float)
    ankles = np.asarray(ankle_world, dtype=float)
    sign = 1.0
    if hips.shape == ankles.shape == (len(pitch), 3):
        delta = hips - ankles
        finite = np.isfinite(delta).all(axis=1)
        if np.any(finite):
            upward = float(np.sum(delta[finite] @ normal))
            sign = 1.0 if upward >= 0.0 else -1.0
    heel_up = -sign * pitch
    valid = (np.isfinite(heel_up) & np.isfinite(lengths)
             & (lengths >= OBSERVED_GROUND_MIN_GROUND_FOOT_LENGTH_METERS))
    return heel_up, valid


_OBSERVED_GROUND_FOOT_CONTACT_STATES = frozenset({
    "stationary_full_sole", "stationary_forefoot", "moving"})


def _observation_ground_contact_seed(
    answer, side, *, count, toe_valid,
):
    """Independent whole-foot ground observation as a contact candidate.

    The coarse support observation can certify that a side rests on the ground
    surface for the clip even when source-pose ankle stationarity yields no
    interval (a heel-up pivot moves the ankle while the forefoot stays down).
    This only seeds the *possibility* of contact so the per-side image ground
    line can be measured; it never asserts full-sole flatness. Flat versus
    heel-up is decided per frame by calibrated ground pitch, or refused when
    that reference is unavailable.
    """
    if not isinstance(answer, dict):
        return None
    if answer.get(f"{side}FootSurface") != "ground":
        return None
    if answer.get(f"{side}FootContactContinuity") != "continuous":
        return None
    if answer.get(f"{side}Foot") not in _OBSERVED_GROUND_FOOT_CONTACT_STATES:
        return None
    seed = np.asarray(toe_valid, dtype=bool)
    if seed.shape != (int(count),):
        return None
    if np.count_nonzero(seed) < OBSERVED_GROUND_MIN_RUN_FRAMES:
        return None
    return seed.copy()


def observed_occluded_toe_support(
    *, frames, side, count, toe_valid, toe_points, heel_points,
    possible_contact, image_axes, full, reject, states,
):
    """Infer bounded toe-only ground support across a temporarily hidden heel.

    The source can hide a heel while its toe landmark stays on the measured
    ground line. That supports the *forefoot contact only*: sole orientation,
    heel height and whole-sole flatness remain unresolved and are never promoted
    to ``full_sole`` or a material anchor. The inference is admitted only for a
    contiguous hidden-heel span that

    * has no explicit airborne observation,
    * is bracketed immediately on both sides by independently observed support
      (a full sole or a visible heel-up toe pivot), and
    * keeps the toe landmark within a foot-length-scaled relocation tolerance
      across the hidden span and its supports.

    Too long a gap, a missing supported neighbour, or toe motion is refused: the
    span is then not temporally anchored to the surrounding stance. Returns
    ``(toe_support, detail)`` where ``detail`` records the accepted and refused
    runs plus the explicit unresolved-uncertainty contract.
    """
    count = int(count)
    toe_support = np.zeros(count, dtype=bool)
    detail = {
        'version': 1,
        'source': OCCLUDED_TOE_SUPPORT_SOURCE,
        'maxOccludedRunFrames': int(OBSERVED_GROUND_MAX_OCCLUDED_RUN_FRAMES),
        'uncertainty': {
            'heelHeight': 'unresolved',
            'wholeSoleFlat': False,
            'soleOrientation': 'unresolved',
            'verticalContact': 'lowest_visible_toe_on_ground_line',
        },
        'toeGrounded': toe_support.tolist(),
        'runs': [],
        'reason': None,
    }
    geometry = _observed_ground_geometry(
        frames=frames, side=side, count=count, toe_valid=toe_valid,
        toe_points=toe_points, heel_points=heel_points,
        possible_contact=possible_contact, image_axes=image_axes,
    )
    if geometry is None:
        detail['reason'] = 'ground_line_unavailable'
        return toe_support, detail
    state_list = list(states) if states is not None else ['unknown'] * count
    if len(state_list) != count:
        detail['reason'] = 'state_length_mismatch'
        return toe_support, detail
    toes = geometry['toe_px']
    airborne = np.asarray([str(state) == 'airborne' for state in state_list], dtype=bool)
    # Bracketing support must itself be a real stance run, not an isolated
    # landmark detection, so a single noisy neighbour cannot justify inference.
    supported = _mask_minimum_runs(
        (np.asarray(full, dtype=bool) | np.asarray(reject, dtype=bool)) & ~airborne,
        OBSERVED_GROUND_MIN_RUN_FRAMES)
    candidates = geometry['toe_grounded'] & ~geometry['heel_visible'] & ~airborne
    excursion_tolerance = max(
        2.5, OBSERVED_GROUND_OCCLUDED_TOE_EXCURSION_RATIO * geometry['median_length'])
    accepted_any = False
    index = 0
    while index < count:
        if not candidates[index]:
            index += 1
            continue
        end = index
        while end + 1 < count and candidates[end + 1]:
            end += 1
        run = {'startFrame': int(index), 'endFrame': int(end),
               'occludedFrameCount': int(end - index + 1)}
        index = end + 1
        if run['occludedFrameCount'] > OBSERVED_GROUND_MAX_OCCLUDED_RUN_FRAMES:
            run.update(accepted=False, reason='occluded_run_too_long')
            detail['runs'].append(run)
            continue
        if run['startFrame'] == 0 or run['endFrame'] == count - 1:
            run.update(accepted=False, reason='missing_bracketing_support')
            detail['runs'].append(run)
            continue
        before, after = run['startFrame'] - 1, run['endFrame'] + 1
        run['boundingSupportFrames'] = [before, after]
        if not (supported[before] and supported[after]):
            run.update(accepted=False, reason='not_bracketed_by_observed_support')
            detail['runs'].append(run)
            continue
        toe_x = toes[before:run['endFrame'] + 2, 0]
        excursion = float(np.ptp(toe_x))
        run['toeExcursionPixels'] = excursion
        run['toeExcursionTolerancePixels'] = float(excursion_tolerance)
        run['minimumHeelConfidence'] = float(np.min(
            geometry['heel_confidence'][run['startFrame']:run['endFrame'] + 1]))
        if excursion > excursion_tolerance:
            run.update(accepted=False, reason='toe_relocation')
            detail['runs'].append(run)
            continue
        toe_support[run['startFrame']:run['endFrame'] + 1] = True
        run.update(accepted=True, reason=None)
        detail['runs'].append(run)
        accepted_any = True
    detail['toeGrounded'] = toe_support.tolist()
    if not accepted_any:
        detail['reason'] = (detail['runs'][-1]['reason'] if detail['runs']
                            else 'no_occluded_heel_candidate')
    return toe_support, detail


def classify_foot_contacts(
    observations: dict[str, Any], evidence: dict[str, Any],
    source_pose: dict[str, Any], camera_normal: list[float] | None = None,
    depth_alignment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve partial contacts from observed heel-to-toe geometry.

    A stationary ankle is only a calibration candidate, never a flat-foot
    command. Image/3D agreement supports resolved heel height; a clear image-only
    toe pivot retains angular evidence but leaves heel height unresolved.
    """
    if not observations.get("available"):
        return {"available": False, "reason": observations.get("reason")}
    frames = observations.get("frames", [])
    source_frames = source_pose.get("frames", [])
    if not frames or not source_frames:
        return {"available": False, "reason": "missing_reference_frames"}
    count = len(frames)
    # MediaPipe normalizes x and y by different image dimensions. Angles
    # require equal axis units; retain normalized coordinates for identity and
    # anchor comparisons, but measure pitch in the actual image plane. Exact
    # source dimensions also cover retained v2 landmark caches without sizes.
    image_width = observations.get("imageWidth", source_pose.get("imageWidth", 1))
    image_height = observations.get("imageHeight", source_pose.get("imageHeight", 1))
    image_axes = np.asarray([image_width, image_height], dtype=float)
    if not np.isfinite(image_axes).all() or np.any(image_axes <= 0):
        return {"available": False, "reason": "invalid_image_dimensions"}
    if camera_normal is not None:
        supplied_normal = np.asarray(camera_normal, dtype=float)
        if (supplied_normal.shape != (3,) or not np.isfinite(supplied_normal).all()
                or np.linalg.norm(supplied_normal) < 1e-8):
            return {"available": False, "reason": "invalid_ground_normal"}
    # This producer stores pose_world_landmarks, not calibrated camera points
    # or sole-surface markers. A camera floor normal cannot change that frame
    # or turn a model prediction into a measured physical sole. In particular,
    # a body-level camera fit has no measured per-foot registration error.
    # Keep relative articulation available, but do not use the supplied normal
    # for absolute pitch, calibration, or image tangent projection.
    ground_referenced = False
    normal = np.array([0., -1., 0.])
    try:
        source_pose_digest = _source_pose_digest(source_pose)
    except (TypeError, ValueError, OverflowError):
        return {"available": False, "reason": "source_pose_binding_digest_unavailable"}
    observed_video_sha = str(observations.get('sourceVideoSha256') or '').casefold()
    evidence_video_sha = str(evidence.get('sourceVideoSha256') or '').casefold()
    if not observed_video_sha or (evidence_video_sha and evidence_video_sha != observed_video_sha):
        return {"available": False, "reason": "source_pose_binding_video_mismatch"}
    contacts = evidence.get("footContactCandidates", evidence.get("contacts", []))
    source_origin = float(source_pose.get("sourceTimeOriginSec", 0.))
    sample_tolerance, sample_tolerance_source = (
        source_pose_sample_boundary_tolerance_details(source_pose))
    result: dict[str, Any] = {"available": True, "policyVersion": POLICY_VERSION,
                            "endpointEvidencePolicyVersion": 1,
                            "source": observations["source"], "sourceFrameCount": count,
                            "sourceFps": observations.get("fps"),
                            **_patch_source_timing_metadata(
                                frames, source_origin, observations.get("fps")),
                            "sourceVideoSha256": observations.get("sourceVideoSha256"),
                             "sourcePoseVideoSha256": (evidence_video_sha or observed_video_sha),
                             "sourcePosePayloadSha256": source_pose_digest,
                             "sourcePoseFrameCount": len(source_frames),
                              "sourcePoseSampleBoundaryToleranceSeconds": sample_tolerance,
                              "sourcePoseSampleBoundaryToleranceSource": sample_tolerance_source,
                             "imageWidth": int(image_width), "imageHeight": int(image_height),
                            "groundPitchAuthority": {
                                "available": False,
                                "reason": (
                                    "landmark_world_not_registered_to_camera"
                                    if camera_normal is not None
                                    else "absolute_sole_reference_unavailable"),
                                "landmarkBasis": "model_predicted_landmarks",
                                "cameraPlaneSupplied": camera_normal is not None,
                                "pitchUncertaintyRadians": None,
                                "uncertaintyStatus": "unmeasured_not_zero",
                            },
                            "feet": {}, "contacts": [], "neutralCalibrationConflicts": [],
                            "neutralCalibrationComparisons": []}
    for side in ("left", "right"):
        valid = np.zeros(count, dtype=bool)
        toe_valid = np.zeros(count, dtype=bool)
        ray_observations = []
        image_pitch = np.zeros(count)
        world_pitch = np.zeros(count)
        toe_points = np.zeros((count, 2))
        heel_points = np.zeros((count, 2))
        ankle_points = np.zeros((count, 2))
        world_toe_points = np.zeros((count, 3))
        world_heel_points = np.zeros((count, 3))
        world_ankle_points = np.zeros((count, 3))
        world_foot_lengths = np.zeros(count)
        ankle_image_pitch = np.zeros(count)
        ankle_world_pitch = np.zeros(count)
        foot_sizes = np.zeros(count)
        pixel_foot_sizes = np.zeros(count)
        for index, frame in enumerate(frames):
            points = frame["joints"]
            ankle, heel, toe = (points.get(f"{side}_{part}")
                                for part in ("ankle", "heel", "toe"))
            if (toe and toe['confidence'] >= .8
                    and np.isfinite(toe['image']).all()
                    and all(0.0 <= value <= 1.0 for value in toe['image'])):
                toe_points[index] = toe['image']
                toe_valid[index] = True
            # The ankle-to-toe ray is independent source motion evidence. A
            # missing/occluded heel keeps contact unknown but must not erase
            # this articulation signal.
            if any(not point or point["confidence"] < 0.8 for point in (ankle, toe)):
                continue
            if any(not np.isfinite(point['image']).all()
                   or any(value < 0.0 or value > 1.0 for value in point['image'])
                   for point in (ankle, toe)):
                continue
            source_time = source_origin + float(frame["timeSeconds"])
            reference_match = _source_pose_frame_at_time(source_pose, source_time)
            if reference_match is None:
                continue
            reference = reference_match['frame']
            reference_ankle = reference.get("joints", {}).get(f"{side}_ankle")
            association = _source_pose_ankle_association(
                ankle['image'], toe['image'], reference_ankle, image_axes)
            if association is None or not association['passed']:
                continue
            ray_delta = np.asarray(toe["image"]) - ankle["image"]
            ray_pixel_delta = ray_delta * image_axes
            ray_pixel_length = np.linalg.norm(ray_pixel_delta)
            ankle_disagreement = association['pixelDistance']
            if ray_pixel_length < 0.005 * min(image_axes):
                continue
            ray_observations.append({
                # Confidence comes from the detector; it does not establish
                # that either physical endpoint is visible in the pixels.
                "measurementBasis": "landmark_estimator_prediction",
                "sourceTimeSec": source_origin + float(frame["timeSeconds"]),
                # Match _pose_frames' aspect-corrected normalized image plane.
                "ankleToToeImageRay": [
                    float(ray_delta[0] * image_width / image_height), float(ray_delta[1]),
                ],
                "toeImagePoint": [
                    float(toe['image'][0] * image_width / image_height),
                    float(toe['image'][1]),
                ],
                "sourceFrameIndex": int(index),
                "referenceFrameIndex": int(reference_match['frameIndex']),
                "referenceFrameSourceTimeSec": float(reference_match['sourceTimeSec']),
                "sourceAnkleImagePoint": [float(ankle['image'][0]), float(ankle['image'][1])],
                "sourceToeImagePoint": [float(toe['image'][0]), float(toe['image'][1])],
                "referenceAnkleImagePoint": [float(reference_ankle[0]), float(reference_ankle[1])],
                "ankleAssociationDistanceNormalized": association['normalizedDistance'],
                "ankleAssociationDistancePixels": association['pixelDistance'],
                "confidence": float(min(ankle["confidence"], toe["confidence"])),
                "state": "unknown",
                "frameIndex": index,
            })
            # Contact classification still requires all three in-frame world
            # landmarks and the established whole-foot geometry checks.
            if (not heel or heel["confidence"] < 0.8
                    or any(not np.isfinite(point['image']).all()
                           or not np.isfinite(point['world']).all()
                           or any(value < 0.0 or value > 1.0 for value in point['image'])
                           for point in (ankle, heel, toe))):
                continue
            image_delta = np.asarray(toe["image"]) - heel["image"]
            world_delta = np.asarray(toe["world"]) - heel["world"]
            image_length, world_length = np.linalg.norm(image_delta), np.linalg.norm(world_delta)
            world_foot_lengths[index] = float(world_length)
            if image_length < 0.005 or world_length < 0.02:
                continue
            pixel_delta = image_delta * image_axes
            pixel_length = np.linalg.norm(pixel_delta)
            # A whole-image identity tolerance can accept an ankle displaced
            # by most of the foot's length. In that case the accompanying heel
            # and toe are not independent evidence of a support change, even
            # when the landmark model reports high confidence.
            if ankle_disagreement > max(.003 * np.min(image_axes), .5 * pixel_length):
                continue
            image_pitch[index] = np.arcsin(np.clip(-pixel_delta[1] / pixel_length, -1, 1))
            world_pitch[index] = np.arcsin(np.clip(np.dot(world_delta, normal) / world_length, -1, 1))
            ankle_image_delta = (np.asarray(toe['image']) - np.asarray(ankle['image'])) * image_axes
            ankle_image_length = float(np.linalg.norm(ankle_image_delta))
            ankle_world_delta = np.asarray(toe['world']) - np.asarray(ankle['world'])
            ankle_world_length = float(np.linalg.norm(ankle_world_delta))
            if ankle_image_length > 1e-9:
                ankle_image_pitch[index] = np.arcsin(np.clip(-ankle_image_delta[1] / ankle_image_length, -1, 1))
            if ankle_world_length > 1e-9:
                ankle_world_pitch[index] = np.arcsin(np.clip(np.dot(ankle_world_delta, normal) / ankle_world_length, -1, 1))
            if ground_referenced:
                # A stationary tilted foot is not a neutral sole. Project its
                # ground-tangent direction into the image, then measure the
                # observed toe/heel ray toward the projected ground normal.
                # This follows camera orientation instead of assuming image-up.
                tangent = world_delta - normal * np.dot(world_delta, normal)
                projected_length = np.linalg.norm(tangent[:2])
                if projected_length < .1 * world_length:
                    continue  # Nearly end-on: image evidence cannot resolve pitch.
                ground_direction = tangent[:2] / projected_length
                lift_direction = normal[:2] - ground_direction * np.dot(normal[:2], ground_direction)
                lift_length = np.linalg.norm(lift_direction)
                if lift_length < .1:
                    continue
                lift_direction /= lift_length
                image_pitch[index] = np.arctan2(
                    np.dot(pixel_delta, lift_direction), np.dot(pixel_delta, ground_direction))
            toe_points[index], heel_points[index], ankle_points[index] = toe["image"], heel["image"], ankle["image"]
            world_toe_points[index], world_heel_points[index], world_ankle_points[index] = (
                toe['world'], heel['world'], ankle['world'])
            foot_sizes[index] = image_length
            pixel_foot_sizes[index] = pixel_length
            valid[index] = True
        hip_world = np.full((count, 3), np.nan)
        ankle_world = np.full((count, 3), np.nan)
        for index, frame in enumerate(frames):
            joints = frame.get("joints") or {}
            if not isinstance(joints, dict):
                continue
            for name, target in ((f"{side}_hip", hip_world), (f"{side}_ankle", ankle_world)):
                point = joints.get(name)
                world = point.get("world") if isinstance(point, dict) else None
                if world is None:
                    continue
                world = np.asarray(world, dtype=float)
                if world.shape == (3,) and np.isfinite(world).all():
                    target[index] = world
        ground_heel_up = None
        ground_heel_up_valid = None
        if ground_referenced:
            ground_heel_up, ground_heel_up_valid = _calibrated_ground_heel_up(
                world_pitch=world_pitch, world_foot_lengths=world_foot_lengths,
                normal=normal, hip_world=hip_world, ankle_world=ankle_world,
            )
        observed_ground_measurement = (
            "calibrated_ground_pitch" if ground_heel_up is not None
            else "image_heel_toe_ground_line_tracking")
        possible_contact = np.zeros(count, dtype=bool)
        calibration = np.zeros(count, dtype=bool)
        forefoot_contact = np.zeros(count, dtype=bool)
        whole_foot_contact = np.zeros(count, dtype=bool)
        for record in contacts:
            if str(record.get("jointName", "")) not in {f"{side}_ankle", f"{side}_foot"}:
                continue
            start, end = contact_frame_bounds(record, count)
            possible_contact[start:end + 1] = True
            if record.get('supportKind') == 'forefoot':
                forefoot_contact[start:end + 1] = True
            elif not record.get('verticalOnly'):
                whole_foot_contact[start:end + 1] = True
            if not record.get("verticalOnly"):
                calibration[start:end + 1] = True
        sole_mode_conflicts = []
        authoritative_forefoot = np.zeros(count, dtype=bool)
        (reviewed_neutral, reviewed_contact, reviewed_forefoot,
         reviewed_heel_only, stationary_review, exact_fullsole_review,
         exact_heel_only_review) = _reviewed_sole_mode_masks(
            evidence, observations, side, source_pose, conflicts=sole_mode_conflicts,
            authoritative_forefoot=authoritative_forefoot)
        if sole_mode_conflicts:
            result.setdefault('soleModeReviewConflicts', []).extend(sole_mode_conflicts)
        conflict_mask = np.zeros(count, dtype=bool)
        if not ground_referenced:
            conflict_mask, conflict_diagnostics = _relative_neutral_conflicts(
                neutral=reviewed_neutral, contact=reviewed_contact,
                forefoot_only=reviewed_forefoot, heel_only=reviewed_heel_only,
                stationary=stationary_review, valid=valid,
                image_pitch=image_pitch, world_pitch=world_pitch,
                ankle_image_pitch=ankle_image_pitch, ankle_world_pitch=ankle_world_pitch,
                image_heel_points=heel_points, image_toe_points=toe_points,
                image_ankle_points=ankle_points, world_heel_points=world_heel_points,
                world_toe_points=world_toe_points, world_ankle_points=world_ankle_points,
                image_axes=image_axes,
            )
            if conflict_diagnostics:
                result['neutralCalibrationComparisons'].extend(
                    {'side': side, **row} for row in conflict_diagnostics)
            if np.any(conflict_mask):
                reviewed_neutral[conflict_mask] = False
                result['neutralCalibrationConflicts'].extend(
                    {'side': side, **row} for row in conflict_diagnostics
                    if row.get('indistinguishable') is True)
        # A nonvertical support candidate does not observe the heel or neutral
        # sole. Relative marker calibration needs independent visual flatness.
        calibration = (calibration if ground_referenced else reviewed_neutral) & valid
        possible_contact |= reviewed_contact
        # Distinguish per-side contact candidates from coarse observation seeds.
        # Neither establishes a physical heel's projection onto the floor.
        legacy_anchor = bool(
            np.count_nonzero(possible_contact & toe_valid)
            >= OBSERVED_GROUND_MIN_RUN_FRAMES)
        seeded_possible_contact = False
        forefoot_contact |= reviewed_forefoot & ~reviewed_neutral
        states = ["unknown"] * count
        image_only_toe = np.zeros(count, dtype=bool)
        unresolved_heel_recontact = np.zeros(count, dtype=bool)
        neutral_pitch_forefoot_only = np.zeros(count, dtype=bool)
        uncalibrated_toe = (np.count_nonzero(calibration) < 4
                            or (not ground_referenced
                                and _heel_raised_within_contact(image_pitch, valid, possible_contact)))
        observed = evidence.get('bodySupportObservation') or {}
        from .body_support_observation import validated_body_support_answer
        answer = validated_body_support_answer(observed)
        if answer is not None and not legacy_anchor:
            seed = _observation_ground_contact_seed(
                answer, side, count=count, toe_valid=toe_valid)
            if seed is not None:
                possible_contact |= seed
                seeded_possible_contact = True
        reviewed_ground_surface = bool(np.any(reviewed_forefoot | reviewed_heel_only))
        # Only a frame-bound visual sole review independently establishes the
        # support surface. A coarse whole-clip answer may seed the *possibility*
        # of ground contact but cannot promote the image ground line into a
        # resolved surface, so it never becomes an independent surface verdict.
        independent_surface_kind = ('ground' if reviewed_ground_surface else None)
        uncalibrated_surface_kind = (
            'ground' if reviewed_ground_surface or (
                answer is not None and answer.get(f'{side}FootSurface') == 'ground'
            ) else 'observed_raised_support_surface' if (
                answer is not None and answer.get(f'{side}FootSurface') == 'raised_surface'
            ) else None
        )
        toe_contact_observed = (
            answer is not None
            and isinstance(observations.get('sourceVideoSha256'), str)
            and observed.get('sourceVideoSha256') == observations['sourceVideoSha256']
            and answer.get(f'{side}Foot') in {'stationary_full_sole', 'stationary_forefoot'}
            and answer.get(f'{side}FootSurface') in {'ground', 'raised_surface'}) or bool(np.any(reviewed_contact))
        if uncalibrated_toe and not toe_contact_observed:
            heel_image_observations = _heel_image_observations(
                frames=frames, side=side, source_origin=source_origin,
                image_width=image_width, image_height=image_height, states=states,
            )
            for row in ray_observations:
                row.pop("frameIndex", None)
            result["feet"][side] = {"states": states, "reason": "no_observed_stance_calibration",
                                    "rayObservationCount": len(ray_observations),
                                    "rayObservations": ray_observations,
                                    "heelImageObservations": heel_image_observations}
            continue
        if uncalibrated_toe and np.count_nonzero(valid) < 3:
            heel_image_observations = _heel_image_observations(
                frames=frames, side=side, source_origin=source_origin,
                image_width=image_width, image_height=image_height, states=states,
            )
            for row in ray_observations:
                row.pop("frameIndex", None)
            result['feet'][side] = {'states': states, 'reason': 'independent_foot_identity_unverified',
                                    'validObservationCount': int(valid.sum()),
                                    'rayObservationCount': len(ray_observations),
                                    'rayObservations': ray_observations,
                                    'heelImageObservations': heel_image_observations}
            continue
        # Estimate the neutral observed sole orientation from supported stance,
        # not from the reconstructed foot or an assumed camera angle.
        references = []
        tolerances = []
        for track in (image_pitch, world_pitch):
            samples = track[calibration]
            center = 0.0 if ground_referenced or uncalibrated_toe else float(np.median(samples))
            references.append(center)
            tolerances.append(np.deg2rad(8) if ground_referenced or uncalibrated_toe else
                              max(np.deg2rad(8), 3 * 1.4826 * float(np.median(np.abs(samples - center)))))
        for index in range(count):
            if not valid[index]:
                continue
            if uncalibrated_toe:
                # Contact still confirms the forefoot anchor, but without a
                # trustworthy neutral reference it cannot establish sole-flat
                # or heel-lift state.
                if possible_contact[index]:
                    states[index] = 'toe_only'
                continue
            if not possible_contact[index]:
                # Flight needs positive separation evidence, not merely a
                # missing contact. Use depth only at its observed timestamp.
                depth = (depth_alignment or {}).get("videoFloorDistanceObservations", {}).get(f"{side}_ankle", [])
                if depth:
                    sample = min(depth, key=lambda value: abs(value["timeSeconds"] - frames[index]["timeSeconds"]))
                    ground_toe_y = float(np.median(toe_points[calibration, 1]))
                    ground_heel_y = float(np.median(heel_points[calibration, 1]))
                    world_points = frames[index]["joints"]
                    foot_reach = np.linalg.norm(np.asarray(world_points[f"{side}_toe"]["world"]) - world_points[f"{side}_heel"]["world"])
                    plane_error = float((depth_alignment or {}).get("cameraGroundPlane", {}).get("rmsError", 0.05))
                    if (abs(sample["timeSeconds"] - frames[index]["timeSeconds"]) <= 1 / observations["fps"]
                            and sample["distance"] > foot_reach + 3 * plane_error
                            and toe_points[index, 1] < ground_toe_y - foot_sizes[index]
                            and heel_points[index, 1] < ground_heel_y - foot_sizes[index]):
                        states[index] = "airborne"
                continue
            differences = [image_pitch[index] - references[0], world_pitch[index] - references[1]]
            if all(abs(value) <= tolerance for value, tolerance in zip(differences, tolerances)):
                # A neutral-looking pitch is not evidence of heel support when
                # the independent contact observation establishes only forefoot
                # contact. Keep its toe anchor without inventing an ankle lock.
                if reviewed_neutral[index]:
                    states[index] = 'full_sole'
                elif not ground_referenced:
                    states[index] = 'toe_only' if toe_contact_observed or reviewed_forefoot[index] else 'unknown'
                    neutral_pitch_forefoot_only[index] = bool(reviewed_forefoot[index])
                else:
                    states[index] = ("toe_only" if forefoot_contact[index] and not whole_foot_contact[index]
                                     else "full_sole")
            elif all(value < -tolerance for value, tolerance in zip(differences, tolerances)):
                states[index] = "toe_only"
            elif all(value > tolerance for value, tolerance in zip(differences, tolerances)):
                states[index] = "heel_only"
            elif (differences[0] < -tolerances[0]
                  and pixel_foot_sizes[index] >= 0.5 * float(np.median(pixel_foot_sizes[calibration]))
                  and differences[1] <= tolerances[1]):
                # MediaPipe's world pose can miss a visible heel pivot. The
                # source-calibrated image angle is sufficient only when the
                # observed forefoot also stays in place across the episode.
                states[index] = "toe_only"
                image_only_toe[index] = True
            # A frame-specific, clock-bound visual sole review is stronger
            # than a coarse chunk decision or a geometry-only neutral estimate.
            if exact_fullsole_review[index]:
                states[index] = 'full_sole'
                neutral_pitch_forefoot_only[index] = False
        # A horizontal image line through a supported toe does not measure the
        # heel's ground projection. Foot azimuth, perspective and a hidden heel
        # can all reverse this heuristic. An ankle contact candidate is not an
        # independent flat-sole observation. Preserve image rays and explicit
        # frame-bound reviews, but do not manufacture sole authority from it.
        observed_full_sole, observed_reject_full_sole = _observed_ground_full_sole(
            frames=frames, side=side, count=count, toe_valid=toe_valid,
            toe_points=toe_points, heel_points=heel_points,
            possible_contact=possible_contact, image_axes=image_axes,
            ground_heel_up=ground_heel_up, ground_heel_up_valid=ground_heel_up_valid,
            allow_legacy_image=False,
        )
        _observed_occluded_toe, occluded_toe_detail = observed_occluded_toe_support(
            frames=frames, side=side, count=count, toe_valid=toe_valid,
            toe_points=toe_points, heel_points=heel_points,
            possible_contact=possible_contact, image_axes=image_axes,
            full=observed_full_sole, reject=observed_reject_full_sole, states=states,
        )
        # An explicit visual forefoot claim or an unresolved neutral-calibration
        # conflict outranks the derived ground line for *toe* states; only an
        # unknown frame can be promoted without contesting a recorded decision.
        promote_observed_toe_full = bool(
            not sole_mode_conflicts
            and not any(row.get('side') == side
                        for row in result['neutralCalibrationConflicts']))

        def apply_observed_ground_states(states):
            for index in np.flatnonzero(observed_full_sole):
                if authoritative_forefoot[index]:
                    continue
                if states[index] == 'unknown' or (
                        promote_observed_toe_full and states[index] == 'toe_only'):
                    states[index] = 'full_sole'
            for index in np.flatnonzero(observed_reject_full_sole):
                # A reliable, visibly heel-up frame cannot be a full sole. Drop
                # a coarse review promotion to unknown rather than assert a toe
                # state the per-frame geometry did not itself classify.
                if states[index] == 'full_sole':
                    states[index] = 'unknown'

        apply_observed_ground_states(states)
        # Observed toe-on-ground geometry is the generic vertical-forefoot
        # support evidence: it does not require a stationary ankle and never
        # resolves a horizontal position. Reuse the same inputs the occluded
        # toe inference uses so the mask cannot drift from it.
        toe_ground_geometry = _observed_ground_geometry(
            frames=frames, side=side, count=count, toe_valid=toe_valid,
            toe_points=toe_points, heel_points=heel_points,
            possible_contact=possible_contact, image_axes=image_axes)
        observed_toe_grounded = (None if toe_ground_geometry is None
                                 else toe_ground_geometry['toe_grounded'])
        # Do not bridge unknown observations or erase a real release. Isolated
        # detections lack enough temporal evidence to impose a new constraint.
        patch_contacts = _materialize_foot_patch_contacts(
            side=side, states=states, valid=valid, toe_valid=toe_valid, heel_points=heel_points,
            toe_points=toe_points, foot_sizes=foot_sizes, image_pitch=image_pitch,
            world_pitch=world_pitch, image_only_toe=image_only_toe,
            unresolved_heel_recontact=unresolved_heel_recontact,
            references=references, tolerances=tolerances, uncalibrated_toe=uncalibrated_toe,
            uncalibrated_surface_kind=uncalibrated_surface_kind,
            support_contacts=contacts, observed_ground_full_sole=observed_full_sole,
            observed_ground_measurement=observed_ground_measurement,
            observed_toe_grounded=observed_toe_grounded,
            independent_surface_kind=independent_surface_kind,
        )
        heel_toe_confidence = np.asarray([
            min(float(frame['joints'][f'{side}_heel']['confidence']),
                float(frame['joints'][f'{side}_toe']['confidence']))
            if (frame['joints'].get(f'{side}_heel') and frame['joints'].get(f'{side}_toe'))
            else 0.0
            for frame in frames
        ])
        _preserve_heel_release_until_recontact(
            side=side, states=states, contacts=patch_contacts, valid=valid, toe_valid=toe_valid,
            heel_points=heel_points, toe_points=toe_points, foot_sizes=foot_sizes,
            heel_toe_confidence=heel_toe_confidence, image_axes=image_axes,
            unresolved_heel_recontact=unresolved_heel_recontact,
        )
        # Exact-video heel contact supersedes a proxy-based recontact guess;
        # preserve only those reviewed instants, never the intervening gap.
        # Without a usable neutral reference (including a heel that lifts inside
        # the contact) a sole-flat review cannot establish the sole mode, so it
        # must not cut the forefoot contact it sits within.
        for index in np.flatnonzero(reviewed_neutral & valid & (not uncalibrated_toe)):
            states[index] = 'full_sole'
            unresolved_heel_recontact[index] = False
        for index in np.flatnonzero(exact_heel_only_review & valid):
            states[index] = 'heel_only'
        apply_observed_ground_states(states)
        patch_contacts = _materialize_foot_patch_contacts(
            side=side, states=states, valid=valid, toe_valid=toe_valid, heel_points=heel_points,
            toe_points=toe_points, foot_sizes=foot_sizes, image_pitch=image_pitch,
            world_pitch=world_pitch, image_only_toe=image_only_toe,
            unresolved_heel_recontact=unresolved_heel_recontact,
            references=references, tolerances=tolerances, uncalibrated_toe=uncalibrated_toe,
            uncalibrated_surface_kind=uncalibrated_surface_kind,
            support_contacts=contacts, observed_ground_full_sole=observed_full_sole,
            observed_ground_measurement=observed_ground_measurement,
            observed_toe_grounded=observed_toe_grounded,
            independent_surface_kind=independent_surface_kind,
        )
        result["contacts"].extend(patch_contacts)
        stationary_groups_by_frame = {}
        for contact_index, contact in enumerate(result["contacts"]):
            if (contact.get('jointName') != f'{side}_foot'
                    or contact.get('contactMotion') != 'stationary'
                    or contact.get('verticalOnly') is True
                    or contact.get('contactState') not in {'full_sole', 'toe_only'}):
                continue
            first, last = contact_frame_bounds(contact, count)
            anchor_group = contact.get('anchorGroupId') or f'{side}:stationary:{contact_index}'
            for frame_index in range(first, last + 1):
                if states[frame_index] == contact.get('contactState'):
                    stationary_groups_by_frame[frame_index] = anchor_group
        for row in ray_observations:
            frame_index = row.get('frameIndex')
            if frame_index in stationary_groups_by_frame:
                row['stationaryAnchorGroupId'] = stationary_groups_by_frame[frame_index]
        ray_by_frame = {
            int(row['frameIndex']): row for row in ray_observations
            if row.get('frameIndex') is not None
        }
        for row in ray_observations:
            row["state"] = states[row["frameIndex"]]
            row.pop("frameIndex", None)
        # The heel trajectory is a separate camera-space observation. Keep it
        # available even when ankle identity prevents an ankle-to-toe ray row.
        heel_image_observations = _heel_image_observations(
            frames=frames, side=side, source_origin=source_origin,
            image_width=image_width, image_height=image_height, states=states,
            stationary_groups_by_frame=stationary_groups_by_frame,
            neutral_forefoot_only=neutral_pitch_forefoot_only,
        )
        sole_grounded = _mask_minimum_runs(
            (observed_full_sole | observed_reject_full_sole)
            & np.asarray([state != "airborne" for state in states]),
            OBSERVED_GROUND_MIN_RUN_FRAMES)
        result["feet"][side] = {"states": states, "validObservationCount": int(valid.sum()),
                                # Plane presence is independent of material stationarity.
                                # In particular a visible heel-up shoe may rest on the
                                # ground without identifying an XYZ toe anchor.
                                "observedSolePlane": {
                                    "version": 1,
                                    "source": "observed_toe_ground_line_visible_heel",
                                    "sourceVideoSha256": observed_video_sha,
                                    "grounded": [
                                        bool(sole_grounded[i]
                                             and str(source_pose.get(
                                                 "sourceVideoSha256") or "").casefold()
                                             == observed_video_sha
                                             and states[i] != "airborne")
                                        for i in range(count)],
                                    "heelUp": observed_reject_full_sole.tolist(),
                                    "measurementBasis": (
                                        "calibrated_ground_pitch"
                                        if ground_heel_up is not None
                                        else "unavailable_fail_closed"),
                                    "unresolvedReason": (
                                        "absolute_sole_pitch_not_identified"
                                        if ground_heel_up is None else None),
                                    "possibleContactSeeded": bool(
                                        seeded_possible_contact),
                                },
                                # Bounded toe-only support across a hidden heel.
                                # Distinct tier: never a full-sole/material claim.
                                "observedSupportInference": {
                                    **occluded_toe_detail,
                                    "sourceVideoSha256": observed_video_sha,
                                },
                                "rayObservationCount": len(ray_observations),
                                "rayObservations": ray_observations,
                                "heelImageObservations": heel_image_observations,
                                "pitchReferenceSource": ("heel_unobserved" if uncalibrated_toe else
                                                         "observed_ground_plane" if ground_referenced else "relative_stance"),
                                "imagePitchReference": references[0], "worldPitchReference": references[1],
                                "pitchTolerances": tolerances}
    return result


def assign_stationary_anchor_groups(
    contacts, *, side, valid, toe_points, foot_sizes, states, toe_valid=None,
):
    """Retain a toe anchor across a pitch-uncertain but visibly stationary gap.

    Contact classification can change from full sole to toe-only without the
    toe changing its location. Unknown contact frames remain unconstrained;
    only the observed episodes share an anchor. Height-only contacts have no
    horizontal material anchor even when their support is stationary. A missing
    toe observation can
    also be resolved by an independently shared stationary ankle and matching
    observed sole positions on either side; it never labels the gap as contact.
    """
    previous = None
    observed_stances = {}
    count = len(valid)
    toe_valid = valid if toe_valid is None else toe_valid
    for number, contact in enumerate(contacts):
        if contact.get('jointName') != f'{side}_foot':
            continue
        if (contact.get('contactMotion') != 'stationary'
                or contact.get('verticalOnly') is True
                or contact.get('contactState') not in {'full_sole', 'toe_only'}):
            previous = None
            continue
        start, end = contact_frame_bounds(contact, count)
        group = f'{side}:toe:{number}'
        if previous is not None:
            previous_contact, previous_end = previous
            indexes = slice(previous_end, start + 1)
            visible = bool(np.all(toe_valid[indexes]))
            compatible = all(state in {'unknown', 'full_sole', 'toe_only'} for state in states[indexes])
            if visible and compatible:
                points = toe_points[indexes]
                spread = float(np.linalg.norm(np.ptp(points, axis=0)))
                local_size = foot_sizes[indexes]
                local_size = local_size[local_size > 0]
                if not len(local_size):
                    previous_start, previous_end = contact_frame_bounds(previous_contact, count)
                    current_start, current_end = contact_frame_bounds(contact, count)
                    local_size = np.concatenate((
                        foot_sizes[previous_start:previous_end + 1],
                        foot_sizes[current_start:current_end + 1],
                    ))
                    local_size = local_size[local_size > 0]
                scale = float(np.median(local_size)) if len(local_size) else 0.0
                tolerance = max(.005, scale * .15)
                if spread <= tolerance:
                    group = previous_contact['anchorGroupId']
        ankle_group = contact.get('ankleAnchorGroupId') if contact.get('contactState') == 'full_sole' else None
        if ankle_group is not None:
            center = np.median(toe_points[start:end + 1], axis=0)
            size = float(np.median(foot_sizes[start:end + 1]))
            candidates = observed_stances.setdefault(ankle_group, [])
            for prior_contact, prior_end, prior_center, prior_size in reversed(candidates):
                # Independent stationary-ankle evidence plus the observed
                # return of the sole can recover spatial anchor identity.
                # This does not infer whether the obscured foot lifted or
                # pivoted in between, and observed flight contradicts it.
                if ('airborne' not in states[prior_end:start + 1]
                        and np.linalg.norm(center - prior_center) <= max(.005, .15 * min(size, prior_size))):
                    group = prior_contact['anchorGroupId']
                    break
            candidates.append((contact, end, center, size))
        contact['anchorGroupId'] = group
        previous = contact, end


def _loop_seam_stationary_anchor_partner(contacts, contact, side, first, last, count):
    """Stationary full-sole contact joined to ``contact`` by the loop seam.

    A cyclic clip represents one continuous stationary stance as two episodes:
    the run ending at the last frame and the run beginning at frame 0. Those
    halves are adjacent playback samples of the same plant, so the material
    point a later binding selects for each half is the same physical shoe point.
    This returns the *other* half's already assigned correspondence identity so a
    material-corroborated promotion can adopt it instead of minting an unrelated
    anchor id. It never joins two runs that are not the two loop-seam halves.
    """
    if count < 2:
        return None
    joins_start_half = int(last) == int(count) - 1
    joins_end_half = int(first) == 0
    if not (joins_start_half or joins_end_half):
        return None
    for other in contacts:
        if other is contact or not isinstance(other, dict):
            continue
        if (other.get("jointName") != f"{side}_foot"
                or other.get("contactState") != "full_sole"
                or other.get("contactMotion") != "stationary"):
            continue
        anchor = other.get("anchorGroupId")
        if not isinstance(anchor, str) or not anchor:
            continue
        other_first, other_last = contact_frame_bounds(other, count)
        if joins_start_half and other_first == 0:
            return other
        if joins_end_half and other_last == count - 1:
            return other
    return None


def _classification_inputs_digest(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()


def foot_patch_input_components(
    evidence: dict[str, Any], observations: dict[str, Any] | None,
    depth_alignment: dict[str, Any] | None = None,
    source_pose: dict[str, Any] | None = None, camera_normal: Any = None,
) -> dict[str, str]:
    """Per-input digests of everything classify_foot_contacts consumes.

    Derived output (the patch itself, material evidence, timings, paths) is
    excluded so an input's identity never depends on its own result. Evidence
    bound to a different video contributes nothing: it cannot influence the
    classification. The landmark component is omitted when landmarks are not
    available, so the remaining components can still prove staleness.
    """
    from .body_support_observation import (
        validated_body_support_answer, validated_body_support_contact_timeline)
    from .source_support_tracking import FOOT_MATERIAL_POLICY_VERSION

    digest = str(evidence.get("sourceVideoSha256") or "").casefold()

    def same_video(payload: Any) -> bool:
        return (isinstance(payload, dict) and bool(digest)
                and str(payload.get("sourceVideoSha256") or "").casefold() == digest)

    body = evidence.get("bodySupportObservation")
    body_bound = same_video(body)
    review = evidence.get("stationarySoleIntervalReview")
    visible = evidence.get("visibleContactSupport") or {}
    candidates = evidence.get("footContactCandidates")
    if not isinstance(candidates, list):
        candidates = evidence.get("contacts") or []
    alignment = depth_alignment or {}
    pose = source_pose or {}
    components = {
        "video": _classification_inputs_digest(digest),
        "candidates": _classification_inputs_digest([
            row for row in candidates if isinstance(row, dict)
            and str(row.get("jointName") or "").endswith(("_ankle", "_foot", "_heel"))]),
        "bodySupportAnswer": _classification_inputs_digest(
            validated_body_support_answer(body) if body_bound else None),
        "contactTimeline": _classification_inputs_digest(
            validated_body_support_contact_timeline(body, expected_video_sha256=digest)
            if body_bound else None),
        "soleIntervalReview": _classification_inputs_digest(review if same_video(review) else None),
        "visibleStates": _classification_inputs_digest(
            visible.get("states") if (visible.get("verification") or {}).get("passed") is True else None),
        "pose": _classification_inputs_digest({
            "video": pose.get("sourceVideoSha256"), "origin": pose.get("sourceTimeOriginSec"),
            "width": pose.get("imageWidth"), "height": pose.get("imageHeight"),
            "frames": pose.get("frames")}),
        "alignment": _classification_inputs_digest({
            "video": alignment.get("sourceVideoSha256"),
            "plane": alignment.get("cameraGroundPlane"),
            "floorDistance": alignment.get("videoFloorDistanceObservations"),
            "suppliedNormal": camera_normal}),
        "policy": _classification_inputs_digest({
            "classifier": POLICY_VERSION, "material": FOOT_MATERIAL_POLICY_VERSION}),
    }
    if observations is not None:
        components["landmarks"] = _classification_inputs_digest({
            key: observations.get(key) for key in (
                "sourceVideoSha256", "modelSha256", "observationCacheVersion", "policyVersion",
                "fps", "imageWidth", "imageHeight", "frames")})
    return components


def foot_patch_input_identity(
    evidence: dict[str, Any], observations: dict[str, Any] | None,
    depth_alignment: dict[str, Any] | None = None,
    source_pose: dict[str, Any] | None = None, camera_normal: Any = None,
) -> str:
    return _classification_inputs_digest(foot_patch_input_components(
        evidence, observations, depth_alignment, source_pose, camera_normal))


def foot_patch_freshness(
    evidence: dict[str, Any], observations: dict[str, Any] | None,
    depth_alignment: dict[str, Any] | None = None,
    source_pose: dict[str, Any] | None = None, camera_normal: Any = None,
) -> str:
    """'current', 'stale' (known) or 'unverifiable' (landmarks unavailable).

    Known-stale must never be treated as current authority, even when it cannot
    be recomputed; unverifiable keeps the prior behavior.
    """
    patch = evidence.get("footPatchEvidence")
    if not isinstance(patch, dict):
        return "stale"
    stamped = patch.get("classificationInputComponents")
    if not isinstance(stamped, dict):
        # Unstamped (legacy): stale only when validated inputs exist that the
        # classifier would now consume.
        components = foot_patch_input_components(
            evidence, None, depth_alignment, source_pose, camera_normal)
        empty = _classification_inputs_digest(None)
        consumes = any(components[name] != empty for name in (
            "bodySupportAnswer", "contactTimeline", "soleIntervalReview"))
        return "stale" if consumes else "current"
    components = foot_patch_input_components(
        evidence, observations, depth_alignment, source_pose, camera_normal)
    for name, value in components.items():
        if name in stamped and stamped[name] != value:
            return "stale"
    if "landmarks" not in components:
        return "unverifiable" if "landmarks" in stamped else "current"
    return "current" if set(stamped) == set(components) else "stale"


def foot_patch_requires_refresh(
    evidence: dict[str, Any], observations: dict[str, Any] | None,
    depth_alignment: dict[str, Any] | None = None,
    source_pose: dict[str, Any] | None = None, camera_normal: Any = None,
) -> bool:
    return foot_patch_freshness(
        evidence, observations, depth_alignment, source_pose, camera_normal) == "stale"


def add_observed_foot_contacts(
    evidence: dict[str, Any], observations: dict[str, Any], source_pose: dict[str, Any],
    camera_normal: list[float] | None = None,
    depth_alignment: dict[str, Any] | None = None,
    *, source_video_path: Path | None = None,
) -> dict[str, Any]:
    import copy

    result = copy.deepcopy(evidence)
    patch_evidence = classify_foot_contacts(observations, evidence, source_pose, camera_normal, depth_alignment)
    if isinstance(patch_evidence, dict):
        components = foot_patch_input_components(
            evidence, observations, depth_alignment, source_pose, camera_normal)
        patch_evidence["classificationInputComponents"] = components
        patch_evidence["classificationInputsIdentity"] = _classification_inputs_digest(components)
    material_evidence = None
    if source_video_path is not None and patch_evidence.get("available"):
        from .source_support_tracking import material_episode_scene_registered

        material_evidence = _corroborate_observed_full_sole_material(
            Path(source_video_path), observations, patch_evidence,
        )
        # Keep the established full-sole container exactly as before; region
        # (rolling toe/heel) measurements live in their own container so a
        # refuted region window cannot masquerade as a refuted full-sole stance.
        full_material_evidence, region_material_evidence = _split_material_evidence(
            material_evidence)
        patch_evidence["materialStationarityEvidence"] = full_material_evidence
        patch_evidence["regionMaterialStationarityEvidence"] = region_material_evidence
        patch_evidence["materialStationarityPolicyVersion"] = material_evidence.get("policyVersion")
        # A registered measurement (accepted or rejected) is authoritative for
        # its window. Only an accepted one may promote a contact or mint an
        # anchor; a rejection attached to an already stationary window lets
        # `is_stationary_contact` fail closed instead of silently retaining it.
        measured = {
            row.get("episodeId"): row
            for row in full_material_evidence.get("episodes", [])
            if (isinstance(row, dict) and row.get("status") in {"verified", "failed"}
                and material_episode_scene_registered(row))
        }
        for contact_index, contact in enumerate(patch_evidence.get("contacts", [])):
            side = str(contact.get("jointName") or "").split("_", 1)[0]
            if (side not in {"left", "right"}
                    or contact.get("contactState") != "full_sole"):
                continue
            first, last = contact_frame_bounds(contact, int(patch_evidence.get("sourceFrameCount") or 0))
            episode_id = f"{side}:full_sole:{contact_index}:{first}:{last}"
            corroboration = measured.get(episode_id)
            if corroboration is None:
                continue
            # Material tracks corroborate or refute the existing full-sole
            # proposal. They do not change the frame interval or detector state
            # labels.
            source_digest = corroboration.get("sourceVideoSha256")
            if (not isinstance(source_digest, str)
                    or source_digest != observations.get("sourceVideoSha256")
                    or corroboration.get("side") != side
                    or corroboration.get("contactState") != "full_sole"
                    or corroboration.get("startFrame") != first
                    or corroboration.get("endFrame") != last):
                continue
            anchor_prefix = f"source-material:{source_digest[:16]}:{side}:{first}:{last}"
            toe_anchor_id = f"{anchor_prefix}:foot"
            ankle_anchor_id = f"{anchor_prefix}:ankle"
            already_stationary = contact.get("contactMotion") == "stationary"
            material_passed = corroboration.get("passed") is True
            contact["materialStationarityEvidence"] = corroboration
            if material_passed and not already_stationary:
                contact["contactMotion"] = "stationary"
                # A promoted window that is one of the two loop-seam halves is
                # the same physical plant as the already-stationary half on the
                # other side of the seam. Adopt that half's correspondence
                # identity instead of minting an unrelated source-material id;
                # the material geometry check at binding time still decides
                # whether the two halves may share one world target. Two windows
                # that are not the loop-seam halves keep distinct identities.
                partner = _loop_seam_stationary_anchor_partner(
                    patch_evidence.get("contacts") or [], contact, side, first, last,
                    int(patch_evidence.get("sourceFrameCount") or 0))
                if partner is not None:
                    contact["anchorGroupId"] = partner.get("anchorGroupId")
                    if partner.get("ankleAnchorGroupId"):
                        contact["ankleAnchorGroupId"] = partner["ankleAnchorGroupId"]
                else:
                    contact["anchorGroupId"] = toe_anchor_id
                    contact["ankleAnchorGroupId"] = ankle_anchor_id
                contact["materialAnchorIdentity"] = {
                    "sourceVideoSha256": source_digest,
                    "side": side,
                    "contactState": "full_sole",
                    "startFrame": first,
                    "endFrame": last,
                    "footAnchorGroupId": contact.get("anchorGroupId"),
                    "ankleAnchorGroupId": contact.get("ankleAnchorGroupId"),
                    "observedMaterialFootGroupId": toe_anchor_id,
                    "observedMaterialAnkleGroupId": ankle_anchor_id,
                    "loopSeamPartner": partner is not None,
                }
            else:
                # Provenance only. An independently stationary observed-ground
                # window keeps its own correspondence identity, and a rejection
                # must not mint one. Two separated windows can each be measured
                # while binding different sole material points, so a shared or
                # averaged anchor is never forced here.
                contact["materialAnchorIdentity"] = {
                    "sourceVideoSha256": source_digest,
                    "side": side,
                    "contactState": "full_sole",
                    "startFrame": first,
                    "endFrame": last,
                    "footAnchorGroupId": contact.get("anchorGroupId"),
                    "ankleAnchorGroupId": contact.get("ankleAnchorGroupId"),
                    "observedMaterialFootGroupId": toe_anchor_id,
                    "observedMaterialAnkleGroupId": ankle_anchor_id,
                    "materialProvenanceOnly": True,
                    "materialPassed": material_passed,
                }
            stamp_id = contact.get("anchorGroupId")
            if stamp_id:
                _stamp_material_anchor_on_observations(
                    patch_evidence, side, first, last, stamp_id,
                )
    result["footPatchEvidence"] = patch_evidence
    if material_evidence is not None:
        result["sourceMaterialStationarityPolicyVersion"] = material_evidence.get("policyVersion")
        result["sourceMaterialStationarityEvidence"] = full_material_evidence
        result["sourceRegionMaterialStationarityEvidence"] = region_material_evidence
    if patch_evidence.get("available"):
        result.setdefault("footContactCandidates", result.get("contacts", []))
        # Uncertain observations must not silently fall back to an ankle-only
        # flat-foot assumption. Non-foot support evidence is unaffected.
        result["contacts"] = [record for record in result.get("contacts", [])
                              if not str(record.get("jointName", "")).endswith(("_ankle", "_foot"))]
        # Preserve independently observed source-pose stance through patch
        # frames classified as unknown. Only explicit airborne observations
        # contradict a continuous stance; in that case retain its supported
        # spans as temporal ankle contacts around the observed release.
        source_support_contacts = []
        patch_feet = patch_evidence.get("feet") or {}
        patch_frame_count = int(patch_evidence.get("sourceFrameCount") or 0)

        # Keep independently measured ankle stationarity as an ankle-only
        # positional constraint. It must not be upgraded to a whole-foot pose:
        # heel/toe heading can still pivot, and only observed airborne frames
        # contradict a source ankle support interval.
        if patch_frame_count >= 3:
            for source_contact in evidence.get("contacts", []):
                if (not isinstance(source_contact, dict)
                        or source_contact.get("contactMotion") != "stationary"
                        or source_contact.get("supportKind") != "foot"):
                    continue
                joint_name = str(source_contact.get("jointName") or "")
                if joint_name not in {"left_ankle", "right_ankle"}:
                    continue
                side = joint_name.split("_", 1)[0]
                if result.get("feet", {}).get(side, {}).get("continuousSupport"):
                    continue
                states = (patch_feet.get(side) or {}).get("states")
                if not isinstance(states, (list, tuple)) or len(states) != patch_frame_count:
                    continue
                bounds = _source_contact_native_frame_bounds(
                    source_contact, evidence, patch_evidence, source_pose,
                )
                if bounds is None:
                    continue
                first, last = bounds
                active = [str(state).casefold() != "airborne" for state in states]
                start = None
                for index in range(first, last + 2):
                    supported = index <= last and active[index]
                    if supported and start is None:
                        start = index
                    if supported or start is None:
                        continue
                    end = index - 1
                    if end - start + 1 >= 3:
                        source_support_contacts.append({
                            "jointName": joint_name,
                            "supportKind": "foot",
                            "contactMotion": "stationary",
                            "anchorKind": "ankle",
                            "startFrame": start,
                            "endFrame": end,
                            "startRatio": start / max(1, patch_frame_count - 1),
                            "endRatio": end / max(1, patch_frame_count - 1),
                            "confidence": min(0.8, float(source_contact.get("confidence", 0.8))),
                            "source": "source_pose_stationary_ankle_excluding_observed_airborne",
                            "sourcePoseStartSample": source_contact.get("sourceStartSample"),
                            "sourcePoseEndSample": source_contact.get("sourceEndSample"),
                            "sourcePoseStartTimeSec": source_contact.get("sourceStartTimeSec"),
                            "sourcePoseEndTimeSec": source_contact.get("sourceEndTimeSec"),
                            "sourceTimeBasis": source_contact.get("sourceTimeBasis"),
                        })
                    start = None

        for side, foot in (result.get("feet") or {}).items():
            if (
                not isinstance(foot, dict)
                or not foot.get("continuousSupport")
                or not is_stationary_contact(foot)
            ):
                continue
            states = (patch_feet.get(side) or {}).get("states")
            if not isinstance(states, (list, tuple)) or not states:
                continue
            airborne = [str(state).casefold() == "airborne" for state in states]
            if not any(airborne):
                if any(str(state).casefold() != 'full_sole' for state in states):
                    foot['continuousSupport'] = False
                    foot['supportSplitByUnresolvedFootPatch'] = True
                continue

            foot["continuousSupport"] = False
            foot["supportSplitByObservedAirborne"] = True
            if any(str(state).casefold() == 'unknown' for state in states):
                foot['supportSplitByUnresolvedFootPatch'] = True
            joint_name = str(foot.get("jointName") or f"{side}_ankle")
            try:
                confidence = max(0.0, min(1.0, float(foot.get("confidence", 1.0))))
            except (TypeError, ValueError):
                confidence = 1.0
            start = None
            for index in range(len(airborne) + 1):
                supported = index < len(airborne) and str(states[index]).casefold() == 'full_sole'
                if supported and start is None:
                    start = index
                if supported or start is None:
                    continue
                end = index - 1
                if end > start and confidence > 0.0:
                    source_support_contacts.append({
                        "jointName": joint_name,
                        "supportKind": "foot",
                        "contactMotion": "stationary",
                        "startFrame": start,
                        "endFrame": end,
                        "startRatio": start / max(1, len(airborne) - 1),
                        "endRatio": end / max(1, len(airborne) - 1),
                        "confidence": confidence,
                        "source": "source_pose_continuous_support_excluding_observed_airborne",
                    })
                start = None
        result["contacts"].extend(patch_evidence["contacts"])
        result["contacts"].extend(source_support_contacts)
    return result


def _source_contact_native_frame_bounds(source_contact, support_evidence, patch_evidence, source_pose):
    """Map sparse source-pose support to native observations by exact source clock.

    Ratios encode the source-pose sample array's endpoints, not native video
    frame timestamps. They are only safe as direct indices for a clockless,
    equal-length legacy payload. Otherwise missing/mismatched time authority
    leaves the ankle interval unresolved.
    """
    source_times = (patch_evidence or {}).get("sourceTimesSec")
    try:
        native_times = np.asarray(source_times, dtype=float)
        fps = float((patch_evidence or {}).get("sourceFps"))
        start_time = float(source_contact.get("sourceStartTimeSec"))
        end_time = float(source_contact.get("sourceEndTimeSec"))
    except (TypeError, ValueError, OverflowError):
        native_times = np.asarray([], dtype=float)
        fps = float("nan")
        start_time = end_time = float("nan")
    if (source_contact.get("sourceTimeBasis") == "absolute_source_video"
            and (patch_evidence or {}).get("sourceTimeBasis") == "absolute_source_video"
            and np.isfinite(native_times).all() and native_times.size >= 3
            and np.isfinite(fps) and fps > 0.
            and np.isfinite(start_time) and np.isfinite(end_time)
            and start_time <= end_time
            and np.all(np.diff(native_times) > 0.)):
        source_digest = str((support_evidence or {}).get("sourceVideoSha256") or "").casefold()
        patch_digest = str((patch_evidence or {}).get("sourceVideoSha256") or "").casefold()
        if not source_digest or source_digest != patch_digest:
            return None
        tolerance = .5 / fps + 1e-7
        start = int(np.argmin(np.abs(native_times - start_time)))
        if abs(float(native_times[start]) - start_time) > tolerance:
            return None
        end = int(np.argmin(np.abs(native_times - end_time)))
        if abs(float(native_times[end]) - end_time) > tolerance:
            # A source-pose sample at the exact media end can represent the
            # final exposure only when the patch clock proves that boundary.
            try:
                origin = float((patch_evidence or {}).get("sourceTimeOriginSec", native_times[0]))
                duration = float((patch_evidence or {}).get("sourceVideoDurationSec"))
                count = int((patch_evidence or {}).get("sourceFrameCount"))
            except (TypeError, ValueError, OverflowError):
                return None
            video_end = origin + duration
            if (count != native_times.size
                    or not np.isfinite(video_end)
                    or abs(end_time - video_end) > 1e-6
                    or abs(float(native_times[-1]) - (video_end - 1. / fps)) > 1e-6):
                return None
            end = native_times.size - 1
        return (start, end) if 0 <= start <= end < native_times.size else None

    # Legacy index identity is accepted only when both arrays are explicitly
    # clockless and have the same row count. A sparse pose ratio is never used
    # to manufacture native frame bounds.
    pose_frames = (source_pose or {}).get("frames") or []
    if (source_times is not None or (patch_evidence or {}).get("sourceTimeBasis") is not None
            or (source_pose or {}).get("sourceTimeBasis") is not None
            or len(pose_frames) != int((patch_evidence or {}).get("sourceFrameCount") or 0)):
        return None
    try:
        start = int(source_contact["sourceStartSample"])
        end = int(source_contact["sourceEndSample"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    count = int((patch_evidence or {}).get("sourceFrameCount") or 0)
    return (start, end) if 0 <= start <= end < count else None


def _stamp_material_anchor_on_observations(patch_evidence, side, first, last, anchor_group_id):
    """Carry a verified material owner only onto same-state native samples."""
    feet = patch_evidence.get("feet") or {}
    foot = feet.get(side) or {}
    states = foot.get("states")
    times = patch_evidence.get("sourceTimesSec")
    try:
        fps = float(patch_evidence.get("sourceFps"))
        native_times = np.asarray(times, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return
    if (not isinstance(states, list) or native_times.shape != (len(states),)
            or not np.isfinite(native_times).all() or not np.isfinite(fps) or fps <= 0.):
        return
    if not (0 <= first <= last < len(states)):
        return
    tolerance = .5 / fps + 1e-7
    for field in ("rayObservations", "heelImageObservations"):
        for row in foot.get(field) or []:
            if not isinstance(row, dict) or str(row.get("state") or "").casefold() != "full_sole":
                continue
            try:
                sample_time = float(row.get("sourceTimeSec"))
            except (TypeError, ValueError, OverflowError):
                continue
            index = int(np.argmin(np.abs(native_times - sample_time)))
            if (first <= index <= last and states[index] == "full_sole"
                    and abs(float(native_times[index]) - sample_time) <= tolerance):
                existing = row.get("stationaryAnchorGroupId")
                if existing in (None, anchor_group_id):
                    row["stationaryAnchorGroupId"] = anchor_group_id


# A rolling/pivoting foot keeps only the named ground-facing region planted, so
# region windows are scanned in bounded overlapping slices. The window length is
# a temporal resolution choice, not an exercise assumption: it keeps feature
# identity tractable while still covering the contact span.
REGION_MATERIAL_CONTACT_STATES = frozenset({"full_sole", "toe_only", "forefoot", "heel_only"})
REGION_MATERIAL_WINDOW_FRAMES = 13
REGION_MATERIAL_WINDOW_STRIDE = 3


def _region_material_windows(start, end, states, contact_state):
    """Split one region contact span into bounded, overlapping measurement windows."""
    span = end - start + 1
    if span < 3:
        return []
    window_states = [str(state).casefold() for state in states[start:end + 1]]
    if "airborne" in window_states:
        return []
    naming = ({"toe_only", "forefoot", "full_sole"}
              if contact_state in {"toe_only", "forefoot"}
              else {"heel_only", "full_sole"})
    if not any(state in naming for state in window_states):
        return []
    length = min(span, REGION_MATERIAL_WINDOW_FRAMES)
    windows = []
    cursor = start
    while cursor + length - 1 <= end:
        windows.append((cursor, cursor + length - 1))
        cursor += REGION_MATERIAL_WINDOW_STRIDE
    if not windows:
        windows.append((start, end))
    elif windows[-1][1] != end:
        windows.append((end - length + 1, end))
    return windows


def _split_material_evidence(evidence):
    """Separate full-sole and region (rolling toe/heel) material measurements."""
    if not isinstance(evidence, dict):
        empty = {"available": False, "episodes": []}
        return empty, dict(empty)
    episodes = [row for row in evidence.get("episodes") or [] if isinstance(row, dict)]
    full_episodes = [row for row in episodes
                     if str(row.get("regionRole") or "full_sole") == "full_sole"]
    region_episodes = [row for row in episodes
                       if str(row.get("regionRole") or "") in {"forefoot", "heel"}]
    full = {**evidence, "episodes": full_episodes,
            "available": bool(full_episodes)}
    region = {**evidence, "episodes": region_episodes,
              "source": "forward_backward_region_material_tracks",
              "available": bool(region_episodes)}
    if not full_episodes and not evidence.get("reason"):
        full["reason"] = "no_proposed_full_sole_episodes"
    if not region_episodes and not evidence.get("reason"):
        region["reason"] = "no_proposed_region_material_episodes"
    return full, region


def _corroborate_observed_full_sole_material(video_path, observations, patch_evidence):
    """Measure classifier-proposed contact windows against video texture.

    Every proposed full-sole interval is submitted, including windows that were
    already stamped ``stationary`` from the observed image ground line. Those
    windows carry no material anchor, so the scene-registered material
    measurement is the only independent evidence that the shoe texture really
    stayed put. Recording it here is provenance only: it never merges two
    windows or changes their contact identity.
    """
    from .source_support_tracking import FOOT_MATERIAL_POLICY_VERSION, observe_foot_material_episodes

    video_path = Path(video_path)
    frames = observations.get("frames") or []
    width, height = int(observations.get("imageWidth") or 0), int(observations.get("imageHeight") or 0)
    frame_count = int(patch_evidence.get("sourceFrameCount") or 0)
    if (not video_path.is_file() or not width or not height or not frames
            or frame_count != len(frames)):
        return {
            "available": False,
            "policyVersion": FOOT_MATERIAL_POLICY_VERSION,
            "source": "forward_backward_heel_toe_material_tracks",
            "episodes": [],
            "reason": "source_video_or_frame_geometry_unavailable",
        }

    episodes = []
    for contact_index, contact in enumerate(patch_evidence.get("contacts") or []):
        if (not isinstance(contact, dict)
                or not str(contact.get("jointName") or "").endswith("_foot")):
            continue
        contact_state = str(contact.get("contactState") or "").casefold()
        if contact_state not in REGION_MATERIAL_CONTACT_STATES:
            continue
        side = str(contact["jointName"]).split("_", 1)[0]
        if side not in {"left", "right"}:
            continue
        start, end = contact_frame_bounds(contact, frame_count)
        if end - start + 1 < 3:
            continue
        states = ((patch_evidence.get("feet") or {}).get(side) or {}).get("states")
        if not isinstance(states, list) or len(states) != frame_count:
            continue
        if contact_state == "full_sole":
            windows = ([(start, end)]
                       if all(str(state).casefold() == "full_sole"
                              for state in states[start:end + 1]) else [])
        else:
            windows = _region_material_windows(start, end, states, contact_state)
        if not windows:
            continue
        # Reuse the classifier's established material-spread tolerance:
        # max(.005 normalized image units, 15% of the observed foot ray).
        foot_sizes = []
        for frame in frames[start:end + 1]:
            joints = frame.get("joints") or {}
            heel, toe = joints.get(f"{side}_heel"), joints.get(f"{side}_toe")
            if not isinstance(heel, dict) or not isinstance(toe, dict):
                continue
            if min(float(heel.get("confidence") or 0.), float(toe.get("confidence") or 0.)) < .8:
                continue
            try:
                heel_xy = np.asarray(heel.get("image"), dtype=float)
                toe_xy = np.asarray(toe.get("image"), dtype=float)
            except (TypeError, ValueError):
                continue
            if (heel_xy.shape == (2,) and toe_xy.shape == (2,)
                    and np.isfinite(heel_xy).all() and np.isfinite(toe_xy).all()):
                delta = (toe_xy - heel_xy) * [width, height]
                foot_sizes.append(float(np.linalg.norm(delta)))
        if not foot_sizes:
            continue
        maximum_displacement = max(.005 * min(width, height), float(np.median(foot_sizes)) * .15)
        source_times = patch_evidence.get("sourceTimesSec") or []
        for window_start, window_end in windows:
            if len(source_times) != frame_count:
                start_time = end_time = None
            else:
                start_time = float(source_times[window_start])
                end_time = float(source_times[window_end])
            episodes.append({
                "episodeId": (f"{side}:{contact_state}:{contact_index}:"
                              f"{window_start}:{window_end}"),
                "side": side,
                "contactState": contact_state,
                "startFrame": window_start,
                "endFrame": window_end,
                "startTimeSec": start_time,
                "endTimeSec": end_time,
                "maximumDisplacementPixels": maximum_displacement,
            })
    if not episodes:
        return {
            "available": False,
            "policyVersion": FOOT_MATERIAL_POLICY_VERSION,
            "source": "forward_backward_heel_toe_material_tracks",
            "sourceVideoSha256": observations.get("sourceVideoSha256"),
            "episodes": [],
            "reason": "no_proposed_material_episodes",
        }
    return observe_foot_material_episodes(
        video_path, observations, patch_evidence, episodes,
        cache_dir=video_path.parent / "foot_landmarks",
    )
