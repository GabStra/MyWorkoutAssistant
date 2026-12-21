"""Canonical source evidence and interval selection for fixed-rig fits."""
from __future__ import annotations

import hashlib
import json
import math

import numpy as np

from ...contracts.bounded_lineage import _has_complete_bounded_lineage
from ...native_foot_geometry import validated_native_foot_geometry


def controlled_motion_fit_source_evidence(payload):
    """Return source and support inputs that can change fit constraints or acceptance."""
    frames = payload.get('frames') or []
    source_support_evidence = payload.get('sourceFootSupportEvidence')
    # Derived contact views depend on the active fitting scope. Source identity
    # binds their canonical inputs; independent geometry gates validate the view.
    selected_interval = _fit_source_interval_selection(payload)
    if (
        not selected_interval.get('available')
        and not _fit_payload_declares_source_interval(payload)
    ):
        selected_interval = _materialized_fit_source_interval(payload)
    selected_interval_evidence = _canonical_fit_source_interval_evidence(
        selected_interval,
        fps=payload.get('fps'),
    )
    source_frame_provenance = [
        {
            key: frame[key]
            for key in ('sourceFrameIndex', 'sourceTimeSec', 'cycleSourceFrameIndex',
                        'cycleSourceTimeSec', 'syntheticLoopBridge')
            if key in frame
        }
        for frame in frames
        if isinstance(frame, dict)
    ]
    source_articulation_references = [
        {
            key: frame[key]
            for key in ('sourceJoints', 'controlledArticulationReferenceJoints')
            if key in frame
        }
        if isinstance(frame, dict)
        else None
        for frame in frames
    ]
    evidence = {
        'sourcePoseCameraReference': payload.get('sourcePoseCameraReference'),
        'sourcePoseReference': payload.get('sourcePoseReference'),
        # The selected interval can be stored in legacy loopCycleSelection
        # while fitting and then moved into artifactState lineage after the fit.
        # Bind its meaning and bounds, not that storage representation.
        'selectedSourceInterval': selected_interval_evidence,
        'observedCycleProposals': payload.get('observedCycleProposals'),
        'sourceCyclePreflight': payload.get('sourceCyclePreflight'),
        'sourceFrameProvenance': source_frame_provenance,
    }
    if 'nativeFootGeometry' in payload:
        native = validated_native_foot_geometry(payload.get('nativeFootGeometry'))
        if native is not None:
            evidence['nativeFootGeometry'] = native
    if (payload.get('preReconstructionSourceIntervalAuthority') or {}).get('sourcePairExecutionUnit'):
        evidence['preReconstructionSourceIntervalAuthority'] = payload['preReconstructionSourceIntervalAuthority']
    if any(source_articulation_references):
        evidence['sourceArticulationReferences'] = source_articulation_references
    fit_context = {
        'sourceFootSupportEvidence': source_support_evidence,
        'sourceFootMarkerPrior': payload.get('sourceFootMarkerPrior'),
        'groundContactMode': payload.get('groundContactMode'),
        'renderFloorY': payload.get('renderFloorY'),
        'elevatedSupportSurfaces': payload.get('elevatedSupportSurfaces'),
        'equipmentConstraints': payload.get('equipmentConstraints'),
        'sourceObjectBinding': payload.get('sourceObjectBinding'),
        'inferredSupportTimeline': payload.get('inferredSupportTimeline'),
        'inferredSupportMapping': payload.get('inferredSupportMapping'),
        'inferredSupportModel': payload.get('inferredSupportModel'),
        'footRestPitchRadians': payload.get('footRestPitchRadians'),
        'postBakeForefootContactConstraint': payload.get('postBakeForefootContactConstraint'),
    }
    fit_context = {
        key: value
        for key, value in fit_context.items()
        if value is not None and value != {} and value != []
    }
    if fit_context:
        evidence['fitContext'] = fit_context
    return evidence


