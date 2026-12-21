"""Map measured selected-frame times to their verified parent exposures."""
from __future__ import annotations

import numpy as np


_INVALID_SOURCE_TIMELINE_MAPPING = object()


def _source_timeline_mapping_for_payload(payload):
    camera_reference = (payload or {}).get('sourcePoseCameraReference')
    if not isinstance(camera_reference, dict):
        return None
    if 'sourceTimelineMapping' not in camera_reference:
        return None
    mapping = camera_reference.get('sourceTimelineMapping')
    return mapping if isinstance(mapping, dict) else _INVALID_SOURCE_TIMELINE_MAPPING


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
