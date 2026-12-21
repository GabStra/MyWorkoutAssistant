"""Validate source-foot patch timestamps against the real selected frame clock."""
import numpy as np


def source_foot_patch_clock_failure(payload, evidence=None):
    """Reject malformed declared source-patch clocks before they erase support.

    Foot-patch states and timestamps are native source evidence. A selected
    cycle may change the fit-frame subset, but must not leave those arrays at
    different lengths or make every overlapping real source frame unmap.
    """
    source_evidence = evidence if isinstance(evidence, dict) else (
        payload.get('sourceFootSupportEvidence') or {})
    patch = source_evidence.get('footPatchEvidence') or {}
    if patch.get('available') is not True:
        return None
    if patch.get('sourceTimeBasis') != 'absolute_source_video':
        if (patch.get('sourceTimeBasis') is not None
                or patch.get('sourceTimesSec') is not None):
            return {'reason': 'source_foot_patch_clock_invalid',
                    'detail': 'unsupported_source_time_basis'}
        return None
    native_times = patch.get('sourceTimesSec')
    feet = patch.get('feet') or {}
    if not isinstance(native_times, list) or not native_times:
        return {'reason': 'source_foot_patch_clock_invalid',
                'detail': 'absolute_source_times_missing'}
    state_counts = {
        side: len(record.get('states'))
        for side, record in feet.items()
        if isinstance(record, dict) and isinstance(record.get('states'), list)
    }
    if (not state_counts or any(count != len(native_times)
                                for count in state_counts.values())):
        return {'reason': 'source_foot_patch_clock_invalid',
                'detail': 'state_timestamp_count_mismatch',
                'sourceTimestampCount': len(native_times),
                'stateCountsBySide': state_counts}
    frames = [frame for frame in (payload.get('frames') or [])
              if isinstance(frame, dict)]
    frame_times = [None if frame.get('syntheticLoopBridge')
                   else frame.get('sourceTimeSec') for frame in frames]
    real_times = []
    for value in frame_times:
        try:
            time_value = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(time_value):
            real_times.append(time_value)
    if not real_times:
        return None
    try:
        native_clock = np.asarray(native_times, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return {'reason': 'source_foot_patch_clock_invalid',
                'detail': 'invalid_absolute_source_times'}
    if (not np.isfinite(native_clock).all()
            or np.any(np.diff(native_clock) <= 0.)):
        return {'reason': 'source_foot_patch_clock_invalid',
                'detail': 'nonmonotonic_or_nonfinite_absolute_source_times'}
    from ...support_contacts import mapped_foot_patch_state_indices
    mapped = mapped_foot_patch_state_indices(
        source_evidence,
        frame_times,
        len(frames),
        source_timeline_mapping=(
            (payload.get('sourcePoseCameraReference') or {}).get('sourceTimelineMapping')
            if isinstance(payload.get('sourcePoseCameraReference'), dict)
            else None
        ),
    )
    if real_times and not np.any(mapped >= 0):
        return {'reason': 'source_foot_patch_clock_unmapped',
                'detail': 'real_source_frames_all_unmapped',
                'realSourceFrameCount': len(real_times),
                'sourceTimestampCount': len(native_times),
                'stateCountsBySide': state_counts}
    return None
