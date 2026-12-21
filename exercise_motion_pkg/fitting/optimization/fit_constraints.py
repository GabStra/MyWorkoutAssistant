"""Fixed-rig constraints, trajectory solving and fit reuse checks."""
from __future__ import annotations

import math
import numpy as np
from collections import defaultdict
from copy import deepcopy
from scipy.optimize import least_squares
from scipy.optimize._numdiff import approx_derivative, group_columns
from scipy.sparse import csr_matrix, vstack
from scipy.spatial.transform import Rotation
from time import monotonic
from exercise_motion_pkg.fitting.anatomy.fixed_rig import FixedRig
from exercise_motion_pkg.fitting.contacts.native_track_refresh import _refresh_native_foot_contact_tracks
from exercise_motion_pkg.fit_identity import (
    _immutable_output_binding_matches, canonical_solver_input_digest,
    controlled_motion_fit_source_evidence, controlled_motion_fit_source_evidence_digest,
    joint_dependencies,
)
from exercise_motion_pkg.fit_observations import (
    _material_foot_ray_observations, _source_foot_ray_fit_evidence, body_relative_points,
)
from exercise_motion_pkg.fit_projection import (
    KEYFRAME_CONTACT_LIMIT_METERS, SOURCE_SUPPORT_RELATIVE_MAX_RMS_BODY_RATIO,
    SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO, SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_RATIO,
    intentional_open_loop_seam, source_foot_patch_clock_failure,
)
from exercise_motion_pkg.parallel_probe_pool import shared_pool
from exercise_motion_pkg.parallel_tail_jacobian import TailJacobianOverlap
from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, anatomical_structure_residuals
from exercise_motion_pkg.rig_interpolation import INTERPOLATION
from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
from exercise_motion_pkg.fitting.contacts.pose_identity import pose_digest
from exercise_motion_pkg.fitting.contacts.controlled_reuse import (
    CONTROLLED_MOTION_STRATEGY,
    FINALIZATION_WINDOW_MIN_REPAIR_BUDGET_SECONDS,
    ADVISORY_FIT_CHECKS,
    REQUIRED_FIT_CHECKS,
    controlled_fit_processing_incomplete,
    failed_check_names,
    EVIDENCE_TERMINATIONS,
    INCOMPLETE_OPTIMIZER_TERMINATIONS,
    fit_finalization_window_starved,
    can_reuse_controlled_motion,
    trajectory_fit_reuse_proof,
    source_foot_patch_pose_binding_failure,
    controlled_motion_has_source_fit_evidence,
    controlled_motion_fit_raw_fallback,
    fit_failed_check_names,
)
from exercise_motion_pkg.fitting.contacts.native_material_proof import (
    native_material_contact_verdict,
    native_height_material_reuse_proof,
    native_typed_material_reuse_proof,
    native_material_tracks_active,
    native_material_playback_sample_requirements,
    native_material_dense_playback_cursors,
    native_material_track_frame_count,
    native_material_serialized_clock_lengths,
    native_material_key_sample_requirements_by_side,
)


TRAJECTORY_SOLVER_FTOL = 1e-6
ROOT_TRAVEL_PRESERVATION_TOLERANCE_METERS = .001
ROOT_TRAVEL_MINIMUM_PRESERVED_RATIO = .9
ROOT_TRAVEL_SMALL_MOTION_BODY_RATIO = .05
# Coarse, additive wall-clock attribution for the hybrid point-space Jacobian.
# Populated only while a solve runs; solve_trajectory publishes the aggregate
# with its solver work so a slow Jacobian is measured by section instead of
# inferred from the aggregate total.
_JACOBIAN_SECTION_TIMINGS = {}


def merge_native_material_clock_metrics(playback_metrics, keyframe_metrics):
    """Preserve raw native material evidence while keeping both clocks typed."""
    playback = dict(playback_metrics or {})
    keyframe = dict(keyframe_metrics or {})
    merged = {**playback}
    merged['available'] = bool(playback.get('available') or keyframe.get('available'))
    merged['sampleCount'] = (int(playback.get('sampleCount') or 0)
                             + int(keyframe.get('sampleCount') or 0))
    merged['maximumErrorMeters'] = max(
        float(playback.get('maximumErrorMeters') or 0.),
        float(keyframe.get('maximumErrorMeters') or 0.))
    merged['playbackSampleCount'] = int(playback.get('sampleCount') or 0)
    merged['playbackMaximumErrorMeters'] = float(
        playback.get('maximumErrorMeters') or 0.)
    merged['keyframeSampleCount'] = int(keyframe.get('sampleCount') or 0)
    merged['keyframeMaximumErrorMeters'] = float(
        keyframe.get('maximumErrorMeters') or 0.)
    for clock, source in (('keyframe', keyframe), ('playback', playback)):
        for kind in ('Stationary', 'Height'):
            merged[f'{clock}{kind}SampleCount'] = int(
                source.get(f'{clock}{kind}SampleCount') or 0)
            merged[f'{clock}{kind}MaximumErrorMeters'] = float(
                source.get(f'{clock}{kind}MaximumErrorMeters') or 0.)
    merged['bySide'] = dict(playback.get('bySide') or {})
    if keyframe.get('bySide'):
        merged['keyframeBySide'] = dict(keyframe.get('bySide') or {})
    return merged


SUPPORT_REFERENCE_CONTACT_LIMIT_METERS = min(
    0.001,
    PLAYBACK_CONTACT_LIMIT_METERS * 0.5,
)
SUPPORT_HEAD_ARTICULATION_FIT_WEIGHT = 5000.


def support_reference_contacts_pass(maximum_error_meters):
    """Allow a near-miss initializer to reach the strict trajectory fit.

    The supported reference only seeds the solver. Final keyframe and playback
    contact checks remain stricter than this initializer tolerance.
    """
    return float(maximum_error_meters or 0.) < SUPPORT_REFERENCE_CONTACT_LIMIT_METERS


def support_reference_anatomy_metrics(points, names, reference):
    """Use the shared reference policy while retaining strict output diagnostics."""
    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
    from exercise_motion_pkg.fitting.anatomy.articulation_bounds import anatomical_reference_is_usable
    errors, labels = repair_residuals(points, names, reference=reference)
    failed = np.max(errors, axis=0) > 1e-6
    return {
        'passed': anatomical_reference_is_usable(points, names, reference=reference),
        'violations': [labels[index] for index in np.flatnonzero(failed)],
        'residualByViolation': {labels[index]: float(np.max(errors[:, index]))
                                for index in np.flatnonzero(failed)},
    }


