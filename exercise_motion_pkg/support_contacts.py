"""Map source support contacts into motion space and scope temporary fit evidence."""
from __future__ import annotations

import hashlib
import json
import numpy as np
from contextvars import ContextVar
from copy import deepcopy
from pathlib import Path
from typing import Any
from .contact_exposures import (
    _body_exposure_resolver, _indistinguishable_forefoot_patch_at_time,
    _neutral_pitch_forefoot_patch_at_time, _same_source_time, _source_timeline_mapping_for_payload,
    _validated_selected_frame_lineage, contact_frame_bounds, is_stationary_contact,
)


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
    from .support_stationarity import materialize_timed_visual_contact_points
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


REGION_MATERIAL_MIN_FRAMES = 3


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
        from .support_answers import validated_body_support_answer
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
    from .support_answers import validated_body_support_answer, validated_body_support_contact_timeline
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
    from .support_stationarity import _verified_source_pose_track_proof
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
    from .support_answers import validated_body_support_contact_timeline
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
    from .support_answers import validated_body_support_answer, validated_body_support_contact_timeline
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
