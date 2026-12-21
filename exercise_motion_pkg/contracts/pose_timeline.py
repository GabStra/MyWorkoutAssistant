"""Project verified source pose observations onto the retained parent clock."""
from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from typing import Any

from .source_pose_digest import _canonical_source_pose_sha256


def _canonical_source_pose_timeline(source_payload, motion_payload):
    """Map selected-cut pose timestamps to the parent video only with a receipt.

    A selected cut's frame timestamps start at zero, while reconstructed frames
    retain native parent-video timestamps. The loader supplies exact selected
    exposure lineage only after checking the selected video, parent video, and
    frame-clock receipts. Requested cut bounds are not exposure timestamps.
    """
    reference = (motion_payload or {}).get("sourcePoseCameraReference")
    if not isinstance(reference, dict):
        return source_payload, None
    mapping = reference.get("sourceTimelineMapping")
    if mapping is None:
        return source_payload, None
    if not isinstance(source_payload, dict) or not isinstance(mapping, dict):
        return None, "source_timeline_mapping_invalid"
    if (
        mapping.get("schemaVersion") != 1
        or mapping.get("verified") is not True
        or mapping.get("mappingKind") != "selected_segment_to_parent_source"
    ):
        return None, "source_timeline_mapping_unverified"
    selected_sha = str(mapping.get("selectedSegmentSha256") or "").casefold()
    annotated_sha = source_payload.get("sourceVideoSha256")
    if annotated_sha is not None and str(annotated_sha).casefold() != selected_sha:
        return None, "source_timeline_mapping_identity_invalid"
    parent_sha = str(mapping.get("parentSourceSha256") or "").casefold()
    pose_sha = str(mapping.get("sourcePosePayloadSha256") or "").casefold()
    receipt_sha = str(mapping.get("selectedFrameClockReceiptSha256") or "").casefold()
    if any(len(value) != 64 or any(c not in "0123456789abcdef" for c in value)
           for value in (selected_sha, parent_sha, pose_sha, receipt_sha)):
        return None, "source_timeline_mapping_identity_invalid"
    try:
        selected_fps = float(mapping["selectedOutputFps"])
        rows = mapping["selectedFrameLineage"]
        selected_frame_count = int(mapping["selectedFrameCount"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None, "source_timeline_frame_lineage_invalid"
    if (not math.isfinite(selected_fps) or selected_fps <= 0.0
            or not isinstance(rows, list) or not rows
            or selected_frame_count != len(rows)):
        return None, "source_timeline_frame_lineage_invalid"
    selected_times = []
    parent_times = []
    previous_selected_time = -math.inf
    previous_parent_time = -math.inf
    previous_parent_index = -1
    for expected_index, row in enumerate(rows):
        if not isinstance(row, dict):
            return None, "source_timeline_frame_lineage_invalid"
        try:
            selected_index = row["selectedFrameIndex"]
            parent_index = row["parentSourceFrameIndex"]
            selected_time = float(row["selectedFrameTimeSec"])
            parent_time = float(row["parentSourceTimeSec"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None, "source_timeline_frame_lineage_invalid"
        if (type(selected_index) is not int or selected_index != expected_index
                or type(parent_index) is not int or parent_index < previous_parent_index
                or not math.isfinite(selected_time) or selected_time <= previous_selected_time
                or not math.isfinite(parent_time) or parent_time < previous_parent_time):
            return None, "source_timeline_frame_lineage_invalid"
        selected_times.append(selected_time)
        parent_times.append(parent_time)
        previous_selected_time = selected_time
        previous_parent_time = parent_time
        previous_parent_index = parent_index

    already_applied = source_payload.get("_sourceTimelineMappingApplied")
    mapping_identity = {
        "selectedSegmentSha256": selected_sha,
        "parentSourceSha256": parent_sha,
        "selectedFrameClockReceiptSha256": receipt_sha,
        "sourcePosePayloadSha256": pose_sha,
    }
    if already_applied == mapping_identity:
        return source_payload, None
    if already_applied is not None:
        return None, "source_timeline_mapping_conflict"
    try:
        actual_pose_sha = _canonical_source_pose_sha256(source_payload)
    except (TypeError, ValueError, OverflowError):
        return None, "source_timeline_pose_digest_invalid"
    if actual_pose_sha != pose_sha:
        return None, "source_timeline_pose_identity_mismatch"

    frames = source_payload.get("frames")
    if not isinstance(frames, list):
        return None, "source_timeline_pose_frames_invalid"
    rebased_frames = []
    previous_time = -math.inf
    # Pose sample times are code-emitted from the selected clip's decoded FPS.
    # Allow only serialization/decimal-rounding noise, not a nearby exposure.
    mapping_tolerance = 1e-6
    for frame in frames:
        if not isinstance(frame, dict):
            return None, "source_timeline_pose_frames_invalid"
        try:
            local_time = float(frame["sourceTimeSec"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None, "source_timeline_pose_time_invalid"
        if not math.isfinite(local_time) or local_time < previous_time - 1e-9:
            return None, "source_timeline_pose_time_invalid"
        previous_time = local_time
        insertion = bisect_left(selected_times, local_time)
        candidates = [index for index in (insertion - 1, insertion) if 0 <= index < len(selected_times)]
        if not candidates:
            return None, "source_timeline_pose_time_unmatched_selected_exposure"
        matched_index = min(candidates, key=lambda index: abs(selected_times[index] - local_time))
        if abs(selected_times[matched_index] - local_time) > mapping_tolerance:
            return None, "source_timeline_pose_time_unmatched_selected_exposure"
        rebased_frames.append({**frame, "sourceTimeSec": parent_times[matched_index]})
    if not rebased_frames:
        return None, "source_timeline_pose_frames_invalid"
    rebased = {
        **source_payload,
        "frames": rebased_frames,
        "sourceTimeOriginSec": parent_times[0],
        "_sourceTimelineMappingApplied": mapping_identity,
    }
    return rebased, None


def source_timeline_mapping_identity(mapping):
    """Return the stable identity that binds camera evidence to a verified mapping."""
    if not isinstance(mapping, dict):
        return None
    identity_fields = (
        "selectedSegmentSha256",
        "parentSourceSha256",
        "selectedFrameClockReceiptSha256",
        "sourcePosePayloadSha256",
    )
    identity = {name: str(mapping.get(name) or "").casefold() for name in identity_fields}
    if any(
        len(value) != 64 or any(character not in "0123456789abcdef" for character in value)
        for value in identity.values()
    ):
        return None
    return identity


def _source_timeline_mapping_declared(motion_payload):
    reference = (motion_payload or {}).get("sourcePoseCameraReference")
    return isinstance(reference, dict) and "sourceTimelineMapping" in reference


def _canonical_source_pose_pair(source_payload, camera_reference):
    """Canonicalize both copies of one hash-verified selected-cut pose."""
    if not isinstance(camera_reference, dict):
        return source_payload, None
    mapping = camera_reference.get("sourceTimelineMapping")
    if mapping is None:
        return source_payload, camera_reference.get("sourcePose")
    embedded = camera_reference.get("sourcePose")
    if not isinstance(embedded, dict) or not isinstance(source_payload, dict):
        return None, None
    source_canonical, source_error = _canonical_source_pose_timeline(
        source_payload, {"sourcePoseCameraReference": camera_reference})
    embedded_canonical, embedded_error = _canonical_source_pose_timeline(
        embedded, {"sourcePoseCameraReference": camera_reference})
    # A selected view can be a strict subset; placement verifies each frame against the bound reference.
    if source_error or embedded_error:
        return None, None
    return source_canonical, embedded_canonical


def source_pose_reference_for_motion(
    source_payload: dict[str, Any],
    motion_payload: dict[str, Any],
    *,
    include_adjacent_boundary_evidence: bool = False,
) -> dict[str, Any]:
    """Select parent-video observations using explicit retained source timestamps.

    Fit callers may retain the immediately adjacent source-pose sample when it
    falls within the existing half-sample boundary tolerance. That evidence is
    useful for checking a cropped movement's exact boundary, but remains opt-in
    so general playback and fidelity comparisons stay clipped to the movement.
    """
    frames = motion_payload.get("frames") or []
    source_payload, mapping_error = _canonical_source_pose_timeline(source_payload, motion_payload)
    if mapping_error or not isinstance(source_payload, dict):
        return {"frames": [], "sourcePoseTimelineError": mapping_error or "source_pose_invalid"}
    if not frames:
        return {**source_payload, "frames": []}
    timestamp_key = next((key for key in ("sourceTimeSec", "cycleSourceTimeSec")
                          if all(isinstance(frame, dict) and key in frame for frame in frames)), None)
    if timestamp_key is None:
        return {**source_payload, "frames": []}
    try:
        source_times = [float(frame[timestamp_key]) for frame in frames]
    except (TypeError, ValueError, OverflowError):
        return {**source_payload, "frames": []}
    if not all(math.isfinite(value) for value in source_times):
        return {**source_payload, "frames": []}
    if timestamp_key == "cycleSourceTimeSec":
        try:
            source_origin = float(source_payload.get("sourceTimeOriginSec", 0.0))
        except (TypeError, ValueError, OverflowError):
            return {**source_payload, "frames": []}
        if not math.isfinite(source_origin):
            return {**source_payload, "frames": []}
        source_times = [source_origin + value for value in source_times]
    start, end = source_times[0], source_times[-1]
    source_frames = source_payload.get("frames", [])
    timestamped_frames = []
    for index, frame in enumerate(source_frames):
        if not isinstance(frame, dict):
            continue
        try:
            source_time = float(frame.get("sourceTimeSec", -math.inf))
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(source_time):
            timestamped_frames.append((source_time, index, frame))
    selected = [row for row in timestamped_frames if start <= row[0] <= end]
    boundary_evidence = []
    if include_adjacent_boundary_evidence and timestamped_frames:
        ordered = sorted(timestamped_frames, key=lambda row: (row[0], row[1]))
        source_deltas = [right[0] - left[0] for left, right in zip(ordered, ordered[1:])
                         if right[0] > left[0]]
        source_step = statistics.median(source_deltas) if source_deltas else 0.0
        motion_deltas = []
        for left, right in zip(frames, frames[1:]):
            try:
                delta = float(right.get("timeSec")) - float(left.get("timeSec"))
            except (AttributeError, TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(delta) and delta > 0.0:
                motion_deltas.append(delta)
        fit_step = statistics.median(motion_deltas) if motion_deltas else 0.0
        tolerance = max(0.5 * source_step, 0.5 * fit_step, 1e-6)
        before = [row for row in ordered if row[0] < start]
        after = [row for row in ordered if row[0] > end]
        if before and start - before[-1][0] <= tolerance + 1e-9:
            boundary_evidence.append(before[-1])
        if after and after[0][0] - end <= tolerance + 1e-9:
            boundary_evidence.append(after[0])
    combined = sorted(selected + boundary_evidence, key=lambda row: row[1])
    selected_reference = {
        **source_payload,
        "sourceTimeOriginSec": start - float(frames[0].get("timeSec", 0.0)),
        "frames": [row[2] for row in combined],
    }
    if include_adjacent_boundary_evidence:
        selected_reference["boundaryEvidenceSourceTimesSec"] = [
            row[0] for row in boundary_evidence
        ]
    return selected_reference


def source_comparison_time(source_payload, motion_frame):
    """Return a motion frame's time on the selected native source timeline.

    This is for source-observation lookups only. It does not alter the frame's
    playback time or the clip timeline used by temporal processing.
    """
    mapped_source_is_required = isinstance(source_payload, dict) and isinstance(
        source_payload.get("_sourceTimelineMappingApplied"), dict
    )
    try:
        if isinstance(motion_frame, dict):
            source_time_value = motion_frame.get("sourceTimeSec")
        else:
            source_time_value = getattr(motion_frame, "source_time_sec", None)
        source_time = float(source_time_value)
        origin = float(source_payload.get("sourceTimeOriginSec", 0.0))
    except (AttributeError, TypeError, ValueError, OverflowError):
        if mapped_source_is_required:
            return math.inf
        if isinstance(motion_frame, dict):
            return float(motion_frame.get("timeSec", 0.0))
        return float(getattr(motion_frame, "time_sec", 0.0))
    if not math.isfinite(source_time) or not math.isfinite(origin):
        if mapped_source_is_required:
            return math.inf
        if isinstance(motion_frame, dict):
            return float(motion_frame.get("timeSec", 0.0))
        return float(getattr(motion_frame, "time_sec", 0.0))
    return source_time - origin