def supported_reference_projection_metrics(
    points,
    *,
    payload,
    names,
    alignment_reference,
    anatomy_reference,
    body_support,
    equipment,
    pinned,
    contact_targets,
    native_side_axes=None,
):
    """Keep local support projections only when every seed-reference gate holds."""
    from exercise_motion_pkg.equipment_constraints import validate_grip
    from exercise_motion_pkg.support_alignment import validate_alignment
    from exercise_motion_pkg.fitting.contacts.support_measurements import validate_support_geometry

    anatomy = support_reference_anatomy_metrics(points, names, anatomy_reference)
    geometry = validate_support_geometry(
        payload, points, names, evidence_override=body_support,
        native_side_axes=native_side_axes)
    alignment = validate_alignment(points, alignment_reference, names, body_support)
    grip = validate_grip(points, names, equipment)
    contact_error = float(np.max(
        np.linalg.norm((points - contact_targets)[pinned], axis=-1), initial=0.))
    contacts = {
        'passed': support_reference_contacts_pass(contact_error),
        'maximumErrorMeters': contact_error,
        'toleranceMeters': SUPPORT_REFERENCE_CONTACT_LIMIT_METERS,
    }
    rejection_reasons = []
    if not anatomy['passed']:
        rejection_reasons.append('support_reference_anatomy_invalid')
    if not geometry['passed']:
        rejection_reasons.extend(geometry.get('rejectionReasons') or ['support_reference_geometry_invalid'])
    if not alignment['passed']:
        rejection_reasons.append(alignment.get('reason') or 'support_alignment_invalid')
    if not grip['passed']:
        rejection_reasons.append('support_equipment_invalid')
    if not contacts['passed']:
        rejection_reasons.append('support_reference_contacts_invalid')
    return {
        'passed': not rejection_reasons,
        'rejectionReasons': list(dict.fromkeys(rejection_reasons)),
        'anatomy': anatomy,
        'geometry': geometry,
        'alignment': alignment,
        'equipment': grip,
        'contacts': contacts,
    }


def support_articulation_guard_required(pinned_foot_contact_owned, body_support, *, names=None,
                                        frame_count=None):
    """Require articulation guards for observed pins and validated native support owners."""
    if pinned_foot_contact_owned or body_support.get('_floorMaterialContacts'):
        return True
    if names is None or type(frame_count) is not int:
        return False
    return active_native_stationary_fullsole_episode(
        body_support.get('_nativeFootMaterialTracks'), names, frame_count)


def active_native_stationary_fullsole_episode(tracks, names, frame_count):
    """Whether validated native material evidence owns a stationary full sole."""
    if (not isinstance(tracks, dict) or tracks.get('version') != 2
            or type(frame_count) is not int or frame_count <= 0):
        return False
    from exercise_motion_pkg.contact_tracks import _validated_native_side_track
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        try:
            active, _, _, _ = _validated_native_side_track(track, frame_count, side)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if f'{side}_ankle' not in names or f'{side}_foot' not in names:
            continue
        for episode in track.get('episodes') or ():
            if (episode.get('regionRole') == 'full_sole'
                    and episode.get('mode') == 'stationary'
                    and np.any(active[episode['startFrame']:episode['endFrame'] + 1])):
                return True
    return False


def anatomical_structure_dependencies(rig, points, names):
    """Keep the structure residual Jacobian local to the affected chains."""
    rows = []
    for label in anatomical_structure_residuals(points, names, pose_only=True)[1]:
        reason, joint = label.split(':', 1)
        if reason == 'anatomy_degenerate_bone':
            affected = [joint, names[rig.parents[names.index(joint)]]]
        elif reason == 'anatomy_bilateral_proportions':
            affected = [joint, joint.replace('left_', 'right_', 1)]
            affected += [names[rig.parents[names.index(n)]] for n in affected.copy()]
        elif reason == 'anatomy_socket_alignment':
            suffix = 'hip' if joint == 'pelvis' else 'collar'
            affected = [joint, 'left_'+suffix, 'right_'+suffix]
        elif reason == 'anatomy_hinge_collapse':
            side, hinge = joint.split('_')
            affected = [side+'_'+n for n in (('hip','knee','ankle') if hinge == 'knee' else ('shoulder','elbow','wrist'))]
        elif reason == 'anatomy_spine_deviation':
            affected = ['pelvis', 'neck', joint]
        elif reason == 'anatomy_spine_fold':
            affected = ['pelvis', 'neck', joint, names[rig.parents[names.index(joint)]]]
        elif reason == 'anatomy_neck_fold':
            affected = ['spine3', 'neck', 'head']
        elif reason == 'anatomy_torso_bend':
            affected = ['left_hip', 'right_hip', 'spine1']
            affected += ['left_shoulder', 'right_shoulder'] if joint == 'shoulders' else ['neck']
        elif reason == 'anatomy_chest_attachment':
            affected = ['spine3', 'neck']
            affected += ['left_shoulder', 'right_shoulder'] if joint == 'shoulders' else ['left_collar', 'right_collar']
        else:
            raise ValueError('Missing anatomy residual dependencies: '+reason)
        dependency = joint_dependencies(rig, affected)
        dependency[:3] = 0.
        dependency[rig.slots[rig.root]:rig.slots[rig.root]+3] = 0.
        rows.append(dependency)
    return np.stack(rows)


def weighted_settling_speed(points, names, fps, weights):
    relative = body_relative_points(points, names)
    return float(np.sqrt(np.sum((np.diff(relative, axis=0)*fps*weights)**2)
                         / max(np.sum(weights)*3, 1.)))