def _fit_payload_declares_source_interval(payload):
    if isinstance(payload.get('loopCycleSelection'), dict):
        return True
    state = payload.get('artifactState')
    evidence = state.get('selectionEvidence') if isinstance(state, dict) else None
    return isinstance(evidence, dict) and any(
        isinstance(evidence.get(key), dict)
        for key in ('cycleSelection', 'boundedMovementSelection')
    )


def _materialized_fit_source_interval(payload):
    """Bind the frame range the fit actually saw when no selection is declared."""
    frames = payload.get('frames')
    if not isinstance(frames, list):
        return {'available': False, 'reason': 'fit_source_frames_unavailable'}
    source_frames = [
        frame for frame in frames
        if isinstance(frame, dict) and not bool(frame.get('syntheticLoopBridge'))
    ]
    if not source_frames:
        return {'available': False, 'reason': 'fit_source_frame_provenance_unavailable'}

    source_indices = [frame.get('sourceFrameIndex') for frame in source_frames]
    source_times = [frame.get('sourceTimeSec') for frame in source_frames]
    if (
        any(type(index) is not int for index in source_indices)
        or any(
            isinstance(value, bool)
            or _optional_fit_evidence_float(value) is None
            for value in source_times
        )
        or any(
            right < left
            for left, right in zip(source_indices, source_indices[1:])
        )
    ):
        return {'available': False, 'reason': 'fit_source_interval_provenance_not_contiguous'}

    normalized_times = [_optional_fit_evidence_float(value) for value in source_times]
    if (any(right < left for left, right in zip(normalized_times, normalized_times[1:]))
            or any((right_index == left_index) != (right_time == left_time)
                   for left_index, right_index, left_time, right_time in zip(
                       source_indices, source_indices[1:], normalized_times, normalized_times[1:]))):
        return {'available': False, 'reason': 'fit_source_interval_time_provenance_invalid'}

    loop = payload.get('loop')
    kind = 'cycle' if isinstance(loop, dict) and loop.get('enabled') is True else 'materialized'
    return {
        'available': True,
        'kind': kind,
        'source': 'materialized_frame_provenance',
        'interval': {
            'startFrame': source_indices[0],
            'endFrame': source_indices[-1],
            'startTimeSec': normalized_times[0],
            'endTimeSec': normalized_times[-1],
        },
    }


def _canonical_fit_source_interval_evidence(selection, *, fps):
    """Normalize legacy and artifact-lineage interval records for fit identity."""
    if not isinstance(selection, dict) or selection.get('available') is not True:
        return {
            'available': False,
            'reason': (
                selection.get('reason')
                if isinstance(selection, dict)
                else 'selected_source_interval_unavailable'
            ),
        }

    interval = selection.get('sourceInterval', selection.get('interval'))
    if not isinstance(interval, dict):
        return {'available': False, 'reason': 'selected_source_interval_bounds_missing'}

    start_frame = interval.get('startFrame')
    end_frame = interval.get('endFrame')
    if end_frame is None:
        stop_frame_exclusive = interval.get('stopFrameExclusive')
        if type(stop_frame_exclusive) is int:
            end_frame = stop_frame_exclusive - 1

    start_time = interval.get('startTimeSec', interval.get('sourceStartTimeSec'))
    end_time = interval.get('endTimeSec')
    if end_time is None:
        stop_time_exclusive = _optional_fit_evidence_float(
            interval.get('sourceStopTimeSec')
        )
        resolved_fps = _optional_fit_evidence_float(fps)
        if stop_time_exclusive is not None and resolved_fps is not None and resolved_fps > 0.0:
            end_time = stop_time_exclusive - 1.0 / resolved_fps

    return {
        'available': True,
        'kind': selection.get('kind'),
        'startFrame': start_frame,
        'endFrame': end_frame,
        # Lineage rematerialization can introduce floating-point subtraction
        # noise. Nanosecond identity precision is finer than the microsecond
        # provenance checks and must not invalidate an unchanged interval.
        'startTimeSec': round(float(start_time), 9),
        'endTimeSec': round(float(end_time), 9),
    }


