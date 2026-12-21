"""Choose observed repetition boundaries before attempting cyclic fitting.

Selection never synthesizes a bridge, fades a restart, or removes root travel.
The returned intervals are proposals: the fitted playback must still pass all
anatomical, contact, motion-preservation and seam checks.
"""
from copy import deepcopy

import numpy as np
from scipy.ndimage import gaussian_filter1d

from exercise_motion_pkg.contact_exposures import contact_frame_bounds
from exercise_motion_pkg.support_contacts import (
    motion_support_contacts, motion_space_support_evidence, vertical_only_contact_mask,
)
from exercise_motion_pkg.anatomy_constraints import body_scale
from exercise_motion_pkg.sequence_geometry import contact_mask, pose_digest
from exercise_motion_pkg.fitting.anatomy.motion_geometry import refresh_motion_bounds
from exercise_motion_pkg.contracts.repetition_phase import complete_repetition


def _zero_phase_velocity(points, fps):
    """Zero-phase velocity shared by ranking and the boundary tangent gate.

    An endpoint tangent is a velocity, so it is estimated with the same
    smoothed derivative :func:`rank_loop_cycles` uses for its direction and
    mismatch checks instead of one adjacent-sample difference. On processed
    coordinates single-frame differences are dominated by the cleanup stage's
    per-frame jitter: the retained Dumbbell Woodchopper clip measured 0.407
    m/s single-frame vs 0.210 m/s smoothed for the same stored motion, while
    its raw stage agreed (0.236 vs 0.214). The unchanged rendered loop-seam
    gate still owns real discontinuity, and a genuine sustained endpoint
    reversal above the limit remains rejected here.
    """
    return np.gradient(gaussian_filter1d(points, max(.5, float(fps)*.04), axis=0),
                       axis=0) * fps


def _boundary_motion_metrics(points, *, fps, scale):
    from exercise_motion_pkg.loop_seam import seam_quality_metrics, MAX_RANKED_SOURCE_WRAP_RATIO
    seam = seam_quality_metrics(points, fps=fps, scale=scale)
    wrap_ratio = max(
        seam['seamStepExcessMeters'] / seam['seamStepExcessLimitMeters'],
        seam['seamVelocityMismatchMetersPerSecond'] / seam['seamVelocityMismatchLimitMetersPerSecond'],
    )
    velocity = _zero_phase_velocity(points, fps)
    mismatch = float(np.max(np.linalg.norm(velocity[0] - velocity[-1], axis=-1)))
    # A wrap step cannot match both observed tangents within the seam limit
    # when their separation exceeds twice that limit (triangle inequality).
    limit = 2 * seam['seamVelocityMismatchLimitMetersPerSecond']
    reasons = []
    if wrap_ratio > MAX_RANKED_SOURCE_WRAP_RATIO:
        reasons.append('source_support_wrap_unrepairable')
    if mismatch > limit:
        reasons.append('source_boundary_tangents_incompatible')
    return {'passed': not reasons, 'rejectionReasons': reasons,
            'failureOwner': 'source' if reasons else None,
            'sourceSupportWrapOverLimitRatio': float(wrap_ratio),
            'maximumEndpointVelocityDifferenceMetersPerSecond': mismatch,
            'endpointVelocityDifferenceLimitMetersPerSecond': float(limit)}


def support_wrap_only_failure(boundary):
    return (not boundary.get('passed')
            and boundary.get('rejectionReasons') == ['source_support_wrap_unrepairable'])


def source_support_boundary_deferable(boundary):
    reasons = boundary.get('rejectionReasons') or []
    return (not boundary.get('passed') and bool(reasons)
            and boundary.get('failureOwner', 'source') == 'source'
            and set(reasons).issubset({
                'source_support_wrap_unrepairable',
                'source_boundary_tangents_incompatible',
            }))


SOURCE_CYCLE_DRIFT_REPAIR_POLICY = 'cyclic_global_horizontal_drift_ramp_v2'
# A loop whose source support is *tangentially* planted may carry a small
# reconstructed world drift. Only a bounded, coherent, linear-in-time
# translation observed on those planted anchors is removed; larger, non-rigid,
# nonlinear or ambiguous residuals stay owned by selection/fitting instead of
# being silently absorbed here.
SOURCE_CYCLE_DRIFT_REPAIR_MAX_TRANSLATION_BODY_RATIO = .05
SOURCE_CYCLE_DRIFT_REPAIR_MAX_MOVING_RANGE_CHANGE_RATIO = .10
# Height-only (``verticalOnly``) contacts constrain the floor normal and say
# nothing about horizontal stationarity, so they never count as a plant here.
# A repair needs continuous tangential pin evidence across the whole cycle.
SOURCE_CYCLE_DRIFT_REPAIR_MIN_SUPPORT_COVERAGE_RATIO = .95
# Every planted anchor must share the same translation; a mean over unrelated
# body joints would erase real root travel instead of removing drift.
SOURCE_CYCLE_DRIFT_REPAIR_MAX_ANCHOR_DISAGREEMENT_BODY_RATIO = .01
# The observed anchor displacement must already be linear in time. A ramp fitted
# to nonlinear motion would inject movement the source never showed.
SOURCE_CYCLE_DRIFT_REPAIR_MAX_LINEAR_RESIDUAL_BODY_RATIO = .01