def native_material_contact_domain(key_points, dense_points, names, offsets, tracks,
                                   dense_cursors, *, cyclic, key_side_axes,
                                   dense_side_axes, native_geometry, foot_scale,
                                   include_keyframe_clock=True, sample_rows_out=None):
    """One typed material-contact domain for iterate admission and final checks.

    Callers supply the actual stage geometry and its matching material axes;
    this function never substitutes stored joint points or a different q pose.

    ``include_keyframe_clock`` keeps the keyframe proof in the returned metrics
    and required counts. Rendered-pose evidence disables it because the exact
    keyframe contract is already measured on the raw candidate; the rendered
    call then proves only the dense playback clock without conflating the two.
    """
    from exercise_motion_pkg.contact_interpolation import (native_material_playback_residuals,
                                        native_material_key_sample_requirements)
    active = native_material_tracks_active(tracks)
    metrics = {'available': False, 'sampleCount': 0, 'maximumErrorMeters': 0.,
               'bySide': {}}
    required = {}
    frame_count = (
        len(key_points) if key_points is not None
        else native_material_track_frame_count(tracks))
    positions = np.asarray(dense_cursors if dense_cursors is not None else (),
                           dtype=float).reshape(-1)
    unsupported_clock = bool(
        active and (frame_count is None or frame_count < 2
                    or (dense_points is not None and positions.size == 0)))
    if unsupported_clock:
        # The production sampler refuses single-frame native tracks, so there
        # is no dense playback clock to prove. Exact keys are still measured
        # here so the raw proof stays truthful, but the verdict fails closed
        # with an explicit reason instead of raising an opaque reshape error.
        key_metrics = {}
        if include_keyframe_clock and key_points is not None:
            _, key_metrics = native_material_playback_residuals(
                key_points, names, offsets, tracks,
                np.arange(len(key_points), dtype=float),
                wrap=False, interpolation=INTERPOLATION, return_metrics=True,
                key_side_axes=key_side_axes, native_geometry=native_geometry,
                foot_scale=foot_scale)
            required = native_material_key_sample_requirements(tracks)
        metrics = merge_native_material_clock_metrics({}, key_metrics)
        return active, metrics, required, {
            'available': bool(metrics.get('available')),
            'passed': False,
            'reason': 'native_material_playback_clock_unsupported',
            'components': [],
        }
    if active:
        dense_metrics = {}
        if dense_points is not None:
            _, dense_metrics = native_material_playback_residuals(
                dense_points, names, offsets, tracks, dense_cursors, wrap=cyclic,
                interpolation=INTERPOLATION, return_metrics=True,
                fractional_side_axes=dense_side_axes,
                native_geometry=native_geometry, foot_scale=foot_scale,
                sample_rows_out=sample_rows_out)
        key_metrics = {}
        if include_keyframe_clock:
            _, key_metrics = native_material_playback_residuals(
                key_points, names, offsets, tracks,
                np.arange(len(key_points), dtype=float),
                wrap=False, interpolation=INTERPOLATION, return_metrics=True,
                key_side_axes=key_side_axes, native_geometry=native_geometry,
                foot_scale=foot_scale, sample_rows_out=sample_rows_out)
            required = native_material_key_sample_requirements(tracks)
        metrics = merge_native_material_clock_metrics(dense_metrics, key_metrics)
        playback_required = {}
        playback_by_side = {}
        if not include_keyframe_clock:
            try:
                playback_required, playback_by_side = (
                    native_material_playback_sample_requirements(
                        tracks, dense_cursors, cyclic=cyclic))
            except (KeyError, TypeError, ValueError, IndexError):
                # The sampling metric above proved the track readable; an
                # inability to derive expected coverage is missing proof.
                playback_required = {}
                playback_by_side = {}
                playback_requirement_failure = True
            else:
                playback_requirement_failure = False
            required = {**required, **playback_required}
        else:
            playback_requirement_failure = False
    else:
        playback_requirement_failure = False
        playback_by_side = {}
    verdict = (native_material_contact_verdict(
        metrics, required=required,
        required_by_side=(playback_by_side if not include_keyframe_clock else None))
        if active
               else {'available': False, 'passed': True, 'reason': None, 'components': []})
    if active and not include_keyframe_clock and playback_requirement_failure:
        verdict = {**verdict, 'passed': False,
                   'reason': 'native_material_required_proof_missing'}
    return active, metrics, required, verdict


def playback_path_admission_regressions(before, after, *, lost_rows_out=None):
    """Compare exact production playback verdicts, not repair-objective scores."""
    for measurement in (before, after):
        if not isinstance(measurement, dict):
            return ['playback_admission_unverified']
        clock = measurement.get('admissionClock') or {}
        if not isinstance(clock, dict):
            return ['playback_admission_unverified']
        times = clock.get('knotTimes')
        fps = clock.get('fps')
        checks = measurement.get('admissionChecks')
        rows = measurement.get('failedAdmissionRows')
        subdivisions = measurement.get('subdivisions')
        offset = clock.get('sampleOffset', 0.)
        if (not isinstance(checks, dict) or not checks
                or any(type(value) is not bool for value in checks.values())
                or not isinstance(rows, list)
                or any(not isinstance(row, list) or not row
                       or any(value is not None and type(value) not in (str, int)
                              for value in row) for row in rows)
                or type(subdivisions) is not int or subdivisions <= 0
                or not isinstance(offset, (float, int)) or not 0 <= offset < 1
                or type(clock.get('cyclic')) is not bool
                or not isinstance(fps, (float, int)) or not math.isfinite(fps) or fps <= 0
                or not isinstance(times, list) or not times
                or any(not isinstance(value, (int, float)) or not math.isfinite(value)
                       for value in times)
                or any(b <= a for a, b in zip(times, times[1:]))):
            return ['playback_admission_unverified']
        expected_count = (len(times) * subdivisions if clock['cyclic']
                          else (len(times) - 1) * subdivisions + (offset == 0.))
        if expected_count <= 0 or measurement.get('sampleCount') != expected_count:
            return ['playback_admission_unverified']
    if any(before.get(key) != after.get(key)
           for key in ('sampleCount', 'subdivisions', 'admissionClock')):
        return ['playback_admission_clock_changed']
    if before.get('sampledAdmissionCoverage') != after.get('sampledAdmissionCoverage'):
        return ['playback_admission_coverage_changed']
    old_checks, new_checks = before['admissionChecks'], after['admissionChecks']
    if old_checks.keys() != new_checks.keys():
        return ['playback_admission_checks_changed']
    failures = [
        f'playback_check_regressed:{key}'
        for key in old_checks if old_checks[key] and not new_checks[key]
    ]
    if before.get('seamContinuous') is True and after.get('seamContinuous') is not True:
        failures.append('playback_check_regressed:loopSeam')
    old_rows = {tuple(row) for row in before['failedAdmissionRows']}
    lost_rows = [row for row in after['failedAdmissionRows'] if tuple(row) not in old_rows]
    if lost_rows:
        failures.append('playback_admission_row_regressed')
        if lost_rows_out is not None:
            lost_rows_out.extend(lost_rows)
    return failures


def reliable_knee_hinge_dependencies(rig):
    basis = joint_dependencies(rig, ('pelvis', 'neck', 'left_shoulder', 'right_shoulder'))
    return np.stack([np.maximum(basis, joint_dependencies(rig, (a, h, b)))
                     for label, a, h, b, _ in ARTICULATIONS if label.endswith('_knee')])


