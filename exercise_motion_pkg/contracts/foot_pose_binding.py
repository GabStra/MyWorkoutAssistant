"""Foot patch identity, pose sampling intervals and classification policy."""
from __future__ import annotations

from typing import Any

import numpy as np


POLICY_VERSION = 24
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
    from .source_pose_digest import _canonical_source_pose_sha256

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