def _source_planted_support_indices(names, contacts):
    """Return distal joints with continuous *tangential* plant evidence."""
    if contacts is None or not len(contacts):
        return []
    coverage = np.mean(contacts, axis=0)
    return [
        index for index, name in enumerate(names)
        if name.endswith(('foot', 'ankle', 'toe'))
        and float(coverage[index]) >= SOURCE_CYCLE_DRIFT_REPAIR_MIN_SUPPORT_COVERAGE_RATIO
    ]


def _planted_anchor_drift(points, planted, scale):
    """Measure the horizontal drift observed *on the planted anchors*.

    ``correction`` is the opposite of the anchors' mean endpoint step, so adding
    ``ramp * correction`` returns the tail to the first sample. The residuals
    reject anchors that disagree between themselves (non-rigid seam) or whose
    path is not linear in time (a ramp would invent motion).
    """
    count = len(points)
    ramp = np.arange(count, dtype=float) / max(count - 1, 1)
    anchor_track = (points[:, planted] - points[0, planted]).copy()
    anchor_track[:, :, 1] = 0.
    endpoint_step = anchor_track[-1]
    mean_step = endpoint_step.mean(axis=0)
    disagreement = float(np.max(
        np.linalg.norm(endpoint_step - mean_step, axis=-1), initial=0.))
    linear_residual = float(np.max(np.linalg.norm(
        anchor_track - ramp[:, None, None]*endpoint_step[None, :, :], axis=-1),
        initial=0.))
    return {
        'correction': -mean_step,
        'disagreementMeters': disagreement,
        'linearResidualMeters': linear_residual,
        'anchorStepsMeters': endpoint_step.tolist(),
        'anchorDisagreementBodyRatio': disagreement/scale if scale else None,
        'anchorLinearResidualBodyRatio': linear_residual/scale if scale else None,
    }


def _translated_reference(reference, shift):
    """Translate a per-joint reference rigidly, preserving its own offsets."""
    translated = {}
    for name, value in reference.items():
        try:
            point = np.asarray(value, dtype=float)
        except (TypeError, ValueError):
            translated[name] = deepcopy(value)
            continue
        translated[name] = (point + shift).tolist() if point.shape == (3,) else deepcopy(value)
    return translated


def _moving_range_change_ratio(points, repaired, names):
    """Largest world-span change among joints with real excursion."""
    scale = body_scale(points, names)
    original_span = np.linalg.norm(np.ptp(points, axis=0), axis=-1)
    repaired_span = np.linalg.norm(np.ptp(repaired, axis=0), axis=-1)
    moving = original_span > .1 * scale
    if not moving.any():
        return 0.
    return float(np.max(np.abs(repaired_span[moving] - original_span[moving])
                        / np.maximum(original_span[moving], 1e-9)))


