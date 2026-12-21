"""Resolve selected frame lineage and contact times against the source clock."""
from __future__ import annotations

import numpy as np
from typing import Any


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
