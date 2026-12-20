"""Shared semantics for source-confirmed stationary surface contacts."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np


def weighted_stationary_anchor(points, weights, episode_ids, *, episode_count=None):
    """Project qualified 3D samples onto one weighted stationary anchor per episode.

    Samples with episode id -1 are excluded (e.g. observed/airborne contacts).
    Returns ``(anchors, residuals, active)``; anchors are (episodes, 3), residuals
    retain the input (samples, 3) shape, and inactive residuals are zero. The
    returned residuals are unweighted; a least-squares caller must multiply
    them and their Jacobian rows by ``sqrt(weights)``.
    """
    points = np.asarray(points, dtype=float)
    weights = np.asarray(weights, dtype=float)
    raw_ids = np.asarray(episode_ids)
    if raw_ids.dtype.kind not in 'iu' or raw_ids.dtype.kind == 'b':
        raise ValueError("anchor episode ids must be integers")
    episode_ids = raw_ids.astype(int, copy=False)
    if points.ndim != 2 or points.shape[1] != 3:
        raise ValueError("anchor points must have shape (samples, 3)")
    count = points.shape[0]
    if weights.shape != (count,) or episode_ids.shape != (count,):
        raise ValueError("anchor weights and episode ids must match sample count")
    if not np.all(np.isfinite(points)) or not np.all(np.isfinite(weights)):
        raise ValueError("anchor points and weights must be finite")
    if np.any(weights < 0):
        raise ValueError("anchor weights must be nonnegative")
    if np.any(episode_ids < -1):
        raise ValueError("anchor episode ids must be -1 or nonnegative")
    inferred_count = int(np.max(episode_ids, initial=-1)) + 1
    if episode_count is None:
        episode_count = inferred_count
    if isinstance(episode_count, bool) or int(episode_count) != episode_count or episode_count < inferred_count:
        raise ValueError("episode_count is invalid for the supplied identities")
    episode_count = int(episode_count)
    active = (episode_ids >= 0) & (weights > 0)
    anchors = np.zeros((episode_count, 3), dtype=float)
    residuals = np.zeros_like(points)
    for episode in range(episode_count):
        selected = active & (episode_ids == episode)
        total = float(np.sum(weights[selected]))
        if total <= 0:
            if np.any(episode_ids == episode) or np.any(episode_ids > episode):
                raise ValueError("each represented episode needs positive total weight")
            continue
        anchors[episode] = np.einsum("i,ij->j", weights[selected], points[selected]) / total
        residuals[selected] = points[selected] - anchors[episode]
    return anchors, residuals, active


def weighted_stationary_anchor_jacobian(point_jacobian, weights, episode_ids,
                                         *, episode_count=None):
    """Return exact reduced residual Jacobians for weighted anchor elimination.

    ``point_jacobian`` has shape (samples, 3, parameters); output has the
    same shape, with the weighted episode-mean derivative removed per row.
    """
    jacobian = np.asarray(point_jacobian, dtype=float)
    weights = np.asarray(weights, dtype=float)
    episode_ids = np.asarray(episode_ids)
    if jacobian.ndim != 3 or jacobian.shape[1] != 3:
        raise ValueError("point Jacobian must have shape (samples, 3, parameters)")
    count = jacobian.shape[0]
    if weights.shape != (count,) or episode_ids.shape != (count,):
        raise ValueError("anchor weights and episode ids must match Jacobian samples")
    if not np.all(np.isfinite(jacobian)):
        raise ValueError("point Jacobian must be finite")
    # Share all weight/identity validation and establish the stable episode axis.
    _, _, active = weighted_stationary_anchor(
        np.zeros((count, 3)), weights, episode_ids, episode_count=episode_count
    )
    episodes = (int(np.max(episode_ids, initial=-1)) + 1
                if episode_count is None else int(episode_count))
    result = np.zeros_like(jacobian)
    for episode in range(episodes):
        selected = active & (episode_ids == episode)
        total = float(np.sum(weights[selected]))
        if total:
            mean_derivative = np.einsum("i,ijk->jk", weights[selected], jacobian[selected]) / total
            result[selected] = jacobian[selected] - mean_derivative
    return result

# Contact IK accepts angular residuals at this numerical precision (radians).
# Envelope validation must use the same precision after converting to degrees;
# this is solver roundoff tolerance, separate from source/anatomical allowances.
ANGLE_NUMERICAL_TOLERANCE_RADIANS = 1e-6
_INVALID_SOURCE_TIMELINE_MAPPING = object()
_FIT_SUPPORT_EVIDENCE_OVERRIDE: ContextVar[tuple[str, dict[str, Any]] | None] = ContextVar(
    "fit_support_evidence_override",
    default=None,
)


def _support_evidence_digest(evidence: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(
        evidence, sort_keys=True, separators=(",", ":"), default=str,
    ).encode("utf-8")).hexdigest()


def remap_feco_sides(receipt):
    """Express FECO observations in rig space without editing the source receipt."""
    opposite = {"left": "right", "right": "left"}
    mapped = dict(receipt)
    for field in ("sides", "fullSole", "stationaryBasis"):
        if field in receipt:
            mapped[field] = {opposite.get(k, k): v for k, v in receipt[field].items()}
    if "stationary" in receipt:
        mapped["stationary"] = [opposite.get(k, k) for k in receipt["stationary"]]
    return mapped


def rig_feco_contact(payload):
    evidence = payload.get("sourceFootSupportEvidence") or {}
    receipt = evidence.get("fecoContact") or {}
    camera = (payload.get("sourcePoseCameraReference") or {}).get("camera") or {}
    mapped = (evidence.get("motionSpaceMapping") or {}).get("bilateralAssignment")
    if receipt and (camera.get("bilateralAssignment") == "swapped") != (mapped == "swapped"):
        return remap_feco_sides(receipt)
    return receipt


def _swap_support_evidence_sides(evidence: dict[str, Any]) -> dict[str, Any]:
    """Swap only anatomical labels; the operation is its own inverse."""
    def swap_side(name: str) -> str:
        if name.startswith("left_"):
            return "right_" + name[5:]
        if name.startswith("right_"):
            return "left_" + name[6:]
        return name

    def swap_observation_key(key: str) -> str:
        for side in ("left", "right"):
            if key.startswith(side) and key[len(side):] in {
                "Foot", "FootSurface", "FootSurfaceMotion", "FootSurfaceOrientation",
                "FootContactContinuity", "Hand", "HandSurface", "HandContactSurface", "Ankle", "AnkleContactSurface",
                "Knee", "KneeContactSurface",
            }:
                return ("right" if side == "left" else "left") + key[len(side):]
        return key

    joint_fields = {"jointName", "anchorJoint"}
    joint_list_fields = {"stationaryJoints", "joints", "endpoints"}

    def remap(value: Any, *, parent_key: str = "") -> Any:
        if isinstance(value, dict):
            result = {}
            for key, child in value.items():
                mapped_key = key
                if parent_key == "feet" and key in {"left", "right"}:
                    mapped_key = "right" if key == "left" else "left"
                elif parent_key == "observation":
                    mapped_key = swap_observation_key(key)
                if key == "fecoContact" and isinstance(child, dict):
                    result[key] = remap_feco_sides(child)
                elif key in joint_fields and isinstance(child, str):
                    result[mapped_key] = swap_side(child)
                elif key in joint_list_fields and isinstance(child, list):
                    result[mapped_key] = [swap_side(item) if isinstance(item, str) else remap(item)
                                          for item in child]
                else:
                    result[mapped_key] = remap(child, parent_key=key)
            return result
        if isinstance(value, list):
            return [remap(item, parent_key=parent_key) for item in value]
        return value

    return remap(deepcopy(evidence))


def _source_evidence_from_motion_space(evidence: dict[str, Any]) -> dict[str, Any] | None:
    """Validate a mapped view and recover its canonical source labels."""
    mapping = evidence.get("motionSpaceMapping")
    if not isinstance(mapping, dict) or mapping.get("bilateralAssignment") != "swapped":
        return None
    expected_digest = mapping.get("sourceEvidenceSha256")
    if not isinstance(expected_digest, str):
        return None
    mapped_content = _without_fit_local_timing_metadata(evidence)
    mapped_content.pop("motionSpaceMapping", None)
    source_evidence = _swap_support_evidence_sides(mapped_content)
    if _support_evidence_digest(source_evidence) != expected_digest:
        return None
    return source_evidence


def _fit_support_evidence_identity(payload: dict[str, Any]) -> str:
    return _support_evidence_digest({
        "sourceFootSupportEvidence": payload.get("sourceFootSupportEvidence") or {},
        "sourcePoseCameraReference": payload.get("sourcePoseCameraReference"),
    })


def _recover_matching_cached_motion_support(payload: dict[str, Any], fallback_mapping: dict[str, Any]):
    """Return a self-validating rig view tied to a stale source mapping digest."""
    cached = payload.get("motionSpaceSupportEvidence")
    if not isinstance(cached, dict):
        return None
    cached_mapping = cached.get("motionSpaceMapping")
    if not isinstance(cached_mapping, dict):
        return None
    if (fallback_mapping.get("bilateralAssignment") != "swapped"
            or cached_mapping.get("bilateralAssignment") != "swapped"
            or fallback_mapping.get("sourceEvidenceSha256")
            != cached_mapping.get("sourceEvidenceSha256")
            or _source_evidence_from_motion_space(cached) is None):
        return None
    fallback = payload.get("sourceFootSupportEvidence")
    if not isinstance(fallback, dict):
        return None
    # The known bug replaced only bodySupport during materialization. Any
    # other difference may be a newer source contact/patch/identity update and
    # must remain authoritative rather than being overwritten by the cache.
    def source_fields(evidence: dict[str, Any]) -> dict[str, Any]:
        fields = deepcopy(evidence)
        fields.pop("bodySupport", None)
        fields.pop("motionSpaceMapping", None)
        return fields

    if source_fields(fallback) != source_fields(cached):
        return None
    camera_reference = payload.get("sourcePoseCameraReference") or {}
    camera = camera_reference.get("camera") if isinstance(camera_reference, dict) else None
    if not isinstance(camera, dict) or camera.get("bilateralAssignment") != "swapped":
        return None
    return cached


def source_support_mapping_unresolved(payload: dict[str, Any]) -> bool:
    """Block reuse/refitting when a mapped source view lost its canonical proof."""
    source = payload.get("sourceFootSupportEvidence")
    if not isinstance(source, dict):
        return False
    mapping = source.get("motionSpaceMapping")
    if not isinstance(mapping, dict) or _source_evidence_from_motion_space(source) is not None:
        return False
    return _recover_matching_cached_motion_support(payload, mapping) is None


@contextmanager
def fit_motion_space_support_evidence_scope(payload: dict[str, Any], evidence: dict[str, Any]):
    """Expose materialized rig-side support only during this fit call tree."""
    evidence = _fit_local_timed_support_evidence(payload, evidence)
    token = _FIT_SUPPORT_EVIDENCE_OVERRIDE.set(
        (_fit_support_evidence_identity(payload), evidence)
    )
    try:
        yield evidence
    finally:
        _FIT_SUPPORT_EVIDENCE_OVERRIDE.reset(token)


def motion_space_support_evidence(
    payload: dict[str, Any],
    *,
    evidence_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return support evidence named in the baked rig's left/right space.

    Source observations retain their original anatomical labels. When camera
    registration assigns those labels to the opposite rig sides, cache a
    remapped view for constraints while leaving the source evidence untouched.
    """
    active_fit_evidence = _FIT_SUPPORT_EVIDENCE_OVERRIDE.get()
    if (
        evidence_override is None
        and active_fit_evidence is not None
        and active_fit_evidence[0] == _fit_support_evidence_identity(payload)
    ):
        return active_fit_evidence[1]

    evidence = evidence_override if isinstance(evidence_override, dict) else (
        payload.get("sourceFootSupportEvidence") or {}
    )
    camera_reference = payload.get("sourcePoseCameraReference") or {}
    camera = camera_reference.get("camera") if isinstance(camera_reference, dict) else None
    camera_is_swapped = isinstance(camera, dict) and camera.get("bilateralAssignment") == "swapped"

    if isinstance(evidence.get("motionSpaceMapping"), dict):
        source_evidence = _source_evidence_from_motion_space(evidence)
        if source_evidence is not None:
            return _fit_local_timed_support_evidence(
                payload, evidence if camera_is_swapped else source_evidence)
        # A stale or modified motion-space view must not silently constrain the
        # opposite rig side. A valid, separately stored mapped view can recover
        # the original source evidence only when both views carry the same
        # original source digest. This handles older artifacts that overwrote
        # the canonical field after materialization without weakening the
        # bilateral mapping check.
        fallback = payload.get("sourceFootSupportEvidence")
        fallback_mapping = (fallback.get("motionSpaceMapping")
                            if isinstance(fallback, dict) else None)
        if isinstance(fallback_mapping, dict):
            recovered = _recover_matching_cached_motion_support(payload, fallback_mapping)
            if recovered is not None:
                return _fit_local_timed_support_evidence(payload, recovered)
        if not isinstance(fallback, dict) or isinstance(fallback_mapping, dict):
            return {}
        evidence = fallback

    if not camera_is_swapped:
        return _fit_local_timed_support_evidence(payload, evidence)

    source_digest = _support_evidence_digest(evidence)
    cached = payload.get("motionSpaceSupportEvidence")
    if isinstance(cached, dict):
        cached_source_evidence = _source_evidence_from_motion_space(cached)
        if (cached_source_evidence is not None
                and _support_evidence_digest(cached_source_evidence) == source_digest):
            return _fit_local_timed_support_evidence(payload, cached)
    mapped = _swap_support_evidence_sides(evidence)
    mapped["motionSpaceMapping"] = {
        "source": "sourceFootSupportEvidence",
        "bilateralAssignment": "swapped",
        "sourceEvidenceSha256": source_digest,
    }
    payload["motionSpaceSupportEvidence"] = mapped
    return _fit_local_timed_support_evidence(payload, mapped)


def _verified_patch_source_end_exclusive(patch, native_times, native_count):
    """Return verified absolute media end, or None when the final exposure is unknown."""
    try:
        source_fps = float(patch.get('sourceFps'))
        source_origin = float(patch.get('sourceTimeOriginSec', native_times[0]))
        raw_count = patch.get('sourceFrameCount')
        if isinstance(raw_count, bool):
            return None
        declared_count = None if raw_count is None else int(raw_count)
        if (raw_count is not None
                and (not np.isfinite(float(raw_count))
                     or float(raw_count) != declared_count)):
            return None
        declared_duration = patch.get('sourceVideoDurationSec')
        declared_duration = (None if declared_duration is None
                             else float(declared_duration))
    except (TypeError, ValueError, OverflowError, IndexError):
        return None
    if (not np.isfinite(source_fps) or source_fps <= 0.
            or not np.isfinite(source_origin)
            or (declared_count is not None and declared_count != native_count)
            or (declared_duration is not None
                and (not np.isfinite(declared_duration) or declared_duration <= 0.))):
        return None

    end_from_count = (source_origin + declared_count / source_fps
                      if declared_count is not None else None)
    end_from_duration = (source_origin + declared_duration
                         if declared_duration is not None else None)
    if (end_from_count is not None and end_from_duration is not None
            and not np.isclose(end_from_count, end_from_duration, rtol=1e-9, atol=1e-6)):
        return None
    source_end_exclusive = (end_from_duration if end_from_duration is not None
                            else end_from_count)
    if source_end_exclusive is None:
        return None
    expected_last_start = source_end_exclusive - 1. / source_fps
    if (not np.isclose(float(native_times[-1]), expected_last_start,
                       rtol=1e-9, atol=1e-6)
            or float(native_times[0]) < source_origin - 1e-6):
        return None
    return float(source_end_exclusive)


def _source_timeline_mapping_for_payload(payload):
    camera_reference = (payload or {}).get('sourcePoseCameraReference')
    if not isinstance(camera_reference, dict):
        return None
    if 'sourceTimelineMapping' not in camera_reference:
        return None
    mapping = camera_reference.get('sourceTimelineMapping')
    return mapping if isinstance(mapping, dict) else _INVALID_SOURCE_TIMELINE_MAPPING


def _foot_patch_fit_time_offset(evidence, source_timeline_mapping=None):
    """Return a scalar offset only when the two evidence clocks truly differ by one origin.

    Selected cuts need per-exposure lineage: their requested cut start is not
    necessarily the first decoded exposure. Callers handling selected-cut
    evidence must use ``_foot_patch_times_in_parent_clock`` instead.
    """
    mapping = source_timeline_mapping
    if mapping is None:
        mapping = (evidence or {}).get('_fitSourceTimelineMapping')
    if mapping is None:
        return 0.0
    if (not isinstance(mapping, dict)
            or mapping.get('schemaVersion') != 1
            or mapping.get('verified') is not True
            or mapping.get('mappingKind') != 'selected_segment_to_parent_source'):
        return None
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold()
    parent_sha = str(mapping.get('parentSourceSha256') or '').casefold()
    evidence_sha = str((evidence or {}).get('sourceVideoSha256') or '').casefold()
    patch = (evidence or {}).get('footPatchEvidence') or {}
    patch_sha = str(patch.get('sourceVideoSha256') or evidence_sha).casefold()
    try:
        selected_start = float(mapping.get('selectedStartSeconds'))
    except (TypeError, ValueError, OverflowError):
        return None
    valid_hashes = all(
        len(value) == 64 and all(character in '0123456789abcdef' for character in value)
        for value in (selected_sha, parent_sha)
    )
    if (not valid_hashes or not np.isfinite(selected_start) or selected_start < 0.0
            or not evidence_sha or patch_sha != evidence_sha):
        return None
    if patch_sha == selected_sha:
        return None
    if patch_sha == parent_sha:
        return 0.0
    return None


def _validated_selected_frame_lineage(mapping):
    """Return ordered, receipt-bound selected-frame exposure lineage or None."""
    if (not isinstance(mapping, dict)
            or mapping.get('schemaVersion') != 1
            or mapping.get('verified') is not True
            or mapping.get('mappingKind') != 'selected_segment_to_parent_source'):
        return None
    receipt_sha = str(mapping.get('selectedFrameClockReceiptSha256') or '').casefold()
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold()
    parent_sha = str(mapping.get('parentSourceSha256') or '').casefold()
    valid_hash = lambda value: len(value) == 64 and all(
        character in '0123456789abcdef' for character in value)
    if not all(valid_hash(value) for value in (receipt_sha, selected_sha, parent_sha)):
        return None
    rows = mapping.get('selectedFrameLineage')
    if not isinstance(rows, list) or not rows:
        return None
    normalized = []
    previous_selected_time = previous_parent_time = -float('inf')
    for expected_index, row in enumerate(rows):
        if not isinstance(row, dict):
            return None
        selected_index = row.get('selectedFrameIndex')
        parent_index = row.get('parentSourceFrameIndex')
        try:
            selected_time = float(row.get('selectedFrameTimeSec'))
            parent_time = float(row.get('parentSourceTimeSec'))
        except (TypeError, ValueError, OverflowError):
            return None
        if (type(selected_index) is not int or selected_index != expected_index
                or type(parent_index) is not int or parent_index < 0
                or not np.isfinite(selected_time) or selected_time < 0.
                or not np.isfinite(parent_time) or parent_time < 0.
                or selected_time <= previous_selected_time
                or parent_time < previous_parent_time):
            return None
        normalized.append((selected_index, selected_time, parent_index, parent_time))
        previous_selected_time, previous_parent_time = selected_time, parent_time
    declared_count = mapping.get('selectedFrameCount')
    if declared_count is not None and declared_count != len(normalized):
        return None
    return normalized