def repair_source_cycle_drift(payload, *, boundary=None, support_aware=False):
    """Close a selected source loop's small reconstructed world-drift seam.

    The source video owns whether a repetition exists. When its *tangential*
    support evidence shows a planted distal joint for the whole cycle, a
    residual *global* horizontal step at the wrap is reconstruction drift, not
    athlete travel: the foot cannot both be stationary and move several
    centimetres between two samples of the same repetition. Height-only
    (``verticalOnly``) contacts constrain the floor normal and are never used
    as tangential stationarity evidence.

    The translation is measured on the planted anchors themselves (never on an
    unrelated lower-body mean, which would erase real root travel and can hide
    per-joint disagreement) and is only applied when those anchors already move
    by one rigid, linear-in-time displacement. Relative pose geometry, phases,
    frame timing and contacts are unchanged; every joint (including
    ``sourceJoints`` and the pre-IK reference arrays when present) receives the
    same translation added to its *existing* value, so no articulation or
    contact offset is overwritten or invented.

    The repair is bounded and fail-closed:

    * loop payload with at least five frames and at least one distal joint with
      continuous tangential plant evidence across the cycle;
    * every planted anchor must share one horizontal translation;
    * the observed anchor displacement must already be linear in time;
    * the correction may not exceed a body-scale fraction;
    * moving-joint excursion may change at most a bounded fraction;
    * the *unchanged* source-wrap gate must pass on the repaired payload.

    Returns ``(repaired_payload, evidence)`` or ``(None, refusal_evidence)``.
    """
    names = list(payload.get('jointNames') or [])
    frames = payload.get('frames') or []
    if (not (payload.get('loop') or {}).get('enabled') or payload.get('fixedRig')
            or not names or len(frames) < 5):
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'not_a_selected_source_cycle'}
    try:
        points = np.asarray([[frame['joints'][name] for name in names] for frame in frames],
                            dtype=float)
    except (KeyError, TypeError, ValueError):
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'joints_unavailable'}
    if not np.isfinite(points).all():
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'joints_non_finite'}

    contacts = contact_mask(payload, names, len(frames))
    if contacts is None:
        contacts = np.zeros((len(frames), len(names)), dtype=bool)
    planted = _source_planted_support_indices(names, contacts)
    if not planted:
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'no_planted_source_support',
                      'minimumSupportCoverageRatio': (
                          SOURCE_CYCLE_DRIFT_REPAIR_MIN_SUPPORT_COVERAGE_RATIO),
                      'distalSupportCoverage': {
                          name: float(np.mean(contacts[:, index]))
                          for index, name in enumerate(names)
                          if name.endswith(('foot', 'ankle', 'toe'))}}

    scale = body_scale(points, names)
    drift = _planted_anchor_drift(points, planted, scale)
    correction = drift['correction']
    magnitude = float(np.linalg.norm(correction))
    limit = SOURCE_CYCLE_DRIFT_REPAIR_MAX_TRANSLATION_BODY_RATIO * scale
    if magnitude <= 1e-6:
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'no_horizontal_drift'}
    if magnitude > limit:
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'drift_exceeds_body_scale_limit',
                      'correctionMeters': correction.tolist(),
                      'magnitudeMeters': magnitude,
                      'limitMeters': limit,
                      'plantedSupportJoints': [names[index] for index in planted]}
    # A seam that is not one shared translation across the planted anchors is
    # pose/contact damage, not global drift. Leave it to selection and fitting.
    if drift['disagreementMeters'] > (
            SOURCE_CYCLE_DRIFT_REPAIR_MAX_ANCHOR_DISAGREEMENT_BODY_RATIO * scale):
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'seam_not_a_coherent_translation',
                      'nonRigidResidualMeters': drift['disagreementMeters'],
                      'plantedSupportJoints': [names[index] for index in planted],
                      'anchorStepsMeters': drift['anchorStepsMeters'],
                      'anchorDisagreementBodyRatio': (
                          drift['anchorDisagreementBodyRatio'])}
    # A linear ramp is only valid when the source anchors already moved along
    # it. Nonlinear drift would make the repair invent movement mid-cycle.
    if drift['linearResidualMeters'] > (
            SOURCE_CYCLE_DRIFT_REPAIR_MAX_LINEAR_RESIDUAL_BODY_RATIO * scale):
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'drift_not_linear_in_time',
                      'linearResidualMeters': drift['linearResidualMeters'],
                      'linearResidualBodyRatio': drift['anchorLinearResidualBodyRatio'],
                      'plantedSupportJoints': [names[index] for index in planted]}

    ramp = (np.arange(len(frames), dtype=float) / max(len(frames) - 1, 1))[:, None]
    repaired_points = points + ramp[:, None, :] * correction[None, None, :]
    if _moving_range_change_ratio(points, repaired_points, names) > (
            SOURCE_CYCLE_DRIFT_REPAIR_MAX_MOVING_RANGE_CHANGE_RATIO):
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'moving_range_change_exceeds_limit'}

    repaired = deepcopy(payload)
    for index, frame in enumerate(repaired['frames']):
        frame['joints'] = {
            name: repaired_points[index, joint_index].tolist()
            for joint_index, name in enumerate(names)
        }
        # The export derives every per-joint world array from one rigid
        # transform, so the articulation target, the pre-IK camera placement
        # reference and the controlled-articulation reference are identical to
        # ``joints`` before IK. They must receive the SAME translation, or the
        # placement reference would silently diverge from the corrected pose.
        # Add the shift to each reference's own value so a legitimate reference
        # offset survives instead of being overwritten by the repaired joints.
        shift = ramp[index][0] * correction
        for key in ('sourceJoints', 'cameraPlacementReferenceJoints',
                    'controlledArticulationReferenceJoints',
                    'temporalReferenceJoints'):
            reference = frame.get(key)
            if isinstance(reference, dict):
                frame[key] = _translated_reference(reference, shift)

    original_boundary = boundary or cycle_boundary_motion_metrics(
        payload, support_aware=support_aware)
    repaired_boundary = cycle_boundary_motion_metrics(
        repaired, support_aware=support_aware)
    if repaired_boundary.get('passed') is not True:
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'repaired_payload_still_fails_unchanged_gate',
                      'originalBoundary': original_boundary,
                      'repairedBoundary': repaired_boundary,
                      'correctionMeters': correction.tolist()}
    original_wrap = float((original_boundary or {}).get(
        'sourceSupportWrapOverLimitRatio') or 0.)
    repaired_wrap = float(repaired_boundary.get('sourceSupportWrapOverLimitRatio') or 0.)
    if original_wrap and repaired_wrap >= original_wrap:
        return None, {'applied': False, 'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
                      'reason': 'repair_did_not_improve_wrap',
                      'originalBoundary': original_boundary,
                      'repairedBoundary': repaired_boundary}

    return repaired, {
        'applied': True,
        'policy': SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
        'frameCount': len(frames),
        'plantedSupportJoints': [names[index] for index in planted],
        'supportReferenceJoints': [names[index] for index in planted],
        'correctionMeters': correction.tolist(),
        'magnitudeMeters': magnitude,
        'magnitudeBodyRatio': magnitude / scale if scale else None,
        'bodyScaleMeters': scale,
        'anchorStepsMeters': drift['anchorStepsMeters'],
        'nonRigidResidualMeters': drift['disagreementMeters'],
        'linearResidualMeters': drift['linearResidualMeters'],
        'maxPerFrameTranslationMeters': float(
            np.max(np.linalg.norm(points - repaired_points, axis=-1))),
        'relativeGeometryResidualMeters': float(np.max(np.linalg.norm(
            (points - points[:, planted].mean(axis=1, keepdims=True))
            - (repaired_points - repaired_points[:, planted].mean(axis=1, keepdims=True)),
            axis=-1))),
        'sourceTimingPreserved': True,
        'phasePreserved': True,
        'originalBoundary': original_boundary,
        'repairedBoundary': repaired_boundary,
    }


