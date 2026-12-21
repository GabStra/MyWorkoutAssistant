"""Canonical solver and source digests, sampled rig payloads and mirrored coordinates."""
from __future__ import annotations

import hashlib
import json
import math
import numpy as np
from copy import deepcopy
from scipy.spatial.transform import Rotation
from .rig_interpolation import INTERPOLATION
from .sequence_geometry import pose_digest


def exact_mirrored_arm_coordinates(fixed_rig, execution):
    """Construct mirrored local trajectories without changing the rig or body."""
    coordinates = np.asarray(fixed_rig['coordinates'], dtype=float).copy()
    if execution.get('arms') != 'mirrored':
        return coordinates
    names = fixed_rig['jointNames']
    slots = {name: index for index, name in enumerate(fixed_rig['rotationJointNames'])}
    offsets = np.asarray(fixed_rig['offsets'], dtype=float)
    parents = fixed_rig['parents']
    left_collar, right_collar = (names.index(side + '_collar') for side in ('left', 'right'))
    if (parents[left_collar] != parents[right_collar]
            or any(side + '_collar' in slots for side in ('left', 'right'))):
        raise ValueError('Mirrored arms require a shared fixed collar parent')
    normal = offsets[right_collar] - offsets[left_collar]
    width = np.linalg.norm(normal)
    if not np.isfinite(width) or width <= 1e-9:
        raise ValueError('Mirrored arms require distinct collar anchors')
    normal /= width
    collar_reflection = np.eye(3) - 2. * np.outer(normal, normal)
    local_reflection = np.diag([-1., 1., 1.])
    for part, parent_part in (('shoulder', 'collar'), ('elbow', 'shoulder'),
                              ('wrist', 'elbow'), ('hand', 'wrist')):
        left, right = (names.index(side + '_' + part) for side in ('left', 'right'))
        if (any(parents[joint] != names.index(side + '_' + parent_part)
                for joint, side in ((left, 'left'), (right, 'right')))
                or not np.array_equal(offsets[left], offsets[right])
                or not np.array_equal(offsets[left, [0, 2]], [0., 0.])):
            raise ValueError('Mirrored arm rotations require equal local-Y chain offsets')
        left_slot, right_slot = slots['left_' + part], slots['right_' + part]
        left_slice = slice(3 + 3 * left_slot, 6 + 3 * left_slot)
        right_slice = slice(3 + 3 * right_slot, 6 + 3 * right_slot)
        left_rotation = Rotation.from_rotvec(coordinates[:, left_slice])
        right_matrix = Rotation.from_rotvec(coordinates[:, right_slice]).as_matrix()
        reflection = collar_reflection if part == 'shoulder' else local_reflection
        right_in_left = Rotation.from_matrix(reflection @ right_matrix @ local_reflection)
        # One SO(3) midpoint retains coherent axial twist and commutes with playback.
        midpoint = left_rotation * Rotation.from_rotvec(
            .5 * (left_rotation.inv() * right_in_left).as_rotvec())
        coordinates[:, left_slice] = midpoint.as_rotvec()
        coordinates[:, right_slice] = Rotation.from_matrix(
            reflection @ midpoint.as_matrix() @ local_reflection).as_rotvec()
    return coordinates


def exact_mirrored_arm_coordinate_jacobian(fixed_rig, execution):
    """Sparse derivative of the same frame-local SO(3) arm constructor."""
    from scipy.sparse import coo_matrix, eye
    values = np.asarray(fixed_rig['coordinates'], dtype=float)
    if execution.get('arms') != 'mirrored':
        return eye(values.size, format='csr')
    slots = {name: index for index, name in enumerate(fixed_rig['rotationJointNames'])}
    blocks = [np.concatenate([np.arange(3+3*slots[side+'_'+part], 6+3*slots[side+'_'+part])
                              for side in ('left', 'right')])
              for part in ('shoulder', 'elbow', 'wrist', 'hand')]
    columns = np.stack(blocks)
    # These six colors are independent across frames and arm parts. The
    # central-difference step follows SciPy's three-point precision policy.
    steps = np.cbrt(np.finfo(float).eps) * np.maximum(1., np.abs(values[:, columns]))
    derivatives = np.empty((len(values), len(blocks), 6, 6))
    for color in range(6):
        plus, minus = values.copy(), values.copy()
        plus[:, columns[:, color]] += steps[:, :, color]
        minus[:, columns[:, color]] -= steps[:, :, color]
        positive = exact_mirrored_arm_coordinates({**fixed_rig, 'coordinates': plus}, execution)
        negative = exact_mirrored_arm_coordinates({**fixed_rig, 'coordinates': minus}, execution)
        derivatives[:, :, :, color] = ((positive[:, columns]-negative[:, columns])
                                       / (2.*steps[:, :, color, None]))
    indices = np.arange(values.size).reshape(values.shape)
    owned = columns.ravel()
    passthrough = np.delete(indices, owned, axis=1).ravel()
    rows, cols, data = [passthrough], [passthrough], [np.ones(len(passthrough))]
    for part, block in enumerate(blocks):
        selected = indices[:, block]
        rows.append(np.broadcast_to(selected[:, :, None], (len(values), 6, 6)).ravel())
        cols.append(np.broadcast_to(selected[:, None, :], (len(values), 6, 6)).ravel())
        data.append(derivatives[:, part].ravel())
    return coo_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                      shape=(values.size, values.size)).tocsr()