def _optional_fit_evidence_float(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def controlled_motion_fit_source_evidence_digest(payload):
    evidence = controlled_motion_fit_source_evidence(payload)
    encoded = json.dumps(evidence, sort_keys=True, separators=(',', ':'), default=str).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _fit_source_interval_selection(payload):
    """Resolve the selected source interval whose endpoints the fit must retain.

    Internal cycle fitting predates artifact-state metadata and still uses
    ``loopCycleSelection``. Preview baking records its interval in artifact
    lineage instead. Prefer the legacy marker when both exist: it describes
    the exact sub-cycle currently being fitted, while artifact lineage can
    describe its parent selection.
    """
    frames = payload.get('frames') or []
    loop = payload.get('loop') or {}
    legacy = payload.get('loopCycleSelection')
    selection = None
    if isinstance(legacy, dict):
        start = legacy.get('startFrame')
        stop = legacy.get('stopFrameExclusive')
        if (type(start) is int and type(stop) is int and start >= 0 and stop > start
                and len(frames) == stop - start):
            input_count = legacy.get('inputFrameCount')
            if (input_count is None or (type(input_count) is int and stop <= input_count)):
                if not all(isinstance(frame, dict) for frame in frames):
                    return {
                        'available': False,
                        'reason': 'selected_source_interval_legacy_frame_provenance_missing',
                    }
                expected_frame_indices = range(start, stop)
                actual_frame_indices = [frame.get('cycleSourceFrameIndex') for frame in frames]
                if any(type(actual) is not int for actual in actual_frame_indices) or list(
                    expected_frame_indices
                ) != actual_frame_indices:
                    return {
                        'available': False,
                        'reason': 'selected_source_interval_legacy_frame_bounds_mismatch',
                    }
                try:
                    source_times = [float(frame['cycleSourceTimeSec']) for frame in frames]
                    source_start = float(legacy['sourceStartTimeSec'])
                    source_stop = float(legacy['sourceStopTimeSec'])
                    fps = float(payload['fps'])
                except (KeyError, TypeError, ValueError, OverflowError):
                    return {
                        'available': False,
                        'reason': 'selected_source_interval_legacy_time_provenance_missing',
                    }
                if (not np.isfinite(source_times).all()
                        or not np.isfinite([source_start, source_stop, fps]).all()
                        or fps <= 0.
                        or any(right <= left for left, right in zip(source_times, source_times[1:]))):
                    return {
                        'available': False,
                        'reason': 'selected_source_interval_legacy_time_provenance_invalid',
                    }
                if (abs(source_start - source_times[0]) > 1e-6
                        or abs(source_stop - (source_times[-1] + 1. / fps)) > 1e-6
                        or any(time < source_start - 1e-6 or time >= source_stop for time in source_times)):
                    return {
                        'available': False,
                        'reason': 'selected_source_interval_legacy_time_bounds_mismatch',
                    }
                selection = {'kind': 'cycle', 'source': 'loopCycleSelection', 'interval': legacy}
    if selection is None:
        state = payload.get('artifactState')
        evidence = state.get('selectionEvidence') if isinstance(state, dict) else None
        if isinstance(evidence, dict):
            cycle = evidence.get('cycleSelection')
            bounded = evidence.get('boundedMovementSelection')
            if isinstance(cycle, dict) and isinstance(cycle.get('interval'), dict):
                source_interval = cycle.get('sourceInterval')
                if 'sourceInterval' in cycle and not isinstance(source_interval, dict):
                    return {
                        'available': False,
                        'reason': 'selected_source_interval_native_bounds_invalid',
                    }
                selection = {
                    'kind': 'cycle', 'source': 'artifactState.cycleSelection',
                    'interval': cycle['interval'],
                    **({'sourceInterval': source_interval} if source_interval is not None else {}),
                }
            elif isinstance(bounded, dict) and isinstance(bounded.get('interval'), dict):
                source_interval = bounded.get('sourceInterval')
                if 'sourceInterval' in bounded and not isinstance(source_interval, dict):
                    return {
                        'available': False,
                        'reason': 'selected_source_interval_native_bounds_invalid',
                    }
                if isinstance(source_interval, dict):
                    if not _has_complete_bounded_lineage(
                            state.get('history'), evidence):
                        return {
                            'available': False,
                            'reason': 'selected_source_interval_identity_invalid',
                        }
                selection = {
                    'kind': 'bounded_movement', 'source': 'artifactState.boundedMovementSelection',
                    'interval': bounded['interval'],
                    **({'sourceInterval': source_interval}
                       if source_interval is not None else {}),
                }
    if selection is None:
        return {'available': False, 'reason': 'selected_source_interval_unavailable'}

    interval = selection['interval']
    # Artifact cycle selection stores local preview bounds as the selection
    # identity and, when available, a separately verified mapping to native
    # source bounds. Exported MotionFrame sourceFrameIndex/sourceTimeSec are
    # native identities, so compare them only with that native interval. Keep
    # the local interval in the returned record for selection identity/cache
    # semantics and cycle frame-count ownership.
    validation_interval = selection.get('sourceInterval', interval)
    first = next((frame for frame in frames if isinstance(frame, dict)), {})
    last = next((frame for frame in reversed(frames) if isinstance(frame, dict)), {})

    def same_frame_bound(expected, actual):
        return type(expected) is int and type(actual) is int and expected == actual

    def same_time_bound(expected, actual):
        try:
            return (not isinstance(expected, bool) and not isinstance(actual, bool)
                    and np.isfinite(float(expected)) and np.isfinite(float(actual))
                    and abs(float(expected) - float(actual)) <= 1e-6)
        except (TypeError, ValueError, OverflowError):
            return False

    if selection['source'].startswith('artifactState.'):
        # Artifact lineage and the exported source bounds must name the same
        # inclusive frame/time interval. Falling back to actual frame provenance
        # supports older payloads whose loop object omitted these fields.
        checks = (
            ('startFrame', 'sourceStartFrame', first.get('sourceFrameIndex'), same_frame_bound),
            ('endFrame', 'sourceEndFrame', last.get('sourceFrameIndex'), same_frame_bound),
            ('startTimeSec', 'sourceStartTimeSec', first.get('sourceTimeSec'), same_time_bound),
            ('endTimeSec', 'sourceEndTimeSec', last.get('sourceTimeSec'), same_time_bound),
        )
        for interval_key, loop_key, frame_value, matcher in checks:
            expected = validation_interval.get(interval_key)
            loop_value = loop.get(loop_key) if isinstance(loop, dict) else None
            if loop_value is not None and not matcher(expected, loop_value):
                return {'available': False, 'reason': 'selected_source_interval_loop_bounds_mismatch'}
            if frame_value is not None and not matcher(expected, frame_value):
                return {'available': False, 'reason': 'selected_source_interval_frame_bounds_mismatch'}
    else:
        # A legacy selection uses parent-frame indices. Verify its crop size
        # above, and when source bounds are present ensure they still describe
        # the actual exported endpoints.
        for loop_key, frame_key in (
            ('sourceStartFrame', 'sourceFrameIndex'),
            ('sourceEndFrame', 'sourceFrameIndex'),
        ):
            loop_value = loop.get(loop_key) if isinstance(loop, dict) else None
            frame_value = first.get(frame_key) if loop_key == 'sourceStartFrame' else last.get(frame_key)
            if loop_value is not None and not same_frame_bound(loop_value, frame_value):
                return {'available': False, 'reason': 'selected_source_interval_loop_bounds_mismatch'}
        for loop_key, frame in (
            ('sourceStartTimeSec', first),
            ('sourceEndTimeSec', last),
        ):
            loop_value = loop.get(loop_key) if isinstance(loop, dict) else None
            frame_value = frame.get('sourceTimeSec')
            if loop_value is not None and not same_time_bound(loop_value, frame_value):
                return {'available': False, 'reason': 'selected_source_interval_loop_bounds_mismatch'}

    return {
        'available': True,
        'kind': selection['kind'],
        'source': selection['source'],
        'interval': interval,
        **({'sourceInterval': selection['sourceInterval']}
           if isinstance(selection.get('sourceInterval'), dict) else {}),
    }