def confirmed_support_joint_indices(payload, names):
    """Return source-confirmed stationary support anchors, never inferred body parts."""
    from exercise_motion_pkg.surface_binding import evidence_is_complete, support_evidence

    evidence = support_evidence(payload)
    if (not evidence.get('required') or evidence.get('status') != 'confirmed'
            or not evidence_is_complete(evidence, names)):
        return []
    return [names.index(name) for name in evidence.get('stationaryJoints', []) if name in names]


def _contacted_support_joint_indices(contacts, start, stop):
    if stop <= start:
        return []
    return np.flatnonzero(np.any(contacts[start:stop], axis=0)).tolist()


def cycle_boundary_motion_metrics(payload, selection=None, *, support_aware=False):
    """Check actual endpoint edges; verified support can defer source-space seams to fitting."""
    names, frames = payload.get('jointNames', []), payload.get('frames', [])
    start = int((selection or {}).get('startFrame', 0))
    stop = int((selection or {}).get('stopFrameExclusive', len(frames)))
    fps = float(payload.get('fps', 0))
    if (not names or not (0 <= start < stop <= len(frames)) or stop - start < 3
            or not np.isfinite(fps) or fps <= 0):
        return {'passed': False, 'rejectionReasons': ['boundary_motion_unresolved']}
    points = np.asarray([[f['joints'][n] for n in names] for f in frames], dtype=float)
    if not np.isfinite(points).all():
        return {'passed': False, 'rejectionReasons': ['boundary_motion_unresolved']}
    indices = confirmed_support_joint_indices(payload, names) if support_aware else []
    if support_aware and not indices:
        indices = _contacted_support_joint_indices(
            contact_mask(payload, names, len(frames)), start, stop)
    if not indices:
        indices = [i for i, name in enumerate(names)
                   if name == 'pelvis' or name.endswith(('hip', 'knee', 'ankle', 'foot'))]
    if not indices:
        return {'passed': False, 'rejectionReasons': ['boundary_motion_unresolved']}
    return _boundary_motion_metrics(points[start:stop, indices], fps=fps,
                                    scale=body_scale(points, names))