def declared_jacobian_row_count(jacobian, initial):
    """Row count of a tail Jacobian without differentiating it.

    Every tail producer in this module knows the structural row layout of its
    conditional sections (an inactive section keeps its row with a zero
    derivative, it does not disappear). Expose that count on the callable so
    ``solve_trajectory`` can size the local slice instead of spending a full
    derivative evaluation only to read ``shape[0]``.

    Unknown callables keep the previous contract: one evaluation at ``initial``.
    """
    for attribute in ('row_count', 'n_rows'):
        declared = getattr(jacobian, attribute, None)
        if declared is not None:
            rows = int(declared)
            if rows < 0:
                raise ValueError('declared jacobian row_count must not be negative')
            return rows
    return int(jacobian(initial).shape[0])


def solve_trajectory(residual, initial, pattern, max_evaluations, *,
                     local_jacobian=None, tail_jacobian=None,
                     initial_jacobian=None, local_residual=None,
                     bounds=(-np.inf, np.inf)):
    # Use an absolute perturbation throughout the solve. Relative steps shrink
    # toward cancellation at tiny rotations, especially under stiff penalties.
    # Reuse the coloring; one-sided grouped differences avoid doubling all FK
    # and interpolated-frame evaluations as central differences would.
    started = monotonic()
    work = {
        'status': 'completed',
        'residualEvaluationCount': 0,
        'jacobianEvaluationCount': 0,
        'jacobianProbeResidualCount': 0,
        'residualWallSeconds': 0.,
        'jacobianWallSeconds': 0.,
        'totalWallSeconds': 0.,
        # One entry per residual evaluation: the cost sequence makes a
        # rejected first trial visible instead of collapsing it into an
        # unexplained zero-step return.
        'residualCosts': [],
        'residualEvaluationSeconds': [],
        'solverStatus': None,
        'solverCost': None,
        'solverOptimality': None,
        'solverNfev': None,
        'solverNjev': None,
        'solverMessage': None,
        'stepNorm': None,
    }

    _JACOBIAN_SECTION_TIMINGS.clear()

    def publish_jacobian_section_timings():
        work['jacobianSectionSeconds'] = {
            name: {'seconds': round(values[0], 6), 'calls': int(values[1])}
            for name, values in _JACOBIAN_SECTION_TIMINGS.items()
        }

    def timed_residual(values):
        moment = monotonic()
        errors = None
        try:
            errors = residual(values)
            return errors
        finally:
            elapsed = max(0., monotonic() - moment)
            work['residualEvaluationCount'] += 1
            work['residualWallSeconds'] += elapsed
            work['residualEvaluationSeconds'].append(elapsed)
            if errors is not None:
                array = np.asarray(errors, dtype=float).reshape(-1)
                work['residualCosts'].append(
                    0.5 * float(np.dot(array, array))
                    if np.all(np.isfinite(array)) else float('inf'))

    tail_rows = (0 if tail_jacobian is None
                 else declared_jacobian_row_count(tail_jacobian, initial))
    if tail_rows > pattern.shape[0]:
        raise ValueError(
            'declared tail row count exceeds the residual pattern')
    local_pattern = ((pattern[:-tail_rows] if tail_rows else pattern)
                     if local_jacobian is None else None)
    groups = group_columns(local_pattern) if local_jacobian is None else None
    tail_overlap = (TailJacobianOverlap(tail_jacobian)
                    if local_jacobian is not None and tail_rows else None)
    initial_values = np.asarray(initial, dtype=float).reshape(-1)
    seeded_jacobian = initial_jacobian
    if (seeded_jacobian is not None
            and getattr(seeded_jacobian, 'shape', None) != pattern.shape):
        seeded_jacobian = None

    def evaluate_local(values):
        if local_residual is not None:
            return local_residual(values)
        errors = timed_residual(values)
        return errors[:-tail_rows] if tail_rows else errors

    def jacobian(values):
        nonlocal seeded_jacobian
        moment = monotonic()
        probe_start = work['residualEvaluationCount']
        try:
            if seeded_jacobian is not None:
                if np.array_equal(np.asarray(values, dtype=float), initial_values):
                    result = seeded_jacobian
                    seeded_jacobian = None
                    return result
                seeded_jacobian = None
            if local_jacobian is not None:
                if tail_overlap is not None:
                    local, tail = tail_overlap.evaluate(local_jacobian, values)
                    return vstack([local, tail], format='csr')
                local = local_jacobian(values)
                return (vstack([local, tail_jacobian(values)], format='csr')
                        if tail_rows else local)
            local = approx_derivative(evaluate_local, values, method='2-point',
                abs_step=np.sqrt(np.finfo(float).eps), sparsity=(local_pattern, groups),
                bounds=bounds)
            return (vstack([local, tail_jacobian(values)], format='csr')
                    if tail_rows else local)
        finally:
            work['jacobianEvaluationCount'] += 1
            work['jacobianProbeResidualCount'] += (
                work['residualEvaluationCount'] - probe_start)
            work['jacobianWallSeconds'] += max(0., monotonic() - moment)
    # Coordinates are meters/radians; residual stiffness must not set trust-region units.
    try:
        try:
            solved = least_squares(timed_residual, initial, jac=jacobian,
                                   bounds=bounds,
                                   max_nfev=max_evaluations, ftol=TRAJECTORY_SOLVER_FTOL,
                                   xtol=None, gtol=1e-6,
                                   x_scale=1.0, tr_options={'maxiter': 600})
        finally:
            if tail_overlap is not None:
                tail_overlap.close()
                work['tailOverlap'] = dict(tail_overlap.stats)
            work['probePool'] = dict(shared_pool().stats)
    except TimeoutError as error:
        # SciPy cannot return an OptimizeResult when our budget fence raises.
        # Preserve the work already measured by the wrappers, without inventing
        # nfev, convergence, or an accepted step from residual trial evaluations.
        work['status'] = 'interrupted'
        work['reason'] = 'time_budget'
        work['evaluations'] = None
        work['totalWallSeconds'] = max(0., monotonic() - started)
        publish_jacobian_section_timings()
        error.solverWork = deepcopy(work)
        raise
    work['totalWallSeconds'] = max(0., monotonic() - started)
    publish_jacobian_section_timings()
    for attribute, key in (
            ('status', 'solverStatus'), ('cost', 'solverCost'),
            ('optimality', 'solverOptimality'), ('nfev', 'solverNfev'),
            ('njev', 'solverNjev'), ('message', 'solverMessage')):
        try:
            value = getattr(solved, attribute)
        except (AttributeError, TypeError):
            continue
        work[key] = value.item() if isinstance(value, np.generic) else value
    work['stepNorm'] = float(np.linalg.norm(
        np.asarray(solved.x, dtype=float).reshape(-1) - initial_values))
    work['evaluations'] = int(getattr(solved, 'nfev', 0) or 0)
    if work['residualEvaluationCount'] > 0:
        work['secondsPerResidualEvaluation'] = (
            work['residualWallSeconds'] / work['residualEvaluationCount'])
    else:
        work['secondsPerResidualEvaluation'] = None
    if work['jacobianEvaluationCount'] > 0:
        work['secondsPerJacobianEvaluation'] = (
            work['jacobianWallSeconds'] / work['jacobianEvaluationCount'])
    else:
        work['secondsPerJacobianEvaluation'] = None
    try:
        solved['solverWork'] = dict(work)
        solved['residualEvaluationCount'] = work['residualEvaluationCount']
        solved['jacobianEvaluationCount'] = work['jacobianEvaluationCount']
        solved['residualWallSeconds'] = work['residualWallSeconds']
        solved['jacobianWallSeconds'] = work['jacobianWallSeconds']
        solved['totalWallSeconds'] = work['totalWallSeconds']
    except (AttributeError, TypeError):
        pass
    return solved