def invalidate_changed_controlled_motion_receipt(payload):
    """Keep the original proof as provenance, not as proof for edited geometry."""
    report = payload.get('controlledMotionFit')
    if not isinstance(report, dict) or report.get('applied') is not True:
        return payload
    current_digest = pose_digest(payload)
    if (report.get('outputPoseDigest') == current_digest
            and _immutable_output_binding_matches(payload, report)):
        return payload
    return {
        **payload,
        'controlledMotionFit': {
            'applied': False,
            'strategy': report.get('strategy'),
            'reason': 'post_fit_pose_requires_validation',
            'unvalidatedPoseDigest': current_digest,
            'upstreamFitReceipt': deepcopy(report),
        },
    }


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
        from .native_foot_geometry import validated_native_foot_geometry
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


def _sampling_payload(rig, coordinates):
    result = {
        'jointNames': list(rig.names),
        'parents': rig.parents,
        'order': rig.order,
        'offsets': rig.offsets,
        'rotationJointNames': [rig.names[j] for j in rig.active],
        'interpolation': INTERPOLATION,
        'coordinates': np.asarray(coordinates, dtype=float),
    }
    if getattr(rig, 'native_foot_geometry_for_sampling', None) is not None:
        result['_nativeFootGeometryForSampling'] = rig.native_foot_geometry_for_sampling
        result['_nativeFootScaleForSampling'] = rig.native_foot_scale_for_sampling
    material_frames = getattr(rig, 'material_frames', None)
    if material_frames is not None:
        # Material frames describe the complete rig clock. Local failing-interval
        # probes sample a 2-frame slice and cannot carry that clock; attaching it
        # would raise inside material_axes instead of returning the joint probe.
        reference = (material_frames.get('referenceCoordinates')
                     if isinstance(material_frames, dict) else None)
        if reference is not None and len(reference) == len(np.asarray(coordinates)):
            result['materialFrames'] = material_frames
    return result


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
                    from .artifact_state import _has_complete_bounded_lineage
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


def joint_dependencies(rig, names):
    return np.max(rig.dependencies[[rig.names.index(name)*3 for name in names]],axis=0)


def canonical_solver_input_digest(payload):
    """Canonical digest of the exact payload handed to the solver.

    The producer/capture boundary recomputes this from the actual solver input
    so a report cannot be bound to a different, merely asserted, digest string.
    """
    if not isinstance(payload, dict):
        return None
    try:
        encoded = json.dumps(
            payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(encoded).hexdigest()


def immutable_fit_output_digest(payload):
    """Hash the validated artifact independently of its report and lineage envelope."""
    return canonical_solver_input_digest({
        key: value for key, value in payload.items()
        if key not in ('controlledMotionFit', 'artifactState')
    })


def _immutable_output_binding_matches(payload, report):
    binding = report.get('immutableValidationBinding')
    if binding is None:
        return report.get('validationOnly') is not True
    return (
        isinstance(binding, dict)
        and _solver_digest_text(binding.get('artifactDigest'))
        and binding['artifactDigest'] == immutable_fit_output_digest(payload)
    )


def _solver_digest_text(value):
    return bool(
        isinstance(value, str)
        and len(value) == 64
        and all(character in '0123456789abcdef' for character in value.lower())
    )