def rank_loop_cycles(payload, *, max_candidates=5, endpoint_correction_ratio=0., diagnostics=None,
                     phase_values=None, allow_repairable_support_wrap=False):
    """Rank matching poses with compatible velocity, support and full excursion.

    End frames are exclusive: the matching endpoint is the first sample of the
    next repetition, not a duplicated pause at the end of this one.

    Opposite endpoint velocity is expected at extreme-to-extreme returns.
    Incomplete windows with opposite phase or whole-body velocity are rejected
    as eccentric/concentric crossings. Complete returns may carry a soft
    whole-body opposite-velocity score penalty, but must have compatible
    support/root boundary tangents. Source wraps above
    MAX_RANKED_SOURCE_WRAP_RATIO on support joints are not proposed.
    Support deferral only ever covers the proven support DOFs themselves:
    unrelated joints (arms, grip, free limbs, head) keep every standard
    source-boundary gate and are never authorized by a pinned stance.
    """
    frames, names = payload['frames'], payload['jointNames']
    count, fps = len(frames), float(payload['fps'])
    if count < 7 or fps <= 0:
        return []
    points = np.asarray([[f['joints'][n] for n in names] for f in frames])
    if not np.isfinite(points).all():
        return []
    contacts = contact_mask(payload, names, count)
    if contacts is None:
        return []
    contacts |= vertical_only_contact_mask(
        motion_space_support_evidence(payload), names, count,
    )
    # Use the same whole-interval support authority as the fitter. Fragmented
    # landmark visibility must not turn a confirmed stationary stance into
    # incompatible endpoint contacts and exclude the actual return cycle.
    from exercise_motion_pkg.surface_binding import evidence_is_complete, support_evidence
    support = support_evidence(payload)
    if (support.get('required') and support.get('status') == 'confirmed'
            and evidence_is_complete(support, names)):
        for name in support['stationaryJoints']:
            contacts[:, names.index(name)] = True
    scale = body_scale(points, names)
    root = names.index('pelvis')
    features = np.concatenate([points[:, root:root+1], points-points[:, root:root+1]], axis=1)
    if phase_values is not None:
        signal = np.asarray(phase_values, dtype=float)
        if signal.shape != (count,) or not np.isfinite(signal).all():
            return []
        # The declared moving/reference relationship owns repetition excursion.
        # Incidental head/foot drift across multiple repetitions is not a range
        # that each single repetition must reproduce. Whole-body endpoint and
        # velocity feasibility below still use every joint.
        features = signal[:, None, None]
    full_range = np.linalg.norm(np.ptp(features, axis=0), axis=-1)
    moving = full_range > .1*scale
    if not moving.any():
        return []  # A held pose is not evidence of a complete repetition.
    velocity = _zero_phase_velocity(points, fps)
    # The principal trajectory is invariant to world rotation. Use the same
    # phase topology as final validation, before spending a fit attempt.
    flattened = features.reshape(count, -1)
    centered = flattened - flattened.mean(axis=0)
    principal = np.linalg.svd(centered, full_matrices=False)[2][0]
    phase_track = gaussian_filter1d(centered @ principal, max(.5, fps*.04))
    phase_velocity = np.gradient(phase_track) * fps
    phase_span = float(np.ptp(phase_track))
    phase_speed_floor = max(.05 * phase_span * fps / max(count - 1, 1), 1e-6)
    minimum_frames = max(6, round(fps*.5))
    counts = {'intervalPairs': 0, 'contactCompatible': 0, 'endpointFeasible': 0,
              'directionCompatible': 0, 'completePhase': 0, 'rangePreserved': 0,
              'wrapFeasible': 0, 'boundaryMotionCompatible': 0}
    if diagnostics is not None:
        diagnostics.update(counts=counts, endpointGapLimitMeters=max(.08, 2*endpoint_correction_ratio)*scale)
    from exercise_motion_pkg.loop_seam import (
        seam_errors, MAX_STEP_EXCESS_BODY_RATIO, MAX_VELOCITY_MISMATCH_BODY_RATIO,
        MAX_RANKED_SOURCE_WRAP_RATIO)
    support_idx = [i for i, name in enumerate(names)
                   if name == 'pelvis' or name.endswith(('hip', 'knee', 'ankle', 'foot'))]
    verified_support_idx = confirmed_support_joint_indices(payload, names)
    complete_proposals = []
    for start in range(count-minimum_frames):
        # The final observed sample can be the return point of a complete
        # cycle. ``stop == count`` is an exclusive bound over every frame; use
        # the last observed frame as its endpoint evidence because no next-
        # cycle sample exists in the clip.
        for stop in range(start+minimum_frames, count + 1):
            counts['intervalPairs'] += 1
            endpoint_index = stop if stop < count else count - 1
            if not np.array_equal(contacts[start], contacts[endpoint_index]):
                continue
            counts['contactCompatible'] += 1
            endpoint_gaps = np.linalg.norm(points[start]-points[endpoint_index], axis=-1)
            jump = float(np.max(endpoint_gaps))
            candidate_support_idx = verified_support_idx or _contacted_support_joint_indices(
                contacts, start, stop)
            endpoint_support_pinned = bool(allow_repairable_support_wrap and candidate_support_idx) and all(
                contacts[frame, index]
                for frame in (start, endpoint_index)
                for index in candidate_support_idx
            )
            # Bounded fit feasibility, not permission to accept a final seam.
            # Support deferral may only exempt the proven support DOFs that
            # support initialization actually re-anchors. Unrelated joints
            # keep the standard endpoint-gap gate even under a pinned stance.
            gap_limit = max(.08, 2*endpoint_correction_ratio)*scale
            unrelated_idx = []
            if endpoint_support_pinned:
                unrelated_mask = np.ones(len(names), dtype=bool)
                unrelated_mask[candidate_support_idx] = False
                unrelated_idx = np.flatnonzero(unrelated_mask).tolist()
                if unrelated_idx and float(np.max(endpoint_gaps[unrelated_idx])) > gap_limit:
                    continue
            elif jump > gap_limit:
                continue
            counts['endpointFeasible'] += 1
            phase_window = phase_track[start:stop]
            if stop < count:
                phase_for_complete = np.concatenate([phase_window, phase_track[stop:stop + 1]])
            else:
                phase_for_complete = np.concatenate([phase_window, phase_track[start:start + 1]])
            complete, _ = complete_repetition(phase_for_complete.tolist())
            # Extreme-to-extreme returns reverse phase velocity at the apex by
            # construction. Hard-reject opposite motion only for incomplete
            # windows (eccentric/concentric pose crossings and half-reps).
            phase_left = float(phase_velocity[start])
            phase_right = float(phase_velocity[endpoint_index])
            phase_opposite = (abs(phase_left) > phase_speed_floor
                              and abs(phase_right) > phase_speed_floor
                              and phase_left * phase_right < 0)
            left, right = velocity[start].ravel(), velocity[endpoint_index].ravel()
            magnitude = np.linalg.norm(left)*np.linalg.norm(right)
            body_opposite = bool(magnitude > (.05*scale)**2 and np.dot(left, right) < 0)
            if not complete and (phase_opposite or body_opposite):
                continue
            counts['directionCompatible'] += 1
            if not complete:
                continue
            counts['completePhase'] += 1
            mismatch = float(np.sqrt(np.mean((left-right)**2)))
            # Prefer intervals whose source wrap already looks playback-feasible.
            # Hard-reject uses support/lower-body joints so incidental head drift
            # cannot empty otherwise-valid geometric proposals.
            _, excess, increments = seam_errors(points[start:stop])
            seam_indices = candidate_support_idx if endpoint_support_pinned else support_idx
            support_points = points[start:stop][:, seam_indices] if seam_indices else points[start:stop]
            step_ratio = float(np.max(excess, initial=0.)) / max(
                MAX_STEP_EXCESS_BODY_RATIO * scale, 1e-9)
            vel_ratio = (
                float(np.max(np.linalg.norm(increments, axis=-1), initial=0.)) * fps
                / max(MAX_VELOCITY_MISMATCH_BODY_RATIO * scale, 1e-9))
            wrap_ratio = max(step_ratio, vel_ratio)
            boundary = _boundary_motion_metrics(support_points, fps=fps, scale=scale)
            repairable_wrap = endpoint_support_pinned
            # The deferral is DOF-scoped: only failures living on the proven
            # support joints can be deferred to support initialization. Every
            # other joint keeps its own never-deferrable wrap and tangent
            # authority, so a pinned stance can authorize no unrelated arm,
            # grip, free-limb or head discontinuity.
            unrelated_boundary = (
                _boundary_motion_metrics(points[start:stop][:, unrelated_idx],
                                         fps=fps, scale=scale)
                if repairable_wrap and unrelated_idx else None)
            if ((boundary['sourceSupportWrapOverLimitRatio'] > MAX_RANKED_SOURCE_WRAP_RATIO
                    and not repairable_wrap)
                    or (unrelated_boundary is not None
                        and unrelated_boundary['sourceSupportWrapOverLimitRatio']
                        > MAX_RANKED_SOURCE_WRAP_RATIO)):
                continue
            counts['wrapFeasible'] += 1
            rejected_boundary = None
            if not boundary['passed'] and not (
                    repairable_wrap and source_support_boundary_deferable(boundary)):
                rejected_boundary = boundary
            elif unrelated_boundary is not None and not unrelated_boundary['passed']:
                rejected_boundary = unrelated_boundary
            if rejected_boundary is not None:
                if diagnostics is not None:
                    previous = diagnostics.get('boundaryMotion')
                    if (previous is None
                            or rejected_boundary['maximumEndpointVelocityDifferenceMetersPerSecond']
                            < previous['maximumEndpointVelocityDifferenceMetersPerSecond']):
                        diagnostics['boundaryMotion'] = rejected_boundary
                continue
            counts['boundaryMotionCompatible'] += 1
            # Whole-body opposite velocity is advisory on complete returns.
            score = (wrap_ratio + 0.2 * (jump / scale) + 0.05 * (mismatch / scale)
                     + (0.25 if body_opposite else 0.)
                     + .01 * (1 - (stop - start) / count))
            retained = np.linalg.norm(np.ptp(features[start:stop], axis=0), axis=-1)
            complete_proposals.append(
                (score, start, stop, jump, mismatch, wrap_ratio, repairable_wrap,
                 bool(boundary['passed']), retained))
    # Whole-clip feature range includes multi-rep drift. A single observed cycle
    # must preserve one-repetition excursion, not incidental drift across the
    # entire source window (same intent as the phase_values path above).
    if complete_proposals:
        cycle_range = np.max([retained for *_, retained in complete_proposals], axis=0)
        moving_cycle = cycle_range > .1 * scale
    else:
        cycle_range = full_range
        moving_cycle = moving
    # A collection of nearly still windows is not a reference repetition.
    # Fall back to the observed excursion before filtering, not just when
    # reporting the ratio; otherwise tiny pauses consume every proposal slot.
    range_basis = cycle_range if moving_cycle.any() else full_range
    moving_basis = moving_cycle if moving_cycle.any() else moving
    accepted = []
    for (score, start, stop, jump, mismatch, wrap_ratio, repairable_wrap,
         boundary_passed, retained) in sorted(complete_proposals):
        if np.any(retained[moving_basis] < .9 * range_basis[moving_basis]):
            continue
        counts['rangePreserved'] += 1
        # Nearby boundary shifts of the same repetition are not useful fit
        # alternatives: they preserve nearly all the same frames and tend to
        # produce the same support/root-travel failure. Deduplicate by interval
        # overlap so candidates separated by just over 100 ms do not consume
        # another expensive controlled-motion solve.
        candidate_length = stop - start
        duplicate_overlap = any(
            (overlap := max(
                0,
                min(stop, candidate['stopFrameExclusive'])
                - max(start, candidate['startFrame']),
            ))
            / max(
                min(
                    candidate_length,
                    candidate['stopFrameExclusive'] - candidate['startFrame'],
                ),
                1,
            )
            >= .9
            for candidate in accepted
        )
        if duplicate_overlap:
            continue
        accepted.append({'startFrame': start, 'stopFrameExclusive': stop,
                         'score': score, 'endpointGapMeters': jump,
                         'velocityMismatchRmsMetersPerSecond': mismatch,
                         'sourceWrapOverLimitRatio': wrap_ratio,
                         'sourceWrapDeferredToSupportInitialization': bool(
                              repairable_wrap and (
                                  jump > max(.08, 2*endpoint_correction_ratio)*scale
                                  or not boundary_passed)),
                         'requiresEndpointCorrection': jump > .08*scale,
                         'minimumRetainedRangeRatio': float(
                             np.min(retained[moving_basis] / np.maximum(range_basis[moving_basis], 1e-12))
                             if moving_basis.any() else 1.)})
        if len(accepted) >= max_candidates:
            break
    if diagnostics is not None and counts['boundaryMotionCompatible']:
        diagnostics.pop('boundaryMotion', None)
    return accepted