def _native_fullsole_camera_yaw_by_side(
        base_fullsole_points, names, native_foot_tracks,
        source_projection_constraint, *, fps=30., material_side_axes=None, native_geometry=None):
    """Choose a common full-sole yaw from qualified camera rays.

    ``base_fullsole_points`` must already satisfy each episode's exact material
    anchor and sole-plane constraints. The returned yaw is an inference from
    the retained 2D camera rays; it is not an observed 3D heading.
    """
    points = np.asarray(base_fullsole_points, dtype=float)
    names = list(names)
    empty_report = {
        'available': False,
        'source': 'inferred_from_qualified_2d_camera_rays',
        'reason': None,
        'objective': 'minimum_absolute_angular_residual_p95_degrees',
        'bySide': {},
    }
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
            or not np.isfinite(points).all()):
        empty_report['reason'] = 'invalid_base_fullsole_points'
        return {}, empty_report
    if (not isinstance(native_foot_tracks, dict)
            or native_foot_tracks.get('version') != 2):
        empty_report['reason'] = 'validated_native_foot_tracks_unavailable'
        return {}, empty_report
    if (not isinstance(source_projection_constraint, dict)
            or source_projection_constraint.get('available') is not True):
        empty_report['reason'] = 'qualified_source_projection_unavailable'
        return {}, empty_report
    projection = np.asarray(source_projection_constraint.get('projection'), dtype=float)
    if projection.shape != (2, 3) or not np.isfinite(projection).all():
        empty_report['reason'] = 'invalid_source_projection'
        return {}, empty_report
    observations = source_projection_constraint.get('sourceFootRayObservations') or []
    if not observations:
        empty_report['reason'] = 'qualified_source_foot_rays_unavailable'
        return {}, empty_report

    from scipy.optimize import minimize_scalar

    yaw_by_side = {}
    report = dict(empty_report)
    report['bySide'] = {}
    for side in ('left', 'right'):
        track = native_foot_tracks.get(side)
        if not isinstance(track, dict):
            continue
        active = np.asarray(track.get('active'), dtype=bool)
        anchor_ids = np.asarray(track.get('anchorIds'), dtype=object)
        if active.shape != (len(points),) or anchor_ids.shape != (len(points),):
            continue
        ankle_name, foot_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or foot_name not in names:
            continue
        ankle_index, foot_index = names.index(ankle_name), names.index(foot_name)
        episodes = []
        for episode in track.get('episodes') or []:
            if (not isinstance(episode, dict)
                    or episode.get('mode') != 'stationary'
                    or episode.get('regionRole') != 'full_sole'):
                continue
            try:
                first = int(episode['startFrame'])
                last = int(episode['endFrame'])
                target = np.asarray(episode['targetWorld'], dtype=float)
                normal = np.asarray(episode['surfaceNormal'], dtype=float)
                anchor_id = episode['anchorId']
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (first < 0 or last < first or last >= len(points)
                    or target.shape != (3,) or normal.shape != (3,)
                    or not np.isfinite(target).all() or not np.isfinite(normal).all()
                    or not isinstance(anchor_id, str) or not anchor_id):
                continue
            normal_length = float(np.linalg.norm(normal))
            if normal_length <= 1e-9 or abs(normal_length - 1.) > 1e-5:
                continue
            normal = normal / normal_length
            interval_frames = np.arange(first, last + 1, dtype=int)
            frames = interval_frames[
                active[interval_frames]
                & (anchor_ids[interval_frames] == anchor_id)]
            if not len(frames):
                continue
            if any(np.any(np.isin(frames, prior['frames'])) for prior in episodes):
                episodes = []
                break
            episodes.append({
                'frames': frames,
                'first': first,
                'last': last,
                'target': target,
                'normal': normal,
                'ankleIndex': ankle_index,
                'footIndex': foot_index,
                'anchorId': anchor_id,
            })
        if not episodes:
            continue

        side_mapping = source_projection_constraint.get('sourceFootRaySideMapping') or {}
        side_observations = []
        for observation in observations:
            if not isinstance(observation, dict):
                continue
            source_side = observation.get('sourceSide')
            if source_side not in ('left', 'right') or side_mapping.get(source_side, source_side) != side:
                continue
            if (observation.get('motionSide', side) != side
                    or observation.get('ankleJointIndex') != ankle_index
                    or observation.get('footJointIndex') != foot_index):
                continue
            try:
                first_frame = int(observation['leftFrame'])
                last_frame = int(observation['rightFrame'])
                alpha = float(observation['alpha'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (first_frame < 0 or last_frame < 0 or first_frame >= len(points)
                    or last_frame >= len(points) or not np.isfinite(alpha)
                    or alpha < 0. or alpha > 1.):
                continue
            if any(first_frame in ep['frames'] and last_frame in ep['frames']
                   for ep in episodes):
                side_observations.append(observation)
        if not side_observations:
            continue

        side_constraint = dict(source_projection_constraint)
        side_constraint['sourceFootRayObservations'] = side_observations
        if material_side_axes is not None:
            if any('sourceRay' not in row for row in side_observations):
                raise ValueError('physical camera yaw requires observed source rays')
            # Initializing against raw rays while the objective and validator
            # use calibrated material rays imposes two different headings on
            # the same rigid sole. Preserve the source-owned calibration here.
            side_observations = _material_foot_ray_observations(side_observations)
            side_constraint['sourceFootRayObservations'] = side_observations

        def yawed_material_vectors(yaw, candidate):
            if material_side_axes is None:
                return None
            from exercise_motion_pkg.native_foot_observations import foot_markers_from_pose, projected_foot_vectors
            axes = {key:np.asarray(value,dtype=float).copy() for key,value in material_side_axes.items()}
            for episode in episodes:
                rotation = Rotation.from_rotvec(episode['normal']*float(yaw))
                axes[side][episode['frames']] = rotation.apply(axes[side][episode['frames']])
            # This initializer proposes rigid transforms of its already projected
            # key poses. Carry their material frames through the SAME pose clock.
            sampled_points=[];sampled_axes={key:[] for key in axes}
            for row in side_observations:
                left,right,alpha=row['leftFrame'],row['rightFrame'],row['alpha']
                sampled_points.append(candidate[left]*(1-alpha)+candidate[right]*alpha)
                for key,value in axes.items():
                    sampled_axes[key].append(value[left]*(1-alpha)+value[right]*alpha)
            markers=foot_markers_from_pose(np.asarray(sampled_points),names,sampled_axes,
                                           side_observations,native_geometry)
            return projected_foot_vectors(markers,projection)

        def yawed_points(yaw):
            candidate = points.copy()
            for episode in episodes:
                frames = episode['frames']
                normal = episode['normal']
                target = episode['target']
                ankle_i, foot_i = episode['ankleIndex'], episode['footIndex']
                ankle = points[frames, ankle_i]
                foot = points[frames, foot_i]
                offset_to_anchor = target[None, :] - ankle
                rotation = Rotation.from_rotvec(normal * float(yaw))
                rotated_offset = rotation.apply(offset_to_anchor)
                rotated_bone = rotation.apply(foot - ankle)
                candidate[frames, ankle_i] = target[None, :] - rotated_offset
                candidate[frames, foot_i] = (
                    candidate[frames, ankle_i] + rotated_bone)
            return candidate

        def score(yaw):
            candidate = yawed_points(yaw)
            evidence = _source_foot_ray_fit_evidence(candidate, side_constraint,
                physical_vectors=yawed_material_vectors(yaw,candidate))
            side_evidence = (evidence.get('bySide') or {}).get(side) or {}
            if (not side_evidence.get('available')
                    or side_evidence.get('degenerateObservationCount', 0)):
                return float('inf')
            return float(side_evidence['absoluteAngularResidualP95Degrees'])

        baseline = score(0.)
        if not np.isfinite(baseline):
            report['bySide'][side] = {
                'available': False,
                'reason': 'invalid_or_degenerate_qualified_camera_rays',
                'observationCount': len(side_observations),
            }
            continue

        # Search the physical yaw circle, then refine each sampled local
        # minimum. This avoids a clip-specific angle bound or preferred yaw.
        sample_count = 360
        step = (2. * np.pi) / sample_count
        samples = -np.pi + step * np.arange(sample_count, dtype=float)
        sample_scores = np.asarray([score(value) for value in samples], dtype=float)
        minima = [i for i in range(sample_count)
                  if sample_scores[i] <= sample_scores[(i - 1) % sample_count]
                  and sample_scores[i] <= sample_scores[(i + 1) % sample_count]]
        candidates = [(baseline, 0.)]
        for index in minima:
            center = float(samples[index])
            lower, upper = center - step, center + step
            result = minimize_scalar(
                score, bounds=(lower, upper), method='bounded',
                options={'xatol': 1e-9})
            if result.success and np.isfinite(result.fun):
                angle = float(np.arctan2(np.sin(result.x), np.cos(result.x)))
                candidates.append((float(result.fun), angle))
            candidates.append((float(sample_scores[index]), center))
        best_score = min(value for value, _ in candidates)
        tied = [(value, angle) for value, angle in candidates
                if value <= best_score + 1e-9]
        selected_score, selected_yaw = min(
            tied, key=lambda item: abs(item[1]))
        if selected_score >= baseline - 1e-9:
            selected_yaw, selected_score = 0., baseline
        yaw_by_side[side] = float(selected_yaw)
        report['bySide'][side] = {
            'available': True,
            'source': 'inferred_from_qualified_2d_camera_rays',
            'observationCount': len(side_observations),
            'episodeCount': len(episodes),
            'yawRadians': float(selected_yaw),
            'yawDegrees': float(np.degrees(selected_yaw)),
            'absoluteAngularResidualP95BeforeDegrees': float(baseline),
            'absoluteAngularResidualP95AfterDegrees': float(selected_score),
            'headingToleranceDegrees': float(
                _source_foot_ray_fit_evidence(points, side_constraint,
                    physical_vectors=yawed_material_vectors(0.,points))
                .get('bySide', {}).get(side, {}).get('headingToleranceDegrees') or 15.),
            'anchorAndPlanePreservedByConstruction': True,
            'endpointKind': 'native_material_toe' if material_side_axes is not None else 'rig_foot_joint',
        }
    report['available'] = bool(yaw_by_side)
    if not yaw_by_side:
        report['reason'] = 'no_qualified_fullsole_camera_ray_rows'
    return yaw_by_side, report


def _source_support_relative_fit_rows(candidate, constraint):
    """Match source-projected temporal travel, invariant to one constant offset."""
    pairs = _source_support_relative_fit_pairs(constraint)
    if not constraint.get('available') or not pairs:
        return np.empty(0, dtype=float)
    projection = constraint['projection']
    normalization = constraint['normalization']
    weight = constraint['supportRelativeWeight']
    rows = []
    for reference, observation in pairs:
        fitted_delta = _projected_source_support_delta(candidate, observation, projection)
        reference_delta = _projected_source_support_delta(candidate, reference, projection)
        source_delta = observation['sourceDelta'] - reference['sourceDelta']
        error = (fitted_delta - reference_delta) - source_delta
        confidence_weight = min(
            observation['confidenceWeight'], reference['confidenceWeight'],
        )
        rows.extend((weight * confidence_weight * error / normalization).tolist())
    return np.asarray(rows, dtype=float)


def _source_support_relative_fit_pairs(constraint):
    if not constraint.get('supportRelativeMaterialMotion', False):
        return []
    grouped = defaultdict(list)
    for observation in constraint.get('supportRelativeObservations') or []:
        grouped[observation.get('supportGroup')].append(observation)
    return [
        (observations[0], observation)
        for observations in grouped.values()
        for observation in observations[1:]
    ]


def _projected_source_support_delta(candidate, observation, projection):
    left, right, alpha = (
        observation['leftFrame'], observation['rightFrame'], observation['alpha'],
    )
    center_joints = observation['centerJointIndices']
    center = np.mean(candidate[left, center_joints], axis=0) * (1. - alpha)
    center += np.mean(candidate[right, center_joints], axis=0) * alpha
    support_joint = observation['supportJointIndex']
    support = (candidate[left, support_joint] * (1. - alpha)
               + candidate[right, support_joint] * alpha)
    return projection @ (center - support)


def _source_support_relative_fit_jacobian(
    constraint, *, frame_count, joint_count, rig, coordinates, fk_jacobian=None,
):
    pairs = _source_support_relative_fit_pairs(constraint)
    if not constraint.get('available') or not pairs:
        return csr_matrix((0, frame_count * rig.width))
    rows, columns, values = [], [], []
    projection = constraint['projection']
    normalization = constraint['normalization']
    weight = constraint['supportRelativeWeight']
    for observation_index, (reference, observation) in enumerate(pairs):
        confidence_weight = min(
            observation['confidenceWeight'], reference['confidenceWeight'],
        )
        gain = weight * confidence_weight / normalization
        for sample, sample_sign in ((observation, 1.), (reference, -1.)):
            left, right, alpha = (
                sample['leftFrame'], sample['rightFrame'], sample['alpha'],
            )
            endpoints = [(left, 1. - alpha)]
            if right != left:
                endpoints.append((right, alpha))
            center_joints = sample['centerJointIndices']
            support_joint = sample['supportJointIndex']
            for frame_index, interpolation_weight in endpoints:
                if interpolation_weight == 0.:
                    continue
                for output_axis in range(2):
                    row = observation_index * 2 + output_axis
                    for coordinate in range(3):
                        component_gain = (sample_sign * gain * interpolation_weight
                                          * projection[output_axis, coordinate])
                        if component_gain == 0.:
                            continue
                        center_gain = component_gain / len(center_joints)
                        for center_joint in center_joints:
                            rows.append(row)
                            columns.append((frame_index * joint_count + center_joint) * 3 + coordinate)
                            values.append(center_gain)
                        rows.append(row)
                        columns.append((frame_index * joint_count + support_joint) * 3 + coordinate)
                        values.append(-component_gain)
    point_jacobian = csr_matrix(
        (values, (rows, columns)),
        shape=(len(pairs) * 2, frame_count * joint_count * 3),
    )
    if fk_jacobian is None:
        fk_jacobian = rig.fk_jacobian(coordinates)
    return point_jacobian @ fk_jacobian


def _source_support_relative_fit_evidence(candidate, constraint):
    observations = constraint.get('supportRelativeObservations') or []
    confidence_weights = []
    for row in observations:
        try:
            weight = float(row.get('confidenceWeight'))
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(weight):
            confidence_weights.append(weight)
    confidence_summary = {
        'kind': 'fit_confidence_weight_sqrt_min_source_joint_confidence',
        'observationCount': len(confidence_weights),
        'minimum': min(confidence_weights) if confidence_weights else None,
        'median': float(np.median(confidence_weights)) if confidence_weights else None,
        'maximum': max(confidence_weights) if confidence_weights else None,
    }
    provenance = {
        'evidenceBasis': constraint.get('supportRelativeEvidenceBasis', 'unavailable'),
        'pixelTrackAvailability': constraint.get(
            'supportRelativePixelTrackAvailability',
            {'available': False, 'reason': 'pixel_track_provenance_unavailable'},
        ),
        'observationConfidenceWeight': confidence_summary,
        'cameraModel': constraint.get('cameraModel'),
    }
    if not constraint.get('available') or not observations:
        return {
            'available': False, 'status': 'not_applicable', 'passed': None,
            'reason': 'confirmed_source_support_unavailable',
            **provenance,
        }
    projection = constraint['projection']
    normalization = constraint['normalization']
    grouped = defaultdict(list)
    for observation in observations:
        grouped[observation.get('supportGroup')].append(observation)
    path_errors = []
    relevant_travel_ratios = []
    source_travel_by_support = {}
    fitted_travel_by_support = {}
    retention_by_support = {}
    position_offsets = []
    material_motion = False
    for support_group, group_observations in grouped.items():
        source_tracks = np.asarray([row['sourceDelta'] for row in group_observations], dtype=float)
        fitted_tracks = np.asarray([
            _projected_source_support_delta(candidate, row, projection)
            for row in group_observations
        ], dtype=float)
        if len(source_tracks) < 2:
            continue
        raw_error = fitted_tracks - source_tracks
        position_offsets.append(np.mean(raw_error, axis=0) / normalization)
        path_error = (fitted_tracks - fitted_tracks[0]) - (source_tracks - source_tracks[0])
        path_errors.extend(path_error[1:] / normalization)
        typical_source_distance = max(
            float(np.median(np.linalg.norm(source_tracks, axis=1))), 1e-9,
        )
        source_span = np.ptp(source_tracks, axis=0) / typical_source_distance
        fitted_span = np.ptp(fitted_tracks, axis=0) / typical_source_distance
        relevant_axes = source_span >= SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO
        ratios = np.divide(
            fitted_span,
            np.maximum(source_span, 1e-12),
            out=np.ones_like(fitted_span),
            where=relevant_axes,
        )
        source_travel_by_support[str(support_group)] = source_span.tolist()
        fitted_travel_by_support[str(support_group)] = fitted_span.tolist()
        retention_by_support[str(support_group)] = [float(value) for value in ratios]
        if np.any(relevant_axes):
            material_motion = True
            relevant_travel_ratios.extend(ratios[relevant_axes].tolist())
    path_errors = np.asarray(path_errors, dtype=float)
    rms_body_ratio = float(np.sqrt(np.mean(np.sum(path_errors ** 2, axis=1)))) if len(path_errors) else 0.
    minimum_travel_ratio = (
        float(np.min(relevant_travel_ratios)) if relevant_travel_ratios else None
    )
    position_offset_body_ratio = (
        float(np.sqrt(np.mean(np.sum(np.asarray(position_offsets) ** 2, axis=1))))
        if position_offsets else 0.
    )
    passed = (
        (not material_motion or rms_body_ratio <= SOURCE_SUPPORT_RELATIVE_MAX_RMS_BODY_RATIO)
        and (minimum_travel_ratio is None
             or minimum_travel_ratio >= SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_RATIO)
    )
    return {
        'available': True,
        **provenance,
        'status': 'verified' if passed else 'failed',
        'passed': bool(passed),
        'observationCount': len(observations),
        'supportJointNames': constraint.get('supportRelativeJointNames') or [],
        'pixelTrackObservationCount': sum(
            row.get('sourceEvidence') == 'source_pixel_tracking' for row in observations),
        'relativePathRmsBodyRatio': rms_body_ratio,
        'relativePositionOffsetBodyRatio': position_offset_body_ratio,
        'sourceTravelRatiosBySupport': source_travel_by_support,
        'fittedTravelRatiosBySupport': fitted_travel_by_support,
        'travelRetentionRatiosBySupport': retention_by_support,
        'minimumRelevantTravelRetentionRatio': minimum_travel_ratio,
        'materialMotion': material_motion,
        'reason': 'source_path_mismatch' if material_motion and not passed else (
            'not_materially_moving' if not material_motion else None),
        'maximumRmsBodyRatio': SOURCE_SUPPORT_RELATIVE_MAX_RMS_BODY_RATIO,
        'minimumTravelRetentionRatio': SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_RATIO,
        'minimumSourceTravelRelativeDistanceRatio': SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO,
    }


def _trajectory_fit_clock_digest(payload):
    """Bind the fit rows to their ordered playback and source sample identities."""
    fields = ('timeSec', 'sourceFrameIndex', 'sourceTimeSec',
              'cycleSourceFrameIndex', 'cycleSourceTimeSec', 'inferenceFrameIndex')
    return canonical_solver_input_digest({
        'fps': payload.get('fps'),
        'frames': [[frame.get(field) for field in fields]
                   for frame in payload.get('frames') or []],
    })


def _trajectory_fit_target_from_authority(authority, payload, shape, *, input_digest=None):
    """Resolve the generation target only when it belongs to this fitting input."""
    if not isinstance(authority, dict):
        return None
    provenance = authority.get('provenance') or {}
    digest = provenance.get('solverInputPayloadDigest')
    allowed = authority.get('trajectoryFitInputDigests') or []
    if (not digest or not isinstance(allowed, list)
            or (input_digest or canonical_solver_input_digest(payload)) not in (digest, *allowed)):
        return None
    target_provenance = authority.get('trajectoryFitTargetProvenance')
    if target_provenance is not None and (
            not isinstance(target_provenance, dict)
            or target_provenance.get('fitClockDigest') != _trajectory_fit_clock_digest(payload)):
        return None
    try:
        target = np.asarray(authority.get('trajectoryFitTarget'), dtype=float)
    except (TypeError, ValueError):
        return None
    return target if target.shape == shape and np.isfinite(target).all() else None


def _immutable_candidate_source_identity(payload, candidate):
    """Fail closed unless the candidate's source observations are the payload's.

    A warm start and immutable validation both need the exact same source
    timeline, pose observations, coordinate reference and camera that the
    candidate was authored against. Re-deriving any of them would make the
    candidate's own fit evidence describe a different movement.
    """
    expected = payload.get('sourcePoseCameraReference') or {}
    actual = candidate.get('sourcePoseCameraReference') or {}
    from exercise_motion_pkg.contracts.source_pose_digest import _canonical_source_pose_sha256
    for key in ('selectedSegmentSha256', 'parentSourceSha256'):
        left = (expected.get('sourceTimelineMapping') or {}).get(key)
        right = (actual.get('sourceTimelineMapping') or {}).get(key)
        if not left or left != right:
            raise ValueError('Immutable candidate source video identity differs')
    if (_canonical_source_pose_sha256(expected.get('sourcePose') or {})
            != _canonical_source_pose_sha256(actual.get('sourcePose') or {})):
        raise ValueError('Immutable candidate source observations differ')
    for reference in ('coordinateReference',):
        left = (expected.get(reference) or {}).get('frames') or []
        right = (actual.get(reference) or {}).get('frames') or []
        if not left or len(left) != len(right) or any(
                a.get('joints') != b.get('joints') for a, b in zip(left, right)):
            raise ValueError('Immutable candidate source coordinates differ')
    if (expected.get('camera', {}).get('cameraRotation')
            != actual.get('camera', {}).get('cameraRotation')):
        raise ValueError('Immutable candidate source camera differs')
    _immutable_candidate_object_binding(payload, candidate)


def _immutable_candidate_object_binding(payload, candidate):
    """Source owns evidence and geometry; the submitted artifact owns motion."""
    source_equipment = payload.get('equipmentConstraints') or {}
    candidate_equipment = candidate.get('equipmentConstraints') or {}
    shared = source_equipment.get('sharedObject')
    submitted = candidate_equipment.get('sharedObject')
    if shared is None and submitted is None:
        return
    motion_fields = {'poses', 'materialPhaseTrack'}
    separately_bound = motion_fields | {'sourceObservations'}
    if (not isinstance(shared, dict) or not isinstance(submitted, dict)
            or {k: v for k, v in source_equipment.items() if k != 'sharedObject'}
            != {k: v for k, v in candidate_equipment.items() if k != 'sharedObject'}
            or {k: v for k, v in shared.items() if k not in separately_bound}
            != {k: v for k, v in submitted.items() if k not in separately_bound}
            # Source observations can be native tuples before serialization.
            # Compare their canonical JSON, not the in-memory container type.
            or ('sourceObservations' in shared) != ('sourceObservations' in submitted)
            or _binding_digest(shared.get('sourceObservations'))
            != _binding_digest(submitted.get('sourceObservations'))
            or any(payload.get(k) != candidate.get(k) for k in (
                'sourceObjectBinding', 'inferredSupportTimeline',
                'inferredSupportMapping', 'inferredSupportModel'))):
        raise ValueError('Immutable candidate object or inferred support evidence differs')


def _canonical_binding_payload(value):
    """Deterministic JSON-compatible projection for identity digests."""
    if isinstance(value, dict):
        return {str(key): _canonical_binding_payload(item)
                for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonical_binding_payload(item) for item in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _binding_digest(value):
    import hashlib
    import json
    payload = json.dumps(_canonical_binding_payload(value),
                         sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()