def _foot_patch_times_in_parent_clock(evidence, source_timeline_mapping, source_times):
    """Map selected-cut exposure times to exact parent PTS; never use cut-start arithmetic."""
    mapping = source_timeline_mapping
    if mapping is None:
        mapping = (evidence or {}).get('_fitSourceTimelineMapping')
    try:
        times = np.asarray(source_times, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return None
    if times.ndim != 1 or not np.isfinite(times).all():
        return None
    if mapping is None:
        return times
    if (not isinstance(mapping, dict)
            or mapping.get('schemaVersion') != 1
            or mapping.get('verified') is not True
            or mapping.get('mappingKind') != 'selected_segment_to_parent_source'):
        return None
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold()
    parent_sha = str(mapping.get('parentSourceSha256') or '').casefold()
    evidence_sha = str((evidence or {}).get('sourceVideoSha256') or '').casefold()
    patch = (evidence or {}).get('footPatchEvidence') or {}
    patch_sha = str(patch.get('sourceVideoSha256') or evidence_sha).casefold()
    if (not evidence_sha or patch_sha != evidence_sha
            or len(selected_sha) != 64 or len(parent_sha) != 64):
        return None
    if patch_sha == parent_sha:
        return times
    if patch_sha != selected_sha:
        return None
    lineage = _validated_selected_frame_lineage(mapping)
    try:
        fps = float(patch.get('sourceFps'))
    except (TypeError, ValueError, OverflowError):
        return None
    if lineage is None or not np.isfinite(fps) or fps <= 0.:
        return None
    mapped = np.full(times.shape, np.nan, dtype=float)
    for position, local_time in enumerate(times):
        local_index = int(round(float(local_time) * fps))
        if (local_index < 0 or local_index >= len(lineage)
                or abs(float(local_time) - local_index / fps) > 1e-6):
            return None
        selected_index, selected_time, _, parent_time = lineage[local_index]
        if (selected_index != local_index
                or abs(selected_time - float(local_time)) > 1e-6):
            return None
        mapped[position] = parent_time
    if np.any(np.diff(mapped) < -1e-9):
        return None
    return mapped


def _source_exposure_groups(native_times, *, epsilon=1e-9):
    """Group selected rows that represent the same verified parent exposure."""
    groups = []
    for index, value in enumerate(native_times):
        if groups and abs(float(value) - groups[-1][2]) <= epsilon:
            start, end, timestamp = groups[-1]
            groups[-1] = (start, index, timestamp)
        else:
            groups.append((index, index, float(value)))
    return groups


def _source_clock_fps(evidence, mapping):
    patch = (evidence or {}).get('footPatchEvidence') or {}
    if mapping is not None:
        patch_sha = str(patch.get('sourceVideoSha256')
                        or (evidence or {}).get('sourceVideoSha256') or '').casefold()
        selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold() \
            if isinstance(mapping, dict) else ''
        if patch_sha == selected_sha:
            try:
                value = float(mapping.get('parentSourceFps'))
            except (TypeError, ValueError, OverflowError):
                return None
            return value if np.isfinite(value) and value > 0. else None
    try:
        value = float(patch.get('sourceFps'))
    except (TypeError, ValueError, OverflowError):
        return None
    return value if np.isfinite(value) and value > 0. else None


def _foot_patch_end_exclusive_in_parent_clock(
    evidence, source_timeline_mapping, native_times, native_count,
):
    mapping = source_timeline_mapping
    if mapping is None:
        mapping = (evidence or {}).get('_fitSourceTimelineMapping')
    if mapping is None:
        return _verified_patch_source_end_exclusive(
            (evidence or {}).get('footPatchEvidence') or {}, native_times, native_count)
    patch = (evidence or {}).get('footPatchEvidence') or {}
    evidence_sha = str((evidence or {}).get('sourceVideoSha256') or '').casefold()
    patch_sha = str(patch.get('sourceVideoSha256') or evidence_sha).casefold()
    parent_sha = str(mapping.get('parentSourceSha256') or '').casefold() \
        if isinstance(mapping, dict) else ''
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold() \
        if isinstance(mapping, dict) else ''
    if patch_sha == parent_sha:
        return _verified_patch_source_end_exclusive(patch, native_times, native_count)
    if patch_sha != selected_sha:
        return None
    lineage = _validated_selected_frame_lineage(mapping)
    if lineage is None or len(native_times) != native_count or native_count == 0:
        return None
    try:
        parent_fps = float(mapping.get('parentSourceFps'))
        local_times = np.asarray(patch.get('sourceTimesSec'), dtype=float)
        source_fps = float(patch.get('sourceFps'))
    except (TypeError, ValueError, OverflowError):
        return None
    if (not np.isfinite(parent_fps) or parent_fps <= 0.
            or not np.isfinite(source_fps) or source_fps <= 0.
            or local_times.shape != (native_count,) or not np.isfinite(local_times).all()):
        return None
    final_local_index = int(round(float(local_times[-1]) * source_fps))
    if final_local_index < 0 or final_local_index >= len(lineage):
        return None
    return lineage[final_local_index][3] + 1. / parent_fps


def _body_timeline_parent_exposure_time(row, source_timeline_mapping, evidence_sha):
    """Resolve a timed observer row by its selected output frame identity."""
    return _body_exposure_resolver(source_timeline_mapping, evidence_sha)(row)


def _body_exposure_resolver(source_timeline_mapping, evidence_sha):
    """Validate the immutable exposure lineage once for this materialization."""
    if source_timeline_mapping is None:
        return lambda row: float(row['sourceTimeSec'])
    mapping = source_timeline_mapping
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold() \
        if isinstance(mapping, dict) else ''
    parent_sha = str(mapping.get('parentSourceSha256') or '').casefold() \
        if isinstance(mapping, dict) else ''
    if evidence_sha == parent_sha:
        return lambda row: float(row['sourceTimeSec'])
    if evidence_sha != selected_sha:
        return lambda row: None
    lineage = _validated_selected_frame_lineage(mapping)
    if lineage is None:
        return lambda row: None

    def resolve(row):
        selected_index = row.get('sourceFrameIndex')
        try:
            selected_fps = float(row.get('sourceFps'))
            selected_time = float(row.get('sourceTimeSec'))
        except (TypeError, ValueError, OverflowError):
            return None
        if (type(selected_index) is not int or selected_index < 0
                or selected_index >= len(lineage)
                or not np.isfinite(selected_fps) or selected_fps <= 0.
                or abs(selected_time - selected_index / selected_fps) > 1e-6):
            return None
        lineage_index, lineage_time, _, parent_time = lineage[selected_index]
        if (lineage_index != selected_index
                or abs(lineage_time - selected_time) > 1e-6):
            return None
        return parent_time
    return resolve


def mapped_foot_patch_state_indices(
    evidence,
    frame_times,
    frame_count=None,
    *,
    source_timeline_mapping=None,
):
    """Map fit source-clock samples to native patch rows; unresolved rows are -1.

    Absolute source-video timestamps are required whenever either track declares
    a clock. The equal-length legacy mapping is retained only for clockless,
    same-length tracks, where index identity is the only available authority.
    """
    patch = (evidence or {}).get('footPatchEvidence') or {}
    states_by_side = patch.get('feet') or {}
    first_side = next((value for value in states_by_side.values()
                       if isinstance(value, dict) and isinstance(value.get('states'), list)), None)
    states = first_side.get('states') if isinstance(first_side, dict) else None
    times = [] if frame_times is None else list(frame_times)
    count = len(times) if frame_count is None else int(frame_count)
    unresolved = np.full(max(0, count), -1, dtype=int)
    if not isinstance(states, list) or not states or len(times) != count:
        return unresolved

    # A verified cut mapping is authoritative only for timestamped evidence.
    # Do not let the legacy equal-length/index fallback bypass a present but
    # mismatched mapping or manufacture an index identity across two clocks.
    fit_time_offset = _foot_patch_fit_time_offset(evidence, source_timeline_mapping)
    # Selected-cut source times must be mapped by exact frame lineage below.
    mapping = source_timeline_mapping
    if mapping is None:
        mapping = (evidence or {}).get('_fitSourceTimelineMapping')
    if fit_time_offset is None and mapping is None:
        return unresolved
    patch_declares_clock = (
        patch.get('sourceTimeBasis') is not None
        or patch.get('sourceTimesSec') is not None
    )
    fit_has_clock = any(value is not None for value in times)
    if not patch_declares_clock and not fit_has_clock:
        if len(states) == count and mapping is None:
            return np.arange(count, dtype=int)
        return unresolved
    if patch.get('sourceTimeBasis') != 'absolute_source_video':
        return unresolved
    native_times = patch.get('sourceTimesSec')
    if not isinstance(native_times, list) or len(native_times) != len(states):
        return unresolved
    if any(
        isinstance(value, dict) and isinstance(value.get('states'), list)
        and len(value['states']) != len(native_times)
        for value in states_by_side.values()
    ):
        return unresolved
    try:
        native_times = _foot_patch_times_in_parent_clock(
            evidence, source_timeline_mapping, native_times)
        if native_times is None:
            return unresolved
        fit_times = np.asarray([
            np.nan if value is None else float(value) for value in times
        ], dtype=float)
        fps = float(patch.get('sourceFps'))
    except (TypeError, ValueError, OverflowError):
        return unresolved
    if (not np.isfinite(native_times).all() or not np.isfinite(fps) or fps <= 0.
            or np.any(np.diff(native_times) < -1e-9)):
        return unresolved
    exposure_groups = _source_exposure_groups(native_times)
    exposure_times = np.asarray([group[2] for group in exposure_groups], dtype=float)
    group_states_consistent = []
    for start, end, _timestamp in exposure_groups:
        consistent = True
        for side in ('left', 'right'):
            side_record = states_by_side.get(side)
            side_states = side_record.get('states') if isinstance(side_record, dict) else None
            if not isinstance(side_states, list):
                continue
            if len(side_states) != len(states):
                consistent = False
                break
            if len({str(state).casefold() for state in side_states[start:end + 1]}) > 1:
                consistent = False
                break
        group_states_consistent.append(consistent)
    # The last native timestamp is the start of the last decoded frame, not the
    # clip boundary. Extend coverage only when the producer retained exact
    # frame-count/FPS (or explicit duration) metadata for that same video.
    source_end_exclusive = _foot_patch_end_exclusive_in_parent_clock(
        evidence, source_timeline_mapping, native_times, len(states))
    if (source_end_exclusive is None
            and ('sourceFrameCount' in patch or 'sourceVideoDurationSec' in patch)):
        return unresolved

    mapped = unresolved.copy()
    for frame_index, time_value in enumerate(fit_times):
        if not np.isfinite(time_value):
            continue
        if source_end_exclusive is None:
            if time_value < exposure_times[0] - 1e-9 or time_value > exposure_times[-1] + 1e-9:
                continue
            group_index = int(np.argmin(np.abs(exposure_times - time_value)))
            if (group_states_consistent[group_index]
                    and abs(float(exposure_times[group_index] - time_value)) <= .5 / fps + 1e-6):
                mapped[frame_index] = exposure_groups[group_index][0]
            continue
        if time_value < exposure_times[0] - 1e-9:
            continue
        # Keep the existing nearest-observation mapping for interior samples.
        # Only the previously clipped final exposure gets special handling.
        if time_value <= exposure_times[-1] + 1e-9:
            group_index = int(np.argmin(np.abs(exposure_times - time_value)))
            if (group_states_consistent[group_index]
                    and abs(float(exposure_times[group_index] - time_value)) <= .5 / fps + 1e-6):
                mapped[frame_index] = exposure_groups[group_index][0]
            continue
        if (source_end_exclusive is not None and group_states_consistent[-1]
                and time_value < source_end_exclusive - 1e-9
                and time_value - exposure_times[-1] < 1.0 / _source_clock_fps(
                    evidence, mapping) - 1e-9):
            mapped[frame_index] = exposure_groups[-1][0]
    return mapped


def _fit_patch_contact_runs(
    evidence,
    frame_times,
    native_times,
    native_count,
    *,
    source_timeline_mapping=None,
):
    """Build conservative timed contact runs from both source observations."""
    patch = (evidence or {}).get('footPatchEvidence') or {}
    states_by_side = patch.get('feet') or {}
    unresolved = [(-1, -1)] * len(frame_times)
    if patch.get('sourceTimeBasis') != 'absolute_source_video':
        return unresolved, {}, ({}, {})
    fit_time_offset = _foot_patch_fit_time_offset(evidence, source_timeline_mapping)
    mapping = source_timeline_mapping
    if mapping is None:
        mapping = (evidence or {}).get('_fitSourceTimelineMapping')
    if fit_time_offset is None and mapping is None:
        return unresolved, {}, ({}, {})
    try:
        native_times = _foot_patch_times_in_parent_clock(
            evidence, source_timeline_mapping, native_times)
        if native_times is None:
            return unresolved, {}, ({}, {})
        source_fps = float(patch.get('sourceFps'))
        fit_times = np.asarray([
            np.nan if value is None else float(value) for value in frame_times
        ], dtype=float)
    except (TypeError, ValueError, OverflowError):
        return unresolved, {}, ({}, {})
    frame_count = len(frame_times)
    if any(isinstance(value, dict)
           and isinstance(value.get('states'), list)
           and len(value['states']) != native_count
           for value in states_by_side.values()):
        return unresolved, {}, ({}, {})
    if (native_times.shape != (native_count,) or not np.isfinite(native_times).all()
            or not np.isfinite(source_fps) or source_fps <= 0.
            or np.any(np.diff(native_times) < -1e-9)):
        return unresolved, {}, ({}, {})
    exposure_groups = _source_exposure_groups(native_times)
    exposure_times = np.asarray([group[2] for group in exposure_groups], dtype=float)
    state_group_consistent = []
    for start, end, _timestamp in exposure_groups:
        consistent = True
        for side in ('left', 'right'):
            side_record = states_by_side.get(side)
            side_states = side_record.get('states') if isinstance(side_record, dict) else None
            if not isinstance(side_states, list):
                continue
            if (len(side_states) != native_count
                    or len({str(state).casefold() for state in side_states[start:end + 1]}) > 1):
                consistent = False
                break
        state_group_consistent.append(consistent)

    # A bracket is either one exact native observation or the two observations
    # surrounding the fit time. Large/dropout gaps and out-of-coverage times
    # stay unresolved rather than carrying contact authority across them.
    brackets = [(-1, -1)] * frame_count
    max_gap = 1.5 / source_fps + 1e-6
    parent_fps = _source_clock_fps(evidence, mapping)
    if parent_fps is None:
        return unresolved, {}, ({}, {})
    source_end_exclusive = _foot_patch_end_exclusive_in_parent_clock(
        evidence, source_timeline_mapping, native_times, native_count)
    if (source_end_exclusive is None
            and ('sourceFrameCount' in patch or 'sourceVideoDurationSec' in patch)):
        return unresolved, {}, ({}, {})
    for frame_index, time_value in enumerate(fit_times):
        if not np.isfinite(time_value) or time_value < exposure_times[0] - 1e-9:
            continue
        if source_end_exclusive is None:
            if time_value > exposure_times[-1] + 1e-9:
                continue
        elif time_value >= source_end_exclusive - 1e-9:
            continue
        if time_value > exposure_times[-1] + 1e-9:
            final_exposure_end = min(source_end_exclusive,
                                     float(exposure_times[-1]) + 1.0 / parent_fps)
            if time_value < final_exposure_end - 1e-9 and state_group_consistent[-1]:
                final_index = exposure_groups[-1][0]
                brackets[frame_index] = (final_index, final_index)
            continue
        upper = int(np.searchsorted(exposure_times, time_value, side='left'))
        nearest = min(max(upper, 0), len(exposure_groups) - 1)
        if upper > 0 and abs(float(exposure_times[upper - 1] - time_value)) < abs(
                float(exposure_times[nearest] - time_value)):
            nearest = upper - 1
        if abs(float(exposure_times[nearest] - time_value)) <= 1e-9:
            if state_group_consistent[nearest]:
                representative = exposure_groups[nearest][0]
                brackets[frame_index] = (representative, representative)
            continue
        lower = upper - 1
        if (lower >= 0 and upper < len(exposure_groups)
                and state_group_consistent[lower] and state_group_consistent[upper]
                and exposure_times[upper] - exposure_times[lower] <= max_gap):
            brackets[frame_index] = (
                exposure_groups[lower][0], exposure_groups[upper][0])

    # Each observed interval contributes anchor identity only at rows whose
    # actual patch state agrees with that interval. Conflicting identities are
    # marked ambiguous and cannot authorize either endpoint.
    owners = {}
    for side in ('left', 'right'):
        side_record = states_by_side.get(side)
        states = side_record.get('states') if isinstance(side_record, dict) else None
        if not isinstance(states, list) or len(states) != native_count:
            continue
        states = list(states)
        toe_anchor = [None] * native_count
        ankle_anchor = [None] * native_count
        for key in ('contacts', 'supportContacts'):
            for contact in (evidence or {}).get(key) or []:
                if (not isinstance(contact, dict)
                        or contact.get('supportKind') != 'observed_foot_patch'
                        or contact.get('jointName') != f'{side}_foot'):
                    continue
                state = str(contact.get('contactState') or '').casefold()
                try:
                    start = int(round(float(contact['startRatio']) * (native_count - 1)))
                    end = int(round(float(contact['endRatio']) * (native_count - 1)))
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if not (0 <= start <= end < native_count):
                    continue
                for row in range(start, end + 1):
                    if str(states[row]).casefold() != state:
                        continue
                    if state in {'full_sole', 'toe_only'}:
                        group = contact.get('anchorGroupId')
                        if group is not None:
                            toe_anchor[row] = (group if toe_anchor[row] in (None, group)
                                               else False)
                    if state == 'full_sole':
                        group = contact.get('ankleAnchorGroupId')
                        if group is not None:
                            ankle_anchor[row] = (group if ankle_anchor[row] in (None, group)
                                                 else False)
        for group_index, (start, end, _timestamp) in enumerate(exposure_groups):
            representative = exposure_groups[group_index][0]
            if not state_group_consistent[group_index]:
                states[representative] = 'unknown'
            for anchors in (toe_anchor, ankle_anchor):
                if len(set(anchors[start:end + 1])) > 1:
                    anchors[representative] = False
                    states[representative] = 'unknown'
        owners[side] = (states, toe_anchor, ankle_anchor)

    toe_bridges = {}
    fullsole_bridges = {}

    def one_contact_interval_covers(side, state, lower, upper, *, toe_group=None,
                                    ankle_group=None):
        for key in ('contacts', 'supportContacts'):
            for contact in (evidence or {}).get(key) or []:
                if (not isinstance(contact, dict)
                        or contact.get('supportKind') != 'observed_foot_patch'
                        or contact.get('jointName') != f'{side}_foot'
                        or str(contact.get('contactState') or '').casefold() != state
                        or (toe_group is not None
                            and contact.get('anchorGroupId') != toe_group)
                        or (ankle_group is not None
                            and contact.get('ankleAnchorGroupId') != ankle_group)):
                    continue
                try:
                    start = int(round(float(contact['startRatio']) * (native_count - 1)))
                    end = int(round(float(contact['endRatio']) * (native_count - 1)))
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if start <= lower <= upper <= end:
                    return True
        return False

    for frame_index, (lower, upper) in enumerate(brackets):
        if lower < 0 or upper < 0 or lower == upper:
            continue
        for side, (states, toe_anchor, ankle_anchor) in owners.items():
            first, second = str(states[lower]).casefold(), str(states[upper]).casefold()
            group0, group1 = toe_anchor[lower], toe_anchor[upper]
            if (first in {'full_sole', 'toe_only'}
                    and second in {'full_sole', 'toe_only'}
                    and group0 not in (None, False) and group0 == group1):
                if (first != second or not one_contact_interval_covers(
                        side, first, lower, upper, toe_group=group0)):
                    toe_bridges.setdefault((side, group0), []).append(frame_index)
            ankle0, ankle1 = ankle_anchor[lower], ankle_anchor[upper]
            if (first == second == 'full_sole'
                    and ankle0 not in (None, False) and ankle0 == ankle1
                    and group0 not in (None, False) and group0 == group1
                    and not one_contact_interval_covers(
                        side, 'full_sole', lower, upper,
                        toe_group=group0, ankle_group=ankle0)):
                fullsole_bridges.setdefault((side, ankle0), []).append(frame_index)

    return brackets, owners, (toe_bridges, fullsole_bridges)


def _fit_local_timed_support_evidence(payload, evidence):
    """Attach ephemeral frame-clock mappings without changing cached authority."""
    if not isinstance(evidence, dict):
        return evidence if isinstance(evidence, dict) else {}
    frames = payload.get('frames') or []
    if not frames:
        return evidence
    patch = evidence.get('footPatchEvidence') or {}
    if patch.get('available') is not True:
        return evidence
    frame_times = [
        None if frame.get('syntheticLoopBridge') else frame.get('sourceTimeSec')
        for frame in frames if isinstance(frame, dict)
    ]
    if len(frame_times) != len(frames):
        return evidence
    states_by_side = patch.get('feet') or {}
    representative = next((value.get('states') for value in states_by_side.values()
                           if isinstance(value, dict) and isinstance(value.get('states'), list)), None)
    if not isinstance(representative, list) or not representative:
        return evidence
    has_patch_clock = (patch.get('sourceTimeBasis') is not None
                       or patch.get('sourceTimesSec') is not None)
    has_fit_clock = any(frame.get('sourceTimeSec') is not None
                        for frame in frames if isinstance(frame, dict))
    if (not has_patch_clock and not has_fit_clock
            and len(representative) == len(frames)
            and _source_timeline_mapping_for_payload(payload) is None):
        # Equal-length clockless legacy tracks have an unambiguous index map.
        # Keep their canonical view compact; consumers already use indices.
        return evidence
    source_timeline_mapping = _source_timeline_mapping_for_payload(payload)
    evidence = _without_fit_local_timing_metadata(evidence)
    if source_timeline_mapping is not None:
        evidence = {**evidence, '_fitSourceTimelineMapping': source_timeline_mapping}
    state_indices = mapped_foot_patch_state_indices(
        evidence,
        frame_times,
        len(frames),
        source_timeline_mapping=source_timeline_mapping,
    )
    result = dict(evidence)
    for key in ('contacts', 'supportContacts'):
        records = result.get(key)
        if isinstance(records, list):
            result[key] = [
                dict(contact) if isinstance(contact, dict) else contact
                for contact in records
            ]
    result['_fitFrameStateIndices'] = state_indices.tolist()
    result['_fitFrameCount'] = len(frames)
    brackets, owners, bridges = _fit_patch_contact_runs(
        evidence,
        frame_times,
        patch.get('sourceTimesSec'),
        len(representative),
        source_timeline_mapping=source_timeline_mapping,
    )

    # Convert observed patch interval ratios through their native observation
    # rows. A fit sample between native rows is owned only when both bracket
    # observations support that same contact state and anchor.
    native_count = len(representative)
    for key in ('contacts', 'supportContacts'):
        records = result.get(key)
        if not isinstance(records, list):
            continue
        for contact in records:
            if isinstance(contact, dict) and contact.get('supportKind') == 'observed_source_stance_interval':
                bounds = contact.get('sourceFrameBounds')
                valid = (contact.get('sourceVideoSha256') == patch.get('sourceVideoSha256')
                         and contact.get('sourceFrameCount') == native_count
                         and isinstance(bounds, list) and len(bounds) == 2
                         and 0 <= bounds[0] <= bounds[1] < native_count)
                contact['_fitFrameRuns'] = (_contiguous_runs(
                    (state_indices >= bounds[0]) & (state_indices <= bounds[1])) if valid else [])
                contact['_fitFrameCount'] = len(frames)
                continue
            if (not isinstance(contact, dict)
                    or contact.get('supportKind') != 'observed_foot_patch'
                    or contact.get('startRatio') is None
                    or contact.get('endRatio') is None):
                continue
            try:
                start_ratio, end_ratio = float(contact['startRatio']), float(contact['endRatio'])
            except (TypeError, ValueError, OverflowError):
                contact['_fitFrameBounds'] = None
                continue
            if (not np.isfinite(start_ratio) or not np.isfinite(end_ratio)
                    or start_ratio < 0. or end_ratio > 1. or start_ratio > end_ratio):
                contact['_fitFrameBounds'] = None
                continue
            native_start = int(round(start_ratio * (native_count - 1)))
            native_end = int(round(end_ratio * (native_count - 1)))
            active = np.zeros(len(frames), dtype=bool)
            joint = str(contact.get('jointName') or '')
            side, separator, part = joint.partition('_')
            owner = owners.get(side)
            state = str(contact.get('contactState') or '').casefold()
            if owner is None:
                contact['_fitFrameRuns'] = []
                contact['_fitFrameCount'] = len(frames)
                continue
            states, toe_anchors, ankle_anchors = owner
            for frame_index, (lower, upper) in enumerate(brackets):
                if lower < 0 or upper < 0:
                    continue
                interval_matches = (native_start <= lower <= native_end
                                    and native_start <= upper <= native_end)
                state_matches = (
                    str(states[lower]).casefold() == state
                    and str(states[upper]).casefold() == state)
                if lower == upper:
                    interval_matches = native_start <= lower <= native_end
                    state_matches = str(states[lower]).casefold() == state
                if lower != upper and interval_matches and state_matches:
                    toe_group = contact.get('anchorGroupId')
                    ankle_group = contact.get('ankleAnchorGroupId')
                    if state == 'full_sole':
                        state_matches = (
                            toe_group is not None and ankle_group is not None
                            and toe_anchors[lower] == toe_group == toe_anchors[upper]
                            and ankle_anchors[lower] == ankle_group == ankle_anchors[upper])
                    elif state == 'toe_only' and contact.get('verticalOnly') is not True:
                        state_matches = (
                            toe_group is not None
                            and toe_anchors[lower] == toe_group == toe_anchors[upper])
                if interval_matches and state_matches:
                    active[frame_index] = True
            contact['_fitFrameRuns'] = _contiguous_runs(active)
            contact['_fitFrameCount'] = len(frames)

    # Source-pose ankle contacts carry absolute source-video times. Their
    # startRatio/endRatio describe native patch-row ratios, so scaling those
    # ratios by the fitted frame count would move them on resampled or sparse
    # fit clocks. Map their inclusive native interval through the same
    # hash-bound source clock used for foot-patch observations instead.
    patch_source_digest = str(patch.get('sourceVideoSha256') or '').casefold()
    evidence_source_digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    for key in ('contacts', 'supportContacts'):
        records = result.get(key)
        if not isinstance(records, list):
            continue
        for contact in records:
            if (isinstance(contact, dict)
                    and contact.get('anchorKind') == 'ankle'
                    and contact.get('sourceTimeBasis') == 'absolute_source_video'):
                # Fail closed even if a digest/clock below cannot be verified;
                # otherwise the legacy ratio fallback would reintroduce the
                # exact retiming error this path is meant to remove.
                contact['_fitFrameRuns'] = []
                contact['_fitFrameCount'] = len(frames)
    if patch_source_digest and patch_source_digest == evidence_source_digest:
        fit_times = []
        for value in frame_times:
            try:
                parsed = float(value)
            except (TypeError, ValueError, OverflowError):
                parsed = float('nan')
            fit_times.append(parsed if np.isfinite(parsed) else float('nan'))
        fit_times = np.asarray(fit_times, dtype=float)
        native_times = patch.get('sourceTimesSec')
        try:
            native_times = _foot_patch_times_in_parent_clock(
                evidence, source_timeline_mapping, native_times)
            if native_times is None:
                native_times = np.asarray([], dtype=float)
            source_fps = float(patch.get('sourceFps'))
        except (TypeError, ValueError, OverflowError):
            native_times = np.asarray([], dtype=float)
            source_fps = float('nan')
        if (native_times.ndim == 1 and native_times.size == len(representative)
                and np.isfinite(native_times).all() and np.isfinite(source_fps)
                and source_fps > 0. and np.all(np.diff(native_times) >= -1e-9)):
            timestamp_epsilon = 1e-6
            for key in ('contacts', 'supportContacts'):
                records = result.get(key)
                if not isinstance(records, list):
                    continue
                for contact in records:
                    if (not isinstance(contact, dict)
                            or contact.get('anchorKind') != 'ankle'
                            or contact.get('sourceTimeBasis') != 'absolute_source_video'):
                        continue
                    try:
                        start_time = float(contact.get('sourcePoseStartTimeSec'))
                        end_time = float(contact.get('sourcePoseEndTimeSec'))
                    except (TypeError, ValueError, OverflowError):
                        contact['_fitFrameRuns'] = []
                        contact['_fitFrameCount'] = len(frames)
                        continue
                    if (not np.isfinite(start_time) or not np.isfinite(end_time)
                            or start_time > end_time):
                        contact['_fitFrameRuns'] = []
                        contact['_fitFrameCount'] = len(frames)
                        continue
                    try:
                        mapped_interval = _foot_patch_times_in_parent_clock(
                            evidence, source_timeline_mapping, [start_time, end_time])
                    except (TypeError, ValueError, OverflowError):
                        mapped_interval = None
                    if mapped_interval is None or len(mapped_interval) != 2:
                        contact['_fitFrameRuns'] = []
                        contact['_fitFrameCount'] = len(frames)
                        continue
                    start_time, end_time = map(float, mapped_interval)
                    native_start = int(np.argmin(np.abs(native_times - start_time)))
                    native_end = int(np.argmin(np.abs(native_times - end_time)))
                    if abs(float(native_times[native_start]) - start_time) > timestamp_epsilon:
                        contact['_fitFrameRuns'] = []
                        contact['_fitFrameCount'] = len(frames)
                        continue
                    if abs(float(native_times[native_end]) - end_time) > timestamp_epsilon:
                        # The sparse source-pose endpoint may be exactly the
                        # media end. Accept it only when patch metadata proves
                        # that this is the final decoded exposure.
                        media_end = _foot_patch_end_exclusive_in_parent_clock(
                            evidence, source_timeline_mapping, native_times,
                            len(representative))
                        if (media_end is None
                                or abs(end_time - media_end) > 1e-6):
                            contact['_fitFrameRuns'] = []
                            contact['_fitFrameCount'] = len(frames)
                            continue
                        native_end = len(native_times) - 1
                    if native_start > native_end:
                        contact['_fitFrameRuns'] = []
                        contact['_fitFrameCount'] = len(frames)
                        continue
                    # Fit rows are timed samples, not native patch indices.
                    # Use the absolute source interval directly so adaptive
                    # or resampled fit clocks do not inherit native ratios.
                    # Only timestamp precision is tolerated at the boundaries;
                    # a pre-contact fitted pose does not inherit contact from
                    # the following source exposure. Synthetic bridge rows
                    # have NaN times.
                    active = (np.isfinite(fit_times)
                              & (fit_times >= start_time - timestamp_epsilon)
                              & (fit_times <= end_time + timestamp_epsilon))
                    contact['_fitFrameRuns'] = _contiguous_runs(active)
                    contact['_fitFrameCount'] = len(frames)

    # Exact source-timeline observations are rematerialized only after the
    # fit clock has been mapped. The canonical evidence cleanup above removes
    # their previous fit-local bounds, so omitting this call silently drops
    # valid one-frame contacts from the actual solver input.
    from .body_support_observation import materialize_timed_visual_contact_points
    materialize_timed_visual_contact_points(
        result, frames, payload.get('jointNames'),
        ground_contact_mode=payload.get('groundContactMode'))

    # Keep a fit-clock view of patch states for consumers that condition
    # source articulation. A verified exact point may resolve an unknown row,
    # but may not contradict known patch evidence or extend a contact interval.
    aligned_states = {}
    exact_by_frame = {}
    for contact in result.get('supportContacts') or []:
        if (not isinstance(contact, dict)
                or contact.get('supportKind') != 'exact_timed_visual_contact'):
            continue
        bounds = contact.get('_fitFrameBounds')
        joint = str(contact.get('jointName') or '')
        side, separator, part = joint.partition('_')
        state = str(contact.get('contactState') or '').casefold()
        if (not separator or part != 'foot' or side not in {'left', 'right'}
                or not isinstance(bounds, list) or len(bounds) != 2
                or bounds[0] != bounds[1] or state not in {'full_sole', 'toe_only'}):
            continue
        try:
            frame_index = int(bounds[0])
        except (TypeError, ValueError, OverflowError):
            continue
        if not 0 <= frame_index < len(frames):
            continue
        exact_by_frame.setdefault((side, frame_index), []).append((contact, state))

    conflicts = []
    for side in ('left', 'right'):
        foot = states_by_side.get(side) or {}
        states = foot.get('states') if isinstance(foot, dict) else None
        if not isinstance(states, list):
            continue
        aligned = ['unknown'] * len(frames)
        for frame_index, native_index in enumerate(state_indices):
            if 0 <= native_index < len(states):
                aligned[frame_index] = str(states[native_index]).casefold()
        for (point_side, frame_index), points in exact_by_frame.items():
            if point_side != side:
                continue
            point_states = {state for _contact, state in points}
            native_state = aligned[frame_index]
            native_known = native_state not in {'', 'unknown', 'unobserved', 'none'}
            if len(point_states) != 1 or (native_known and native_state not in point_states):
                conflicts.append({'side': side, 'frameIndex': frame_index,
                                  'nativeState': native_state,
                                  'timelineStates': sorted(point_states)})
                for contact, _state in points:
                    contact['_fitFrameBounds'] = None
                aligned[frame_index] = 'unknown'
                continue
            if not native_known:
                aligned[frame_index] = next(iter(point_states))
        aligned_states[side] = aligned
    result['_fitFrameFootPatchStatesBySide'] = aligned_states
    if conflicts:
        result['_fitTimedContactStateConflicts'] = conflicts

    # The toe anchor persists across adjacent full-sole/toe-only observations
    # with the same identity. Emit it as a toe-only bridge so the ankle remains
    # governed by the stricter full-sole interval above.
    toe_bridges, fullsole_bridges = bridges
    for (side, anchor_id), indexes in toe_bridges.items():
        source_entry = next(((key, contact) for key in ('contacts', 'supportContacts')
                             for contact in evidence.get(key) or []
                             if isinstance(contact, dict)
                             and contact.get('supportKind') == 'observed_foot_patch'
                             and contact.get('jointName') == f'{side}_foot'
                             and contact.get('contactState') == 'toe_only'
                             and contact.get('anchorGroupId') == anchor_id), None)
        if source_entry is None:
            continue
        source_key, source = source_entry
        bridge = {**source, 'contactState': 'toe_only', '_fitGeneratedBridge': True,
                  '_fitFrameRuns': _contiguous_runs(np.isin(np.arange(len(frames)), indexes)),
                  '_fitFrameCount': len(frames)}
        result.setdefault(source_key, []).append(bridge)
    for (side, anchor_id), indexes in fullsole_bridges.items():
        source_entry = next(((key, contact) for key in ('contacts', 'supportContacts')
                             for contact in evidence.get(key) or []
                             if isinstance(contact, dict)
                             and contact.get('supportKind') == 'observed_foot_patch'
                             and contact.get('jointName') == f'{side}_foot'
                             and contact.get('contactState') == 'full_sole'
                             and contact.get('ankleAnchorGroupId') == anchor_id), None)
        if source_entry is None:
            continue
        source_key, source = source_entry
        bridge = {**source, '_fitGeneratedBridge': True,
                  '_fitFrameRuns': _contiguous_runs(np.isin(np.arange(len(frames)), indexes)),
                  '_fitFrameCount': len(frames)}
        result.setdefault(source_key, []).append(bridge)
    return result


def _contiguous_runs(mask):
    indexes = np.flatnonzero(mask)
    if not len(indexes):
        return []
    breaks = np.flatnonzero(np.diff(indexes) > 1) + 1
    return [[int(run[0]), int(run[-1])] for run in np.split(indexes, breaks)]


def fit_frame_foot_patch_states_by_side(evidence, frame_count):
    """Return the validated ephemeral patch-state view aligned to fit frames."""
    aligned = (evidence or {}).get('_fitFrameFootPatchStatesBySide')
    aligned = aligned if isinstance(aligned, dict) else {}
    result = {}
    for side in ('left', 'right'):
        states = aligned.get(side)
        if isinstance(states, list) and len(states) == int(frame_count):
            result[side] = [str(state).casefold() for state in states]
    patch = (evidence or {}).get('footPatchEvidence') or {}
    for contact in motion_support_contacts(evidence):
        if (contact.get('supportKind') != 'observed_source_stance_interval'
                or not contact.get('sourceVideoSha256')
                or contact.get('sourceVideoSha256') != patch.get('sourceVideoSha256')):
            continue
        side = str(contact.get('jointName') or '').split('_', 1)[0]
        if side not in {'left', 'right'}:
            continue
        first, last = contact_frame_bounds(contact, frame_count)
        states = result.setdefault(side, ['unknown'] * frame_count)
        states[first:last + 1] = [contact['contactState']] * max(0, last - first + 1)
    return {side: tuple(states) for side, states in result.items()}


def fit_frame_full_sole_masks(evidence, frame_times, frame_count):
    """Return physical full-sole state per fit frame, independent of pins.

    The observed foot patch owns the sole state. Exact XYZ point ownership stays
    in the pin mask, where a full-sole foot contact pins only the foot and an
    explicit ankle contact owns the ankle.
    """
    count = max(0, int(frame_count))
    masks = {side: np.zeros(count, dtype=bool) for side in ('left', 'right')}
    if count == 0:
        return masks
    aligned = fit_frame_foot_patch_states_by_side(evidence, count)
    patch_feet = ((evidence or {}).get('footPatchEvidence') or {}).get('feet') or {}
    state_indices = (evidence or {}).get('_fitFrameStateIndices')
    if (not isinstance(state_indices, (list, tuple))
            or len(state_indices) != count):
        state_indices = None
    for side in ('left', 'right'):
        selected = aligned.get(side)
        if selected is None or len(selected) != count:
            record = patch_feet.get(side) if isinstance(patch_feet, dict) else None
            patch_states = record.get('states') if isinstance(record, dict) else None
            if not isinstance(patch_states, list) or not patch_states:
                continue
            if state_indices is None:
                state_indices = mapped_foot_patch_state_indices(
                    evidence, frame_times, count)
            selected = [
                (patch_states[int(index)]
                 if 0 <= int(index) < len(patch_states) else 'unknown')
                for index in state_indices
            ]
        masks[side] = np.asarray(
            [str(state).casefold() == 'full_sole' for state in selected],
            dtype=bool,
        )
    # Legacy callers may carry timed full-sole contacts without a patch track.
    # The contact interval is still observed physical state, not a joint pin.
    for contact in motion_support_contacts(evidence):
        if (str(contact.get('contactState') or '').casefold() != 'full_sole'
                or not is_stationary_contact(contact)):
            continue
        joint = str(contact.get('jointName') or '')
        if not joint.endswith(('_ankle', '_foot')):
            continue
        side = joint.split('_', 1)[0]
        if side not in masks:
            continue
        start, stop = contact_frame_bounds(contact, count)
        if stop >= start:
            masks[side][start:stop + 1] = True
    return masks


def _without_fit_local_timing_metadata(evidence):
    """Strip derived fit-clock fields before validating a canonical cache hash."""
    if not isinstance(evidence, dict):
        return deepcopy(evidence)
    cleaned = dict(evidence)
    generated_support_collection = (
        cleaned.pop('_fitGeneratedSupportContactsCollection', False) is True
    )
    cleaned.pop('_fitFrameStateIndices', None)
    cleaned.pop('_fitFrameCount', None)
    cleaned.pop('_fitSourceTimelineMapping', None)
    cleaned.pop('_fitFrameFootPatchStatesBySide', None)
    cleaned.pop('_fitTimedContactStateConflicts', None)
    for key in ('contacts', 'supportContacts'):
        records = cleaned.get(key)
        if not isinstance(records, list):
            continue
        cleaned[key] = [dict(contact) for contact in records
                        if not (isinstance(contact, dict)
                                and (contact.get('_fitGeneratedBridge') is True
                                     or contact.get('supportKind')
                                     == 'exact_timed_visual_contact'))
                        and isinstance(contact, dict)]
        non_dict = [contact for contact in records if not isinstance(contact, dict)]
        if non_dict:
            cleaned[key] = [
                (dict(contact) if isinstance(contact, dict) else contact)
                for contact in records
                if not (isinstance(contact, dict)
                        and (contact.get('_fitGeneratedBridge') is True
                             or contact.get('supportKind')
                             == 'exact_timed_visual_contact'))
            ]
        if key == 'supportContacts' and generated_support_collection and not cleaned[key]:
            cleaned.pop(key, None)
        for contact in cleaned.get(key, []):
            if isinstance(contact, dict):
                contact.pop('_fitFrameBounds', None)
                contact.pop('_fitFrameRuns', None)
                contact.pop('_fitFrameCount', None)
    return cleaned


# Inferred stationary-support qualification.
#
# A sparse ankle-stationarity interval plus a dense observed toe/sole patch
# state is *not* an observed world-XYZ pin. It is, however, independent evidence
# that the named contact endpoint stayed on the ground while the rest of the
# foot could pivot or lift. These constants qualify that inference and keep it
# clearly separate from observed anchors. Consumers must label the resulting
# episodes as inferred and must not use ``verticalOnly`` contacts to claim
# horizontal stationarity.
INFERRED_SUPPORT_MIN_FRAMES = 3
INFERRED_SUPPORT_MIN_ANKLE_CONFIDENCE = 0.75
INFERRED_SUPPORT_MIN_ANKLE_COVERAGE = 0.60
INFERRED_SUPPORT_ENDPOINT_MIN_CONFIDENCE = 0.50
INFERRED_SUPPORT_ENDPOINT_MIN_VALID_FRACTION = 0.60
INFERRED_SUPPORT_ENDPOINT_MAX_STEP_NORMALIZED = 0.008
INFERRED_SUPPORT_ENDPOINT_MAX_RANGE_NORMALIZED = 0.03
INFERRED_SUPPORT_MIN_KNOWN_ROLE_FRACTION = 0.40

_INFERRED_SUPPORT_STATE_ROLES = {
    "toe_only": "forefoot",
    "forefoot": "forefoot",
    "full_sole": "full_sole",
    "heel_only": "heel",
}


def _inferred_support_state_role(state):
    """Map a dense foot-patch state to the contact region that owns it."""
    text = str(state or "").casefold()
    if text == "airborne":
        return "barrier"
    return _INFERRED_SUPPORT_STATE_ROLES.get(text)


def _inferred_support_endpoint(record, role, frame):
    """Return one observed 2D contact endpoint and its confidence."""
    if role == "heel":
        point, confidence = record.get("heelImagePoint"), record.get("heelConfidence")
    else:
        point, confidence = record.get("toeImagePoint"), record.get("toeConfidence")
    try:
        point = np.asarray(point, dtype=float)
        confidence = float(confidence)
    except (TypeError, ValueError, OverflowError):
        return None, 0.
    if (point.shape != (2,) or not np.isfinite(point).all()
            or not np.isfinite(confidence)):
        return None, 0.
    return point, confidence


REGION_MATERIAL_MIN_FRAMES = 3


def _region_material_states_for_frames(evidence, side, frame_count):
    states = fit_frame_foot_patch_states_by_side(evidence, frame_count).get(side)
    if not isinstance(states, (list, tuple)) or len(states) != frame_count:
        return None
    return [str(state).casefold() for state in states]


def _material_region_episodes(evidence, side, *, toe_anchors=False, refuted=None):
    """Collect verified region material episodes for one side from their owners."""
    from .source_support_tracking import material_episode_scene_registered

    containers = (
        (evidence or {}).get('sourceRegionMaterialStationarityEvidence'),
        ((evidence or {}).get('footPatchEvidence') or {})
        .get('regionMaterialStationarityEvidence'),
    )
    digest = str((evidence or {}).get('sourceVideoSha256') or '').casefold()
    seen = set()
    episodes = []
    for container in containers:
        if not isinstance(container, dict):
            continue
        container_digest = str(container.get('sourceVideoSha256') or '').casefold()
        if digest and container_digest and digest != container_digest:
            continue
        for row in container.get('episodes') or ():
            if not isinstance(row, dict):
                continue
            role = str(row.get('regionRole') or '')
            if role not in {'forefoot', 'heel'} or row.get('side') != side:
                continue
            if toe_anchors:
                if (role != 'forefoot' or row.get('contactState') != 'toe_only'
                        or not digest or digest != container_digest
                        or row.get('sourceVideoSha256') != digest):
                    continue
                if row.get('status') == 'failed' or row.get('passed') is False:
                    if refuted is not None:
                        refuted.append(row)
                    continue
            if row.get('status') != 'verified' or row.get('passed') is not True:
                continue
            if row.get('regionStationary') is not True:
                continue
            if not material_episode_scene_registered(row):
                continue
            row_digest = str(row.get('sourceVideoSha256') or container_digest).casefold()
            if digest and row_digest and row_digest != digest:
                continue
            key = (role, row.get('startFrame'), row.get('endFrame'))
            if key in seen:
                continue
            seen.add(key)
            episodes.append(row)
    return episodes


def infer_source_guided_material_trajectory(
        measurement, prior_world, projection_pixels, *, source_video_sha256,
        surface_normal=None, plane_offset=None, smoothness=1.):
    """Propose a moving world trajectory, never an observed or stationary anchor.

    The caller supplies one fixed material identity evaluated on the retained
    pose at the measurement's exact source times and its placement-aware camera
    Jacobian (pixels/metre). Region texture displacement constrains observable
    motion only, with an uncertainty dead zone. Camera-nullspace depth is an
    inferred variable with the same weak reconstruction preference as visible
    coordinates and a temporal acceleration cost. It is neither frozen nor
    pinned to reconstruction steps that the camera cannot observe.
    Unknown/released samples have no floor equality. Support state alone never
    establishes a plane: omit both plane arguments for unresolved world height.
    Native sole, reach and root/leg dynamics must be checked by the coupled
    consumer before admission.
    """
    from scipy.optimize import least_squares

    if (not isinstance(measurement, dict)
            or measurement.get('reference') != 'registered_scene'
            or not source_video_sha256
            or measurement.get('sourceVideoSha256') != source_video_sha256):
        raise ValueError('source trajectory requires matching registered source identity')
    times = np.asarray(measurement.get('sourceTimesSec'), dtype=float)
    pixels = np.asarray(measurement.get('positionsPixels'), dtype=float)
    uncertainty = np.asarray(measurement.get('uncertaintyRadiusPixels'), dtype=float)
    prior = np.asarray(prior_world, dtype=float)
    projection = np.asarray(projection_pixels, dtype=float)
    has_plane = surface_normal is not None and plane_offset is not None
    if (surface_normal is None) != (plane_offset is None):
        raise ValueError('source trajectory plane needs both normal and offset')
    normal = np.asarray(surface_normal if has_plane else [0., 1., 0.], dtype=float)
    states = measurement.get('supportStates') or []
    count = len(times) if times.ndim == 1 else 0
    if (count < 3 or prior.shape != (count, 3) or pixels.shape != (count, 2)
            or uncertainty.shape != (count,) or len(states) != count
            or projection.shape != (2, 3) or normal.shape != (3,)
            or not all(np.isfinite(value).all()
                       for value in (times, pixels, uncertainty, prior, projection, normal))
            or np.any(np.diff(times) <= 0.) or np.any(uncertainty <= 0.)
            or np.linalg.norm(normal) < 1e-9
            or (has_plane and not np.isfinite(plane_offset)) or not np.isfinite(smoothness)
            or smoothness < 0. or np.linalg.matrix_rank(projection) != 2):
        raise ValueError('source trajectory geometry or clock is malformed')
    normal = normal / np.linalg.norm(normal)
    role = measurement.get('regionRole')
    supported_states = {
        'forefoot': {'toe_only', 'forefoot', 'full_sole'},
        'heel': {'heel_only', 'full_sole'},
    }.get(role)
    if supported_states is None:
        raise ValueError('source trajectory requires a named rolling region')
    supported = np.asarray([state in supported_states for state in states])
    grounded = supported & has_plane
    # Anchor only the arbitrary world gauge to the retained candidate, not the
    # opposite endpoint: independent endpoint gauges caused the rolling jump.
    image_delta = pixels - pixels[0]
    dt = np.diff(times)
    nominal_dt = float(np.median(dt))
    velocity_dt = (dt[:-1] + dt[1:]) / 2.
    pixel_scale = float(np.linalg.norm(projection, ord=2))
    radius = uncertainty + uncertainty[0]

    def residual(flat):
        world = flat.reshape(count, 3)
        error = (world - world[0]) @ projection.T - image_delta
        length = np.linalg.norm(error, axis=1)
        image_rows = error * np.maximum(0., 1. - radius / np.maximum(length, 1e-12))[:, None]
        velocity = np.diff(world, axis=0) / dt[:, None]
        # Velocities live at interval midpoints. Using their actual separation
        # makes the regularizer independent of irregular source-frame spacing.
        acceleration = np.diff(velocity, axis=0) / velocity_dt[:, None]
        return np.concatenate((
            image_rows.ravel(),
            ((world[0] - prior[0]) * pixel_scale * 10.).ravel(),
            ((world[grounded] @ normal - plane_offset) * pixel_scale * 10.
             if has_plane else np.empty(0)),
            (acceleration * nominal_dt**2 * pixel_scale * smoothness).ravel(),
            ((world - prior) * pixel_scale * .01).ravel(),
        ))

    result = least_squares(residual, prior.ravel(), max_nfev=20)
    targets = result.x.reshape(count, 3)
    image_errors = np.linalg.norm(
        (targets - targets[0]) @ projection.T - image_delta, axis=1)
    return {
        'kind': 'inferred_source_guided_material_trajectory',
        'sourceVideoSha256': source_video_sha256,
        'sourceTimesSec': times.tolist(),
        'targetWorld': targets.tolist(),
        'grounded': grounded.tolist(),
        'regionSupported': supported.tolist(),
        'heightAuthority': 'caller_supplied_plane' if has_plane else 'unresolved',
        'supportStates': list(states),
        'regionRole': role,
        'imageUncertaintyRadiusPixels': radius.tolist(),
        'worldXyzObserved': False,
        'meshPointCorrespondenceObserved': False,
        'stationarityClaimed': False,
        'admitted': False,
        'requiresCoupledAdmission': ['native_sole_clearance', 'root_leg_dynamics',
                                     'contact_transitions', 'full_loop_source_and_camera'],
        'solverConverged': bool(result.success),
        'maximumImageResidualPixels': float(image_errors.max()),
        # A soft dead-zone objective is not proof of satisfying observations.
        # Expose its excess separately from numerical solver convergence.
        'maximumImageUncertaintyExcessPixels': float(np.maximum(
            image_errors - radius, 0.).max()),
        'provenance': {
            'reference': 'registered_scene',
            'referenceFrame': measurement.get('referenceFrame'),
            'depthAuthority': 'temporally_regularized_inference_not_observed',
            'worldGaugeAuthority': 'retained_first_material_position_not_observed',
        },
    }


def _material_region_support_runs(evidence, side, count, *, episodes=None):
    """Infer region runs whose registered shoe texture stayed approximately planted.

    This is independent of ankle stationarity: a rolling foot moves the ankle
    while the named ground-facing toe/heel material keeps one stationary
    tracked point. Each run preserves the source video identity, the measured
    interval, the region and its texture residual. It never claims world XYZ;
    the native material binding downstream owns the world target.
    """
    diagnostic = {'available': False, 'reason': None, 'runs': [], 'episodes': []}
    if not isinstance(evidence, dict):
        diagnostic['reason'] = 'evidence_unavailable'
        return [], diagnostic
    if evidence.get('elevatedSupportSurfaces'):
        diagnostic['reason'] = 'elevated_support_not_inferred'
        return [], diagnostic
    frame_count = int(count)
    if frame_count <= 0:
        diagnostic['reason'] = 'frame_count_invalid'
        return [], diagnostic
    if episodes is None:
        episodes = _material_region_episodes(evidence, side)
    if not episodes:
        diagnostic['reason'] = 'no_verified_region_material_episode'
        return [], diagnostic
    states = _region_material_states_for_frames(evidence, side, frame_count)
    if states is None:
        diagnostic['reason'] = 'dense_foot_patch_states_unavailable'
        return [], diagnostic
    naming = {
        'forefoot': {'toe_only', 'forefoot', 'full_sole'},
        'heel': {'heel_only', 'full_sole'},
    }
    # Episode bounds are on the detector clock, not the selected loop's
    # clock. Crops, repeated exposures and synthetic gaps must not acquire
    # support from a numerically coincident source frame.
    indices = evidence.get('_fitFrameStateIndices')
    if indices is not None and (not isinstance(indices, list) or len(indices) != frame_count):
        diagnostic['reason'] = 'invalid_material_frame_mapping'
        return [], diagnostic
    intervals = []
    for row in episodes:
        try:
            start = int(row['startFrame'])
            end = int(row['endFrame'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        role = str(row['regionRole'])
        if start < 0 or end - start + 1 < REGION_MATERIAL_MIN_FRAMES:
            continue
        if indices is None:
            spans = [(start, end)] if end < frame_count else []
        else:
            spans = _contiguous_runs([
                type(index) is int and start <= index <= end for index in indices])
        for first, last in spans:
            window = states[first:last + 1]
            if 'airborne' in window or not any(state in naming[role] for state in window):
                continue
            intervals.append((first, last, role, row))
    if not intervals:
        diagnostic['reason'] = 'no_qualified_region_material_interval'
        return [], diagnostic
    intervals.sort(key=lambda item: (item[0], item[1]))
    merged = []
    for start, end, role, row in intervals:
        if merged and merged[-1][2] == role and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
            merged[-1][3].append(row)
        else:
            merged.append([start, end, role, [row]])
    runs = []
    for start, end, role, rows in merged:
        best = None
        for row in rows:
            metrics = row.get('toe' if role == 'forefoot' else 'heel') or {}
            try:
                value = float(metrics.get('minimumFeatureMaximumDisplacementPixels'))
            except (TypeError, ValueError):
                value = float('inf')
            if best is None or value < best[0]:
                best = (value, row)
        minimum_feature = best[0] if best and np.isfinite(best[0]) else None
        digest = str((best[1].get('sourceVideoSha256')
                      or (evidence.get('sourceVideoSha256')) or '')).casefold()
        runs.append({
            'startFrame': int(start), 'endFrame': int(end), 'regionRole': role,
            'supportInterval': {
                'startFrame': int(start), 'endFrame': int(end), 'regionRole': role,
                'sourceVideoSha256': digest,
                'sourceBasis': 'registered_source_material_texture',
            },
            'ankleInterval': {
                'startFrame': int(start), 'endFrame': int(end),
                'confidence': None, 'stationarityClaimed': False,
            },
            'observedStationaryAuthorityCount': int(len(rows)),
            'minimumFeatureMaximumDisplacementPixels': minimum_feature,
            'materialIntervalCount': int(len(rows)),
            'inferenceBasis': [
                'registered_source_material_texture',
                'region_material_near_stationary',
                'dense_region_contact_state',
            ],
            'uncertainty': {
                'continuousAnkleSupport': False,
                'ankleStationary': False,
                'regionMaterialStationary': True,
                'temporalContactCoverageRatio': None,
                'worldXyzObserved': False,
                'sourceEvidence': 'monocular_texture_tracking',
            },
        })
    diagnostic['available'] = bool(runs)
    diagnostic['episodes'] = [
        {k: row.get(k) for k in ('episodeId', 'side', 'regionRole', 'startFrame',
                                 'endFrame', 'status', 'passed', 'regionStationary')}
        for row in episodes
    ]
    diagnostic['runs'] = runs
    if not runs:
        diagnostic['reason'] = 'no_qualified_region_material_run'
    return runs, diagnostic


def registered_forefoot_coverage(evidence, side):
    """Fit frames with matching scene-registered toe material, never ankle pins."""
    count = evidence.get('_fitFrameCount')
    patch = evidence.get('footPatchEvidence') or {}
    digest = evidence.get('sourceVideoSha256')
    indices = evidence.get('_fitFrameStateIndices')
    if (side not in ('left', 'right') or not digest or digest != patch.get('sourceVideoSha256')
            or not isinstance(indices, list) or not indices or len(indices) != count):
        return None
    # Require explicit source identity on both the measurement and its owner.
    # An unregistered or refuted measurement cannot be rescued by overlap.
    confirmed = np.zeros(count, dtype=bool)
    refuted = np.zeros(count, dtype=bool)
    states = _region_material_states_for_frames(evidence, side, count)
    if not states:
        return None
    failed = []
    episodes = _material_region_episodes(evidence, side, toe_anchors=True, refuted=failed)
    runs, _ = _material_region_support_runs(evidence, side, count, episodes=episodes)
    for run in runs:
        confirmed[run['startFrame']:run['endFrame'] + 1] = True
    for row in failed:
        first, last = row.get('startFrame'), row.get('endFrame')
        if type(first) is int and type(last) is int:
            refuted |= np.array([type(i) is int and first <= i <= last for i in indices])
    return confirmed & ~refuted & (np.asarray(states) == 'toe_only')


def qualified_stationary_support_runs(evidence, side, count):
    """Infer contiguous planted-endpoint runs from independent source evidence.

    Returns ``(runs, diagnostic)``. A run is admitted only when all of the
    following hold inside one producer-declared stationary *ankle* interval:

    * the interval meets a minimum confidence and temporal coverage, but does
      not claim continuous support (``continuousSupport`` is intentionally not
      required: sparse observation is exactly the occlusion case this covers);
    * the dense per-frame foot-patch states name one contact region (toe/sole/
      heel) and never report that foot airborne;
    * an observed visible ground row that is not stationary splits the run;
    * the matching 2D toe/heel endpoint stays within calibrated step/range
      limits, so a genuinely sliding or swinging foot is not frozen;
    * at least one observed stationary anchor row or stationary patch contact
      overlaps the run.

    The returned runs carry the evidence and uncertainty needed by the track
    producer and by acceptance. They are inferences about an endpoint, never
    observed world-XYZ material anchors.
    """
    diagnostic = {
        'available': False,
        'reason': None,
        'runs': [],
        'intervals': [],
    }
    if not isinstance(evidence, dict):
        diagnostic['reason'] = 'evidence_unavailable'
        return [], diagnostic
    if evidence.get('elevatedSupportSurfaces'):
        diagnostic['reason'] = 'elevated_support_not_inferred'
        return [], diagnostic
    frame_count = int(count)
    if frame_count <= 0:
        diagnostic['reason'] = 'frame_count_invalid'
        return [], diagnostic
    conflict = ((evidence.get('feet') or {}).get(side) or {}).get('groundContactConflict') or {}
    if (conflict.get('reason') == 'elevated_ankle_at_supported_knee'
            and conflict.get('sourceVideoSha256') == evidence.get('sourceVideoSha256')):
        diagnostic['reason'] = conflict['reason']
        return [], diagnostic
    # Region material evidence is independent of ankle stationarity. A rolling
    # toe keeps one stationary material point while the ankle moves, so these
    # runs can qualify even when no stationary ankle interval exists.
    material_runs, material_diagnostic = _material_region_support_runs(
        evidence, side, frame_count)

    def without_ankle_evidence(reason):
        diagnostic.update(available=bool(material_runs), reason=None if material_runs else reason,
                          runs=material_runs, ankleEvidenceReason=reason)
        if material_runs:
            diagnostic['materialRegionDiagnostic'] = material_diagnostic
        return material_runs, diagnostic

    record = (evidence.get('feet') or {}).get(side)
    if not isinstance(record, dict):
        return without_ankle_evidence('ankle_support_record_unavailable')
    intervals = [item for item in (record.get('contactIntervals') or [])
                 if isinstance(item, dict)
                 and item.get('contactMotion') == 'stationary'
                 and item.get('startFrame') is not None
                 and item.get('endFrame') is not None]
    if not intervals:
        return without_ankle_evidence('no_stationary_ankle_interval')
    coverage = record.get('temporalContactCoverageRatio')
    try:
        coverage = float(coverage)
    except (TypeError, ValueError, OverflowError):
        coverage = 0.
    if not np.isfinite(coverage) or coverage < INFERRED_SUPPORT_MIN_ANKLE_COVERAGE:
        diagnostic['temporalContactCoverageRatio'] = float(coverage)
        return without_ankle_evidence('ankle_stationarity_coverage_insufficient')
    states = fit_frame_foot_patch_states_by_side(evidence, frame_count).get(side)
    if not isinstance(states, (list, tuple)) or len(states) != frame_count:
        return without_ankle_evidence('dense_foot_patch_states_unavailable')
    patch_side = (((evidence.get('footPatchEvidence') or {}).get('feet') or {})
                  .get(side) or {})
    observations = patch_side.get('heelImageObservations')
    if not isinstance(observations, list) or len(observations) != frame_count:
        return without_ankle_evidence('dense_endpoint_observations_unavailable')

    # A visible observed ground row that explicitly is not stationary is a
    # motion boundary, not an occlusion gap. Stationary rows additionally name
    # the region of an otherwise-unknown dense state.
    observation = evidence.get('bodySupportObservation') or {}
    rows = (observation.get('samples')
            or (observation.get('contactTimeline') or {}).get('samples') or [])
    row_role = [None] * frame_count
    row_barrier = np.zeros(frame_count, dtype=bool)
    for row in rows:
        if (not isinstance(row, dict) or row.get('visible') is not True
                or str(row.get('side') or '') != side):
            continue
        if str(row.get('surface') or '').casefold() not in {'ground', 'raised_surface'}:
            continue
        role = _inferred_support_state_role(row.get('contactState'))
        if role is None:
            continue
        index = row.get('sourceFrameIndex')
        if (isinstance(index, bool) or not isinstance(index, int)
                or not 0 <= index < frame_count):
            index = row.get('sourcePoseFrameIndex')
        if (isinstance(index, bool) or not isinstance(index, int)
                or not 0 <= index < frame_count):
            continue
        if role == 'barrier' or row.get('sourceTrackStationary') is not True:
            row_barrier[index] = True
        elif row_role[index] is None:
            row_role[index] = role
        elif row_role[index] != role:
            row_barrier[index] = True

    # Stationary patch contacts are independent observed anchors. They also
    # bound the runs that may claim an inferred material point.
    observed_contacts = []
    for contact in motion_support_contacts(evidence):
        if (not isinstance(contact, dict)
                or str(contact.get('jointName') or '') != f'{side}_foot'
                or not is_stationary_contact(contact)):
            continue
        role = _inferred_support_state_role(contact.get('contactState'))
        if role is None or role == 'barrier':
            continue
        start, end = contact_frame_bounds(contact, frame_count)
        if end >= start:
            observed_contacts.append((start, end, role))

    accepted = []
    for interval in intervals:
        try:
            interval_start = int(interval['startFrame'])
            interval_end = int(interval['endFrame'])
            confidence = float(interval.get('confidence') or 0.)
        except (TypeError, ValueError, OverflowError):
            continue
        detail = {
            'startFrame': interval_start,
            'endFrame': interval_end,
            'confidence': confidence,
            'accepted': False,
            'reason': None,
        }
        diagnostic['intervals'].append(detail)
        if not (0 <= interval_start <= interval_end < frame_count):
            detail['reason'] = 'interval_bounds_invalid'
            continue
        if not np.isfinite(confidence) or confidence < INFERRED_SUPPORT_MIN_ANKLE_CONFIDENCE:
            detail['reason'] = 'interval_confidence_insufficient'
            continue
        barrier = row_barrier.copy()
        roles = [None] * frame_count
        for index in range(frame_count):
            role = _inferred_support_state_role(states[index])
            if role == 'barrier':
                barrier[index] = True
                roles[index] = None
            elif role is not None:
                roles[index] = role
            if roles[index] is None and row_role[index] is not None:
                roles[index] = row_role[index]
            elif (roles[index] is not None and row_role[index] is not None
                  and roles[index] != row_role[index]
                  and {roles[index], row_role[index]} != {'forefoot', 'full_sole'}):
                # Full-sole and forefoot both contain the toe region. A review
                # that names the whole sole where the dense patch names the toe
                # is compatible with a toe endpoint; heel support is not. Keep
                # the dense-state role rather than inventing a whole-sole pin.
                barrier[index] = True
        # Split at barriers and at a change of named contact region. Unknown
        # frames are occlusions inside an otherwise consistent run, not proof
        # that the endpoint left the ground.
        segments = []
        current_start = None
        current_role = None
        known = 0
        for index in range(interval_start, interval_end + 1):
            if barrier[index]:
                if current_start is not None:
                    segments.append((current_start, index - 1, current_role, known))
                    current_start, current_role, known = None, None, 0
                continue
            role = roles[index]
            if role is None:
                if current_start is None:
                    current_start = index
                continue
            if current_start is None:
                current_start, current_role, known = index, role, 1
            elif role != current_role:
                segments.append((current_start, index - 1, current_role, known))
                current_start, current_role, known = index, role, 1
            else:
                known += 1
        if current_start is not None:
            segments.append((current_start, interval_end, current_role, known))

        for start, end, role, known_count in segments:
            length = end - start + 1
            if length < INFERRED_SUPPORT_MIN_FRAMES:
                continue
            if known_count < max(1, int(np.ceil(INFERRED_SUPPORT_MIN_KNOWN_ROLE_FRACTION * length))):
                continue
            authority = sum(1 for anchor_start, anchor_end, anchor_role in observed_contacts
                            if anchor_role == role and anchor_start <= end and anchor_end >= start)
            authority += sum(1 for row in rows
                             if isinstance(row, dict) and row.get('visible') is True
                             and str(row.get('side') or '') == side
                             and row.get('sourceTrackStationary') is True
                             and _inferred_support_state_role(row.get('contactState')) == role
                             and isinstance(row.get('sourceFrameIndex'), int)
                             and not isinstance(row.get('sourceFrameIndex'), bool)
                             and start <= row['sourceFrameIndex'] <= end)
            if authority <= 0:
                continue
            points = []
            for index in range(start, end + 1):
                point, point_confidence = _inferred_support_endpoint(
                    observations[index], role, index)
                if (point is not None
                        and point_confidence >= INFERRED_SUPPORT_ENDPOINT_MIN_CONFIDENCE):
                    points.append((index, point))
            valid_fraction = len(points) / max(1, length)
            if valid_fraction < INFERRED_SUPPORT_ENDPOINT_MIN_VALID_FRACTION:
                continue
            values = np.asarray([point for _, point in points], dtype=float)
            indexes = np.asarray([index for index, _ in points], dtype=float)
            steps = np.linalg.norm(np.diff(values, axis=0), axis=1)
            gaps = np.diff(indexes)
            if len(steps) and np.any(gaps <= 0):
                continue
            step_rate = (steps / gaps) if len(steps) else np.zeros(0)
            median = np.median(values, axis=0)
            endpoint_range = float(np.max(np.linalg.norm(values - median, axis=1)))
            max_step = float(np.max(step_rate)) if len(step_rate) else 0.
            if max_step > INFERRED_SUPPORT_ENDPOINT_MAX_STEP_NORMALIZED:
                continue
            if endpoint_range > INFERRED_SUPPORT_ENDPOINT_MAX_RANGE_NORMALIZED:
                continue
            run = {
                'startFrame': int(start),
                'endFrame': int(end),
                'regionRole': role,
                'ankleInterval': {
                    'startFrame': interval_start,
                    'endFrame': interval_end,
                    'confidence': confidence,
                },
                'observedStationaryAuthorityCount': int(authority),
                'endpointValidFraction': float(valid_fraction),
                'endpointMaxStepNormalized': max_step,
                'endpointRangeNormalized': endpoint_range,
                'knownRoleFrameCount': int(known_count),
                'inferenceBasis': [
                    'stationary_ankle_interval',
                    'dense_foot_patch_contact_state',
                    'observed_stationary_ground_rows',
                    'stable_2d_contact_endpoint',
                ],
                'uncertainty': {
                    'continuousAnkleSupport': False,
                    'temporalContactCoverageRatio': float(coverage),
                    'endpointEvidence': '2d_landmark_estimator_prediction',
                    'worldXyzObserved': False,
                },
            }
            accepted.append(run)
    # Do not duplicate a region already owned by a stronger stationary-ankle
    # run; otherwise add each independent region material run.
    for run in material_runs:
        if any(run['regionRole'] == other['regionRole']
               and run['startFrame'] <= other['endFrame']
               and other['startFrame'] <= run['endFrame']
               for other in accepted):
            continue
        accepted.append(run)
    if material_diagnostic.get('episodes'):
        diagnostic['materialRegionDiagnostic'] = material_diagnostic
    diagnostic['available'] = bool(accepted)
    diagnostic['runs'] = accepted
    if not accepted and diagnostic['reason'] is None:
        diagnostic['reason'] = 'no_qualified_support_run'
    return accepted, diagnostic


def has_continuous_ankle_support(evidence, side):
    """Only a fully observed sole track can preserve a legacy whole-clip ankle pin."""
    foot = ((evidence or {}).get('feet') or {}).get(side) or {}
    states = (((evidence or {}).get('footPatchEvidence') or {}).get('feet') or {}).get(side) or {}
    patch = (evidence or {}).get('footPatchEvidence') or {}
    if patch.get('available') is True:
        if foot.get('reconstructed3dSupport'):
            return False
        track = states.get('states') or []
        if not track or any(str(state).casefold() != 'full_sole' for state in track):
            return False
    return bool(foot.get('continuousSupport') and is_stationary_contact(foot)
                and not any(state in {'toe_only', 'heel_only', 'airborne'}
                            for state in states.get('states') or []))


def motion_support_contacts(evidence: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Normalize modern and legacy support evidence without inventing contacts."""
    evidence = evidence or {}
    contacts = list(evidence.get("contacts") or []) + list(evidence.get("supportContacts") or [])
    for side, record in (evidence.get("feet") or {}).items():
        if isinstance(record, dict) and has_continuous_ankle_support(evidence, side):
            contact = {**record, "jointName": record.get("jointName", f"{side}_ankle"),
                       "startRatio": 0.0, "endRatio": 1.0}
            state_indexes = evidence.get('_fitFrameStateIndices')
            if isinstance(state_indexes, list):
                side_states = (((evidence.get('footPatchEvidence') or {}).get('feet') or {})
                               .get(side) or {}).get('states') or []
                active = [index >= 0 and index < len(side_states)
                          and str(side_states[index]).casefold() == 'full_sole'
                          for index in state_indexes]
                contact['_fitFrameRuns'] = _contiguous_runs(active)
                contact['_fitFrameCount'] = len(state_indexes)
            contacts.append(contact)
    patch_available = (evidence.get('footPatchEvidence') or {}).get('available') is True
    expanded = []
    for contact in contacts:
        if (not isinstance(contact, dict)
                or (patch_available and contact.get('reconstructed3dSupport')
                    and str(contact.get('jointName') or '').endswith(('_ankle', '_foot', '_heel')))):
            continue
        if '_fitFrameRuns' in contact:
            for start, end in contact['_fitFrameRuns']:
                expanded.append({**contact, '_fitFrameBounds': [start, end]})
        elif '_fitFrameBounds' not in contact or contact.get('_fitFrameBounds') is not None:
            expanded.append(contact)
    return expanded


def is_stationary_contact(contact: dict[str, Any]) -> bool:
    """Surface proximity alone does not authorize a tangential lock."""
    if contact.get('reviewOnly') is True:
        return False
    if str(contact.get("surfaceKind") or "").startswith("contract_"):
        # A generated posture plus a slow image-space joint is not observed
        # physical contact. Treat it as advisory, including cached evidence.
        return False
    if 'materialStationarityEvidence' in contact:
        from .source_support_tracking import material_episode_scene_registered
        material = contact.get('materialStationarityEvidence')
        if (not material_episode_scene_registered(material)
                or material.get('passed') is not True):
            return False
    motion = str(contact.get("contactMotion") or "").casefold()
    if motion in {"sliding", "rolling", "moving", "unknown"}:
        return False
    if contact.get("allowSliding") is True:
        return False
    if contact.get("verticalOnly") is True:
        return motion == "stationary"
    return True


def contact_frame_bounds(contact: dict[str, Any], count: int) -> tuple[int, int]:
    if (contact.get("supportKind") == "observed_stationary_ankle_restraint"
            and "_fitFrameBounds" not in contact):
        # Its startRatio/endRatio are legacy placeholders, not source coverage.
        # Without an exact fit-clock mapping the contact covers nothing.
        return 0, -1
    if (contact.get("supportKind") == "exact_timed_visual_contact"
            and "_fitFrameBounds" not in contact):
        # Source-readiness records may carry an exact observed timestamp before
        # a fit timeline exists. Never let them fall through to the legacy
        # full-range frame defaults.
        return 0, -1
    if '_fitFrameBounds' in contact:
        if contact.get('_fitFrameCount') not in (None, count):
            return 0, -1
        bounds = contact.get('_fitFrameBounds')
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
            return 0, -1
        return int(bounds[0]), int(bounds[1])
    start = (
        round(float(contact["startRatio"]) * (count - 1))
        if contact.get("startRatio") is not None else int(contact.get("startFrame", 0))
    )
    end = (
        round(float(contact["endRatio"]) * (count - 1))
        if contact.get("endRatio") is not None else int(contact.get("endFrame", count - 1))
    )
    return max(0, min(count - 1, start)), max(0, min(count - 1, end))


def _airborne_epoch_track(evidence, joint_name, count):
    """Map explicit release epochs to fit frames with one pass over patch states."""
    side = str(joint_name).split("_", 1)[0]
    patch = (evidence or {}).get("footPatchEvidence") or {}
    foot = (patch.get("feet") or {}).get(side)
    states = foot.get("states") if isinstance(foot, dict) else None
    if not isinstance(states, (list, tuple)) or not states:
        return None
    if count <= 0:
        return []
    state_indexes = (evidence or {}).get('_fitFrameStateIndices')
    if isinstance(state_indexes, list) and len(state_indexes) == count:
        state_indexes = np.asarray(state_indexes, dtype=int)
    elif len(states) == count:
        state_indexes = np.arange(count, dtype=int)
    else:
        return None
    epoch = 0
    was_airborne = False
    epochs = []
    for state_index in state_indexes:
        if state_index < 0 or state_index >= len(states):
            epochs.append(None)
            was_airborne = None
            continue
        state = states[state_index]
        airborne = str(state).casefold() == "airborne"
        if airborne and was_airborne is False:
            epoch += 1
        was_airborne = airborne
        epochs.append(epoch)
    return epochs


def _airborne_scoped_anchor_id(group_id, epoch):
    if group_id is None:
        return None
    group_id = str(group_id)
    if epoch is None or epoch == 0:
        return group_id
    return f"{group_id}:after_airborne:{epoch}"


def is_observed_ground_contact(contact, evidence):
    """Use explicit contact and source-reviewed surface identity before legacy inference."""
    surface = str(contact.get('surfaceKind') or '').lower()
    if surface:
        return surface in {'ground', 'floor', 'ground_plane'}
    if contact.get('supportKind') == 'observed_foot_patch':
        observation = (evidence or {}).get('bodySupportObservation') or {}
        from .body_support_observation import validated_body_support_answer
        observed = validated_body_support_answer(observation)
        if observed is not None:
            side = str(contact.get('jointName') or '').split('_', 1)[0]
            observed_surface = str(observed.get(f'{side}FootSurface') or '').strip().lower()
            if observed_surface:
                return observed_surface == 'ground'
    if contact.get('supportKind') != 'observed_foot_patch':
        return False
    # Legacy inference from ``sharedSupportPlaneY`` is advisory only: an
    # explicitly elevated/uncertain support must never be floored as ground.
    if (evidence or {}).get('elevatedSupportSurfaces'):
        return False
    plane_evidence = (evidence or {}).get('supportPlaneEvidence') or {}
    if isinstance(plane_evidence, dict):
        plane_source = str(plane_evidence.get('source') or '').lower()
        if plane_source and 'ground' not in plane_source and 'floor' not in plane_source:
            return False
    return (evidence or {}).get('sharedSupportPlaneY') is not None


SUPPORT_SURFACE_KINDS = frozenset({
    'ground', 'floor', 'ground_plane', 'raised_surface',
})


def _same_source_time(left, right):
    try:
        left, right = float(left), float(right)
    except (TypeError, ValueError, OverflowError):
        return False
    return np.isfinite(left) and np.isfinite(right) and abs(left - right) <= 1e-6


class _PatchTimeIndex:
    """One local clock snapshot. Keep all matches, including duplicate exposures."""

    def __init__(self, evidence):
        self.times = (evidence.get('footPatchEvidence') or {}).get('sourceTimesSec')
        self.values = None

    def matching(self, times, source_time):
        if times is not self.times:
            return [i for i, t in enumerate(times) if _same_source_time(t, source_time)]
        if self.values is None:
            self.values = np.fromiter((self._number(t) for t in times), dtype=float)
        t = self._number(source_time)
        if not np.isfinite(t):
            return []
        with np.errstate(over='ignore', invalid='ignore'):
            return np.flatnonzero(np.abs(self.values - t) <= 1e-6).tolist()

    @staticmethod
    def _number(t):
        try:
            return float(t)
        except (TypeError, ValueError, OverflowError):
            return np.nan


def observed_full_sole_patch_support_at_time(evidence, side, source_time):
    return _observed_full_sole_patch_support_at_time(evidence, side, source_time)


def _observed_full_sole_patch_support_at_time(evidence, side, source_time, *, clock=None):
    """Per-frame foot-patch support for an exact full-sole visual review row.

    A sparse visual contact review can label a chunk ``full_sole`` even when the
    calibrated heel-to-toe patch at that exact frame is unresolved or shows a
    raised heel. Exact-timed contacts must therefore be corroborated by the
    producer's own per-frame state before they impose a flat-sole constraint:

    * ``full_sole`` - the patch row at this time is a full sole.
    * ``toe_only`` - the patch row is a toe pivot, or the row is an isolated
      ``unknown`` inside an otherwise observed toe-pivot run.
    * ``unverified`` - the patch has no usable per-frame evidence here.

    Only the retained per-frame states are used; no geometry is invented.
    """
    if side not in {'left', 'right'}:
        return 'unverified'
    evidence = evidence or {}
    patch = evidence.get('footPatchEvidence') or {}
    patch_side = (patch.get('feet') or {}).get(side) or {}
    times = patch.get('sourceTimesSec')
    states = patch_side.get('states')
    if (patch.get('available') is not True or not isinstance(times, list)
            or not isinstance(states, list) or not times
            or len(times) != len(states)):
        return 'unverified'
    matching = (clock or _PatchTimeIndex(evidence)).matching(times, source_time)
    if len(matching) != 1:
        return 'unverified'
    index = matching[0]
    state = str(states[index]).casefold()
    if state == 'full_sole':
        return 'full_sole'
    if state == 'toe_only':
        return 'toe_only'
    if state not in {'', 'unknown', 'unobserved', 'none'}:
        return 'unverified'
    neighbours = [str(states[position]).casefold()
                  for position in (index - 1, index + 1)
                  if 0 <= position < len(states)]
    neighbours = [neighbour for neighbour in neighbours
                  if neighbour in {'full_sole', 'toe_only'}]
    if not neighbours:
        return 'unverified'
    if all(neighbour == 'toe_only' for neighbour in neighbours):
        return 'toe_only'
    if any(neighbour == 'full_sole' for neighbour in neighbours):
        return 'full_sole'
    return 'unverified'


def _indistinguishable_forefoot_patch_at_time(evidence, side, source_time, *, clock=None):
    """Whether a bound patch row supports only forefoot at this exact time.

    A neutral-calibration conflict is narrower than general classifier
    uncertainty: it only applies to source-pose frames explicitly listed in a
    same-video, same-side record saying stationary full-sole and forefoot
    geometry are indistinguishable. It never promotes heel contact or applies
    to adjacent frames.
    """
    if side not in {'left', 'right'}:
        return False
    evidence = evidence or {}
    observed = evidence.get('bodySupportObservation') or {}
    timeline = observed.get('contactTimeline') or {}
    patch = evidence.get('footPatchEvidence') or {}
    digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    observed_digest = str(observed.get('sourceVideoSha256') or '').casefold()
    patch_digest = str(patch.get('sourceVideoSha256') or '').casefold()
    if (not digest or digest != observed_digest or digest != patch_digest
            or str(patch.get('sourcePoseVideoSha256') or '').casefold() != digest
            or patch.get('sourceTimeBasis') != 'absolute_source_video'
            or timeline.get('sourceClock') != 'video_frame_zero_seconds'
            or str(timeline.get('sourceVideoSha256') or '').casefold() != digest):
        return False
    times = patch.get('sourceTimesSec')
    patch_side = (patch.get('feet') or {}).get(side) or {}
    states = patch_side.get('states')
    if (not isinstance(times, list) or not isinstance(states, list)
            or len(times) != len(states) or not times
            or patch.get('sourceFrameCount') != len(times)
            or patch.get('sourcePoseFrameCount') != len(times)):
        return False
    matching = (clock or _PatchTimeIndex(evidence)).matching(times, source_time)
    if len(matching) != 1:
        return False
    frame_index = matching[0]
    if str(states[frame_index]).casefold() != 'toe_only':
        return False
    for conflict in patch.get('neutralCalibrationConflicts') or []:
        if (not isinstance(conflict, dict)
                or conflict.get('side') != side
                or conflict.get('indistinguishable') is not True
                or conflict.get('reason') !=
                'stationary_full_sole_and_forefoot_geometry_indistinguishable'
                or conflict.get('positiveMode') != 'forefoot'):
            continue
        start = conflict.get('stationarySpanStartFrame')
        end = conflict.get('stationarySpanEndFrame')
        if (type(start) is not int or type(end) is not int
                or start > frame_index or frame_index > end):
            continue
        for frame_range in conflict.get('conflictingNeutralFrameRanges') or []:
            if (isinstance(frame_range, dict)
                    and type(frame_range.get('startFrame')) is int
                    and type(frame_range.get('endFrame')) is int
                    and frame_range['startFrame'] <= frame_index <= frame_range['endFrame']):
                return True
    return False


def _neutral_pitch_forefoot_patch_at_time(evidence, side, source_time, *, clock=None):
    """Whether a bound patch row explicitly leaves heel state unknown.

    This is narrower than accepting ``toe_only`` generally. The producer marks
    only frames whose pitch was neutral and whose current same-source visual
    review independently established forefoot contact. Recheck that review,
    frame index, absolute time, side, and video binding before using the common
    forefoot constraint.
    """
    if side not in {'left', 'right'}:
        return False
    evidence = evidence or {}
    patch = evidence.get('footPatchEvidence') or {}
    observed = evidence.get('bodySupportObservation') or {}
    timeline = observed.get('contactTimeline') or {}
    digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    if (not digest
            or str(patch.get('sourceVideoSha256') or '').casefold() != digest
            or str(patch.get('sourcePoseVideoSha256') or '').casefold() != digest
            or patch.get('sourceTimeBasis') != 'absolute_source_video'
            or str(observed.get('sourceVideoSha256') or '').casefold() != digest
            or str(timeline.get('sourceVideoSha256') or '').casefold() != digest
            or timeline.get('sourceClock') != 'video_frame_zero_seconds'):
        return False
    times = patch.get('sourceTimesSec')
    patch_side = (patch.get('feet') or {}).get(side) or {}
    states = patch_side.get('states')
    heel_rows = patch_side.get('heelImageObservations')
    frame_count = len(times) if isinstance(times, list) else 0
    if (patch_side.get('pitchReferenceSource') != 'relative_stance'
            or not isinstance(states, list) or len(states) != frame_count
            or not isinstance(heel_rows, list)
            or patch.get('sourceFrameCount') != frame_count
            or patch.get('sourcePoseFrameCount') != frame_count
            or frame_count <= 0):
        return False
    matching = (clock or _PatchTimeIndex(evidence)).matching(times, source_time)
    if len(matching) != 1:
        return False
    frame_index = matching[0]
    if str(states[frame_index]).casefold() != 'toe_only':
        return False
    row = next((value for value in heel_rows
                if isinstance(value, dict)
                and type(value.get('sourceFrameIndex')) is int
                and value.get('sourceFrameIndex') == frame_index
                and _same_source_time(value.get('sourceTimeSec'), source_time)), None)
    marker = row.get('heelStateEvidence') if isinstance(row, dict) else None
    if (not isinstance(marker, dict)
            or marker.get('state') != 'unknown'
            or marker.get('reason') != 'neutral_pitch_with_reviewed_forefoot_contact'
            or marker.get('sourceFrameIndex') != frame_index
            or not _same_source_time(marker.get('sourceTimeSec'), source_time)):
        return False

    review = evidence.get('stationarySoleIntervalReview') or {}
    finding = (review.get('feet') or {}).get(side) or {}
    frames_per_chunk = review.get('framesPerChunk')
    decisions = finding.get('decisions')
    interval_forefoot = (
        str(review.get('sourceVideoSha256') or '').casefold() == digest
        and review.get('sourceFrameCount') == frame_count
        and finding.get('reviewedFrameCount') == frame_count
        and finding.get('confirmed') is True
        and type(frames_per_chunk) is int and frames_per_chunk > 0
        and isinstance(decisions, list)
        and len(decisions) == (frame_count + frames_per_chunk - 1) // frames_per_chunk
        and decisions[frame_index // frames_per_chunk] == 'stationary_forefoot_ground'
    )
    exact_timeline_forefoot = any(
        isinstance(value, dict)
        and value.get('side') == side
        and value.get('contactState') == 'forefoot'
        and value.get('surface') == 'ground'
        and value.get('visible') is True
        and value.get('sourceTrackStationary') is True
        and value.get('reviewOnly') is not True
        and value.get('sourceFrameIndex') == frame_index
        and value.get('sourcePoseFrameIndex') == frame_index
        and _same_source_time(value.get('sourceTimeSec'), source_time)
        for value in timeline.get('samples', [])
    )
    # A matching exact timeline row overrides the coarse chunk at that frame.
    exact_rows = [value for value in timeline.get('samples', [])
                  if isinstance(value, dict)
                  and value.get('side') == side
                  and value.get('sourceFrameIndex') == frame_index
                  and _same_source_time(value.get('sourceTimeSec'), source_time)]
    if exact_rows and not exact_timeline_forefoot:
        return False
    return bool(interval_forefoot or exact_timeline_forefoot)


def _support_timeline_rig_side(row, evidence):
    mapping = (evidence or {}).get('motionSpaceMapping') or {}
    if mapping.get('bilateralAssignment') == 'swapped':
        return 'right' if row.get('side') == 'left' else 'left'
    return row.get('side')


NONFOOT_SUPPORT_CONTACT_KIND = 'observed_stationary_ankle_restraint'
NONFOOT_SUPPORT_RECEIPT_SCHEMA_VERSION = 1


def nonfoot_support_source_bound(evidence):
    """True only when the top-level evidence binds the observation source.

    A differing selected/parent digest is accepted only through the same
    verified selected-frame lineage used by exact-time support contacts.
    """
    evidence = evidence or {}
    observed = evidence.get('bodySupportObservation') or {}
    observed_digest = str(observed.get('sourceVideoSha256') or '').casefold()
    evidence_digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    if not observed_digest or not evidence_digest:
        return False
    if evidence_digest == observed_digest:
        return True
    mapping = evidence.get('_fitSourceTimelineMapping')
    if not isinstance(mapping, dict):
        return False
    bound_digests = {str(mapping.get(key) or '').casefold()
                     for key in ('selectedSegmentSha256', 'parentSourceSha256')}
    return ({evidence_digest, observed_digest} == bound_digests
            and _validated_selected_frame_lineage(mapping) is not None)


def is_observed_nonfoot_support_contact(contact, evidence):
    """Verify a non-foot anchor only through its exact row/source receipt.

    A bare ``supportKind`` or trust flag never authorizes support. The contact
    must re-join every retained sample to the validated observation timeline,
    match the top-level evidence identity, and declare exactly the observed
    coverage: its own sample instant, or the run bracketed by all verified
    samples of the joint (never a whole-clip default).
    """
    if not isinstance(contact, dict):
        return False
    if contact.get('supportKind') != NONFOOT_SUPPORT_CONTACT_KIND:
        return False
    if contact.get('reviewOnly') is True or not is_stationary_contact(contact):
        return False
    joint = str(contact.get('jointName') or '')
    if not joint.endswith('_ankle'):
        return False
    surface = str(contact.get('surfaceKind') or '')
    receipt = contact.get('nonFootSupportReceipt')
    if (not isinstance(receipt, dict)
            or receipt.get('schemaVersion') != NONFOOT_SUPPORT_RECEIPT_SCHEMA_VERSION
            or receipt.get('source') != 'verified_nonfoot_support_source_rows'):
        return False
    if (contact.get('anchorKind') != 'ankle'
            or contact.get('sourceTimeBasis') != 'absolute_source_video'
            or contact.get('sourceClock') != 'video_frame_zero_seconds'):
        return False
    observed = (evidence or {}).get('bodySupportObservation') or {}
    observed_digest = str(observed.get('sourceVideoSha256') or '').casefold()
    if (not observed_digest
            or observed.get('sourceClock') != 'video_frame_zero_seconds'
            or not nonfoot_support_source_bound(evidence)
            or str(receipt.get('sourceVideoSha256') or '').casefold() != observed_digest
            or receipt.get('sourceClock') != 'video_frame_zero_seconds'
            or str(receipt.get('jointName') or '') != joint
            or str(receipt.get('surfaceKind') or '') != surface):
        return False
    from .body_support_observation import (
        validated_body_support_answer, validated_body_support_contact_timeline,
    )
    answer = validated_body_support_answer(observed)
    if answer is None:
        return False
    side = joint.split('_', 1)[0]
    if (answer.get(f'{side}Ankle') != 'stationary_support'
            or answer.get(f'{side}AnkleContactSurface') != surface):
        return False
    timeline_rows = validated_body_support_contact_timeline(
        observed, expected_video_sha256=observed_digest) or []
    observed_rows = [row for row in timeline_rows if row.get('jointName') == joint]
    fact = receipt.get('row')
    row_id = receipt.get('rowId')
    if (not isinstance(fact, dict) or not isinstance(row_id, str)
            or str(fact.get('sampleId')) != row_id):
        return False
    rows_by_id = {str(row.get('sampleId')): row for row in observed_rows}
    row = rows_by_id.get(row_id)
    if (row is None or row.get('reviewOnly') is True
            or row.get('contactState') != 'direct_contact'
            or row.get('surface') != surface
            or row.get('visible') is not True
            or row.get('sourceTrackStationary') is not True
            or fact.get('side') != row.get('side')
            or fact.get('contactState') != row.get('contactState')
            or fact.get('surface') != row.get('surface')
            or fact.get('visible') is not True
            or fact.get('sourceTrackStationary') is not True
            or type(fact.get('sourceFrameIndex')) is not int
            or fact.get('sourceFrameIndex') != row.get('sourceFrameIndex')
            or type(fact.get('sourcePoseFrameIndex')) is not int
            or fact.get('sourcePoseFrameIndex') != row.get('sourcePoseFrameIndex')
            or not _same_source_time(fact.get('sourceTimeSec'), row.get('sourceTimeSec'))):
        return False
    pose_video_path = receipt.get('sourcePoseVideoPath')
    if not isinstance(pose_video_path, str) or not pose_video_path.strip():
        return False
    from .body_support_observation import _verified_source_pose_track_proof
    track_proof, verified_pose = _verified_source_pose_track_proof(
        Path(pose_video_path), side, observed_digest)
    if (track_proof is None or track_proof.get('stationary') is not True
            or receipt.get('sourcePoseTrackProof') != track_proof):
        return False
    frames = (verified_pose.get('pose', verified_pose) or {}).get('frames') or []
    pose_index = fact.get('sourcePoseFrameIndex')
    if type(pose_index) is not int or not 0 <= pose_index < len(frames):
        return False
    if not _same_source_time(frames[pose_index].get('sourceTimeSec'), row.get('sourceTimeSec')):
        return False
    try:
        start_time = float(contact.get('sourcePoseStartTimeSec'))
        end_time = float(contact.get('sourcePoseEndTimeSec'))
    except (TypeError, ValueError, OverflowError):
        return False
    if not (np.isfinite(start_time) and np.isfinite(end_time) and start_time <= end_time):
        return False
    if (_same_source_time(start_time, row.get('sourceTimeSec'))
            and _same_source_time(end_time, row.get('sourceTimeSec'))):
        return True
    # A whole-clock stationary track proof lets the verified samples bound one
    # stationary run; every observed sample of this joint must then agree.
    if any(other.get('reviewOnly') is True
           or other.get('contactState') != 'direct_contact'
           or other.get('surface') != surface
           or other.get('visible') is not True
           or other.get('sourceTrackStationary') is not True
           for other in observed_rows):
        return False
    times = [float(other['sourceTimeSec']) for other in observed_rows]
    return (len(set(times)) >= 2
            and _same_source_time(start_time, min(times))
            and _same_source_time(end_time, max(times)))


def validated_support_contact_timeline_row(contact, evidence):
    """Join an exact timed support contact to its validated observed timeline row.

    This is the single trust boundary shared by source support readiness and
    generic (including raised-surface) trajectory anchors. A matching digest or
    presence of a sample id alone is insufficient: the sample must resolve to a
    validated row with the same side, state, surface, clock and parent exposure
    time. Returns the row only when every identity check passes.
    """
    if (not isinstance(contact, dict)
            or contact.get('supportKind') != 'exact_timed_visual_contact'):
        return None
    if (contact.get('reviewOnly') is True or contact.get('reconstructed3dSupport')
            or contact.get('continuousSupportSource')):
        return None
    evidence = evidence or {}
    observed = evidence.get('bodySupportObservation') or {}
    observed_digest = str(observed.get('sourceVideoSha256') or '').casefold()
    if not observed_digest:
        return None
    evidence_digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    if not evidence_digest:
        return None
    if evidence_digest != observed_digest:
        mapping = evidence.get('_fitSourceTimelineMapping') or {}
        if not isinstance(mapping, dict):
            return None
        bound_digests = {str(mapping.get(key) or '').casefold()
                         for key in ('selectedSegmentSha256', 'parentSourceSha256')}
        if ({evidence_digest, observed_digest} != bound_digests
                or _validated_selected_frame_lineage(mapping) is None):
            return None
    contact_digest = str(
        contact.get('contactTimelineSourceVideoSha256') or '').casefold()
    if contact_digest != observed_digest:
        return None
    sample_id = contact.get('contactTimelineSampleId')
    if sample_id is None:
        return None
    from .body_support_observation import validated_body_support_contact_timeline
    rows = validated_body_support_contact_timeline(observed)
    if not isinstance(rows, list):
        return None
    row = next((candidate for candidate in rows
                if isinstance(candidate, dict)
                and str(candidate.get('sampleId')) == str(sample_id)), None)
    if row is None:
        return None
    name = str(contact.get('jointName') or '')
    if not name.endswith(('_ankle', '_foot')):
        return None
    expected_state = {'full_sole': 'full_sole', 'forefoot': 'toe_only',
                      'heel_only': 'heel_only'}.get(row.get('contactState'))
    heel_unobserved = False
    if row.get('contactState') == 'full_sole':
        patch = evidence.get('footPatchEvidence') or {}
        patch_digest = str(patch.get('sourceVideoSha256') or '').casefold()
        source_side = row.get('side')
        side_patch = ((patch.get('feet') or {}).get(source_side) or {})
        heel_unobserved = (
            patch_digest == observed_digest
            and side_patch.get('pitchReferenceSource') == 'heel_unobserved')
        indistinguishable_forefoot = (
            patch_digest == observed_digest
            and _indistinguishable_forefoot_patch_at_time(
                evidence, row.get('side'), row.get('sourceTimeSec')))
        neutral_pitch_forefoot = (
            patch_digest == observed_digest
            and _neutral_pitch_forefoot_patch_at_time(
                evidence, row.get('side'), row.get('sourceTimeSec')))
        # The raw visual row remains full-sole. If this exact patch frame
        # cannot establish heel state, only their common forefoot subset is
        # usable as a constraint.
        if heel_unobserved or indistinguishable_forefoot or neutral_pitch_forefoot:
            expected_state = 'toe_only'
    parent_exposure_time = _body_timeline_parent_exposure_time(
        row, evidence.get('_fitSourceTimelineMapping'), observed_digest)
    if (expected_state is None
            or _support_timeline_rig_side(row, evidence) != name.split('_', 1)[0]
            or row.get('sourceTrackStationary') is not True
            or row.get('reviewOnly') is True
            or row.get('visible') is not True
            or row.get('surface') not in {'ground', 'raised_surface'}
            or (row.get('surface') == 'raised_surface'
                and row.get('contactState') != 'forefoot')
            or row.get('contactState') not in {'full_sole', 'forefoot'}
            or contact.get('contactState') != expected_state
            or contact.get('surfaceKind') not in {None, row.get('surface')}
            or contact.get('sourceTimeBasis') != 'absolute_source_video'
            or contact.get('contactTimelineSourceClock')
            != 'video_frame_zero_seconds'
            or not _same_source_time(
                contact.get('contactTimelineSourceTimeSec'),
                row.get('sourceTimeSec'))
            or parent_exposure_time is None
            or not _same_source_time(
                contact.get('contactTimelineParentExposureTimeSec'),
                parent_exposure_time)
            or not _same_source_time(
                contact.get('sourceTimeSec'), parent_exposure_time)):
        return None
    return row






def _registered_raised_toe(contact, evidence):
    """Join one measured stationary toe to visible support on its exact native clock."""
    from .body_support_observation import (
        validated_body_support_answer, validated_body_support_contact_timeline,
    )
    if (contact.get('supportKind') != 'observed_foot_patch'
            or contact.get('source') != 'exact_visual_contact_and_independent_stationary_toe'
            or contact.get('contactState') != 'toe_only'
            or contact.get('verticalOnly') is not False
            or contact.get('contactMotion') != 'stationary'
            or not is_stationary_contact(contact)
            or contact.get('jointName') not in ('left_foot', 'right_foot')
            or not contact.get('anchorGroupId')):
        return False
    side = contact['jointName'].split('_')[0]
    observed = evidence.get('bodySupportObservation') or {}
    answer = validated_body_support_answer(observed) or {}
    patch = evidence.get('footPatchEvidence') or {}
    digest = evidence.get('sourceVideoSha256')
    count = patch.get('sourceFrameCount')
    times = patch.get('sourceTimesSec')
    if (not digest or patch.get('available') is not True
            or patch.get('sourceVideoSha256') != digest or patch.get('sourcePoseVideoSha256') != digest
            or patch.get('sourceTimeBasis') != 'absolute_source_video'
            or patch.get('sourcePoseFrameCount') != count
            or type(count) is not int or count < REGION_MATERIAL_MIN_FRAMES
            or not isinstance(times, list) or len(times) != count
            or answer.get(side + 'FootSurface') != 'raised_surface'
            or answer.get(side + 'FootSurfaceMotion') != 'stationary'
            or answer.get(side + 'FootContactContinuity') != 'continuous'
            or answer.get(side + 'Foot') not in {'stationary_full_sole', 'stationary_forefoot'}
            or contact.get('startRatio') != 0 or contact.get('endRatio') != 1
            or ((patch.get('feet') or {}).get(side) or {}).get('states') != ['toe_only'] * count):
        return False
    if not any(all(contact.get(key) == native.get(key) for key in (
            'jointName', 'anchorGroupId', 'supportKind', 'contactState', 'contactMotion',
            'surfaceKind', 'verticalOnly', 'startRatio', 'endRatio', 'source'))
            for native in patch.get('contacts') or [] if isinstance(native, dict)):
        return False
    # Contact rows and registered tracks keep anatomical labels even when
    # patch joints and the body answer have been remapped into rig space.
    source_side = _support_timeline_rig_side({'side': side}, evidence)
    rows = validated_body_support_contact_timeline(
        observed, expected_video_sha256=digest, require_complete=True) or []
    rows = [r for r in rows if r.get('contactRegion') == 'foot' and r.get('side') == source_side]
    if (len(rows) != count or any(
            row.get('contactState') != 'direct_contact' or row.get('surface') != 'raised_surface'
            or row.get('visible') is not True or row.get('reviewOnly') is True
            or row.get('sourceFrameIndex') != i or row.get('sourcePoseFrameIndex') != i
            or not _same_source_time(row['sourceTimeSec'], times[i])
            for i, row in enumerate(sorted(rows, key=lambda r: r['sourceFrameIndex'])))):
        return False
    failed = []
    episodes = _material_region_episodes(evidence, source_side, toe_anchors=True, refuted=failed)
    covered = np.zeros(count, dtype=bool)
    for episode in episodes:
        first, last = episode.get('startFrame'), episode.get('endFrame')
        if (type(first) is not int or type(last) is not int or not 0 <= first <= last < count
                or last - first + 1 < REGION_MATERIAL_MIN_FRAMES
                or not _same_source_time(episode.get('sourceStartTimeSec'), times[first])
                or not _same_source_time(episode.get('sourceEndTimeSec'), times[last])):
            return False
        covered[first:last + 1] = True
    return not failed and bool(covered.all())


def is_observed_support_contact(contact, evidence):
    """Observed stationary support on any explicit surface, not a floor-height claim.

    Raised-surface anchors only enter placement-invariant trajectory evidence;
    floor-height consumers must keep using ``is_observed_ground_contact``.
    """
    if not isinstance(contact, dict):
        return False
    if contact.get('reviewOnly') is True:
        return False
    if contact.get('reconstructed3dSupport') or contact.get('continuousSupportSource'):
        return False
    if str(contact.get('supportKind') or '').casefold().startswith('contract_'):
        return False
    if is_observed_ground_contact(contact, evidence):
        return True
    if is_observed_nonfoot_support_contact(contact, evidence):
        return True
    surface = str(contact.get('surfaceKind') or '').casefold()
    if surface == 'observed_raised_support_surface':
        return _registered_raised_toe(contact, evidence or {})
    if surface not in SUPPORT_SURFACE_KINDS:
        return False
    if contact.get('supportKind') != 'exact_timed_visual_contact':
        return False
    return validated_support_contact_timeline_row(contact, evidence) is not None


def observed_support_contact_mask(evidence, names, count):
    """Observed stationary toe/sole anchors on any verified support surface."""
    result = np.zeros((count, len(names)), dtype=bool)
    support = (evidence or {}).get('bodySupport') or {}
    calibrated = set(support.get('stationaryJoints', [])) if (
        support.get('required') and support.get('status') == 'confirmed') else set()
    for contact in motion_support_contacts(evidence):
        name = str(contact.get('jointName') or '')
        if name not in names or not is_stationary_contact(contact):
            continue
        nonfoot = is_observed_nonfoot_support_contact(contact, evidence)
        if not nonfoot and (name in calibrated or not name.endswith('_foot')
                            or contact.get('contactState') == 'heel_only'):
            continue
        if not is_observed_support_contact(contact, evidence):
            continue
        start, end = contact_frame_bounds(contact, count)
        result[start:end+1, names.index(name)] = True
    return result


def verified_body_support_anchor_samples(evidence, names, frames, source_pose):
    """Count exact, source-bound body-support rows inside the retained fit clock."""
    result = {'sampleCount': 0, 'jointSampleCounts': {}}
    if not isinstance(evidence, dict) or not isinstance(source_pose, dict):
        return result
    support = evidence.get('bodySupport') or {}
    observed = evidence.get('bodySupportObservation') or {}
    pose = source_pose.get('pose') if isinstance(source_pose.get('pose'), dict) else source_pose
    digest = str(source_pose.get('sourceVideoSha256') or pose.get('sourceVideoSha256') or '').casefold()
    evidence_digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    if (support.get('required') is not True or support.get('status') != 'confirmed'
            or support.get('source') != 'exact_source_contacts_and_stationary_pose_tracks'
            or not digest or digest != evidence_digest
            or str(support.get('sourceVideoSha256') or '').casefold() != digest):
        return result

    from .body_support_observation import (
        observed_body_support_contact_claims,
        stationary_source_track,
    )
    if not nonfoot_support_source_bound(evidence):
        return result
    claims = observed_body_support_contact_claims(observed, source_pose)
    verified_roles = set(claims)
    source_frames = pose.get('frames') or []
    source_times = []
    try:
        source_times = [float(frame['sourceTimeSec']) for frame in source_frames]
    except (KeyError, TypeError, ValueError, OverflowError):
        return result
    if (not source_times or not np.isfinite(source_times).all()
            or np.any(np.diff(source_times) < -1e-9)):
        return result
    fit_times = []
    try:
        source_origin = float(pose.get('sourceTimeOriginSec', 0.))
        if not np.isfinite(source_origin):
            return result
        for frame in frames:
            if not isinstance(frame, dict) or frame.get('syntheticLoopBridge'):
                fit_times.append(np.nan)
            elif frame.get('sourceTimeSec') is not None:
                fit_times.append(float(frame['sourceTimeSec']))
            elif frame.get('cycleSourceTimeSec') is not None:
                fit_times.append(source_origin + float(frame['cycleSourceTimeSec']))
            else:
                return result
    except (TypeError, ValueError, OverflowError):
        return result
    fit_times = np.asarray(fit_times, dtype=float)
    valid_fit_times = fit_times[np.isfinite(fit_times)]
    if (not len(valid_fit_times)
            or np.any(np.diff(valid_fit_times) < -1e-9)
            or np.any((valid_fit_times < source_times[0] - 1e-6)
                      | (valid_fit_times > source_times[-1] + 1e-6))):
        return result

    from .body_support_observation import validated_body_support_contact_timeline
    timeline = validated_body_support_contact_timeline(
        observed, expected_video_sha256=digest)
    if timeline is None:
        return result
    for joint in support.get('stationaryJoints') or []:
        side, _, part = str(joint).partition('_')
        locator = f'{side}_wrist' if part == 'hand' else str(joint)
        if joint not in names or locator not in verified_roles:
            continue
        if part == 'wrist' and f'{side}_hand' in names:
            # The producer anchors the physical hand when the rig exposes it.
            continue
        if not stationary_source_track(pose, locator):
            continue
        surface = claims.get(locator)
        if surface is None:
            continue
        row_times = [float(row['sourceTimeSec']) for row in timeline
                     if row.get('jointName') == locator
                     and row.get('contactState') == 'direct_contact'
                     and row.get('surface') == surface and row.get('visible') is True
                     and row.get('sourceTrackStationary') is True]
        if len(set(row_times)) < 2:
            continue
        samples = sorted({time for time in row_times
                          if valid_fit_times[0] - 1e-6 <= time <= valid_fit_times[-1] + 1e-6})
        if len(samples) >= 2:
            result['jointSampleCounts'][joint] = len(samples)
    result['sampleCount'] = sum(result['jointSampleCounts'].values())
    return result


ANKLE_HEIGHT_SUPPORT_SOURCE = (
    "exact_visual_contact_and_independent_stationary_ankle_height_only"
)


def source_contact_is_ankle_height_only(contact):
    """Whether a contact proves ankle presence only, not a resolved world height.

    ``foot_contact_observation`` emits this fallback when the dense forefoot
    anchor is not stationary but an independently observed source-pose ankle
    is. It sets ``verticalOnly`` without a resolved world height, so only
    contact presence and the loose source articulation allowance are proven.
    Intermediate producers may drop the textual ``source`` provenance, so an
    explicit ``worldHeightResolved: False`` carries the same authority.
    """
    joint_name = str(contact.get('jointName') or '')
    return bool(
        contact.get('verticalOnly') is True
        and joint_name.endswith(('_foot', '_ankle'))
        and (
            contact.get('worldHeightResolved') is False
            or contact.get('source') == ANKLE_HEIGHT_SUPPORT_SOURCE
        )
    )


INFERRED_SOURCE_POSE_ANKLE_SOURCES = frozenset({
    # ``foot_contact_observation`` keeps independently measured source-pose
    # ankle stationarity as an ankle-only positional row. Its world position is
    # carried by the reconstructed source pose, not by a measured ground anchor.
    "source_pose_stationary_ankle_excluding_observed_airborne",
    "source_pose_continuous_support_excluding_observed_airborne",
})


def contact_is_inferred_source_pose_anchor(contact):
    """Whether a contact's world position comes from reconstructed source pose."""
    return str((contact or {}).get('source') or '') in INFERRED_SOURCE_POSE_ANKLE_SOURCES


def ankle_contact_owns_observed_world_anchor(contact, evidence):
    """Whether an ankle row supplies a genuine observed world position.

    A source-pose stationary ankle row proves presence and stationarity at a
    reconstructed position; it is a positional prior, not an observed world
    height or ground anchor. Only a row that re-joins a verified observed
    support anchor may own an explicit ankle world pin that suppresses native
    full-sole material rows.
    """
    if not isinstance(contact, dict):
        return False
    if not str(contact.get('jointName') or '').endswith('_ankle'):
        return False
    if contact_is_inferred_source_pose_anchor(contact):
        return False
    return is_observed_support_contact(contact, evidence)


def _source_bound_foot_patch_context(evidence, names, count):
    """Validate the shared source binding of foot-patch frame evidence.

    Returns ``(patch, mapping, digest)`` or ``None``. ``mapping`` projects fit
    frames onto the patch's source frame indices; it is never a rescale.
    """
    patch = evidence.get('footPatchEvidence') or {}
    digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    if (patch.get('available') is not True or not digest
            or str(patch.get('sourceVideoSha256') or '').casefold() != digest
            or str(patch.get('sourcePoseVideoSha256') or '').casefold() != digest):
        return None
    mapping = evidence.get('_fitFrameStateIndices')
    if mapping is None:
        if patch.get('sourceFrameCount') != count:
            return None
        mapping = np.arange(count)
    mapping = np.asarray(mapping)
    if mapping.shape != (count,) or not np.issubdtype(mapping.dtype, np.integer):
        return None
    return patch, mapping, digest


def _bind_source_foot_flag_mask(
    evidence, names, count, *, block_field, flag_key, version, source,
):
    """Map a source-bound per-foot boolean list onto fit frames.

    Explicit airborne states always clear the row; a missing/mismatched source
    binding, flag list, or frame count refuses the whole side.
    """
    result = np.zeros((count, len(names)), dtype=bool)
    context = _source_bound_foot_patch_context(evidence, names, count)
    if context is None:
        return result
    patch, mapping, digest = context
    for side in ('left', 'right'):
        name = f'{side}_foot'
        if name not in names:
            continue
        foot = (patch.get('feet') or {}).get(side) or {}
        block = foot.get(block_field) or {}
        states, flags = foot.get('states'), block.get(flag_key)
        if (block.get('version') != version or block.get('source') != source
                or str(block.get('sourceVideoSha256') or '').casefold() != digest
                or not isinstance(states, list) or not isinstance(flags, list)
                or len(states) != len(flags)
                or len(states) != patch.get('sourceFrameCount')):
            continue
        for frame, source_index in enumerate(mapping):
            if (0 <= source_index < len(states) and flags[source_index] is True
                    and states[source_index] != 'airborne'):
                result[frame, names.index(name)] = True
    return result


def observed_sole_plane_mask(evidence, names, count):
    """Source-bound sole-plane presence, never a joint/material XYZ anchor.

    Unknown patch *orientation* may coexist with a measured grounded sole.
    Missing plane evidence, hidden heels and explicit airborne states cannot.
    Use the existing source-clock mapping; never rescale masks by frame count.
    """
    return _bind_source_foot_flag_mask(
        evidence or {}, names, count, block_field='observedSolePlane',
        flag_key='grounded', version=1,
        source='observed_toe_ground_line_visible_heel')


def observed_toe_support_mask(evidence, names, count):
    """Bounded toe-only ground support inferred across a temporarily hidden heel.

    Distinct from :func:`observed_sole_plane_mask`: this asserts only that the
    visible toe stays on the observed ground line, bracketed by independently
    observed support. Heel height, sole orientation and whole-sole flatness are
    explicitly unresolved, so this mask must never drive a material-Y target or
    a flat-sole command.
    """
    return _bind_source_foot_flag_mask(
        evidence or {}, names, count, block_field='observedSupportInference',
        flag_key='toeGrounded', version=1,
        source='occluded_heel_toe_ground_line_continuity')


def observed_sole_ground_mask(evidence, names, count):
    """Lowest-sole-vertex grounding: visible plane plus occluded toe support.

    Only consumers whose contract is "some sole vertex touches the floor" may
    use this union. ``observed_sole_plane_mask`` remains the authority for
    flat-sole/material-Y and inferred-material re-signing.
    """
    return (observed_sole_plane_mask(evidence, names, count)
            | observed_toe_support_mask(evidence, names, count))


def observed_ground_contact_mask(evidence, names, count, *, require_resolved=False):
    """Only observed stationary toe/sole contacts own a floor-height anchor.

    ``require_resolved`` excludes the ankle-height-only fallback, whose world
    height the producer explicitly refused to resolve. That fallback may prove
    presence and stationarity, but it must never own a scene floor height or
    drive a whole-body vertical shift.
    """
    result = np.zeros((count, len(names)), dtype=bool)
    support = (evidence or {}).get('bodySupport') or {}
    calibrated = set(support.get('stationaryJoints', [])) if (
        support.get('required') and support.get('status') == 'confirmed') else set()
    for contact in motion_support_contacts(evidence):
        name = str(contact.get('jointName') or '')
        if (name not in names or name in calibrated or not name.endswith('_foot')
                or contact.get('contactState') == 'heel_only'
                or not is_stationary_contact(contact)
                or not is_observed_ground_contact(contact, evidence)):
            continue
        if require_resolved and source_contact_is_ankle_height_only(contact):
            continue
        start, end = contact_frame_bounds(contact, count)
        result[start:end+1, names.index(name)] = True
    return result


def vertical_only_contact_mask(evidence, names, count):
    """Select stationary contacts that constrain height without a tangent pin."""
    result = np.zeros((count, len(names)), dtype=bool)
    for contact in motion_support_contacts(evidence):
        if (contact.get('verticalOnly') is not True
                and (contact.get('contactState') != 'toe_only'
                     or contact.get('verticalOnly') is False)):
            continue
        if not is_stationary_contact(contact) or contact.get('contactState') == 'heel_only':
            continue
        name = str(contact.get('jointName') or '')
        if name not in names:
            continue
        start, end = contact_frame_bounds(contact, count)
        result[start:end + 1, names.index(name)] = True
    return result


def stationary_contact_anchor_ids(evidence, names, count):
    """Transport observed anchor identity without adding contact frames."""
    result = np.full((count, len(names)), None, dtype=object)
    airborne_epochs = {}
    for contact in motion_support_contacts(evidence):
        if not is_stationary_contact(contact):
            continue
        name = contact.get('jointName', '')
        identities = {name: contact.get('anchorGroupId')}
        if contact.get('contactState') == 'full_sole' and name.endswith('_foot'):
            identities[name.replace('_foot', '_ankle')] = contact.get('ankleAnchorGroupId')
        start, end = contact_frame_bounds(contact, count)
        for joint, group in identities.items():
            if joint not in names or group is None:
                continue
            joint_index = names.index(joint)
            side = joint.split('_', 1)[0]
            if side not in airborne_epochs:
                airborne_epochs[side] = _airborne_epoch_track(evidence, joint, count)
            epochs = airborne_epochs[side]
            for frame_index in range(start, end + 1):
                result[frame_index, joint_index] = _airborne_scoped_anchor_id(
                    group, None if epochs is None else epochs[frame_index],
                )
    return result


def interpolated_contact_mask(pinned, first, last, anchor_ids=None, *, model_pinned=None):
    """A stationary interval needs one stable identity at both ends.

    Observed contacts are stable only when their source anchor identity agrees
    across the interval. Model-declared stance pins carry their own stable,
    separately typed identity: an unknown source patch at one endpoint must not
    erase a declared stationary model pin. ``model_pinned`` is intentionally
    separate from ``anchor_ids`` so source facts are never synthesized.
    """
    active = pinned[first] & pinned[last]
    if anchor_ids is None and model_pinned is None:
        return active
    stable = np.ones(pinned.shape[1], dtype=bool)
    if anchor_ids is not None:
        identities = np.asarray(anchor_ids, dtype=object)
        if identities.shape != pinned.shape:
            raise ValueError('contact anchor identities must match pinned frames and joints')
        stable = identities[first] == identities[last]
    if model_pinned is not None:
        model = np.asarray(model_pinned, dtype=bool)
        if model.shape != pinned.shape:
            raise ValueError('model contact pins must match pinned frames and joints')
        stable = stable | (model[first] & model[last])
    return active & stable


def vertical_only_contact_targets(points, evidence, names, *, floor=None):
    """Return height-only targets while leaving each contact's tangent free.

    The absolute floor-plane target applies only to contacts whose world
    height the producer resolved. An ankle-height-only fallback proves contact
    presence and stationarity but explicitly refused a world height, so it
    keeps its observed stance median (the foot-local height/stationarity
    authority). The evidence therefore still reaches the solver as a local
    target, owns no support plane, and cannot drive a whole-body vertical
    shift toward a fabricated placement. This mirrors the ``require_resolved``
    authority scene grounding and the absolute-sole playback check already use.
    """
    values = np.asarray(points, dtype=float)
    mask = vertical_only_contact_mask(evidence, names, len(values))
    targets = values.copy()
    if not np.any(mask):
        return mask, targets
    anchor_ids = stationary_contact_anchor_ids(evidence, names, len(values))
    for joint in range(len(names)):
        track, _ = stationary_target_track(
            values[:, joint], mask[:, joint], anchor_ids=anchor_ids[:, joint],
        )
        targets[:, joint] = track
    ground = observed_ground_contact_mask(
        evidence, names, len(values), require_resolved=True) & mask
    ground_y = floor if floor is not None else (evidence or {}).get('sharedSupportPlaneY')
    try:
        ground_y = float(ground_y)
    except (TypeError, ValueError, OverflowError):
        ground_y = None
    if ground_y is not None and np.isfinite(ground_y):
        targets[:, :, 1][ground] = ground_y
    return mask, targets


HEIGHT_CONTRACT_VERSION_LEGACY_ABSOLUTE = 1
HEIGHT_CONTRACT_VERSION_ANKLE_EPISODE_RELATIVE = 2
HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE = 3
HEIGHT_CONTRACT_KIND = "ankle_episode_relative_final_pose_plus_resolved_absolute"
HEIGHT_CONTRACT_KIND_RELATIVE_ONLY = "ankle_episode_relative_plus_resolved_absolute"
# The evaluation rule is part of the contract, not an implementation detail.
# Every consumer (objective, playback helper, capture and validation) must
# sample the same production final pose F at keys and qualified quarter
# subframes, measure one keyframe-derived scalar per episode and share it
# unchanged across all samples.  Projection keeps one free common episode
# offset instead of fixing the incoming mean.
HEIGHT_CONTRACT_EVALUATION = {
    "sampling": "production_sample_rig",
    "keyframeScalar": "episode_mean_of_final_pose_keys",
    "qualifiedSamples": "quarter_frame_shared_episode_scalar",
    "projection": "free_common_episode_offset",
    "episodeDependency": "dense_episode_translation_outside_frame_local_fk",
}


def _indexed_contact_runs(contacts):
    """Expand fit-local runs without losing the originating evidence row index."""
    for index, contact in enumerate(contacts):
        if not isinstance(contact, dict):
            continue
        if '_fitFrameRuns' in contact:
            for bounds in contact['_fitFrameRuns'] or []:
                yield index, {**contact, '_fitFrameBounds': bounds}
        else:
            yield index, contact


def ankle_height_only_stationary_episodes(evidence, names, count):
    """Return evidence-linked stationary *ankle* episodes for unresolved rows.

    The ``worldHeightResolved: False`` fallback is emitted on the patch joint
    (historically ``*_foot``) while the producer's actual stationarity proof is
    the independently observed same-side ``*_ankle`` support run.  Presence of
    ``worldHeightResolved: False`` alone is not stationarity evidence.  An
    episode is admitted only when the explicit exact-fallback source string is
    present *and* exactly one stationary ankle interval covers the emitted foot
    interval.  The raw rows are never rewritten; the returned records preserve
    both identities and their exact clocks.
    """
    evidence = evidence if isinstance(evidence, dict) else {}
    names = list(names)
    raw_contacts = list(evidence.get("contacts") or []) + list(
        evidence.get("supportContacts") or [])
    episodes = []
    unmatched = []
    for source_index, contact in _indexed_contact_runs(raw_contacts):
        if not isinstance(contact, dict) or not source_contact_is_ankle_height_only(contact):
            continue
        foot_joint = str(contact.get("jointName") or "")
        side, _, part = foot_joint.partition("_")
        start, end = contact_frame_bounds(contact, count)
        record = {
            "sourceContactIndex": int(source_index),
            "side": side,
            "emittedJoint": foot_joint,
            "source": contact.get("source"),
            "worldHeightResolved": contact.get("worldHeightResolved"),
            "anchorGroupId": contact.get("anchorGroupId"),
            "ankleAnchorGroupId": contact.get("ankleAnchorGroupId"),
            "startFrame": int(start),
            "endFrame": int(end),
        }
        if contact.get("source") != ANKLE_HEIGHT_SUPPORT_SOURCE:
            unmatched.append({**record, "reason": "no_explicit_stationary_ankle_source"})
            continue
        if not is_stationary_contact(contact) or contact.get("contactState") == "heel_only":
            unmatched.append({**record, "reason": "contact_is_not_stationary"})
            continue
        if part not in ("foot", "ankle"):
            unmatched.append({**record, "reason": "unresolved_row_is_not_a_foot_or_ankle"})
            continue
        if end < start:
            unmatched.append({**record, "reason": "contact_interval_is_empty"})
            continue
        ankle_joint = f"{side}_ankle"
        if ankle_joint not in names:
            unmatched.append({**record, "reason": "observed_ankle_joint_absent"})
            continue
        intervals = ((evidence.get("feet") or {}).get(side) or {}).get(
            "contactIntervals") or []
        matches = []
        for interval_index, interval in _indexed_contact_runs(intervals):
            if not isinstance(interval, dict):
                continue
            if str(interval.get("jointName") or "") != ankle_joint:
                continue
            if not is_stationary_contact(interval):
                continue
            try:
                first, last = contact_frame_bounds(interval, count)
            except (TypeError, ValueError):
                continue
            if first <= start and end <= last:
                matches.append((interval_index, first, last, interval))
        if len(matches) != 1:
            unmatched.append({
                **record,
                "reason": ("ambiguous_stationary_ankle_episode" if matches
                           else "missing_stationary_ankle_episode"),
                "matchingAnkleIntervalCount": len(matches),
            })
            continue
        interval_index, first, last, interval = matches[0]
        episodes.append({
            **record,
            "observedJoint": ankle_joint,
            "ankleIntervalIndex": int(interval_index),
            "ankleStartFrame": int(first),
            "ankleEndFrame": int(last),
            "ankleIntervalSource": interval.get("source"),
            "ankleIntervalAnchorGroupId": interval.get("anchorGroupId"),
            "ankleSourceStartTimeSec": interval.get("sourceStartTimeSec"),
            "ankleSourceEndTimeSec": interval.get("sourceEndTimeSec"),
            "ankleSourceTimeBasis": interval.get("sourceTimeBasis"),
            "ankleContactMotion": interval.get("contactMotion"),
            "ankleSupportKind": interval.get("supportKind"),
            "matchedBy": "same_side_stationary_ankle_interval_covers_foot_run",
        })
    return episodes, unmatched


def height_only_contact_contract(points, evidence, names, *, floor=None,
                                 native_tracks=None):
    """Classify height-only evidence into absolute and relative ankle contracts.

    Resolved/observed targets keep the existing absolute floor or observed
    stance median and the unchanged tolerance.  Unresolved ankle-height-only
    rows own no world height: they are removed from the absolute mask and, when
    a proven same-side stationary ankle episode exists, become one shared
    per-episode height nuisance ``h_E`` measured on the emitted ankle.  Native
    material ownership suppresses foot rows only; identity is derived from the
    raw source rows first so native overlap never splits or discharges an ankle
    episode.  Unproven unresolved rows retain presence/clearance but provide no
    stationarity measurement and are reported explicitly.
    """
    values = np.asarray(points, dtype=float)
    if values.ndim != 3:
        raise ValueError("height contract points must be (frames, joints, xyz)")
    count, joints = values.shape[:2]
    names = list(names)
    base_mask, targets = vertical_only_contact_targets(
        values, evidence, names, floor=floor)

    raw_contacts = list((evidence or {}).get("contacts") or []) + list(
        (evidence or {}).get("supportContacts") or [])
    raw_contacts = [contact for _, contact in _indexed_contact_runs(raw_contacts)]
    unresolved_named = np.zeros((count, joints), dtype=bool)
    unresolved_rows = []
    for contact in raw_contacts:
        if not isinstance(contact, dict) or not source_contact_is_ankle_height_only(contact):
            continue
        name = str(contact.get("jointName") or "")
        if name not in names:
            continue
        start, end = contact_frame_bounds(contact, count)
        if end >= start:
            unresolved_named[start:end + 1, names.index(name)] = True
            side = name.split("_", 1)[0]
            for frame in range(start, end + 1):
                unresolved_rows.append((frame, side))
    absolute_mask = base_mask & ~unresolved_named
    if isinstance(native_tracks, dict) and native_tracks.get("version") == 2:
        from .contact_interpolation import suppress_native_foot_pins
        absolute_mask = suppress_native_foot_pins(
            absolute_mask, names, native_tracks, support_evidence=evidence)

    episodes, unmatched = ankle_height_only_stationary_episodes(
        evidence, names, count)
    # Material-point stationarity and ankle-height stationarity have distinct
    # evidence owners. Inferred horizontal support cannot discharge the
    # original ankle episode's normal-axis constraint, even with full coverage.
    # Keep one nuisance height for the whole original episode.
    discharged_frames = 0
    relative_mask = np.zeros((count, joints), dtype=bool)
    episode_index = np.full((count, joints), -1, dtype=int)
    reference_frame = np.full((count, joints), -1, dtype=int)
    records = []
    for episode_id, episode in enumerate(episodes):
        joint_index = names.index(episode["observedJoint"])
        start, end = episode["startFrame"], episode["endFrame"]
        frames = np.arange(start, end + 1)
        episode["episodeIndex"] = int(episode_id)
        episode["jointIndex"] = int(joint_index)
        if len(frames) < 2:
            episode.update(
                measurable=False,
                reason="singleton_episode_has_no_stationarity_measurement")
            records.append(episode)
            continue
        relative_mask[frames, joint_index] = True
        episode_index[frames, joint_index] = episode_id
        episode["measurable"] = True
        episode["reason"] = None
        heights = values[frames, joint_index, 1]
        median_height = float(np.median(heights))
        reference = int(frames[int(np.argmin(np.abs(heights - median_height)))])
        episode["referenceFrame"] = reference
        episode["sourceMedianHeightMeters"] = median_height
        # A same-joint observed absolute anchor, when present, fixes the
        # nuisance scalar instead of leaving it free.  A forefoot anchor alone
        # does not fix ankle height without orientation, so only an ankle row
        # that owns an observed world anchor qualifies.
        fixed = None
        for anchor in raw_contacts:
            if not isinstance(anchor, dict):
                continue
            if str(anchor.get("jointName") or "") != episode["observedJoint"]:
                continue
            if not is_stationary_contact(anchor):
                continue
            if not ankle_contact_owns_observed_world_anchor(anchor, evidence):
                continue
            try:
                first, last = contact_frame_bounds(anchor, count)
            except (TypeError, ValueError):
                continue
            if first <= start and end <= last:
                fixed = float(np.median(values[first:last + 1, joint_index, 1]))
                break
        episode["fixedHeightMeters"] = fixed
        episode["fixedHeightSource"] = (
            "observed_same_joint_anchor" if fixed is not None else None)
        reference_frame[frames, joint_index] = reference
        records.append(episode)

    measurable_ids = [record["episodeIndex"] for record in records
                      if record.get("measurable")]
    covered_frames = {
        side: np.zeros(count, dtype=bool)
        for side in {record["side"] for record in records if record.get("measurable")}
    }
    native_overlap = 0
    for record in records:
        if not record.get("measurable"):
            continue
        start, end = record["startFrame"], record["endFrame"]
        covered_frames[record["side"]][start:end + 1] = True
        if isinstance(native_tracks, dict) and native_tracks.get("version") == 2:
            track = native_tracks.get(record["side"])
            active = (track or {}).get("active")
            if isinstance(active, list) and len(active) == count:
                native_overlap += int(np.count_nonzero(
                    np.asarray(active, dtype=bool)[start:end + 1]))
    unmeasured_rows = sum(
        1 for frame, side in unresolved_rows
        if side not in covered_frames or not covered_frames[side][frame])
    coverage = {
        "version": HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE,
        "kind": HEIGHT_CONTRACT_KIND,
        "evaluation": dict(HEIGHT_CONTRACT_EVALUATION),
        "absoluteFrameJointCount": int(np.count_nonzero(absolute_mask)),
        "relativeFrameJointCount": int(np.count_nonzero(relative_mask)),
        "sourceContactCount": len(episodes) + len(unmatched),
        "provenEpisodeCount": len(episodes),
        "measuredEpisodeCount": len(measurable_ids),
        "singletonEpisodeCount": sum(
            1 for record in records if not record.get("measurable")),
        "unmatchedContactCount": len(unmatched),
        "unmatchedReasons": sorted({str(item.get("reason")) for item in unmatched}),
        "observedJoints": sorted({record["observedJoint"] for record in records}),
        "sides": sorted({record["side"] for record in records}),
        "nativeOverlapDischargedFrames": int(discharged_frames),
        "nativeOverlapWithinEpisodeFrameCount": native_overlap,
        "unmeasuredUnresolvedFrameJointCount": int(unmeasured_rows),
    }
    return {
        "version": HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE,
        "kind": HEIGHT_CONTRACT_KIND,
        "evaluation": dict(HEIGHT_CONTRACT_EVALUATION),
        "absoluteMask": absolute_mask,
        "relativeMask": relative_mask,
        "episodeIndex": episode_index,
        "referenceFrame": reference_frame,
        "targets": targets,
        "episodes": records,
        "unmatched": unmatched,
        "coverage": coverage,
        "available": bool(np.any(absolute_mask) or measurable_ids),
    }


def height_only_contract_heights(points, contract):
    """Measure one shared nuisance height per relative episode."""
    values = np.asarray(points, dtype=float)
    if values.ndim != 3:
        raise ValueError("height contract points must be (frames, joints, xyz)")
    heights = {}
    for episode in contract.get("episodes") or []:
        if not episode.get("measurable"):
            continue
        key = int(episode["episodeIndex"])
        joint = int(episode["jointIndex"])
        start, end = int(episode["startFrame"]), int(episode["endFrame"])
        fixed = episode.get("fixedHeightMeters")
        heights[key] = (float(fixed) if fixed is not None
                        else float(np.mean(values[start:end + 1, joint, 1])))
    return heights


def height_only_contract_residuals(points, contract, heights=None):
    """Absolute residual on resolved rows plus relative ankle residual.

    ``heights`` lets a caller reuse the one keyframe-derived scalar instead of
    re-centering a subset.  Passing it is mandatory whenever ``points`` is a
    subframe or other qualified sample array.  When omitted the scalar is
    measured on these keyframes, which is the production rule at integer keys.
    """
    values = np.asarray(points, dtype=float)
    if values.ndim != 3:
        raise ValueError("height contract points must be (frames, joints, xyz)")
    y = values[:, :, 1]
    residual = np.zeros(y.shape, dtype=float)
    absolute = np.asarray(contract.get("absoluteMask", np.zeros(y.shape, dtype=bool)),
                          dtype=bool)
    targets = np.asarray(contract.get("targets"), dtype=float)
    if targets.shape != values.shape:
        raise ValueError("height contract targets shape mismatch")
    if np.any(absolute):
        residual[absolute] = y[absolute] - targets[:, :, 1][absolute]
    if heights is None:
        heights = height_only_contract_heights(values, contract)
    for episode in contract.get("episodes") or []:
        if not episode.get("measurable"):
            continue
        key = int(episode["episodeIndex"])
        joint = int(episode["jointIndex"])
        start, end = int(episode["startFrame"]), int(episode["endFrame"])
        if heights.get(key) is None:
            continue
        residual[start:end + 1, joint] = y[start:end + 1, joint] - heights[key]
    return residual


def height_only_contract_sample_residuals(samples, contract, heights, *,
                                          episode_ids, active):
    """Residual for arbitrary production samples sharing one episode scalar.

    ``episode_ids`` maps each sample to its contract episode (``-1`` when
    none) and ``active`` selects samples qualified by the enclosing keyframe
    interval.  The supplied ``heights`` must come from the final pose at the
    integer keyframes; this function never re-centers a sample subset.
    """
    values = np.asarray(samples, dtype=float)
    if values.ndim != 3:
        raise ValueError("height contract samples must be (samples, joints, xyz)")
    episode_ids = np.asarray(episode_ids, dtype=int)
    active = np.asarray(active, dtype=bool)
    if episode_ids.shape != values.shape[:2] or active.shape != values.shape[:2]:
        raise ValueError("height contract sample qualification shape mismatch")
    y = values[:, :, 1]
    residual = np.zeros(y.shape, dtype=float)
    baseline = np.zeros(y.shape, dtype=float)
    for episode in contract.get("episodes") or []:
        if not episode.get("measurable"):
            continue
        key = int(episode["episodeIndex"])
        height = heights.get(key)
        if height is None:
            continue
        baseline[episode_ids == key] = float(height)
    selected = active & (episode_ids >= 0)
    residual[selected] = y[selected] - baseline[selected]
    return residual


def height_only_contract_projection_targets(points, contract):
    """Shared projection target: absolute rows keep targets, relative share h_E."""
    values = np.asarray(points, dtype=float)
    targets = np.asarray(contract.get("targets"), dtype=float).copy()
    if targets.shape != values.shape:
        raise ValueError("height contract targets shape mismatch")
    heights = height_only_contract_heights(values, contract)
    for episode in contract.get("episodes") or []:
        if not episode.get("measurable"):
            continue
        key = int(episode["episodeIndex"])
        joint = int(episode["jointIndex"])
        start, end = int(episode["startFrame"]), int(episode["endFrame"])
        if heights.get(key) is not None:
            targets[start:end + 1, joint, 1] = heights[key]
    return targets


def stationary_target_track(
    points: np.ndarray, mask: np.ndarray, *, fps: float | None = None, anchor_ids=None,
) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """One immutable anchor per connected stance, never across a release.

    With timing available, fit anchors together with free spans so independent
    stance medians cannot compress reconstruction drift into a short release.
    Each stance still has exactly one anchor; releases remain unconstrained.
    """
    targets = points.copy()
    episodes = []
    edges = np.diff(np.r_[False, mask, False].astype(int))
    for start, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        anchor = np.median(points[start:stop], axis=0)
        targets[start:stop] = anchor
        episodes.append({
            "startFrame": int(start), "endFrame": int(stop - 1),
            "anchor": anchor.tolist(),
            "baselineMaxDistanceFromAnchor": float(np.max(
                np.linalg.norm(points[start:stop] - anchor, axis=1)
            )),
        })
    if fps is None and anchor_ids is not None:
        for group in {value for value in anchor_ids[mask] if value is not None}:
            shared = mask & (anchor_ids == group)
            targets[shared] = np.median(points[shared], axis=0)
    if fps is not None and len(points) >= 3 and episodes:
        from scipy.sparse import csr_matrix, diags, eye
        from scipy.sparse.linalg import spsolve

        groups = np.arange(len(points))
        observed_groups = {}
        for episode in episodes:
            start, stop = episode["startFrame"], episode["endFrame"] + 1
            anchor_id = anchor_ids[start] if anchor_ids is not None else None
            owner = observed_groups.setdefault(anchor_id, start) if anchor_id is not None else start
            groups[start:stop] = owner
        _, columns = np.unique(groups, return_inverse=True)
        mapping = csr_matrix((np.ones(len(points)), (np.arange(len(points)), columns)),
                             shape=(len(points), int(columns.max()) + 1))
        difference = diags([np.ones(len(points) - 2), -2 * np.ones(len(points) - 2),
                            np.ones(len(points) - 2)], [0, 1, 2], shape=(len(points) - 2, len(points)))
        system = eye(len(points)) + (max(fps, 1.) * .15)**4 * difference.T @ difference
        # Robust episode centers supply the data term. Equal columns impose
        # stationary contact exactly rather than smoothing a planted foot.
        anchors = spsolve((mapping.T @ system @ mapping).tocsc(), mapping.T @ targets)
        targets = np.asarray(mapping @ anchors)
    for episode in episodes:
        start, stop = episode["startFrame"], episode["endFrame"] + 1
        anchor = targets[start]
        episode["anchor"] = anchor.tolist()
        episode["baselineMaxDistanceFromAnchor"] = float(np.max(
            np.linalg.norm(points[start:stop] - anchor, axis=1)))
    return targets, episodes


class InfeasibleContactCorrection(ValueError):
    """A contact proposal cannot satisfy its geometric constraints."""


def calibrate_shared_contact_pair(points, mask, anchor_ids, *, distance, ground_mask, floor):
    """Calibrate linked stationary anchors without splitting their identities.

    Each node is one observed anchor, each edge one fixed-length segment. The small
    static solve changes anchor positions, never contact intervals or releases.
    Calibration is bounded to ten percent of the segment length; larger source
    disagreements need new evidence rather than a substantially rewritten stance.
    """
    from scipy.optimize import minimize

    groups = np.full(mask.shape, -1, dtype=int)
    members = []
    for joint in range(2):
        identities = {}
        episode = -1
        for frame in range(len(points)):
            if not mask[frame, joint]:
                continue
            if frame == 0 or not mask[frame - 1, joint]:
                episode += 1
            identity = anchor_ids[frame, joint]
            key = ('observed', identity) if identity is not None else ('episode', episode)
            if key not in identities:
                identities[key] = len(members)
                members.append((joint, []))
            group = identities[key]
            groups[frame, joint] = group
            members[group][1].append(frame)
    reference = np.asarray([np.mean(points[frames, joint], axis=0) for joint, frames in members])
    weights = np.asarray([len(frames) for _, frames in members], dtype=float)
    weights /= weights.max()
    edges = np.unique(groups[np.all(mask, axis=1)], axis=0)
    first, last = edges.T
    length_squared = float(distance)**2
    allowance = .1 * float(distance)
    bounds = [(value - allowance, value + allowance) for value in reference.ravel()]
    for group, (joint, frames) in enumerate(members):
        if floor is not None and np.any(ground_mask[frames, joint]):
            bounds[group * 3 + 1] = (float(floor), float(floor))

    def objective(values):
        delta = values.reshape(-1, 3) - reference
        return .5 * np.sum(weights[:, None] * delta**2) / length_squared

    def gradient(values):
        return (weights[:, None] * (values.reshape(-1, 3) - reference) / length_squared).ravel()

    def lengths(values):
        values = values.reshape(-1, 3)
        return np.sum((values[first] - values[last])**2, axis=1) / length_squared - 1.

    def length_jacobian(values):
        values = values.reshape(-1, 3)
        delta = 2. * (values[first] - values[last]) / length_squared
        jacobian = np.zeros((len(edges), len(reference), 3))
        jacobian[np.arange(len(edges)), first] = delta
        jacobian[np.arange(len(edges)), last] = -delta
        return jacobian.reshape(len(edges), -1)

    def correction_limits(values):
        return 1. - np.sum((values.reshape(-1, 3) - reference)**2, axis=1) / allowance**2

    def correction_jacobian(values):
        jacobian = np.zeros((len(reference), len(reference), 3))
        indexes = np.arange(len(reference))
        jacobian[indexes, indexes] = -2. * (values.reshape(-1, 3) - reference) / allowance**2
        return jacobian.reshape(len(reference), -1)

    solved = minimize(objective, reference.ravel(), jac=gradient, method='SLSQP', bounds=bounds,
                      constraints=[{'type': 'eq', 'fun': lengths, 'jac': length_jacobian},
                                   {'type': 'ineq', 'fun': correction_limits, 'jac': correction_jacobian}],
                      options={'maxiter': 100, 'ftol': 1e-12})
    calibrated = solved.x.reshape(-1, 3)
    errors = np.abs(np.linalg.norm(calibrated[first] - calibrated[last], axis=1) - distance)
    if (not solved.success or not np.isfinite(calibrated).all()
            or np.max(errors, initial=0.) > 1e-7
            or np.max(np.linalg.norm(calibrated - reference, axis=1), initial=0.)
            > allowance + 1e-7):
        raise InfeasibleContactCorrection('Stationary anchors cannot share rigid lengths within the calibration allowance')
    result = points.copy()
    for group, (joint, frames) in enumerate(members):
        result[frames, joint] = calibrated[group]
    return result


def reachable_root_track(
    count: int, fps: float, constraints: list[tuple[np.ndarray, np.ndarray, float]],
) -> np.ndarray:
    """Fit one smooth body translation inside all active chain reach balls.

    Entries contain frame indexes, target-minus-root offsets, and rigid reach.
    This changes neither body proportions nor contact anchors.
    """
    from scipy.linalg import cho_factor, cho_solve

    correction = np.zeros((count, 3))
    if not constraints:
        return correction
    indexes = np.concatenate([item[0] for item in constraints])
    offsets = np.concatenate([item[1] for item in constraints])
    radii = np.concatenate([np.full(len(item[0]), item[2]) for item in constraints])
    if np.all(np.linalg.norm(offsets, axis=1) <= radii):
        return correction
    second_difference = np.diff(np.eye(count), n=2, axis=0)
    system = np.eye(count) + (max(fps, 1.0) * 0.10)**4 * second_difference.T @ second_difference

    # Split smooth trajectory fitting from convex reach-ball projections.
    # The factorization is reused; no per-frame nonlinear optimization.
    penalty = 10.0
    factor = cho_factor(2 * system + penalty * np.diag(np.bincount(indexes, minlength=count)))
    projected = offsets.copy()
    dual = np.zeros_like(projected)
    constraint_counts = np.diag(np.bincount(indexes, minlength=count))
    for iteration in range(4000):
        rhs = np.zeros_like(correction)
        np.add.at(rhs, indexes, penalty * (projected - dual))
        correction = cho_solve(factor, rhs)
        previous = projected.copy()
        relative = correction[indexes] + dual - offsets
        projected = offsets + relative * np.minimum(
            1, radii / np.maximum(np.linalg.norm(relative, axis=1), 1e-10)
        )[:, None]
        residual = correction[indexes] - projected
        dual += residual
        if np.max(np.abs(residual)) < 1e-7 and np.max(np.abs(projected - previous)) < 1e-7:
            break
        # A fixed penalty can stall close to a contact boundary and exhaust
        # the budget on a feasible trajectory. Balance primal feasibility
        # against dual convergence; rescale the scaled dual when rho changes.
        if (iteration + 1) % 50 == 0:
            primal_norm = float(np.linalg.norm(residual))
            dual_norm = penalty * float(np.linalg.norm(projected - previous))
            new_penalty = penalty
            if primal_norm > 10 * dual_norm:
                new_penalty = min(penalty * 2, 1e6)
            elif dual_norm > 10 * primal_norm:
                new_penalty = max(penalty / 2, 1e-4)
            if new_penalty != penalty:
                dual *= penalty / new_penalty
                penalty = new_penalty
                factor = cho_factor(2 * system + penalty * constraint_counts)
    maximum_excess = float(np.max(np.linalg.norm(correction[indexes] - offsets, axis=1) - radii))
    if maximum_excess > 1e-6:
        raise InfeasibleContactCorrection(f"Support trajectory solver did not reach feasibility; reach excess {maximum_excess:.6g}")
    return correction