def _cycle_interval_bounds(record, original_count):
    """Return a record's current-clip bounds, or ``None`` when unresolvable.

    A record with no timing hint at all must never fall through to the legacy
    full-range default: that would silently promote an untimed record to a
    whole-clip contact. ``contact_frame_bounds`` already returns ``(0, -1)`` for
    explicitly unlocatable records, so the only extra case is the absent-timing
    fallback.
    """
    if not isinstance(record, dict):
        return None
    has_timing = (
        ('_fitFrameBounds' in record and record.get('_fitFrameBounds') is not None)
        or any(record.get(key) is not None
               for key in ('startRatio', 'endRatio', 'startFrame', 'endFrame')))
    if not has_timing:
        return None
    try:
        first, last = contact_frame_bounds(record, original_count)
    except (TypeError, ValueError, OverflowError):
        return None
    if last < first:
        return None
    return first, last


def _rebase_independent_foot_record(record, *, start, stop, original_count, count):
    """Carry one side's independently observed ankle evidence onto this clip.

    ``sourceFootSupportEvidence['feet'][side]`` is nested *provenance*, not a
    flat contact. Its ``contactIntervals`` are the independently observed
    stationary-ankle episodes that authorize the emitted ankle-height-only foot
    rows, so deleting the record during cycle selection erases the very
    evidence the fit validates against. Rebase the interval extent onto the
    sliced fit clock while leaving the native source identity (sample indices,
    absolute source times, motion classification) untouched.

    Fail closed: an interval whose bounds cannot be resolved is dropped rather
    than promoted to the whole clip, and a boundary crop smaller than two
    frames cannot carry a stationarity measurement, so it is dropped too. When
    any interval is dropped, a record's whole-clip ``continuousSupport`` claim
    is withdrawn so it cannot synthesize an uncorroborated cycle-wide pin.
    """
    if not isinstance(record, dict):
        return record
    intervals = record.get('contactIntervals')
    if not isinstance(intervals, list):
        # Without an interval list the record can only be a whole-clip claim,
        # which a different time window cannot inherit.
        return {**record, 'continuousSupport': False} if record.get('continuousSupport') else record
    rebased = []
    dropped = False
    for interval in intervals:
        bounds = _cycle_interval_bounds(interval, original_count)
        if bounds is None:
            dropped = True
            continue
        first, last = bounds
        clipped_first, clipped_last = max(first, start), min(last, stop - 1)
        if clipped_first > clipped_last:
            dropped = True
            continue
        local_first, local_last = clipped_first - start, clipped_last - start
        cropped = (clipped_first, clipped_last) != (first, last)
        if cropped and local_last - local_first + 1 < 2:
            dropped = True
            continue
        item = {
            **interval,
            'startFrame': local_first,
            'endFrame': local_last,
            'startRatio': local_first / max(count - 1, 1),
            'endRatio': local_last / max(count - 1, 1),
            # Fit-clock extent for raw consumers of ``contact_frame_bounds``.
            # Native ratios above this record are *not* rewritten elsewhere:
            # ``_fit_patch_contact_runs`` keeps reading the flat contact's
            # native ratios for anchor identity.
            '_fitFrameBounds': [local_first, local_last],
            '_fitFrameCount': count,
        }
        if cropped:
            item['_cycleIntervalCropped'] = True
            item.setdefault('_sourceIntervalFrameBounds', [int(first), int(last)])
        rebased.append(item)
    covered = np.zeros(count, dtype=bool)
    stationary = np.zeros(count, dtype=bool)
    for interval in rebased:
        first, last = interval['_fitFrameBounds']
        covered[first:last + 1] = True
        if str(interval.get('contactMotion') or '').casefold() == 'stationary':
            stationary[first:last + 1] = True
    result = {
        **record,
        'contactIntervals': rebased,
        'temporalContactCoverageRatio': float(np.mean(covered)) if count else 0.,
        # A cycle-wide continuous-support pin survives only when the original
        # observation proved it and every retained frame stays stationary.
        'continuousSupport': bool(record.get('continuousSupport')) and bool(stationary.all()),
    }
    if dropped:
        result['_cycleIntervalsDropped'] = True
    return result


def slice_loop_cycle(payload, selection, *, repair_drift=True):
    """Slice a proposal while preserving source timing and contact provenance."""
    start, stop = selection['startFrame'], selection['stopFrameExclusive']
    original_count = len(payload['frames'])
    if not 0 <= start < stop <= original_count or stop-start < 7:
        raise ValueError('Invalid cycle interval')
    if payload.get('fixedRig'):
        raise ValueError('Select a source cycle before fitting its fixed rig')
    result = deepcopy(payload)
    fps, count = float(payload['fps']), stop-start
    result['frames'] = result['frames'][start:stop]
    for index, frame in enumerate(result['frames']):
        frame.setdefault('cycleSourceTimeSec', frame['timeSec'])
        frame.setdefault('cycleSourceFrameIndex', start+index)
        frame['frameIndex'] = index
        frame['timeSec'] = index/fps
    evidence = deepcopy(payload.get('sourceFootSupportEvidence') or {})
    identity = start == 0 and stop == original_count

    def clipped_contacts(records):
        contacts = []
        for contact in records:
            if isinstance(contact, dict) and contact.get('supportKind') == 'observed_foot_patch':
                # Native ratios are not current-clip ratios (especially after
                # a second crop). Only the source-clock mapper may localize
                # them; do not prune or manufacture bounds from clip length.
                contacts.append(contact)
                continue
            bounds = _cycle_interval_bounds(contact, original_count)
            if bounds is None:
                continue
            first, last = max(bounds[0], start), min(bounds[1], stop-1)
            if first > last:
                continue
            local_first, local_last = first-start, last-start
            contacts.append({**contact, 'startFrame': local_first, 'endFrame': local_last,
                             'startRatio': local_first/(count-1), 'endRatio': local_last/(count-1),
                             '_fitFrameBounds': [local_first, local_last], '_fitFrameCount': count})
        return contacts

    # Nested feet remain provenance and may generate legacy continuous support
    # at consumption time. Flattening them here as well would duplicate it.
    # Keep footPatchEvidence native and internally aligned: states, rays,
    # heel observations, timestamps and patch contacts are one source-clock
    # record. The fit-time mapper selects the cycle rows without rewriting it.
    # Normalize the two flat interval lists into ``contacts`` so legacy fields
    # cannot retain unsliced duplicate intervals.
    feet = evidence.get('feet')
    if not identity:
        evidence['contacts'] = clipped_contacts(
            list(evidence.get('contacts') or []) + list(evidence.get('supportContacts') or []))
        if 'footContactCandidates' in evidence:
            evidence['footContactCandidates'] = clipped_contacts(evidence['footContactCandidates'])
        if isinstance(feet, dict):
            evidence['feet'] = {
                side: _rebase_independent_foot_record(
                    record, start=start, stop=stop,
                    original_count=original_count, count=count)
                for side, record in feet.items()}
        evidence.pop('supportContacts', None)
    # A full-interval selection carries the original source-audited evidence.
    result['sourceFootSupportEvidence'] = evidence
    result['frameCount'] = count
    result['totalFrames'] = count
    result['durationSec'] = count/fps
    result['loop'] = {'enabled': True, 'startFrame': 0, 'endFrame': count-1,
                      'durationSec': count/fps, 'transition': 'continuous',
                      'label': 'Observed repetition'}
    result['loopCycleSelection'] = {**selection, 'inputPoseDigest': pose_digest(payload),
                                    'inputFrameCount': original_count,
                                    'sourceStartTimeSec': payload['frames'][start]['timeSec'],
                                    'sourceStopTimeSec': payload['frames'][stop-1]['timeSec']+1/fps}
    if repair_drift:
        # A selected source cycle whose only endpoint defect is a coherent
        # world-horizontal step on planted support is reconstruction drift, not
        # athlete travel. The repair is bounded and re-gated by the unchanged
        # source-wrap checks, so loops that already pass are byte-identical.
        boundary = cycle_boundary_motion_metrics(result)
        if support_wrap_only_failure(boundary):
            try:
                repaired, repair_evidence = repair_source_cycle_drift(result, boundary=boundary)
            except (KeyError, TypeError, ValueError, IndexError):
                repaired, repair_evidence = None, None
            if repaired is not None:
                result = repaired
                result['sourceCycleDriftRepair'] = repair_evidence
    result.pop('controlledMotionFit', None)
    result.pop('sequenceStabilization', None)
    refresh_motion_bounds(result)
    return result
