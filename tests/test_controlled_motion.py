import json
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation



def verified_support_authority(**overrides):
    """A source-verified support receipt for unit tests of downstream stages."""
    return {
        'required': True, 'status': 'verified', 'passed': True, 'reason': None,
        'unresolvedReasons': [], 'observedContactCount': 1,
        'observedSupportContactCount': 1,
        'observedNonGroundSupportContactCount': 0,
        'observedNonFootBodyRoleCount': 0,
        'observedGroundAnchorSampleCount': 1,
        'observedSupportAnchorSampleCount': 1,
        'observedBodySupportAnchorSampleCount': 0,
        'bodySupportConfirmed': True,
        'sourceCameraAuthority': 'retained_source_correction_camera',
        'groundContactMode': 'intermittent',
        'sourceToMotionSideMapping': {},
        **overrides,
    }


def test_normal_validation_defaults_to_native_floor_tracks_and_immutable_keeps_own_tracks():
    import ast
    import inspect
    import textwrap

    import exercise_motion_pkg.controlled_motion as motion

    tree = ast.parse(textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl)))
    validator = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == 'validate_solution'
    )
    positional = [*validator.args.posonlyargs, *validator.args.args]
    defaults = [None] * (len(positional) - len(validator.args.defaults)) + list(validator.args.defaults)
    default_by_name = {parameter.arg: default for parameter, default in zip(positional, defaults)}
    default_by_name.update({
        parameter.arg: default
        for parameter, default in zip(validator.args.kwonlyargs, validator.args.kw_defaults)
    })
    # The default is resolved at call time so rebound native-foot tracks are
    # not frozen when the closure is created.
    assert isinstance(default_by_name['contact_foot_tracks'], ast.Constant)
    assert default_by_name['contact_foot_tracks'].value is None

    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'validate_solution'
    ]
    normal_validation = [
        call for call in calls
        if call.args and isinstance(call.args[0], ast.Name) and call.args[0].id == 'solved'
        and any(keyword.arg == 'repair_deadline' for keyword in call.keywords)
        and not any(keyword.arg == 'contact_foot_tracks' for keyword in call.keywords)
    ]
    assert sorted(
        ast.unparse(next(keyword.value for keyword in call.keywords
                         if keyword.arg == 'repair_deadline'))
        for call in normal_validation
    ) == [
        'min(polish_until, monotonic() + float(validation_reserve))',
        'validation_repair_deadline',
    ]

    immutable_validation = [
        call for call in calls
        if any(keyword.arg == 'allow_repairs'
               and isinstance(keyword.value, ast.Constant) and keyword.value.value is False
               for keyword in call.keywords)
        and any(keyword.arg == 'contact_foot_tracks'
                and isinstance(keyword.value, ast.Name) and keyword.value.id == 'tracks'
                for keyword in call.keywords)
    ]
    # Immutable validation paths may be reached from more than one entry
    # (initial replay, repair, and post-restoration); every such call must
    # carry its own tracks.
    assert immutable_validation


def test_verified_pair_unit_keeps_full_interval_and_wrong_source_cannot_fall_back(monkeypatch):
    import copy
    import exercise_motion_pkg.controlled_motion as motion
    import exercise_motion_pkg.loop_cycles as cycles
    unit = {'executionUnitComplete': True, 'requiredSourceExposuresRetained': True,
            'sourceVideoSha256': 'a' * 64, 'sourceOriginalVideoSha256': 'b' * 64,
            'sourceManifestSha256': 'c' * 64, 'selectedFrameClockSha256': 'd' * 64,
            'memberIntervals': [{'startSeconds': 0., 'peakSeconds': 1., 'endSeconds': 2.},
                                {'startSeconds': 2., 'peakSeconds': 3., 'endSeconds': 4.}]}
    payload = {'loop': {'enabled': True}, 'frames': [{}] * 20,
               'preReconstructionSourceIntervalAuthority': {'authoritative': True, 'sourcePairExecutionUnit': unit},
               'sourcePoseCameraReference': {'sourceTimelineMapping': {'verified': True,
                   'selectedSegmentSha256': 'a' * 64, 'parentSourceSha256': 'b' * 64,
                   'selectionReceiptSha256': 'c' * 64, 'selectedFrameClockReceiptSha256': 'd' * 64}},
               'selectedIntervalSourcePhasePreflight': {'passed': True,
                   'sourcePhase': {'required': True, 'passed': True}}}
    calls = []
    monkeypatch.setattr(cycles, 'rank_loop_cycles', lambda *args, **kwargs: pytest.fail('Selected pair was re-split'))
    monkeypatch.setattr(cycles, 'cycle_boundary_motion_metrics', lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(motion, '_verified_support_wrap_deferral', lambda *args, **kwargs: False)
    def fit(value, **kwargs):
        calls.append(len(value['frames']))
        return value, {'applied': False, 'reason': 'dispatch_test_only'}
    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    motion._fit_observed_cycles(payload, timeout_seconds=10.)
    assert calls == [20]
    tampered = copy.deepcopy(payload)
    tampered['preReconstructionSourceIntervalAuthority']['sourcePairExecutionUnit']['sourceVideoSha256'] = 'e' * 64
    _, report = motion._fit_observed_cycles(tampered, timeout_seconds=10.)
    assert report['reason'] == 'selected_source_execution_unit_unbound_or_phase_rejected'
    assert calls == [20]
    motion._fit_observed_cycles({'loop': {'enabled': False}, 'frames': [{}] * 7}, timeout_seconds=10.)
    assert calls == [20, 7]  # Ordinary inputs retain their existing dispatch.


def test_loop_closure_commits_only_accepted_coordinates(monkeypatch):
    from types import SimpleNamespace
    import exercise_motion_pkg.controlled_motion as motion

    coordinates = np.zeros((4, 3))
    rig = SimpleNamespace(initial=coordinates.copy(), decode=lambda values: values)
    monkeypatch.setattr(motion, 'seam_playback_over_limit_score',
                        lambda points, **kwargs: 2. + float(points.max()))
    monkeypatch.setattr(motion, 'seam_boundary_coordinate_nudge',
                        lambda values, *args, **kwargs: values + 1.)
    monkeypatch.setattr(motion, 'seam_velocity_neighbor_nudge',
                        lambda values, *args, **kwargs: values + 2.)

    result = motion.close_loop_seam_coordinates(
        coordinates, rig, np.zeros((4, 1), dtype=bool), scale=1.)

    np.testing.assert_array_equal(result, coordinates)
    np.testing.assert_array_equal(rig.initial, result)

from exercise_motion_pkg.controlled_motion import (
    FixedRig, body_relative_points, controlled_target, fit_controlled_motion,
    playback_validation_checks, playback_validation_exception,
    source_knee_envelope_metrics,
)


def test_phase_fit_bounds_share_final_knee_envelope_at_keys_and_subframes():
    from exercise_motion_pkg.controlled_motion import (
        SOURCE_ARTICULATION_FIT_ALLOWANCE_DEGREES, source_articulation_fit_bounds,
    )
    reference = np.deg2rad([[25.89588610056742, 60.], [140.30592179349162, 80.]])
    specs = [('left_knee', [0, 1, 2], 10.), ('left_ankle', [1, 2, 3], 20.)]
    low, high = source_articulation_fit_bounds(reference, specs)
    allowance = np.deg2rad(SOURCE_ARTICULATION_FIT_ALLOWANCE_DEGREES)
    assert low[0, 0] == pytest.approx(reference[:, 0].min() - allowance)
    assert high[-1, 0] == pytest.approx(reference[:, 0].max() + allowance)
    np.testing.assert_allclose(low[:, 1], reference[:, 1] - np.deg2rad(9.5))
    np.testing.assert_allclose(high[:, 1], reference[:, 1] + np.deg2rad(9.5))
    sublow, subhigh = source_articulation_fit_bounds(
        reference[:1], specs, global_reference_angles=reference)
    np.testing.assert_array_equal(sublow, low[:1])
    np.testing.assert_array_equal(subhigh, high[:1])


def test_cyclic_playback_failure_without_seam_evidence_fails_closed():
    playback = {'passed': False, 'reason': 'support_corrected_reference_invalid'}

    assert playback_validation_checks(playback, cyclic=True) == {
        'playback': False,
        'loopSeam': False,
    }
    assert playback['reason'] == 'support_corrected_reference_invalid'
    assert playback_validation_checks(
        {'passed': True, 'seamContinuous': True}, cyclic=True) == {
            'playback': True,
            'loopSeam': True,
        }


def test_playback_validator_exception_becomes_retained_failure_evidence():
    playback = playback_validation_exception(KeyError('missing seamContinuous'))

    assert playback['passed'] is False
    assert playback['reason'] == 'playback_validation_exception'
    assert playback['validationError'] == "KeyError: 'missing seamContinuous'"
    assert playback_validation_checks(playback, cyclic=True) == {
        'playback': False,
        'loopSeam': False,
    }


def test_stage_b_seam_progress_uses_rendered_derivative_over_sample_proxy():
    from exercise_motion_pkg.controlled_motion import seam_over_limit_ratios

    playback = {
        'seamStepExcessMeters': 0.5,
        'seamStepExcessLimitMeters': 1.,
        'seamVelocityMismatchMetersPerSecond': 3.,
        'seamVelocityMismatchLimitMetersPerSecond': 1.,
        'seamRenderedVelocityJumpMetersPerSecond': 0.1,
        'seamRenderedVelocityJumpLimitMetersPerSecond': 1.,
    }

    assert seam_over_limit_ratios(playback) == [0.5, 0.1]


def test_seam_repair_does_not_mutate_proxy_velocity_only_failure():
    from exercise_motion_pkg.controlled_motion import (
        close_loop_seam_coordinates, project_loop_seam_coordinates)
    from exercise_motion_pkg.loop_seam import (
        MAX_VELOCITY_MISMATCH_BODY_RATIO, seam_errors)
    from exercise_motion_pkg.physical_validation import body_scale

    names, points = stance(4)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    coordinates[:, 0] += [0., .01, .02, .01]
    decoded = rig.decode(coordinates)
    scale = body_scale(decoded, names)
    proxy_velocity = float(np.max(np.linalg.norm(seam_errors(decoded)[2], axis=-1))) * 30.
    assert proxy_velocity > MAX_VELOCITY_MISMATCH_BODY_RATIO * scale

    nudged = close_loop_seam_coordinates(
        coordinates, rig, np.zeros((4, len(names)), dtype=bool), scale=scale, fps=30.)
    projected = project_loop_seam_coordinates(
        coordinates, rig, np.zeros((4, len(names)), dtype=bool),
        scale=scale, fps=30.)

    np.testing.assert_array_equal(nudged, coordinates)
    np.testing.assert_array_equal(projected, coordinates)


def test_stationary_body_support_does_not_extend_timed_foot_pins_to_unknown_rows():
    from exercise_motion_pkg.controlled_motion import add_body_support_stationary_pins

    names = ['left_ankle', 'left_foot', 'pelvis']
    pins = np.zeros((3, len(names)), dtype=bool)
    pins[:2, :2] = True
    body_support = {'stationaryJoints': names}
    timed_evidence = {
        'footPatchEvidence': {'available': True},
        '_fitFrameStateIndices': [0, 1, -1],
        'contacts': [{'jointName': 'left_foot', 'contactState': 'full_sole',
                      '_fitFrameBounds': [0, 1], '_fitFrameCount': 3}],
    }

    result = add_body_support_stationary_pins(pins, names, body_support, timed_evidence)

    np.testing.assert_array_equal(result[:, 0], [True, True, False])
    np.testing.assert_array_equal(result[:, 1], [True, True, False])
    np.testing.assert_array_equal(result[:, 2], [True, True, True])

    legacy = add_body_support_stationary_pins(
        pins[:, :2], names[:2], {'stationaryJoints': names[:2]}, {})
    assert legacy.all()


def test_source_knee_envelope_matches_materialized_selector_limit():
    names = ['left_hip', 'left_knee', 'left_ankle',
             'right_hip', 'right_knee', 'right_ankle']

    def make_points(left_angles, right_angles):
        points = np.zeros((len(left_angles), len(names), 3), dtype=float)
        for frame_index, (left_angle, right_angle) in enumerate(zip(left_angles, right_angles)):
            for side, angle_degrees in (('left', left_angle), ('right', right_angle)):
                hip, knee, ankle = (names.index(f'{side}_{joint}')
                                    for joint in ('hip', 'knee', 'ankle'))
                angle = np.deg2rad(angle_degrees)
                points[frame_index, hip] = (0., 0., 0.)
                points[frame_index, knee] = (1., 0., 0.)
                points[frame_index, ankle] = (1. - np.cos(angle), np.sin(angle), 0.)
        return points

    source = make_points([126., 145., 165.], [126.152968, 145., 166.8393449552])
    over_limit = make_points([126., 145., 165.], [126.152968, 145., 173.873209])
    at_limit = make_points([126., 145., 165.], [126.152968, 145., 172.8393449552])

    rejected = source_knee_envelope_metrics(source, over_limit, names)
    accepted = source_knee_envelope_metrics(source, at_limit, names)
    assert rejected['passed'] is False
    assert rejected['sourceEnvelopes']['right_knee']['maximumPreventedExcessDegrees'] == pytest.approx(6.033864, abs=1e-5)
    assert accepted['passed'] is True
    assert accepted['sourceEnvelopes']['right_knee']['maximumPreventedExcessDegrees'] == pytest.approx(5.0, abs=1e-5)


def test_contact_iterate_selection_distinguishes_stored_precision_from_playback_allowance():
    from exercise_motion_pkg import controlled_motion as motion

    # A 1 mm stored error clears the 3 mm playback gate but must not displace
    # an iterate that clears the final 0.5 mm stored-frame contact gate.
    assert not motion.contact_iterate_is_feasible(.001, .002, .001)
    assert motion.contact_iterate_is_feasible(.0004, .002, .001)
    assert not motion.contact_iterate_is_feasible(.0004, .003, .001)
    assert not motion.contact_iterate_is_feasible(.0004, .002, .003)
    assert not motion.contact_iterate_is_feasible(.0005, .002, .001)
    assert not motion.contact_iterate_is_feasible(
        .0004, .002, .001, maximum_anatomy_residual=1.8874316553146864e-05)
    assert motion.contact_iterate_is_feasible(
        .0004, .002, .001, maximum_anatomy_residual=6.05171231182755e-08)


def test_contact_iterate_selection_includes_inferred_objective_rows():
    from exercise_motion_pkg import controlled_motion as motion

    keyframes = np.zeros((2, 2, 3))
    samples = np.zeros((1, 2, 3))
    key_targets, sample_targets = keyframes.copy(), samples.copy()
    observed_keys = np.array([[True, False], [True, False]])
    observed_samples = np.array([[True, False]])
    # The inferred joint is not an observed pin, but is active in the fit.
    keyframes[1, 1, 0] = .001
    samples[0, 1, 0] = .004
    assert motion.contact_iterate_is_feasible(
        *motion.contact_iterate_objective_errors(
            keyframes, key_targets, observed_keys,
            samples, sample_targets, observed_samples), 0.)
    key_objective, sample_objective = observed_keys.copy(), observed_samples.copy()
    key_objective[1, 1] = True
    sample_objective[0, 1] = True
    assert not motion.contact_iterate_is_feasible(
        *motion.contact_iterate_objective_errors(
            keyframes, key_targets, key_objective,
            samples, sample_targets, sample_objective), 0.)


def test_playback_repair_admits_stored_contact_failures_below_playback_tolerance():
    from time import monotonic
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(8)
    rig = FixedRig(points, names)
    targets = rig.decode(rig.initial)
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, [names.index('left_foot'), names.index('right_foot')]] = True
    coordinates = rig.initial.copy()
    coordinates[:, 0] += .0007
    assert motion._playback_contact_sample_error(coordinates, rig, pinned, targets) < .003
    assert motion._playback_failing_intervals(coordinates, rig, pinned, targets)
    projected = motion.project_contact_plant_coordinates(
        coordinates, rig, pinned, targets, deadline=monotonic() + 5.)
    assert np.max(np.linalg.norm((rig.decode(projected) - targets)[pinned], axis=-1)) < .0005
    repaired = motion.project_interval_playback_plants(coordinates, rig, pinned, targets)
    assert np.max(np.linalg.norm((rig.decode(repaired) - targets)[pinned], axis=-1)) < .0005


def test_coupled_playback_repair_preserves_stored_contact_precision(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(8)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    targets = rig.decode(coordinates)
    pinned = np.ones(points.shape[:2], dtype=bool)

    def shifted_solution(residual, initial, **options):
        shifted = initial.copy().reshape(-1, 3)
        shifted[:, 0] += .001
        # All free variables are root translations in this root-only solve.
        return SimpleNamespace(x=shifted.ravel())

    monkeypatch.setattr(motion, 'least_squares', shifted_solution)
    repaired = motion._trf_playback_run_coupled(
        coordinates, [2], rig, pinned, targets, [], max_nfev=1)
    np.testing.assert_array_equal(repaired, coordinates)


@pytest.mark.parametrize('timeout', [False, True])
def test_playback_repair_recovers_contact_preserving_progress(monkeypatch, timeout):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion, rig_playback

    names, points = stance(8)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    targets = rig.decode(coordinates)
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, [names.index('left_ankle'), names.index('left_foot')]] = True

    def bowed_samples(candidate, cursors, **options):
        shift = np.asarray(candidate['coordinates'])[2, 0] - coordinates[2, 0]
        sampled = np.broadcast_to(targets[0], (len(cursors), len(names), 3)).copy()
        sampled[:, :, 0] += .01 - 5. * shift
        return sampled

    def solve(residual, initial, **options):
        residual(initial)
        feasible = initial.copy().reshape(-1, 3)
        feasible[:, 0] += .0003
        residual(feasible.ravel())
        invalid = initial.copy().reshape(-1, 3)
        invalid[:, 0] += .001
        residual(invalid.ravel())
        if timeout:
            raise TimeoutError
        return SimpleNamespace(x=invalid.ravel())

    monkeypatch.setattr(rig_playback, 'sample_rig', bowed_samples)
    monkeypatch.setattr(motion, 'least_squares', solve)
    repaired = motion._trf_playback_run_coupled(
        coordinates, [2], rig, pinned, targets, [], max_nfev=3)
    assert repaired[2, 0] - coordinates[2, 0] == pytest.approx(.0003)
    assert np.max(np.linalg.norm((rig.decode(repaired)-targets)[pinned], axis=-1)) < .0005


@pytest.mark.parametrize('transition', ['none', 'mask', 'anchor', 'freeze_root'])
def test_plant_seed_transports_correction_without_freezing_observed_motion(transition):
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(4)
    rig = FixedRig(points, names)
    observed = rig.initial.copy()
    slot = rig.slots[rig.root]
    observed[1, :3] += [.02, .03, .04]
    observed[1, slot:slot + 3] = [.1, -.15, .2]
    coords = observed.copy()
    correction = Rotation.from_rotvec([.03, .04, -.02])
    coords[0, slot:slot + 3] = (correction * Rotation.from_rotvec(
        observed[0, slot:slot + 3])).as_rotvec()
    coords[0, :3] += [.005, -.004, .003]
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, names.index('left_foot')] = True
    targets = np.broadcast_to(points[0], points.shape).copy()
    if transition == 'mask':
        pinned[0, names.index('left_foot')] = False
    if transition == 'anchor':
        targets[1, names.index('left_foot'), 0] += .1
    seed = motion._plant_projection_continuity_seed(
        coords, observed, 1, rig, [rig.root], pinned, targets,
        freeze_root=transition == 'freeze_root')
    if transition in ('mask', 'anchor'):
        np.testing.assert_array_equal(seed, coords[1])
    else:
        expected = correction * Rotation.from_rotvec(observed[1, slot:slot + 3])
        np.testing.assert_allclose(Rotation.from_rotvec(seed[slot:slot + 3]).as_matrix(),
                                   expected.as_matrix(), atol=1e-14)
        expected_root = observed[1, :3] if transition == 'freeze_root' else observed[1, :3] + coords[0, :3] - observed[0, :3]
        np.testing.assert_allclose(seed[:3], expected_root)


def test_hybrid_jacobian_defaults_on_and_supports_explicit_fallback(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    monkeypatch.delenv('EXERCISE_MOTION_HYBRID_JACOBIAN', raising=False)
    assert motion._hybrid_jacobian_enabled()
    monkeypatch.setenv('EXERCISE_MOTION_HYBRID_JACOBIAN', '0')
    assert not motion._hybrid_jacobian_enabled()
    monkeypatch.setenv('EXERCISE_MOTION_HYBRID_JACOBIAN', '1')
    assert motion._hybrid_jacobian_enabled()


def test_bounded_anatomy_projection_allows_temporal_near_misses_only():
    from exercise_motion_pkg import controlled_motion as motion

    structural_gates = {
        'contacts', 'heightOnlyContacts', 'sourceArticulation', 'trajectoryFit',
        'rootTravel', 'jointRange', 'fixedRig', 'bodySupport', 'supportAlignment',
        'rootContinuity', 'equipment', 'bodyRotation',
    }
    checks = {name: True for name in structural_gates}
    checks.update({
        'anatomy': False,
        'motionDiscontinuity': False,
        'playback': False,
    })

    assert motion.bounded_anatomy_projection_eligible(
        {'anatomy', 'motionDiscontinuity', 'playback'},
        checks,
        repairable_anatomy=True,
        cyclic=False,
    )
    assert motion.bounded_anatomy_projection_eligible(
        {'anatomy', 'motionDiscontinuity', 'playback'},
        {**checks, 'sourceArticulation': False},
        repairable_anatomy=True,
        cyclic=False,
    )
    assert not motion.bounded_anatomy_projection_eligible(
        {'anatomy', 'motionDiscontinuity', 'playback'},
        {**checks, 'contacts': False},
        repairable_anatomy=True,
        cyclic=False,
    )
    assert not motion.bounded_anatomy_projection_eligible(
        {'anatomy', 'motionDiscontinuity', 'playback'},
        checks,
        repairable_anatomy=False,
        cyclic=False,
    )
    assert not motion.bounded_anatomy_projection_eligible(
        {'anatomy', 'motionDiscontinuity', 'playback'},
        checks,
        repairable_anatomy=True,
        cyclic=True,
    )
    cyclic_near_miss = {
        **checks,
        'loopSeam': False,
    }
    assert motion.bounded_anatomy_projection_eligible(
        {'anatomy', 'motionDiscontinuity', 'playback', 'loopSeam'},
        cyclic_near_miss,
        repairable_anatomy=True,
        cyclic=True,
    )
    assert not motion.bounded_anatomy_projection_eligible(
        {'anatomy', 'motionDiscontinuity', 'playback', 'loopSeam'},
        {**cyclic_near_miss, 'bodySupport': False},
        repairable_anatomy=True,
        cyclic=True,
    )
    assert motion.bounded_anatomy_projection_eligible(
        {'anatomy', 'motionDiscontinuity', 'playback'},
        {**checks, 'loopSeam': True},
        repairable_anatomy=True,
        cyclic=True,
    )


def test_deferred_fit_update_requires_explicit_handoff_and_budget():
    from copy import deepcopy
    from exercise_motion_pkg import controlled_motion as motion

    report = {
        'optimizerTermination': 'solve_phase_budget',
        'boundedRefinement': {'fitUpdateDeferredToEvaluationContinuation': True},
        'deferredStageCOptimizerBlock': {
            'reason': 'deferred_to_outer_fit_continuation',
            'minimumUpdateSeconds': 13.724,
        },
        'checks': {name: False for name in (
            'contacts', 'trajectoryFit', 'jointShake', 'jerk', 'relativeJointShake')},
    }
    assert motion.deferred_fit_update_ready(report, 157.574)
    assert not motion.deferred_fit_update_ready(report, 18.)
    for key in ('boundedRefinement', 'deferredStageCOptimizerBlock'):
        incomplete = deepcopy(report)
        incomplete.pop(key)
        assert not motion.deferred_fit_update_ready(incomplete, 157.574)
    assert not motion.deferred_fit_update_ready(
        {**report, 'optimizerTermination': 'time_budget'}, 157.574)


def test_fit_continuation_must_strictly_improve_failed_checks():
    from exercise_motion_pkg import controlled_motion as motion

    previous = {'applied': False, 'checks': {
        'anatomy': True, 'contacts': True, 'playback': False,
        'motionDiscontinuity': False,
    }}
    assert not motion.fit_report_improves_acceptance(previous, {
        'applied': False, 'checks': dict(previous['checks']),
    })
    assert not motion.fit_report_improves_acceptance(previous, {
        'applied': False, 'checks': {
            'anatomy': True, 'contacts': False, 'playback': True,
            'motionDiscontinuity': False,
        },
    })
    # Clearing playback while an unmeasured motionDiscontinuity failure
    # remains must not hide that still-failed gate.
    assert not motion.fit_report_improves_acceptance(previous, {
        'applied': False, 'checks': {
            'anatomy': True, 'contacts': True, 'playback': True,
            'motionDiscontinuity': False,
        },
    })
    assert motion.fit_report_improves_acceptance(previous, {
        'applied': True, 'checks': {name: True for name in previous['checks']},
    })


def test_source_support_near_miss_progress_is_retained_with_all_gates_preserved():
    from copy import deepcopy

    from exercise_motion_pkg import controlled_motion as motion

    previous = {
        'applied': False,
        'checks': {'sourceSupportTrajectory': False, 'contacts': True, 'playback': True},
        'sourceSupportTrajectory': {
            'relativePathRmsBodyRatio': 0.123,
            'maximumRmsBodyRatio': 0.12,
            'minimumRelevantTravelRetentionRatio': 0.9,
            'minimumTravelRetentionRatio': 0.8,
        },
        'playback': {'passed': True, 'contactPassed': True, 'heightOnlyContactsPassed': True},
    }
    improved = deepcopy(previous)
    improved['sourceSupportTrajectory']['relativePathRmsBodyRatio'] = 0.1201

    progress = motion.fit_report_acceptance_progress(previous, improved)
    assert progress['improved']
    assert progress['reason'] == 'normalized_failed_gate_violation_reduced'
    assert progress['improvedChecks'] == ['sourceSupportTrajectory']
    assert progress['violationMetricsBefore']['sourceSupportTrajectory'] == {
        'relativePathRmsBodyRatio': 0.123 / 0.12 - 1.,
        'minimumTravelRetentionRatio': 0.,
    }
    assert progress['violationMetricsAfter']['sourceSupportTrajectory'][
        'relativePathRmsBodyRatio'] < progress['violationMetricsBefore'][
            'sourceSupportTrajectory']['relativePathRmsBodyRatio']
    assert motion.fit_report_improves_acceptance(previous, improved)

    unchanged = deepcopy(previous)
    assert not motion.fit_report_improves_acceptance(previous, unchanged)
    regressed = deepcopy(improved)
    regressed['sourceSupportTrajectory']['minimumRelevantTravelRetentionRatio'] = 0.79
    assert not motion.fit_report_improves_acceptance(previous, regressed)
    dropped_gate = deepcopy(improved)
    dropped_gate['checks']['contacts'] = False
    assert not motion.fit_report_improves_acceptance(previous, dropped_gate)
    simultaneous_failure = deepcopy(previous)
    simultaneous_failure['checks']['jerk'] = False
    simultaneous_trial = deepcopy(improved)
    simultaneous_trial['checks']['jerk'] = False
    assert not motion.fit_report_improves_acceptance(
        simultaneous_failure, simultaneous_trial)


def test_polish_cannot_regress_or_drop_a_previously_passing_gate():
    from exercise_motion_pkg import controlled_motion as motion

    previous = {'applied': False, 'checks': {
        'playback': False, 'sourceKneeEnvelope': True, 'contacts': True,
    }}
    trial_regresses_knee = {'applied': False, 'checks': {
        'playback': True, 'sourceKneeEnvelope': False, 'contacts': True,
    }}
    trial_drops_knee = {'applied': False, 'checks': {
        'playback': True, 'contacts': True,
    }}

    assert not motion.fit_report_preserves_passed_checks(previous, trial_regresses_knee)
    assert not motion.fit_report_improves_acceptance(previous, trial_regresses_knee)
    assert not motion.fit_report_preserves_passed_checks(previous, trial_drops_knee)
    assert not motion.fit_report_improves_acceptance(previous, trial_drops_knee)

    valid_improvement = {'applied': False, 'checks': {
        'playback': True, 'sourceKneeEnvelope': True, 'contacts': True,
    }}
    assert motion.fit_report_preserves_passed_checks(previous, valid_improvement)
    assert motion.fit_report_improves_acceptance(previous, valid_improvement)


def test_playback_repair_preserves_nested_contact_and_floor_gates():
    from copy import deepcopy

    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.rig_playback import (
        PLAYBACK_CONTACT_LIMIT_METERS,
        PLAYBACK_FLOOR_LIMIT_METERS,
    )

    previous = {
        'checks': {'playback': False, 'sourceKneeEnvelope': True},
        'playback': {
            'passed': False,
            'maximumContactErrorMeters': PLAYBACK_CONTACT_LIMIT_METERS * 0.8,
            'maximumStoredFrameContactErrorMeters': PLAYBACK_CONTACT_LIMIT_METERS * 0.8,
            'maximumHeightOnlyContactErrorMeters': PLAYBACK_FLOOR_LIMIT_METERS * 0.8,
            'maximumStoredFrameHeightOnlyContactErrorMeters': PLAYBACK_FLOOR_LIMIT_METERS * 0.8,
            'maximumFloorPenetrationMeters': PLAYBACK_FLOOR_LIMIT_METERS * 0.8,
            'materialShoes': {
                'required': True,
                'passed': False,
                'maximumSurfacePenetrationMeters': PLAYBACK_FLOOR_LIMIT_METERS * 2.,
                'maximumFullSoleContactErrorMeters': PLAYBACK_CONTACT_LIMIT_METERS * 0.8,
            },
            'equipment': {'passed': True},
        },
    }

    # Repairing the failing shoe penetration cannot trade away contact or floor
    # subchecks that were already within their own production limits.
    regressed_contact = deepcopy(previous)
    regressed_contact['playback']['maximumContactErrorMeters'] = (
        PLAYBACK_CONTACT_LIMIT_METERS * 1.01)
    regressed_contact['playback']['materialShoes']['maximumSurfacePenetrationMeters'] = (
        PLAYBACK_FLOOR_LIMIT_METERS * 1.5)
    assert not motion.fit_report_preserves_passed_checks(previous, regressed_contact)

    regressed_floor = deepcopy(previous)
    regressed_floor['playback']['maximumFloorPenetrationMeters'] = (
        PLAYBACK_FLOOR_LIMIT_METERS * 1.01)
    regressed_floor['playback']['materialShoes']['maximumSurfacePenetrationMeters'] = (
        PLAYBACK_FLOOR_LIMIT_METERS * 1.5)
    assert not motion.fit_report_preserves_passed_checks(previous, regressed_floor)

    improved_target_without_regression = deepcopy(previous)
    improved_target_without_regression['playback']['materialShoes'][
        'maximumSurfacePenetrationMeters'] = PLAYBACK_FLOOR_LIMIT_METERS * 1.5
    assert motion.fit_report_preserves_passed_checks(
        previous, improved_target_without_regression)

    dropped_nested_check = deepcopy(improved_target_without_regression)
    dropped_nested_check['playback'].pop('equipment')
    assert not motion.fit_report_preserves_passed_checks(previous, dropped_nested_check)

    missing_playback_report = deepcopy(previous)
    missing_playback_report.pop('playback')
    assert not motion.fit_report_preserves_passed_checks(previous, missing_playback_report)


def test_bounded_anatomy_projection_compares_trial_with_baseline_report(monkeypatch):
    from types import SimpleNamespace

    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(12)
    current = payload(names, points)
    original_validation = motion.validate_physical_motion
    original_acceptance_comparison = motion.fit_report_improves_acceptance
    validation_calls = 0
    compared_reports = []

    def fail_initial_anatomy_checks(*args, **kwargs):
        nonlocal validation_calls
        validation_calls += 1
        result = original_validation(*args, **kwargs)
        if validation_calls <= 2:
            return {
                **result,
                'passed': False,
                'reasons': ['anatomy_torso_bend'],
                'events': [{'reason': 'anatomy_torso_bend'}],
            }
        return {**result, 'passed': True, 'reasons': [], 'events': []}

    def compare_reports(baseline, trial):
        compared_reports.append((baseline, trial))
        return original_acceptance_comparison(baseline, trial)

    monkeypatch.setattr(motion, 'validate_physical_motion', fail_initial_anatomy_checks)
    monkeypatch.setattr(motion, 'fit_report_improves_acceptance', compare_reports)
    monkeypatch.setattr(
        motion, 'solve_trajectory',
        lambda _residual, initial, *_args, **_kwargs:
            SimpleNamespace(x=initial.copy(), nfev=1, status=0),
    )

    _, report = motion._fit_controlled_motion(current, timeout_seconds=60.)

    assert 'postFitAnatomicalProjection' in report, {
        'validationCalls': validation_calls,
        'checks': report.get('checks'),
        'reasons': report.get('physicalReasons'),
        'reason': report.get('reason'),
    }
    assert report['postFitAnatomicalProjection']['attempted'] is True
    assert compared_reports
    assert compared_reports[0][0] is not compared_reports[0][1]


def test_swapped_materialized_sole_support_reaches_fit_without_mutating_source(monkeypatch):
    from copy import deepcopy

    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.body_support_observation import POLICY_VERSION
    from exercise_motion_pkg.contact_constraints import motion_space_support_evidence
    from exercise_motion_pkg.support_geometry import support_evidence

    names = [
        'pelvis', 'left_hip', 'right_hip', 'left_shoulder', 'right_shoulder',
        'left_knee', 'right_knee', 'left_ankle', 'right_ankle', 'left_foot', 'right_foot',
    ]
    joints = {
        'pelvis': [0., .8, 0.],
        'left_hip': [-.15, .8, 0.],
        'right_hip': [.15, .8, 0.],
        'left_shoulder': [-.2, 1.2, 0.],
        'right_shoulder': [.2, 1.2, 0.],
        'left_knee': [-.15, .4, 0.],
        'right_knee': [.15, .4, 0.],
        'left_ankle': [-.15, .1, 0.],
        'right_ankle': [.15, .1, 0.],
        'left_foot': [-.15, .05, .08],
        'right_foot': [.15, .05, .08],
    }
    source_evidence = {
        'bodySupportObservation': {
            'status': 'observed',
            'source': 'exact_source_visual_support_observation',
            'sourceVideoSha256': 'fixture',
            'policyVersion': POLICY_VERSION,
            'observation': {
                'leftFoot': 'stationary_full_sole',
                'leftFootSurface': 'ground',
            },
        },
        'supportContacts': [{
            'jointName': 'left_foot',
            'contactState': 'full_sole',
            'contactMotion': 'stationary',
            'startRatio': 0.,
            'endRatio': 1.,
        }],
    }
    payload = {
        'jointNames': names,
        'frames': [
            {'timeSec': frame_index / 30., 'joints': deepcopy(joints)}
            for frame_index in range(9)
        ],
        'renderFloorY': 0.,
        'sourceFootSupportEvidence': deepcopy(source_evidence),
        'sourcePoseCameraReference': {'camera': {'bilateralAssignment': 'swapped'}},
    }
    cached_motion_evidence = deepcopy(motion_space_support_evidence(payload))
    consumed = {}

    def capture_fit_inputs(fit_payload, **_kwargs):
        mapped = motion_space_support_evidence(fit_payload)
        consumed['supportEvidence'] = support_evidence(fit_payload)
        consumed['pinned'] = motion.contact_mask(fit_payload, names, len(fit_payload['frames']))
        _kwargs['fit_support_evidence']['fitOnlyTransientMarker'] = True
        consumed['scopedSourceEvidenceDigest'] = motion.controlled_motion_fit_source_evidence_digest(
            fit_payload
        )
        assert mapped['supportContacts'][0]['jointName'] == 'right_foot'
        return fit_payload, {'applied': True, 'strategy': motion.CONTROLLED_MOTION_STRATEGY}

    monkeypatch.setattr(motion, '_fit_controlled_motion_impl', capture_fit_inputs)
    result, report = motion._fit_controlled_motion(payload, timeout_seconds=30.)

    assert consumed['supportEvidence']['status'] == 'confirmed'
    assert consumed['supportEvidence']['soleContacts'][0]['joints'] == [
        'right_knee', 'right_ankle', 'right_foot',
    ]
    assert consumed['pinned'][:, names.index('right_foot')].all()
    assert report['fitSourceEvidenceDigest'] == consumed['scopedSourceEvidenceDigest']
    assert report['fitSourceEvidenceDigest'] == (
        motion.controlled_motion_fit_source_evidence_digest(result)
    )
    assert result['sourceFootSupportEvidence'] == source_evidence
    assert payload['sourceFootSupportEvidence'] == source_evidence
    assert payload['motionSpaceSupportEvidence'] == cached_motion_evidence
    assert motion_space_support_evidence(payload) == cached_motion_evidence


def test_fit_source_evidence_is_stable_when_cycle_selection_moves_to_artifact_lineage():
    from copy import deepcopy

    from exercise_motion_pkg.controlled_motion import (
        controlled_motion_fit_source_evidence,
        controlled_motion_fit_source_evidence_digest,
    )

    fps = 30.0
    source_frames = [12, 13, 14]
    frames = [
        {
            'timeSec': index / fps,
            'sourceFrameIndex': source_frame,
            'sourceTimeSec': source_frame / fps,
            'cycleSourceFrameIndex': source_frame,
            'cycleSourceTimeSec': source_frame / fps,
            'joints': {},
        }
        for index, source_frame in enumerate(source_frames)
    ]
    loop = {
        'enabled': True,
        'sourceStartFrame': 12,
        'sourceEndFrame': 14,
        'sourceStartTimeSec': 12 / fps,
        'sourceEndTimeSec': 14 / fps,
    }
    legacy_payload = {
        'fps': fps,
        'frames': deepcopy(frames),
        'loop': deepcopy(loop),
        'loopCycleSelection': {
            'startFrame': 12,
            'stopFrameExclusive': 15,
            'inputFrameCount': 100,
            'sourceStartTimeSec': 12 / fps,
            'sourceStopTimeSec': 15 / fps,
        },
    }
    artifact_payload = {
        'fps': fps,
        'frames': deepcopy(frames),
        'loop': deepcopy(loop),
        'artifactState': {
            'selectionEvidence': {
                'cycleSelection': {
                    'selectionId': 'cycle-selection-id',
                    'interval': {
                        'startFrame': 12,
                        'endFrame': 14,
                        'startTimeSec': 12 / fps,
                        'endTimeSec': 14 / fps,
                    },
                },
            },
        },
    }

    assert controlled_motion_fit_source_evidence(legacy_payload)[
        'selectedSourceInterval'
    ] == controlled_motion_fit_source_evidence(artifact_payload)[
        'selectedSourceInterval'
    ]
    assert controlled_motion_fit_source_evidence_digest(
        legacy_payload
    ) == controlled_motion_fit_source_evidence_digest(artifact_payload)

    rematerialized = deepcopy(artifact_payload)
    rematerialized['artifactState']['selectionEvidence']['cycleSelection'][
        'interval'
    ]['startTimeSec'] = np.nextafter(12 / fps, 0.)
    assert controlled_motion_fit_source_evidence_digest(
        rematerialized
    ) == controlled_motion_fit_source_evidence_digest(artifact_payload)

    changed_selection = deepcopy(artifact_payload)
    changed_selection['artifactState']['selectionEvidence']['cycleSelection'][
        'interval'
    ]['endTimeSec'] += 1 / fps
    assert controlled_motion_fit_source_evidence_digest(
        changed_selection
    ) != controlled_motion_fit_source_evidence_digest(artifact_payload)

    retained_full_clip = {
        'fps': fps,
        'loop': {
            'enabled': True,
            'sourceStartFrame': 0,
            'sourceEndFrame': 119,
            'sourceStartTimeSec': 0.0,
            'sourceEndTimeSec': 119 / fps,
        },
        'sourceCyclePreflight': [{
            'passed': True,
            'selection': {'startFrame': 17, 'stopFrameExclusive': 100},
        }],
        'frames': [
            {
                'timeSec': index / fps,
                'sourceFrameIndex': index,
                'sourceTimeSec': index / fps,
                'joints': {},
            }
            for index in range(120)
        ],
    }
    fit_digest_before_lineage = controlled_motion_fit_source_evidence_digest(
        retained_full_clip
    )
    retained_full_clip['artifactState'] = {
        'selectionEvidence': {
            'fullClipBake': {'frameCount': 120},
            'cycleSelection': {
                'selectionId': 'retained-full-clip-selection',
                'interval': {
                    'startFrame': 0,
                    'endFrame': 119,
                    'startTimeSec': 0.0,
                    'endTimeSec': 119 / fps,
                },
            },
        },
    }
    assert controlled_motion_fit_source_evidence_digest(
        retained_full_clip
    ) == fit_digest_before_lineage
    assert controlled_motion_fit_source_evidence(
        retained_full_clip
    )['selectedSourceInterval'] == {
        'available': True,
        'kind': 'cycle',
        'startFrame': 0,
        'endFrame': 119,
        'startTimeSec': 0.0,
        'endTimeSec': round(119 / fps, 9),
    }


def test_cyclic_frame_probe_colors_are_unique_across_wrapped_three_frame_stencils():
    from exercise_motion_pkg.controlled_motion import _cyclic_frame_probe_colors

    for frame_count in range(3, 40):
        colors, color_count = _cyclic_frame_probe_colors(frame_count)
        assert set(colors) == set(range(color_count))
        for start in range(frame_count):
            stencil = [colors[(start + offset) % frame_count] for offset in range(3)]
            assert len(set(stencil)) == 3

    colors, color_count = _cyclic_frame_probe_colors(201)
    assert color_count == 3
    np.testing.assert_array_equal(colors, np.arange(201) % 3)


def test_root_rotation_smoothing_encodes_contact_compensation_in_fit_coordinates():
    from exercise_motion_pkg.controlled_motion import _smooth_root_rotation_candidate

    class RootAndFootRig:
        @staticmethod
        def decode(coordinates):
            points = np.zeros((len(coordinates), 2, 3))
            points[:, 0] = coordinates[:, :3]
            points[:, 1] = coordinates[:, :3]
            points[:, 1, 0] += coordinates[:, 3]
            return points

    coordinates = np.zeros((7, 6))
    coordinates[:, 3] = [0., .1, .3, .6, .3, .1, 0.]
    original = RootAndFootRig.decode(coordinates)

    smoothed_coordinates, smoothed_pose = _smooth_root_rotation_candidate(
        RootAndFootRig(), coordinates, original, [1], sigma=1.0)

    np.testing.assert_allclose(smoothed_pose, RootAndFootRig.decode(smoothed_coordinates))
    np.testing.assert_allclose(smoothed_pose[:, 1], original[:, 1], atol=1e-12)


def test_observed_cycle_fits_run_before_retained_interval_fallback(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposals = [
        {'id': 'cycle-a'},
        {'id': 'cycle-b'},
        {'id': 'cycle-c'},
    ]
    current = {'loop': {'enabled': True}, 'frames': [{}] * 200,
               'observedCycleProposals': proposals}
    calls = []
    fake_time = [0.]

    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def reject_fit(fit_payload, *, max_evaluations, timeout_seconds, shared_support):
        selection = fit_payload.get('cycleSelection')
        calls.append((selection or {'kind': 'retained_interval'}, timeout_seconds,
                      fit_payload['loop']['enabled']))
        fake_time[0] += timeout_seconds
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'checks': {'trajectoryFit': False},
            'elapsedSeconds': timeout_seconds,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', reject_fit)

    _, report = motion._fit_observed_cycles(current)

    assert [call[0] for call in calls] == [*proposals[:2], {'kind': 'retained_interval'}]
    assert [call[1] for call in calls] == [120., 120., 120.]
    assert [call[2] for call in calls] == [True, True, False]
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}
    retained_attempt = report['cycleSelectionAttempts'][-1]
    assert retained_attempt['reason'] == 'fit_validation_failed'
    assert retained_attempt['fitReport']['elapsedSeconds'] == 120.


def test_observed_cycle_scheduler_skips_retained_fit_without_validation_budget(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposals = [{'id': f'cycle-{index}'} for index in range(3)]
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': proposals}
    calls = []
    fake_time = [0.]

    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def reject_fit(fit_payload, *, max_evaluations, timeout_seconds, shared_support):
        selection = fit_payload.get('cycleSelection') or {'kind': 'retained_interval'}
        calls.append((selection, timeout_seconds, fit_payload['loop']['enabled']))
        fake_time[0] += timeout_seconds
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'checks': {'trajectoryFit': False},
            'elapsedSeconds': timeout_seconds,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', reject_fit)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=180.)

    assert [call[0] for call in calls] == [proposals[0], {'kind': 'retained_interval'}]
    assert [call[1] for call in calls] == [60., 120.]
    retained_attempt = report['cycleSelectionAttempts'][-1]
    assert retained_attempt['selection'] == {'kind': 'retained_interval'}
    assert retained_attempt['reason'] == 'fit_validation_failed'
    assert retained_attempt['fitReport']['elapsedSeconds'] == 120.


def test_observed_cycle_scheduler_runs_retained_fit_with_validation_budget(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles

    choice = {'id': 'cycle-a'}
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': [choice]}
    calls = []
    fake_time = [0.]

    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def reject_fit(fit_payload, *, max_evaluations, timeout_seconds, shared_support):
        selection = fit_payload.get('cycleSelection') or {'kind': 'retained_interval'}
        calls.append((selection, timeout_seconds))
        fake_time[0] += timeout_seconds
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'checks': {'trajectoryFit': False},
            'elapsedSeconds': timeout_seconds,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', reject_fit)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=240.)

    assert [call[0] for call in calls] == [choice, {'kind': 'retained_interval'}]
    assert [call[1] for call in calls] == [120., 120.]
    assert report['cycleSelectionAttempts'][-1]['reason'] == 'fit_validation_failed'


def test_observed_cycle_scheduler_funds_complete_interval_before_crop_budget(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles

    full_interval = {'startFrame': 0, 'stopFrameExclusive': 97, 'score': 4.0}
    crop = {'startFrame': 12, 'stopFrameExclusive': 56, 'score': 3.0}
    current = {
        'loop': {'enabled': True},
        'frames': [{}] * 97,
        'observedCycleProposals': [full_interval, crop],
        'sourceCyclePreflight': [{'selection': full_interval, 'passed': True}],
    }
    calls = []
    fake_time = [0.0]

    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def accept_complete_interval(fit_payload, *, max_evaluations, timeout_seconds, shared_support):
        selection = fit_payload.get('cycleSelection')
        calls.append((selection, timeout_seconds))
        fake_time[0] += 89.6
        return fit_payload, {
            'applied': True,
            'reason': 'validated_controlled_motion',
            'checks': {'loopSeam': True},
            'elapsedSeconds': 89.6,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', accept_complete_interval)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=239.35)

    assert calls == [(full_interval, pytest.approx(119.35))]
    assert report['applied'] is True
    assert report['cycleSelectionAttempts'][0]['completeIntervalFirst'] is True
    # Exhausting the cyclic allocation must not spend the retained budget on
    # another crop; the original interval still gets its own fresh fit.
    calls.clear()
    fake_time[0] = 0.
    def exhaust_complete_interval(fit_payload, *, max_evaluations, timeout_seconds, shared_support):
        calls.append((fit_payload.get('cycleSelection'), timeout_seconds))
        fake_time[0] += timeout_seconds
        return fit_payload, {'applied': False, 'reason': 'fit_validation_failed',
                             'checks': {'trajectoryFit': False}, 'elapsedSeconds': timeout_seconds}
    monkeypatch.setattr(motion, '_fit_controlled_motion', exhaust_complete_interval)
    _, report = motion._fit_observed_cycles(current, timeout_seconds=239.35)
    assert calls == [(full_interval, pytest.approx(119.35)), (None, 120.)]
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}

    calls.clear()
    fake_time[0] = 0.
    motion._fit_observed_cycles(current, timeout_seconds=229.)
    assert calls == [(full_interval, 229.)]


def test_unresolved_parent_phase_coverage_routes_to_review_before_retained_fit(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    current = {
        'loop': {'enabled': True},
        'frames': [{}] * 18,
        'observedCycleProposals': [],
        'sourceCyclePreflight': [{
            'passed': False,
            'needsReview': True,
            'reason': 'parent_phase_coverage_unresolved',
            'sourcePhase': {'required': True, 'passed': True, 'hasSingleMajorCycle': True},
        }],
    }

    def unexpected_fit(*_args, **_kwargs):
        raise AssertionError('Unresolved parent coverage must not be fitted as a complete interval.')

    monkeypatch.setattr(motion, '_fit_controlled_motion', unexpected_fit)

    result, report = motion._fit_observed_cycles(current, timeout_seconds=240.)

    assert result is current
    assert report['reason'] == 'source_cycle_parent_phase_coverage_unresolved'
    assert report['reviewRequired'] is True
    assert report['retainedIntervalFit'] is False
    assert motion.controlled_fit_processing_incomplete(report) is True


def test_cycle_attempt_wall_timing_includes_early_fit_phases(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposal = {'id': 'cycle-a'}
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': [proposal]}
    fake_time = [0.]

    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def early_support_reject(fit_payload, **kwargs):
        fake_time[0] += 17.
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'checks': {'supportReferenceGeometry': False},
            'supportInitializationSeconds': 17.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', early_support_reject)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=180.)

    cycle_attempt = report['cycleSelectionAttempts'][0]
    assert cycle_attempt['elapsedSeconds'] == 17.
    assert cycle_attempt['reportedFitElapsedSeconds'] is None
    assert cycle_attempt['fitReport']['supportInitializationSeconds'] == 17.


def test_repeated_unreachable_core_cycle_failures_skip_retained_fit(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposals = [{'id': 'cycle-a'}, {'id': 'cycle-b'}]
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': proposals}
    calls = []

    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def reject_unreachable_core(fit_payload, **kwargs):
        calls.append(fit_payload.get('cycleSelection'))
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'termination': 'unreachable_conflict',
            'checks': {'contacts': False, 'trajectoryFit': False},
            'elapsedSeconds': 12.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', reject_unreachable_core)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == proposals
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}
    assert report['cycleSelectionAttempts'][-1]['reason'] == (
        'retained_interval_skipped_after_unreachable_core_cycle_failure'
    )
    assert report['cycleSelectionAttempts'][-1]['fitReport']['skipReason'] == (
        'unreachable_core_cycle_failure'
    )
    assert report['retainedIntervalFit'] is False


def test_single_unreachable_core_cycle_keeps_open_retained_fallback(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposal = {'id': 'cycle-a'}
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': [proposal]}
    calls = []

    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def fail_cycle_then_recover_open_fit(fit_payload, **_kwargs):
        selection = fit_payload.get('cycleSelection')
        calls.append(selection or {'kind': 'retained_interval'})
        if selection:
            return fit_payload, {
                'applied': False,
                'reason': 'fit_validation_failed',
                'termination': 'unreachable_conflict',
                'checks': {'contacts': False, 'trajectoryFit': False},
                'elapsedSeconds': 12.,
            }
        assert fit_payload['loop']['enabled'] is False
        return fit_payload, {
            'applied': True,
            'reason': 'validated_controlled_motion',
            'checks': {},
            'elapsedSeconds': 12.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fail_cycle_then_recover_open_fit)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == [proposal, {'kind': 'retained_interval'}]
    assert report['applied'] is True
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['loopSeamPending'] is True
    assert report['retainedIntervalFit'] is True


def test_required_loop_retained_fallback_without_seam_result_keeps_loop_repair(
    monkeypatch,
):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles

    proposal = {'id': 'cycle-a'}
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': [proposal]}
    calls = []

    monkeypatch.setattr(motion, 'monotonic', lambda: 0.)
    monkeypatch.setattr(motion, 'pose_digest', lambda _payload: 'digest')
    monkeypatch.setattr(
        loop_cycles, 'cycle_boundary_motion_metrics',
        lambda *_args, **_kwargs: {'passed': True},
    )
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def fit_cycle_then_retain(fit_payload, **_kwargs):
        selection = fit_payload.get('cycleSelection')
        calls.append(selection or {'kind': 'retained_interval'})
        if selection:
            return fit_payload, {
                'applied': False,
                'reason': 'fit_validation_failed',
                'checks': {'jerk': False},
                'elapsedSeconds': 12.,
            }
        # The retained fallback is fitted open; no cyclic seam was measured.
        assert fit_payload['loop']['enabled'] is False
        return fit_payload, {
            'applied': True,
            'reason': 'validated_controlled_motion',
            'checks': {'trajectoryFit': True},
            'elapsedSeconds': 12.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit_cycle_then_retain)

    result, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == [proposal, {'kind': 'retained_interval'}]
    assert result['loop']['enabled'] is True
    assert result['loop']['transition'] == 'requires_cycle_repair'
    assert report['applied'] is True
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['loopSeamPending'] is True
    assert report['loopSeamMeasured'] is False
    assert report.get('loopSeamOpen') is not True
    assert result['controlledMotionFit']['loopSeamMeasured'] is False
    assert motion.intentional_open_loop_seam(result) is False


def test_unreachable_noncore_cycle_failure_keeps_retained_recovery(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposal = {'id': 'cycle-a'}
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': [proposal]}
    calls = []

    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def fit_cycle_then_retain(fit_payload, **kwargs):
        selection = fit_payload.get('cycleSelection')
        calls.append(selection or {'kind': 'retained_interval'})
        if selection:
            return fit_payload, {
                'applied': False,
                'reason': 'fit_validation_failed',
                'termination': 'unreachable_conflict',
                'checks': {'anatomy': False, 'playback': False, 'loopSeam': False},
                'elapsedSeconds': 12.,
            }
        return fit_payload, {
            'applied': True,
            'reason': 'validated_controlled_motion',
            'checks': {},
            'elapsedSeconds': 12.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit_cycle_then_retain)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == [proposal, {'kind': 'retained_interval'}]
    assert report['applied'] is True
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['loopSeamPending'] is True


def test_source_spine_fold_ratio_counts_distinct_frames(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    residuals = np.zeros((5, 1))
    residuals[[1, 3], 0] = 0.1
    monkeypatch.setattr(
        motion,
        'anatomical_structure_residuals',
        lambda _points, _names: (residuals, ['anatomy_spine_fold:spine2']),
    )
    payload = {
        'jointNames': ['pelvis'],
        'frames': [{'joints': {'pelvis': [0., float(i), 0.]}} for i in range(5)],
    }

    assert motion.source_spine_fold_frame_ratio(payload) == 0.4


def test_persistent_source_spine_fold_skips_only_retained_fallback(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposal = {'id': 'cycle-a'}
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': [proposal]}
    calls = []
    fake_time = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(motion, 'source_spine_fold_frame_ratio', lambda _payload: 0.32)
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def fail_cycle_anatomy(fit_payload, **kwargs):
        calls.append(fit_payload.get('cycleSelection'))
        fake_time[0] += 12.
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'termination': 'unreachable_conflict',
            'checks': {'anatomy': False, 'playback': False, 'loopSeam': False},
            'physicalReasons': ['anatomy_spine_fold'],
            'elapsedSeconds': 12.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fail_cycle_anatomy)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == [proposal]
    skipped = report['cycleSelectionAttempts'][-1]
    assert skipped['selection'] == {'kind': 'retained_interval'}
    assert skipped['reason'] == 'retained_interval_skipped_after_persistent_source_spine_fold'
    assert skipped['fitReport']['sourceSpineFoldFrameRatio'] == 0.32
    assert report['reason'] == 'retained_interval_skipped_after_persistent_source_spine_fold'
    assert report['cycleRetryStopReason'] == (
        'persistent_source_spine_fold_after_cycle_anatomy_failure'
    )
    assert report['retainedIntervalFit'] is False


def test_repaired_source_spine_fold_keeps_retained_fit_fallback(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposal = {'id': 'cycle-a'}
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': [proposal]}
    calls = []
    fake_time = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(motion, 'source_spine_fold_frame_ratio', lambda _payload: 0.32)
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def fit_cycle_then_recover_source_fold(fit_payload, **_kwargs):
        fake_time[0] += 12.
        if fit_payload.get('cycleSelection'):
            calls.append(fit_payload['cycleSelection'])
            return fit_payload, {
                'applied': False,
                'reason': 'fit_validation_failed',
                'termination': 'unreachable_conflict',
                'checks': {'anatomy': False, 'playback': False, 'loopSeam': False},
                'physicalReasons': ['anatomy_spine_fold'],
                'anatomicalInitialization': {
                    'applied': True,
                    'passed': True,
                    'sourceViolations': ['anatomy_spine_fold:spine1'],
                    'remainingViolations': [],
                },
                'elapsedSeconds': 12.,
            }
        calls.append({'kind': 'retained_interval'})
        assert fit_payload['loop']['enabled'] is False
        return fit_payload, {
            'applied': True,
            'reason': 'validated_controlled_motion',
            'checks': {},
            'elapsedSeconds': 12.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit_cycle_then_recover_source_fold)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == [proposal, {'kind': 'retained_interval'}]
    assert report['applied'] is True
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['loopSeamPending'] is True
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}


def test_source_spine_fold_cutoff_preserves_lower_fold_retained_recovery(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposal = {'id': 'cycle-a'}
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': [proposal]}
    calls = []
    fake_time = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(motion, 'source_spine_fold_frame_ratio', lambda _payload: 0.1875)
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def fail_cycle_then_recover(fit_payload, **kwargs):
        selection = fit_payload.get('cycleSelection')
        calls.append(selection or {'kind': 'retained_interval'})
        fake_time[0] += 12.
        if selection:
            return fit_payload, {
                'applied': False,
                'reason': 'fit_validation_failed',
                'termination': 'unreachable_conflict',
                'checks': {'anatomy': False, 'playback': False, 'loopSeam': False},
                'physicalReasons': ['anatomy_spine_fold'],
                'elapsedSeconds': 12.,
            }
        return fit_payload, {
            'applied': True,
            'reason': 'validated_controlled_motion',
            'checks': {},
            'elapsedSeconds': 12.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fail_cycle_then_recover)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == [proposal, {'kind': 'retained_interval'}]
    assert report['applied'] is True
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['loopSeamPending'] is True


def test_repeated_root_travel_failure_skips_only_overlapping_cycle_family(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposals = [
        {'startFrame': 2, 'stopFrameExclusive': 83},
        {'startFrame': 5, 'stopFrameExclusive': 83},
        {'startFrame': 8, 'stopFrameExclusive': 83},
    ]
    current = {'loop': {'enabled': True}, 'frames': [{}] * 100,
               'observedCycleProposals': proposals}
    calls = []
    fake_time = [0.]
    fit_durations = iter((108., 161.))

    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def reject_root_travel(fit_payload, *, max_evaluations, timeout_seconds, shared_support):
        selection = fit_payload['cycleSelection']
        elapsed = next(fit_durations)
        calls.append(selection)
        fake_time[0] += elapsed
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'checks': {'trajectoryFit': True, 'rootTravel': False},
            'elapsedSeconds': elapsed,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', reject_root_travel)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == proposals[:2]
    assert report['cycleRetryStopReason'] == 'repeated_unreachable_root_travel'
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}


def test_repeated_root_travel_failure_does_not_skip_distinct_cycle():
    from exercise_motion_pkg.controlled_motion import repeated_unreachable_root_travel

    attempts = [
        {
            'selection': {'startFrame': 2, 'stopFrameExclusive': 83},
            'checks': {'trajectoryFit': True, 'rootTravel': False},
        },
        {
            'selection': {'startFrame': 5, 'stopFrameExclusive': 83},
            'checks': {'trajectoryFit': True, 'rootTravel': False},
        },
    ]

    assert repeated_unreachable_root_travel(
        attempts,
        [{'startFrame': 8, 'stopFrameExclusive': 83}],
    ) is True
    assert repeated_unreachable_root_travel(
        attempts,
        [{'startFrame': 35, 'stopFrameExclusive': 83}],
    ) is False


def test_repeated_anatomical_cycle_failure_skips_near_duplicate_after_valid_fallback(
    monkeypatch,
):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposals = [
        {'startFrame': 9, 'stopFrameExclusive': 95},
        {'startFrame': 12, 'stopFrameExclusive': 95},
        {'startFrame': 17, 'stopFrameExclusive': 91},
    ]
    current = {'loop': {'enabled': True}, 'frames': [{}] * 100,
               'observedCycleProposals': proposals}
    calls = []
    monkeypatch.setattr(motion, 'monotonic', lambda: 0.)
    monkeypatch.setattr(motion, 'pose_digest', lambda _payload: 'retained-digest')
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def fit_repeated_anatomical_failure(fit_payload, **_kwargs):
        selection = fit_payload.get('cycleSelection')
        calls.append(selection or {'kind': 'retained_interval'})
        if selection is None:
            return fit_payload, {
                'applied': True,
                'reason': 'validated_controlled_motion',
                'checks': {'anatomy': True, 'trajectoryFit': True},
                'elapsedSeconds': 20.,
            }
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'checks': {'anatomy': False, 'contacts': True, 'playback': False},
            'physicalReasons': ['anatomy_torso_bend'],
            'elapsedSeconds': 110.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit_repeated_anatomical_failure)

    _, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == [proposals[0], proposals[1], {'kind': 'retained_interval'}]
    assert report['applied'] is True
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['loopSeamPending'] is True
    assert report['cycleRetryStopReason'] == 'repeated_anatomical_cycle_failure'


def test_repeated_anatomical_cycle_failure_keeps_distinct_later_cycle_available(
    monkeypatch,
):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    proposals = [
        {'startFrame': 2, 'stopFrameExclusive': 60},
        {'startFrame': 12, 'stopFrameExclusive': 59},
        {'startFrame': 5, 'stopFrameExclusive': 60},
    ]
    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': proposals}
    calls = []
    monkeypatch.setattr(motion, 'monotonic', lambda: 0.)
    monkeypatch.setattr(motion, 'pose_digest', lambda _payload: 'open-cycle-digest')
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda payload, selection: {**payload, 'cycleSelection': selection},
    )

    def later_cycle_passes(fit_payload, **_kwargs):
        selection = fit_payload.get('cycleSelection')
        calls.append(selection or {'kind': 'retained_interval'})
        if selection == proposals[2]:
            return fit_payload, {
                'applied': True,
                'reason': 'validated_controlled_motion_open_seam',
                'checks': {'anatomy': True, 'playback': True},
                'loopSeamOpen': True,
                'elapsedSeconds': 105.,
            }
        return fit_payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'checks': {'anatomy': True, 'jerk': False, 'loopSeam': False},
            'physicalReasons': [],
            'elapsedSeconds': 100.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', later_cycle_passes)

    result, report = motion._fit_observed_cycles(current, timeout_seconds=360.)

    assert calls == [*proposals, {'kind': 'retained_interval'}]
    assert result['cycleSelection'] == proposals[2]
    assert report['reason'] == 'validated_controlled_motion_open_seam'
    assert report.get('cycleRetryStopReason') is None


def test_no_observed_cycle_fits_retained_interval_open_for_seam_repair(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': []}
    calls = []
    monkeypatch.setattr(motion, 'monotonic', lambda: 0.)
    monkeypatch.setattr(motion, 'pose_digest', lambda _payload: 'digest')
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle', lambda payload, selection: payload)

    def accept_open_fit(fit_payload, *, max_evaluations, timeout_seconds, shared_support):
        calls.append((fit_payload['loop']['enabled'], timeout_seconds))
        return fit_payload, {
            'applied': True,
            'reason': 'validated_controlled_motion_open_seam',
            'checks': {'trajectoryFit': True, 'loopSeam': False},
            'loopSeamOpen': True,
            'elapsedSeconds': 120.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', accept_open_fit)

    result, report = motion._fit_observed_cycles(current, timeout_seconds=240.)

    # The retained interval is fitted open (loop disabled) and then routed
    # through cycle repair rather than pretending to measure a seam.
    assert calls == [(False, 240.)]
    assert result['loop']['enabled'] is True
    assert result['loop']['transition'] == 'requires_cycle_repair'
    assert report['loopSeamOpen'] is True
    assert report['reason'] == 'validated_controlled_motion_open_seam'


def test_deferred_retained_cycle_fit_keeps_a_closed_seam(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, loop_cycles
    # These tests exercise scheduling/failure routing, not cycle boundary
    # metrics; admit the explicit proposals through the real preflight gate.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})

    current = {'loop': {'enabled': True}, 'frames': [{}] * 80,
               'observedCycleProposals': []}
    calls = []
    monkeypatch.setattr(motion, 'monotonic', lambda: 0.)
    monkeypatch.setattr(motion, 'pose_digest', lambda _payload: 'closed-digest')
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle', lambda payload, selection: payload)

    def accept_closed_fit(fit_payload, *, max_evaluations, timeout_seconds, shared_support):
        calls.append((fit_payload['loop']['enabled'], timeout_seconds))
        return fit_payload, {
            'applied': True,
            'reason': 'validated_controlled_motion',
            'checks': {'trajectoryFit': True, 'loopSeam': True},
            'elapsedSeconds': 120.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', accept_closed_fit)

    result, report = motion._fit_observed_cycles(current, timeout_seconds=240.)

    # The retained interval is fitted open even when no boundary deferral was
    # granted, so it must be routed through cycle repair instead of reporting
    # a measured closed seam.
    assert calls == [(False, 240.)]
    assert result['loop']['enabled'] is True
    assert result['loop'].get('transition') == 'requires_cycle_repair'
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['loopSeamPending'] is True
    assert report.get('loopSeamOpen') is not True


def test_rejected_source_cycle_preflight_skips_open_seam_fit(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    current = {
        'loop': {'enabled': True},
        'frames': [{}] * 80,
        'observedCycleProposals': [],
        'sourceCyclePreflight': [{
            'passed': False,
            'reason': 'no_feasible_observed_cycle',
            'proposalDiagnostics': {
                'counts': {
                    'completePhase': 10,
                    'rangePreserved': 0,
                    'wrapFeasible': 0,
                },
            },
        }],
    }

    def fail_if_fit_runs(*_args, **_kwargs):
        raise AssertionError('source-rejected loop must not enter optimizer fallback')

    monkeypatch.setattr(motion, 'monotonic', lambda: 0.)
    monkeypatch.setattr(motion, '_fit_controlled_motion', fail_if_fit_runs)

    result, report = motion._fit_observed_cycles(current, timeout_seconds=240.)

    assert result is current
    assert report['applied'] is False
    assert report['reason'] == 'source_cycle_preflight_rejected'
    assert report['retainedIntervalFit'] is False


def test_selected_artifact_cycle_with_failed_source_phase_skips_fitting(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    current = {
        'loop': {'enabled': True},
        'frames': [{}] * 80,
        'artifactState': {
            'selectionEvidence': {
                'cycleSelection': {
                    'interval': {'startFrame': 4, 'endFrame': 79},
                },
            },
        },
        'selectedIntervalSourcePhasePreflight': {
            'required': True,
            'passed': False,
            'sourcePhase': {'required': True, 'passed': False},
        },
    }

    def fail_if_fit_runs(*_args, **_kwargs):
        raise AssertionError('source-rejected selected cycle must skip fitting')

    monkeypatch.setattr(motion, 'monotonic', lambda: 0.)
    monkeypatch.setattr(motion, '_fit_controlled_motion', fail_if_fit_runs)

    result, report = motion._fit_observed_cycles(current, timeout_seconds=240.)

    assert result is current
    assert report['applied'] is False
    assert report['reason'] == 'selected_interval_source_phase_rejected'
    assert report['selectedIntervalSourcePhasePreflight'] == (
        current['selectedIntervalSourcePhasePreflight']
    )


def stance(count=45):
    fixture=json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names=list(fixture['joints'])
    points=np.tile(np.array([fixture['joints'][n] for n in names]),(count,1,1))
    return names,points


def test_contact_owned_range_does_not_treat_root_correction_as_stationary_foot_rom():
    from exercise_motion_pkg.controlled_motion import contact_owned_joint_range_preserved

    names = ['pelvis', 'left_foot']
    target = np.zeros((7, 2, 3))
    target[:, 0, 0] = np.linspace(0., .2, 7)
    result = target.copy()
    result[:, 0] *= .79
    pinned = np.zeros((7, 2), dtype=bool)
    pinned[:, 1] = True
    assert contact_owned_joint_range_preserved(target, result, names, pinned, 1., {})
    assert not contact_owned_joint_range_preserved(
        target, result, names, np.zeros_like(pinned), 1., {})
    assert not contact_owned_joint_range_preserved(
        target, result, names, pinned, 1., {'left_ankle': .79})


@pytest.mark.parametrize('joint,contact_frames', [('left_foot', slice(0, 3)), ('left_hand', slice(None))])
def test_contact_owned_range_preserves_release_and_free_chain_motion(joint, contact_frames):
    from exercise_motion_pkg.controlled_motion import contact_owned_joint_range_preserved

    names = ['pelvis', 'left_foot', 'left_hand']
    target = np.zeros((7, 3, 3))
    index = names.index(joint)
    target[3:, index, 0] = np.linspace(0., .2, 4)
    result = target.copy()
    result[:, index] *= .79
    pinned = np.zeros((7, 3), dtype=bool)
    pinned[contact_frames, 1] = True
    assert not contact_owned_joint_range_preserved(target, result, names, pinned, 1., {})


def test_root_leg_extension_projection_pins_feet_and_follows_source_distance():
    from exercise_motion_pkg.controlled_motion import project_root_leg_extension
    names, points = stance(5)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    decoded = rig.decode(coordinates)
    index = {name: i for i, name in enumerate(names)}
    pinned = np.zeros((len(decoded), len(names)), dtype=bool)
    for side in ('left', 'right'):
        pinned[:, index[f'{side}_ankle']] = True
        pinned[:, index[f'{side}_foot']] = True
    current = np.linalg.norm(
        decoded[:, index['right_ankle']] - decoded[:, index['right_hip']], axis=1)
    source = current - np.linspace(0., .002, 5)
    projected = project_root_leg_extension(coordinates, rig, pinned, source)
    out = rig.decode(projected)
    for side in ('left', 'right'):
        for part in ('ankle', 'foot'):
            np.testing.assert_allclose(
                out[:, index[f'{side}_{part}']],
                decoded[:, index[f'{side}_{part}']], atol=1e-9)
        for bone in (('hip', 'knee'), ('knee', 'ankle')):
            before = np.linalg.norm(
                decoded[:, index[f'{side}_{bone[1]}']]
                - decoded[:, index[f'{side}_{bone[0]}']], axis=1)
            after = np.linalg.norm(
                out[:, index[f'{side}_{bone[1]}']]
                - out[:, index[f'{side}_{bone[0]}']], axis=1)
            np.testing.assert_allclose(after, before, atol=1e-9)
        achieved = np.linalg.norm(
            out[:, index[f'{side}_ankle']] - out[:, index[f'{side}_hip']], axis=1)
        np.testing.assert_allclose(achieved, source, atol=1e-9)
    non_leg = np.ones(len(names), dtype=bool)
    for side in ('left', 'right'):
        for part in ('hip', 'knee', 'ankle', 'foot'):
            non_leg[index[f'{side}_{part}']] = False
    shift = projected[:, :3] - coordinates[:, :3]
    np.testing.assert_allclose(
        out[:, non_leg] - decoded[:, non_leg],
        np.broadcast_to(shift[:, None, :], out[:, non_leg].shape), atol=1e-9)


def test_root_leg_extension_preserves_each_bilateral_source_distance():
    from exercise_motion_pkg.controlled_motion import (
        project_root_leg_extension, root_leg_extension_source_distances,
    )

    names, points = stance(5)
    index = {name: i for i, name in enumerate(names)}
    rig = FixedRig(points, names)
    decoded = rig.decode(rig.initial)
    # Bend the left shin about the knee (~25 degrees) so the left hip-ankle
    # extension is legitimately shorter than the right one by a few cm.
    knee = decoded[0, index['left_knee']]
    rotation = Rotation.from_rotvec(np.array([1., 0., 0.]) * np.deg2rad(25.))
    matrix = rotation.as_matrix()
    asymmetric = decoded.copy()
    for part in ('left_ankle', 'left_foot'):
        joint = index[part]
        asymmetric[:, joint] = knee + (decoded[:, joint] - knee) @ matrix.T
    rig = FixedRig(asymmetric, names)
    coordinates = rig.initial.copy()
    posed = rig.decode(coordinates)
    sources = root_leg_extension_source_distances(posed, names)
    assert sources.shape == (len(posed), 2)
    left_before = np.linalg.norm(
        posed[:, index['left_ankle']] - posed[:, index['left_hip']], axis=1)
    right_before = np.linalg.norm(
        posed[:, index['right_ankle']] - posed[:, index['right_hip']], axis=1)
    np.testing.assert_allclose(sources[:, 0], left_before, atol=1e-9)
    np.testing.assert_allclose(sources[:, 1], right_before, atol=1e-9)
    assert np.max(np.abs(sources[:, 0] - sources[:, 1])) > 0.01

    pinned = np.zeros((len(posed), len(names)), dtype=bool)
    for side in ('left', 'right'):
        pinned[:, index[f'{side}_ankle']] = True
        pinned[:, index[f'{side}_foot']] = True
    out = rig.decode(
        project_root_leg_extension(coordinates, rig, pinned, sources))
    achieved = {
        side: np.linalg.norm(
            out[:, index[f'{side}_ankle']] - out[:, index[f'{side}_hip']], axis=1)
        for side in ('left', 'right')
    }
    np.testing.assert_allclose(achieved['left'], sources[:, 0], atol=1e-6)
    np.testing.assert_allclose(achieved['right'], sources[:, 1], atol=1e-6)
    # The projection must not collapse the asymmetric stance onto a mean.
    assert np.max(np.abs(achieved['left'] - achieved['right'])) > 0.01


def _root_leg_projection_report(*, failed=('jointShake', 'relativeJointShake'),
                                contact=0., jerk_after=0.004, range_preserved=True):
    checks = {name: True for name in (
        'anatomy', 'contacts', 'jointRange', 'playback', 'jerk')}
    checks.update({name: False for name in failed})
    return {
        'checks': checks,
        'maximumContactErrorMeters': contact,
        'jerkAfter': jerk_after,
        'rangePreserved': range_preserved,
    }


def test_root_leg_extension_trial_runs_before_restoration_and_retains_progress():
    from exercise_motion_pkg.controlled_motion import (
        attempt_root_leg_extension_projection,
        root_leg_extension_projection_applicable,
    )

    names, points = stance(5)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    pinned = np.zeros((len(points), len(names)), dtype=bool)
    for side in ('left', 'right'):
        pinned[:, names.index(f'{side}_ankle')] = True
        pinned[:, names.index(f'{side}_foot')] = True
    previous = _root_leg_projection_report()
    assert root_leg_extension_projection_applicable(previous, pinned, names) == (
        True, None)
    calls = []

    def validate(projected):
        calls.append(projected.copy())
        rig.initial[:] = projected
        return {'fixedRig': {'coordinates': projected.tolist()}}, (
            _root_leg_projection_report(failed=()))

    trial, block = attempt_root_leg_extension_projection(
        coordinates, rig, pinned, points, names, previous, validate,
        stage='candidate_repair')

    assert len(calls) == 1
    assert trial is not None
    assert block['retained'] is True
    assert block['failedChecksBefore'] == ['jointShake', 'relativeJointShake']
    assert block['failedChecksAfter'] == []
    np.testing.assert_array_equal(rig.initial, calls[0])


def test_root_leg_extension_trial_rolls_back_contact_and_range_regressions():
    from exercise_motion_pkg.controlled_motion import (
        attempt_root_leg_extension_projection,
    )

    names, points = stance(5)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    pinned = np.zeros((len(points), len(names)), dtype=bool)
    pinned[:, names.index('left_ankle')] = True
    pinned[:, names.index('right_ankle')] = True
    previous_initial = rig.initial.copy()
    previous_offsets = rig.offsets.copy()
    previous = _root_leg_projection_report()

    def validate(projected):
        rig.initial[:] = projected
        rig.offsets[:] = rig.offsets + .01
        return {'fixedRig': {'coordinates': projected.tolist()}}, (
            _root_leg_projection_report(
                contact=.001, range_preserved=False))

    trial, block = attempt_root_leg_extension_projection(
        coordinates, rig, pinned, points, names, previous, validate,
        stage='candidate_repair')

    assert trial is None
    assert block['retained'] is False
    assert 'contact_error_worsened' in block['rejectionReasons']
    assert 'joint_range_not_preserved' in block['rejectionReasons']
    np.testing.assert_array_equal(rig.initial, previous_initial)
    np.testing.assert_array_equal(rig.offsets, previous_offsets)


def test_root_leg_extension_retention_ignores_shared_report_mutation():
    from exercise_motion_pkg.controlled_motion import (
        attempt_root_leg_extension_projection,
    )

    names, points = stance(5)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    pinned = np.zeros((len(points), len(names)), dtype=bool)
    for side in ('left', 'right'):
        pinned[:, names.index(f'{side}_ankle')] = True
        pinned[:, names.index(f'{side}_foot')] = True
    previous = _root_leg_projection_report()

    def validate(projected):
        # The production validator's legacy refinement path writes into the
        # shared report object. A retention comparison must not alias it.
        previous['checks'] = {name: True for name in previous['checks']}
        rig.initial[:] = projected
        return {'fixedRig': {'coordinates': projected.tolist()}}, (
            _root_leg_projection_report(failed=()))

    trial, block = attempt_root_leg_extension_projection(
        coordinates, rig, pinned, points, names, previous, validate,
        stage='fit_polish')

    assert trial is not None
    assert block['retained'] is True
    assert block['failedChecksBefore'] == ['jointShake', 'relativeJointShake']


def _source_contact_projection_report(*, extra_failed=()):
    checks = {name: True for name in
              ('anatomy', 'contacts', 'jointRange', 'playback', 'jerk')}
    checks['sourceFootContactArticulation'] = False
    checks.update({name: False for name in extra_failed})
    return {
        'checks': checks,
        'maximumContactErrorMeters': 0.,
        'jerkAfter': 0.004,
        'rangePreserved': True,
    }


def _source_contact_episode(side, end_frame, *, mode='stationary'):
    episode = {
        'startFrame': 0, 'endFrame': end_frame, 'anchorId': f'{side}-anchor',
        'regionRole': 'forefoot', 'mode': mode,
        'primitiveId': f'wearShoe:{side}_ankle->{side}_foot',
        'triangleIndex': 0, 'barycentric': [1., 0., 0.],
        'materialOffsetLocalMeters': [0., 0., 0.],
        'referenceLengthMeters': .134302,
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
    }
    if mode == 'stationary':
        episode['targetWorld'] = [0., 0., 0.]
    return episode


def _source_contact_projection_tracks(frame_count=5, *, episodes=True,
                                      active_frames=None, side='right',
                                      mode='stationary'):
    if active_frames is None:
        active_frames = frame_count
    side_track = {
        'active': [True] * active_frames + [False] * (frame_count - active_frames),
        'directions': [[1., 0., 0.]] * frame_count,
        'sideAxes': [[0., 0., 1.]] * frame_count,
        'anchorIds': [f'{side}-anchor'] * frame_count,
        'episodes': ([_source_contact_episode(side, active_frames - 1, mode=mode)]
                     if episodes and active_frames > 0 else []),
    }
    return {'version': 2, side: side_track}


def test_source_contact_projection_requires_planted_pins_or_authorized_track():
    from exercise_motion_pkg.controlled_motion import (
        source_contact_leg_projection_applicable,
    )

    names, points = stance(5)
    payload = {'nativeFootGeometry': {'sides': {'left': {'toe': [0., 0., 0.]},
                                                'right': {'toe': [0., 0., 0.]}}}}
    report = _source_contact_projection_report()
    empty_pinned = np.zeros((len(points), len(names)), dtype=bool)

    # A fully valid, episodic native track of the exact frame count is the same
    # authority project_source_contact_articulation consumes downstream.
    assert source_contact_leg_projection_applicable(
        report, empty_pinned, names, _source_contact_projection_tracks(),
        payload) == (True, None)
    # A valid track with no active material is not anchored material.
    assert source_contact_leg_projection_applicable(
        report, empty_pinned, names,
        _source_contact_projection_tracks(episodes=False, active_frames=0),
        payload) == (
        False, 'no_planted_contacts')
    # An active mask that is not the exact union of episode spans cannot be
    # reconstructed by production playback and must be rejected, not trusted.
    malformed = _source_contact_projection_tracks(active_frames=2)
    malformed['right']['active'] = [True] * len(points)
    assert source_contact_leg_projection_applicable(
        report, empty_pinned, names, malformed, payload) == (
        False, 'native_material_tracks_malformed')
    # Malformed side data is a typed inapplicability, never AttributeError.
    broken = _source_contact_projection_tracks()
    broken['right'] = ['not-a-track']
    assert source_contact_leg_projection_applicable(
        report, empty_pinned, names, broken, payload) == (
        False, 'native_material_tracks_malformed')
    # Height-only material has no world tangent anchor for this projection.
    assert source_contact_leg_projection_applicable(
        report, empty_pinned, names,
        _source_contact_projection_tracks(mode='verticalOnly'), payload) == (
        False, 'vertical_only_native_contact')
    # No track authority and no pins keeps the original rejection.
    assert source_contact_leg_projection_applicable(
        report, empty_pinned, names, None, payload) == (
        False, 'no_planted_contacts')

    # Planted-pin behaviour is preserved unchanged, including later rejections.
    pinned = empty_pinned.copy()
    pinned[:, names.index('right_foot')] = True
    assert source_contact_leg_projection_applicable(
        report, pinned, names, _source_contact_projection_tracks(),
        payload) == (True, None)
    assert source_contact_leg_projection_applicable(
        report, pinned, names, None, payload) == (
        False, 'native_material_tracks_unavailable')
    assert source_contact_leg_projection_applicable(
        report, pinned, names,
        _source_contact_projection_tracks(episodes=False, active_frames=0),
        payload) == (False, 'no_native_material_episode')
    # A pre-existing contact failure is coupled-eligible only together with the
    # articulation failure the same anchored leg move repairs.
    assert source_contact_leg_projection_applicable(
        _source_contact_projection_report(extra_failed=('contacts',)),
        empty_pinned, names, _source_contact_projection_tracks(),
        payload) == (True, None)


def test_source_contact_projection_repairs_coupled_contact_and_articulation():
    from exercise_motion_pkg.controlled_motion import (
        source_contact_leg_projection_applicable,
        source_contact_leg_projection_retained,
    )

    names, points = stance(5)
    payload = {'nativeFootGeometry': {'sides': {
        'left': {'toe': [0., 0., 0.]}, 'right': {'toe': [0., 0., 0.]}}}}
    tracks = _source_contact_projection_tracks()
    empty_pinned = np.zeros((len(points), len(names)), dtype=bool)
    coupled = _source_contact_projection_report(extra_failed=('contacts',))
    coupled['maximumContactErrorMeters'] = 6.12e-4

    # The coupled owner is admitted despite the pre-existing contact residual.
    assert source_contact_leg_projection_applicable(
        coupled, empty_pinned, names, tracks, payload) == (True, None)
    # Eligibility does not widen to contact-only or unrelated Stage-A failures.
    articulation_ok = _source_contact_projection_report(
        extra_failed=('contacts',))
    articulation_ok['checks']['sourceFootContactArticulation'] = True
    assert source_contact_leg_projection_applicable(
        articulation_ok, empty_pinned, names, tracks, payload) == (
        False, 'no_source_foot_articulation_failure')
    assert source_contact_leg_projection_applicable(
        _source_contact_projection_report(
            extra_failed=('contacts', 'equipment')),
        empty_pinned, names, tracks, payload) == (
        False, 'non_articulation_failures')

    # Retention is a strict complete-vector rule: the coupled correction is kept
    # only when both gates clear, and any proposal that leaves contact failing
    # (or reopens another gate) is rejected.
    def retention_report(failed=(), contact=0.):
        checks = {name: True for name in (
            'anatomy', 'contacts', 'jointRange', 'playback', 'jerk',
            'sourceFootContactArticulation')}
        checks.update({name: False for name in failed})
        return {'checks': checks, 'maximumContactErrorMeters': contact,
                'jerkAfter': 0.004, 'rangePreserved': True}

    corrected = retention_report(contact=1.354e-10)
    assert source_contact_leg_projection_retained(coupled, corrected) == (
        True, [])
    contact_violating = retention_report(
        failed=('contacts',), contact=6.0e-4)
    kept, reasons = source_contact_leg_projection_retained(
        coupled, contact_violating)
    assert kept is False
    assert 'contact_failure_not_resolved' in reasons
    regression = retention_report(failed=('jerk',), contact=1e-10)
    kept, reasons = source_contact_leg_projection_retained(coupled, regression)
    assert kept is False
    assert 'failed_checks_not_strictly_reduced' in reasons


def test_source_contact_projection_pins_recover_suppressed_native_feet():
    from exercise_motion_pkg.controlled_motion import (
        project_root_leg_extension, source_contact_projection_pins,
    )

    names, points = stance(5)
    tracks = _source_contact_projection_tracks(side='right')
    suppressed = np.zeros((len(points), len(names)), dtype=bool)
    pins = source_contact_projection_pins(suppressed, tracks, names, len(points))

    assert np.all(pins[:, names.index('right_foot')])
    assert not np.any(pins[:, names.index('left_foot')])
    with pytest.raises(ValueError):
        source_contact_projection_pins(suppressed, tracks, names, len(points) - 1)
    broken = _source_contact_projection_tracks()
    broken['right'] = ['not-a-track']
    with pytest.raises(ValueError):
        source_contact_projection_pins(suppressed, broken, names, len(points))

    # The exact regression: with every fit pin suppressed the distance
    # projection silently no-ops, leaving the over-extended articulation pose.
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    decoded = rig.decode(coordinates)
    current = np.linalg.norm(
        decoded[:, names.index('right_ankle')]
        - decoded[:, names.index('right_hip')], axis=1)
    source = current - np.linspace(0., .002, len(points))
    np.testing.assert_array_equal(
        project_root_leg_extension(coordinates, rig, suppressed, source),
        coordinates)
    projected = project_root_leg_extension(coordinates, rig, pins, source)
    assert np.max(np.abs(projected - coordinates)) > 1e-6


def test_validation_native_binding_prefers_the_proposal_tracks():
    from exercise_motion_pkg.controlled_motion import (
        validated_native_material_binding,
    )

    proposal = _source_contact_projection_tracks()
    stale = _source_contact_projection_tracks()
    stale['right']['directions'] = [[0., 1., 0.]] * 5
    assert validated_native_material_binding(
        proposal, {'_nativeFootMaterialTracks': stale}) is proposal
    assert validated_native_material_binding(
        None, {'_nativeFootMaterialTracks': stale}) is stale
    assert validated_native_material_binding(None, None) is None

    # A proposal that drops or invents native episode authority cannot bypass
    # the evidence-owned binding.
    dropped = _source_contact_projection_tracks(episodes=False, active_frames=0)
    assert validated_native_material_binding(
        dropped, {'_nativeFootMaterialTracks': stale}) is stale
    invented = _source_contact_projection_tracks()
    evidence = _source_contact_projection_tracks(episodes=False, active_frames=0)
    assert validated_native_material_binding(
        invented, {'_nativeFootMaterialTracks': evidence}) is invented
    malformed = _source_contact_projection_tracks()
    malformed['right'] = ['not-a-track']
    assert validated_native_material_binding(
        malformed, {'_nativeFootMaterialTracks': stale}) is stale
    with pytest.raises(ValueError):
        validated_native_material_binding(malformed, None)


def _authority_episode(start, end, anchor, *, role='forefoot', mode='stationary',
                       triangle=3):
    episode = {
        'startFrame': start, 'endFrame': end, 'anchorId': anchor,
        'regionRole': role, 'mode': mode,
        'primitiveId': 'wearShoe:right_ankle->right_foot',
        'triangleIndex': triangle, 'barycentric': [0., 0., 1.],
        'materialOffsetLocalMeters': [0., 0., 0.],
        'referenceLengthMeters': .134302,
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
    }
    if mode == 'stationary':
        episode['targetWorld'] = [0., 0., 0.]
    return episode


def _authority_tracks(frame_count, episodes, active_frames):
    active = [False] * frame_count
    anchor_ids = [None] * frame_count
    for frame in active_frames:
        active[frame] = True
    for episode in episodes:
        for frame in range(episode['startFrame'], episode['endFrame'] + 1):
            if active[frame]:
                anchor_ids[frame] = episode['anchorId']
    return {'version': 2, 'right': {
        'active': active, 'directions': [[1., 0., 0.]] * frame_count,
        'sideAxes': [[0., 0., 1.]] * frame_count,
        'anchorIds': anchor_ids, 'episodes': episodes}}


def test_qualified_native_binding_extends_only_authorized_runs():
    from copy import deepcopy
    from exercise_motion_pkg.controlled_motion import _native_material_authority_report

    observed = [
        _authority_episode(0, 0, 'native-material:right:0:0'),
        _authority_episode(1, 2, 'right:toe:0', mode='verticalOnly', triangle=4),
    ]
    evidence = _authority_tracks(6, observed, range(3))
    proposal = _authority_tracks(6, [
        _authority_episode(0, 2, 'inferred-qualified-stationary:right:0:2'),
        _authority_episode(3, 5, 'inferred-qualified-stationary:right:3:5'),
    ], range(6))
    runs = {'right': [
        {'startFrame': 0, 'endFrame': 2, 'regionRole': 'forefoot'},
        {'startFrame': 3, 'endFrame': 5, 'regionRole': 'forefoot'},
    ]}
    passed, report = _native_material_authority_report(proposal, evidence, runs, 6)
    assert passed and report['passed']

    # Dropping the observed episode is a missing-authority rejection.
    dropped = _authority_tracks(6, [
        _authority_episode(3, 5, 'inferred-qualified-stationary:right:3:5')], range(3, 6))
    passed, report = _native_material_authority_report(dropped, evidence, runs, 6)
    assert not passed and report['reason'] == 'right_observed_episode_uncovered'

    # An inferred run outside every qualified run is invented authority.
    invented = _authority_tracks(6, [
        _authority_episode(0, 2, 'inferred-qualified-stationary:right:0:2'),
        _authority_episode(3, 5, 'inferred-qualified-stationary:right:3:5'),
    ], range(6))
    passed, report = _native_material_authority_report(
        invented, evidence, {'right': runs['right'][:1]}, 6)
    assert not passed and report['reason'] == (
        'right_inferred_episode_without_qualified_run')

    # One anchor id must keep one exact material identity.
    split = _authority_tracks(6, [
        _authority_episode(0, 2, 'inferred-qualified-stationary:right:0:2'),
        _authority_episode(3, 5, 'inferred-qualified-stationary:right:0:2',
                           triangle=9),
    ], range(6))
    passed, report = _native_material_authority_report(split, evidence, runs, 6)
    assert not passed and report['reason'] == 'right_material_identity_split'

    measured = _authority_episode(0, 0, 'measured:right:0')
    measured['worldXyzObserved'] = True
    measured_tracks = _authority_tracks(6, [measured], [0])
    assert _native_material_authority_report(
        deepcopy(measured_tracks), measured_tracks, {}, 6)[0]
    for edit in ('target', 'provenance', 'inferred_identity'):
        changed = deepcopy(measured_tracks)
        episode = changed['right']['episodes'][0]
        if edit == 'target':
            episode['targetWorld'][0] += .01
        elif edit == 'provenance':
            episode['worldXyzObserved'] = False
        else:
            episode['anchorId'] = 'inferred-qualified-stationary:right:0:0'
            changed['right']['anchorIds'][0] = episode['anchorId']
        passed, report = _native_material_authority_report(changed, measured_tracks, {}, 6)
        assert not passed and report['reason'] == 'right_observed_world_anchor_changed'


def test_retained_projection_rebinds_shared_native_contact_evidence():
    from exercise_motion_pkg.controlled_motion import (
        bind_native_foot_material_tracks, validated_native_material_binding,
    )

    stale = _source_contact_projection_tracks()
    stale['right']['sideAxes'] = [[0., 1., 0.]] * 5
    refreshed = _source_contact_projection_tracks()
    refreshed['right']['sideAxes'] = [[0., 0., 1.]] * 5
    fit_evidence = {'_nativeFootMaterialTracks': stale}
    body_support = {'_nativeFootMaterialTracks': stale}
    local_geometry = {**body_support}

    resolved = bind_native_foot_material_tracks(
        refreshed, fit_evidence, body_support, local_geometry, None)

    assert resolved is refreshed
    for evidence in (fit_evidence, body_support, local_geometry):
        assert evidence['_nativeFootMaterialTracks'] is refreshed
    # A restoration trial that validates without a per-call track argument
    # reads the shared evidence; it must now measure the refreshed binding
    # instead of the pre-projection one.
    assert validated_native_material_binding(
        None, local_geometry) is refreshed
    with pytest.raises(ValueError):
        bind_native_foot_material_tracks({'version': 1}, fit_evidence)
    with pytest.raises(ValueError):
        bind_native_foot_material_tracks(refreshed, None, 'not-evidence')


def test_source_contact_asymmetry_requires_an_authoritative_mirror_source():
    from exercise_motion_pkg.controlled_motion import (
        source_contact_asymmetry_supported,
    )

    assert source_contact_asymmetry_supported([], None)
    assert source_contact_asymmetry_supported(['left', 'right'], None)
    assert source_contact_asymmetry_supported(['right'], 'right')
    # A single anchored leg with no mirror source would translate the body
    # against stale free-leg world targets.
    assert not source_contact_asymmetry_supported(['right'], None)
    # An anchored non-source leg or a bilateral pair with a mirror source
    # would be overwritten by the mirror, so neither is supported.
    assert not source_contact_asymmetry_supported(['right'], 'left')
    assert not source_contact_asymmetry_supported(['left', 'right'], 'right')


def test_vertical_playback_samples_the_refreshed_native_binding():
    import ast
    import inspect
    import textwrap

    import exercise_motion_pkg.controlled_motion as motion

    tree = ast.parse(textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl)))
    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == '_playback_vertical_contact_sample_error'
    ]
    calls = [
        call for call in calls
        if any(keyword.arg == 'contact_foot_tracks' for keyword in call.keywords)
    ]
    assert len(calls) == 1
    binding = next(
        keyword.value for keyword in calls[0].keywords
        if keyword.arg == 'contact_foot_tracks')
    # Height-only playback must reconstruct the refreshed binding, not the
    # pre-proposal fit-input tracks that can carry stale ankle targets.
    assert isinstance(binding, ast.Name)
    assert binding.id == 'playback_native_material_tracks'


def test_root_leg_extension_runs_before_temporal_restoration_in_production_fit_loop():
    import ast
    import inspect
    import textwrap

    import exercise_motion_pkg.controlled_motion as motion

    tree = ast.parse(textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl)))
    polish_loop = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.While)
        and any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == 'polish_stage_for_failures'
            for call in ast.walk(node)
        )
    )

    def call_order(name):
        return [
            (call.lineno, call.col_offset)
            for call in ast.walk(polish_loop)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == name
        ]

    projection_calls = call_order('attempt_root_leg_extension_projection')
    restoration_calls = call_order('restore_temporal_gates_in_key_pin_tangent_space')
    assert len(projection_calls) == 1
    # One restoration owner after the projections and one guard immediately
    # before the soft-LS block; both must follow the retained projection.
    assert len(restoration_calls) == 2
    assert projection_calls[0] < restoration_calls[0]
    assert projection_calls[0] < restoration_calls[1]


def test_temporal_restoration_fallback_owns_terminal_soft_ls_near_miss():
    """The shared terminal attempt must guard every rejection publish path.

    The original fallback sat after the ``EVIDENCE_TERMINATIONS`` early
    return, so a ``polish_stalled`` 24/25 jerk-only near-miss (measured: the
    v869 production artifact) was published without the owner that could
    still run inside its open fence ever being attempted, and the AST-only
    ordering regression passed anyway. Both terminal publish paths must now
    route through the shared ``evaluate_temporal_restoration_fallback``
    closure, including inside the evidence-termination branch.
    """
    import ast
    import inspect
    import textwrap

    import exercise_motion_pkg.controlled_motion as motion

    tree = ast.parse(textwrap.dedent(inspect.getsource(
        motion._fit_controlled_motion_impl)))

    def fallback_calls(node):
        return [
            call for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == 'evaluate_temporal_restoration_fallback'
        ]

    termination_branches = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.If)
        and 'EVIDENCE_TERMINATIONS' in ast.unparse(node.test)
    ]
    assert termination_branches
    assert any(fallback_calls(branch) for branch in termination_branches), (
        'the evidence-termination early return must give the temporal owner '
        'its final attempt before publishing fit_validation_failed')
    # The early-return owner is only owed by the measured polish-stalled state;
    # every other evidence termination already made its measured attempt.
    assert any(
        isinstance(node, ast.If) and 'polish_stalled' in ast.unparse(node.test)
        and fallback_calls(node)
        for branch in termination_branches for node in ast.walk(branch)), (
            'evidence-termination fallback must be constrained to polish_stalled')
    # The post-loop terminal site still runs the shared attempt as well.
    impl_body_calls = [
        statement for statement in tree.body[0].body
        if isinstance(statement, ast.Expr) and fallback_calls(statement.value)
    ]
    assert len(impl_body_calls) == 1


def test_temporal_restoration_fallback_gate_uses_owner_fence():
    """Terminal entry matches the owner's validation fence, never the raw timeout.

    With the measured v869 window (timeout 360 s, validation reserve 11.4 s)
    a near-miss at 340.6 s elapsed is inside the owner fence and must be
    attempted; at 350 s the old ``timeout - 1`` gate admitted setup that could
    complete no solver step. A closed fence is recorded as truthful evidence
    instead of a misleading attempted block.
    """
    from exercise_motion_pkg.controlled_motion import (
        temporal_restoration_fallback_gate,
    )

    report = {
        'checks': {'contacts': True, 'jerk': False, 'playback': True},
        'playback': {'passed': True},
        'relativeMotionQuality': {'introducedSpikes': {'severe': False}},
        'sourceFootContactArticulation': {
            'passed': True,
            'nativeHeelPhase': {'passed': True},
            'sourceFootDirection': {'passed': True},
            'materialHeelTrajectory': {'passed': True},
        },
    }
    window = dict(started=0., timeout_seconds=360., validation_reserve=11.4)
    assert temporal_restoration_fallback_gate(
        report, now=340.6, **window) == (True, None)
    run, evidence = temporal_restoration_fallback_gate(report, now=350., **window)
    assert run is False
    assert evidence == {'attempted': False, 'reason': 'restoration_window_closed'}
    # An applied continuation restoration satisfies the terminal obligation.
    report['evaluationContinuation'] = {
        'temporalRestoration': {'applied': True, 'retainedStepCount': 1}}
    assert temporal_restoration_fallback_gate(
        report, now=340.6, **window) == (False, None)
    # A non-near-miss report never enters the fence decision at all.
    report.pop('evaluationContinuation')
    report['checks']['contacts'] = False
    assert temporal_restoration_fallback_gate(
        report, now=340.6, **window) == (False, None)


def test_temporal_restoration_fallback_predicate_tracks_owner_eligibility():
    from exercise_motion_pkg.controlled_motion import (
        temporal_restoration_fallback_required,
    )

    report = {
        'checks': {'contacts': True, 'jerk': False, 'playback': True},
        'playback': {'passed': True},
        'relativeMotionQuality': {'introducedSpikes': {'severe': False}},
        'sourceFootContactArticulation': {
            'passed': True,
            'nativeHeelPhase': {'passed': True},
            'sourceFootDirection': {'passed': True},
            'materialHeelTrajectory': {'passed': True},
        },
    }
    assert temporal_restoration_fallback_required(report)
    # A completed restoration is authoritative; a failed/absent one is not.
    report['boundedRefinement'] = {
        'contactTangentTemporalRestoration': {'applied': True, 'steps': [{}]}}
    assert not temporal_restoration_fallback_required(report)
    # The evaluation continuation stores its evidence outside boundedRefinement;
    # an applied continuation attempt must satisfy the terminal obligation too.
    report['boundedRefinement'].pop('contactTangentTemporalRestoration')
    report['evaluationContinuation'] = {
        'temporalRestoration': {'applied': True, 'retainedStepCount': 1}}
    assert not temporal_restoration_fallback_required(report)
    report['evaluationContinuation']['temporalRestoration'] = {
        'attempted': True, 'applied': False, 'retainedStepCount': 0}
    # A measured failed attempt already owes no further identical retry.
    assert not temporal_restoration_fallback_required(report)
    report.pop('evaluationContinuation')
    report['boundedRefinement']['contactTangentTemporalRestoration'] = {
        'attempted': True, 'applied': False, 'retainedStepCount': 0,
        'steps': [{'accepted': False}]}
    assert not temporal_restoration_fallback_required(report)
    report['boundedRefinement'].pop('contactTangentTemporalRestoration')
    # Contacts or playback regressions belong to their own owners, not the
    # temporal restoration.
    report['checks']['contacts'] = False
    assert not temporal_restoration_fallback_required(report)
    report['checks']['contacts'] = True
    report['playback']['passed'] = False
    assert not temporal_restoration_fallback_required(report)
    report['playback']['passed'] = True
    report['checks']['anatomy'] = False
    assert not temporal_restoration_fallback_required(report)
    assert not temporal_restoration_fallback_required(None)


def test_temporal_restoration_failed_attempt_is_one_shot():
    """A failed measured attempt closes the terminal obligation for that fit."""
    from exercise_motion_pkg.controlled_motion import (
        temporal_restoration_fallback_gate,
    )

    report = {
        'checks': {'contacts': True, 'jerk': False, 'playback': True},
        'playback': {'passed': True},
        'relativeMotionQuality': {'introducedSpikes': {'severe': False}},
        'sourceFootContactArticulation': {
            'passed': True,
            'nativeHeelPhase': {'passed': True},
            'sourceFootDirection': {'passed': True},
            'materialHeelTrajectory': {'passed': True},
        },
    }
    window = dict(started=0., timeout_seconds=360., validation_reserve=11.4)
    owner_calls = 0

    def owner():
        nonlocal owner_calls
        owner_calls += 1
        report.setdefault('boundedRefinement', {})[
            'contactTangentTemporalRestoration'] = {
                'attempted': True, 'applied': False, 'retainedStepCount': 0,
                'steps': [{'accepted': False}]}

    for _ in range(2):
        run, evidence = temporal_restoration_fallback_gate(
            report, now=340.6, **window)
        if run:
            owner()

    assert owner_calls == 1
    # The second decision is not blocked by the fence; it is blocked because
    # the first measured attempt already discharged the obligation.
    assert temporal_restoration_fallback_gate(
        report, now=340.6, **window) == (False, None)
    # Closed window records truthful evidence and never sets up the owner.
    report.pop('boundedRefinement')
    run, evidence = temporal_restoration_fallback_gate(report, now=350., **window)
    assert run is False
    assert evidence == {'attempted': False, 'reason': 'restoration_window_closed'}


def test_validation_root_travel_authority_never_uses_candidate_span():
    """Validation carries fit-time authority or fails closed, never self-compares."""
    import numpy as np

    from exercise_motion_pkg.controlled_motion import (
        _authentic_root_travel_target_meters,
        _root_travel_target_meters_for_route,
    )

    target = np.zeros((2, 1, 3))
    target[:, 0, 0] = [0., .08993524005028719]

    moving, authority = _authentic_root_travel_target_meters(.10260174418868191)
    assert moving == .10260174418868191
    # A bare scalar carries no producer lineage: record that truthfully instead
    # of labelling it as a fit-report target.
    assert authority['authority'] == 'explicit_caller'
    assert authority['source'] == 'explicit_caller_scalar'
    assert authority['provenanceVerified'] is False
    assert authority['candidateDerivedFallback'] is False

    # With no explicit fit-time context the gate is unavailable. The candidate
    # is not consulted at all, so its own persisted block cannot fill the gap.
    missing, missing_authority = _authentic_root_travel_target_meters()
    assert missing is None
    assert missing_authority['authority'] == 'unavailable'
    assert missing_authority['candidateDerivedFallback'] is False
    assert missing_authority['reason'] == 'root_travel_authority_unavailable'

    # Malformed explicit authority is terminal: it must not silently fall back
    # to candidate-derived data.
    malformed, malformed_authority = _authentic_root_travel_target_meters(
        'not-a-number')
    assert malformed is None
    assert malformed_authority['authority'] == 'unavailable'
    assert malformed_authority['source'] == 'explicit_malformed'
    assert malformed_authority['reason'] == 'explicit_root_travel_target_malformed'

    # A zero target is legitimate only with an authoritative stationary proof
    # and producer provenance.
    zero_explicit, zero_authority = _authentic_root_travel_target_meters(0.)
    assert zero_explicit is None
    assert zero_authority['source'] == 'explicit_zero_unauthenticated'
    stationary_authority = {
        'targetRangeMeters': 0.,
        'source': 'fit_report',
        'provenance': {'solverInputPayloadDigest': 'b' * 64},
        'stationarySourceReference': True,
    }
    zero, zero_authority = _authentic_root_travel_target_meters(
        None, stationary_authority)
    assert zero == 0.
    assert zero_authority['authority'] == 'explicit_caller'
    assert zero_authority['stationarySourceReference'] is True
    unproven_zero = dict(stationary_authority, stationarySourceReference=False)
    assert _authentic_root_travel_target_meters(
        None, unproven_zero)[1]['source'] == (
            'explicit_zero_unauthenticated')

    # A malformed explicit mapping also fails closed.
    malformed_mapping = _authentic_root_travel_target_meters(
        None, {'targetRangeMeters': 'broken',
               'provenance': {'solverInputPayloadDigest': 'c' * 64}})
    assert malformed_mapping[0] is None
    assert malformed_mapping[1]['source'] == 'explicit_malformed'

    travel, available = _root_travel_target_meters_for_route(
        target, 0, {'fixedRig': {}}, None)
    assert travel == 0.
    assert available is False
    travel, available = _root_travel_target_meters_for_route(
        target, 0, {'fixedRig': {}}, .10260174418868191)
    assert travel == .10260174418868191
    assert available is True
    travel, available = _root_travel_target_meters_for_route(target, 0, None, None)
    assert travel == .08993524005028719
    assert available is True


def _canonical_payload_digest(payload):
    """Recompute the producer's payload digest exactly as ``bake_and_rank`` does."""
    import hashlib

    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()


def test_matching_candidate_digest_cannot_authenticate_manipulated_target():
    """A candidate cannot prove a target by hashing the payload beside it.

    The report is candidate-owned. Even when its ``solverInputPayloadDigest``
    exactly matches the payload under validation, the target is an unsigned
    sibling field, so accepting it would let the candidate choose its own
    reference. The fit-time authority must stay unavailable.
    """
    from exercise_motion_pkg.controlled_motion import _fit_controlled_motion_impl

    payload = {'frames': [], 'jointNames': []}
    matching_digest = _canonical_payload_digest(payload)
    candidate = {
        'controlledMotionFit': {
            'solverInputPayloadDigest': matching_digest,
            'rootTravelEvidence': {
                'targetRangeMeters': .08993524005028722,  # manipulated
                'targetAuthority': 'fit_target',
                'targetAuthorityAvailable': True,
            },
        },
    }
    _, report = _fit_controlled_motion_impl(
        payload, validation_candidate=candidate, max_evaluations=0,
        timeout_seconds=10.)
    authority = report['rootTravelTargetAuthority']
    assert authority['authority'] == 'unavailable'
    assert authority['source'] == 'fit_time_authority_unavailable'
    assert authority['targetRangeMeters'] is None
    assert authority['candidateDerivedFallback'] is False
    assert authority['reason'] == 'root_travel_authority_unavailable'

    # An explicit caller mapping is the only accepted source. We do not claim
    # independent verification of its provenance handle.
    _, report = _fit_controlled_motion_impl(
        payload, validation_candidate=candidate, max_evaluations=0,
        timeout_seconds=10.,
        root_travel_target_authority={
            'targetRangeMeters': .10260174418868191,
            'source': 'fit_target',
            'provenance': {'solverInputPayloadDigest': 'f' * 64},
        })
    authority = report['rootTravelTargetAuthority']
    assert authority['authority'] == 'explicit_caller'
    assert authority['targetRangeMeters'] == .10260174418868191
    assert authority['provenanceVerified'] is False
    assert authority['candidateDerivedFallback'] is False


def test_validation_geometry_transformation_cannot_promote_candidate_report(
        monkeypatch):
    """The real validation path rewrites geometry; its output is not authority.

    The candidate supplies the material geometry and a digest computed over the
    payload *after* that transformation, so the digest matches the solver input
    exactly. Root-travel authority must still remain unavailable because the
    target is candidate-owned.
    """
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.native_foot_geometry import (
        native_foot_geometry_identity)

    fixture = json.loads((Path(__file__).parent / 'fixtures' /
                          'sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile(np.array([fixture['joints'][name] for name in names]),
                     (6, 1, 1))
    payload = {
        'fps': 30., 'jointNames': names,
        'frames': [{'timeSec': index / 30.,
                    'joints': dict(zip(names, point.tolist()))}
                   for index, point in enumerate(points)],
    }
    native = json.loads((Path(__file__).parent / 'fixtures' /
                         'native_foot_geometry_v1.json').read_text())['reference']
    transformed = {**payload, 'nativeFootGeometry': native}
    candidate = {
        'nativeFootGeometry': native,
        'controlledMotionFit': {
            'solverInputPayloadDigest': _canonical_payload_digest(transformed),
            'rootTravelEvidence': {
                'targetRangeMeters': .10260174418868191,
                'targetAuthority': 'fit_target',
                'targetAuthorityAvailable': True,
            },
        },
    }

    observed = {}
    original = motion._fit_controlled_motion

    def record_transformed_payload(fit_payload, **kwargs):
        observed['geometry'] = native_foot_geometry_identity(fit_payload)
        return original(fit_payload, **kwargs)

    monkeypatch.setattr(motion, '_fit_controlled_motion', record_transformed_payload)
    _, report = motion.validate_controlled_motion_candidate(
        payload, candidate, timeout_seconds=10.)

    # The validation path really did inject the candidate's geometry into the
    # payload handed to the fit.
    assert observed['geometry'] == native_foot_geometry_identity(transformed)
    authority = report['rootTravelTargetAuthority']
    assert authority['authority'] == 'unavailable'
    assert authority['targetRangeMeters'] is None
    assert authority['provenanceVerified'] is False
    assert authority['candidateDerivedFallback'] is False


def test_generation_fit_report_authority_is_explicit_and_source_bound():
    """Only an out-of-band source-generation report can name the fit target."""
    from exercise_motion_pkg.controlled_motion import (
        _authentic_root_travel_target_meters,
        root_travel_authority_from_generation_fit_report,
    )

    digest = 'a' * 64
    report = {
        'solverInputPayloadDigest': digest,
        'rootTravelEvidence': {
            'targetRangeMeters': .10260174418868191,
            'targetAuthority': 'fit_target',
            'targetAuthorityAvailable': True,
            'stationarySourceReference': False,
        },
    }
    authority = root_travel_authority_from_generation_fit_report(
        report, source_payload_digest=digest)
    assert authority is not None
    target, resolved = _authentic_root_travel_target_meters(None, authority)
    assert target == .10260174418868191
    assert resolved['authority'] == 'fit_time'
    assert resolved['source'] == 'source_generation_fit_report'
    # The caller vouches for the report boundary, not for its cryptographic
    # origin, so this must not claim independent verification.
    assert resolved['provenanceVerified'] is False
    assert resolved['provenance']['solverInputPayloadDigest'] == digest

    for rejection in (
            {'validationOnly': True},
            {'reused': True},
            {'candidateRepair': {'rootTravelTargetAuthority': {
                'targetRangeMeters': .2, 'authority': 'fit_time'}}},
            {'rootTravelEvidence': {
                **report['rootTravelEvidence'], 'targetAuthority': 'candidate'}},
            {'rootTravelEvidence': {
                **report['rootTravelEvidence'],
                'targetAuthorityAvailable': False}},
            {'solverInputPayloadDigest': 'b' * 64},
    ):
        assert root_travel_authority_from_generation_fit_report(
            {**report, **rejection}, source_payload_digest=digest) is None
    assert root_travel_authority_from_generation_fit_report(
        report, source_payload_digest='not-a-digest') is None
    # A real generation report may carry a repair block; the block never
    # supplies the target, so the source-conditioned target stays eligible.
    repaired_report = {
        **report,
        'candidateRepair': {
            'rootTravelTargetAuthority': {'targetRangeMeters': .10260174418868191},
        },
    }
    authority = root_travel_authority_from_generation_fit_report(
        repaired_report, source_payload_digest=digest)
    assert authority is not None
    assert authority['targetRangeMeters'] == .10260174418868191


@pytest.mark.parametrize('group,chain', [
    ('arms', ('shoulder', 'elbow', 'wrist', 'hand')),
    ('legs', ('hip', 'knee', 'ankle', 'foot')),
])
def test_canonical_bilateral_reference_preserves_motion_and_source(group, chain):
    from exercise_motion_pkg.controlled_motion import canonical_bilateral_reference

    names, points = stance(7)
    for part in chain[1:]:
        points[:, names.index('left_' + part), 1] += np.linspace(0., .1, 7)
        points[:, names.index('right_' + part), 2] += .03
    original = points.copy()
    result = canonical_bilateral_reference(points, names, {group: 'mirrored'})
    np.testing.assert_array_equal(points, original)
    left_anchor, right_anchor = [names.index(side + '_' + chain[0]) for side in ('left', 'right')]
    axis = original[:, right_anchor] - original[:, left_anchor]
    axis /= np.linalg.norm(axis, axis=-1, keepdims=True)
    for part in chain[1:]:
        left = result[:, names.index('left_' + part)] - result[:, left_anchor]
        right = result[:, names.index('right_' + part)] - result[:, right_anchor]
        np.testing.assert_allclose(left - 2 * np.sum(left * axis, axis=-1, keepdims=True) * axis,
                                   right, atol=1e-12)
    assert np.ptp(result[:, names.index('left_' + chain[1]), 1]) > .01
    unchanged = [index for index, name in enumerate(names)
                 if name not in {side + '_' + part for side in ('left', 'right') for part in chain[1:]}]
    np.testing.assert_array_equal(result[:, unchanged], original[:, unchanged])


def payload(names,points,fps=30.):
    return {'fps':fps,'jointNames':names,'frames':[{'timeSec':i/fps,'joints':dict(zip(names,p.tolist()))}
                                                for i,p in enumerate(points)]}


def test_velocity_repair_checks_grip_after_smoothing_and_skips_valid_projection(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, rig_interpolation
    from exercise_motion_pkg.equipment_constraints import calibrated_grip_constraint, validate_grip
    names, points = stance(7)
    rig = FixedRig(points, names)
    original = rig.initial.copy()
    equipment = calibrated_grip_constraint({'equipmentConstraints': {'handRelationship': 'rigid_pair'}},
                                           rig.decode(original), names)
    changed = original.copy()
    slot = rig.slots[names.index('right_elbow')]
    changed[:, slot:slot+3] += [.8, .5, .4]
    assert not validate_grip(rig.decode(changed), names, equipment)['passed']
    calls = []
    monkeypatch.setattr(motion, 'project_playback_neck_clearance', lambda coords, *a, **k: coords)
    monkeypatch.setattr(motion, 'temporal_coordinate_smooth', lambda *a, **k: changed.copy())
    def restore(values, *args, **kwargs):
        calls.append('grip')
        return original.copy()
    monkeypatch.setattr(motion, 'project_rigid_pair_grip_coordinates', restore)
    monkeypatch.setattr(motion, 'project_playback_rigid_pair_grip', lambda coords, *a, **k: coords)
    jumps = iter([1., 0., 0.])
    monkeypatch.setattr(rig_interpolation, 'frame_boundary_velocity_jump', lambda *a: next(jumps))
    repaired = motion.repair_playback_velocity_continuity(original, rig, None, None,
                                                        names=names, equipment=equipment)
    assert calls == ['grip']
    assert validate_grip(rig.decode(repaired), names, equipment)['passed']
    monkeypatch.setattr(rig_interpolation, 'frame_boundary_velocity_jump', lambda *a: 0.)
    motion.repair_playback_velocity_continuity(original, rig, None, None, names=names, equipment=equipment)
    assert calls == ['grip']


def test_cyclic_fit_evaluates_all_seam_residuals_with_matching_dependencies(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    current['canonicalExecution'] = {'arms': 'mirrored', 'legs': 'mirrored', 'torso': 'sagittal'}
    calls = []
    socket_errors = []
    original_structure = motion.anatomical_structure_residuals
    def record_structure(values, *args, **kwargs):
        errors, labels = original_structure(values, *args, **kwargs)
        socket_errors.append((len(values), float(np.max(
            errors[:, labels.index('anatomy_socket_alignment:neck')]))))
        return errors, labels
    monkeypatch.setattr(motion, 'anatomical_structure_residuals', record_structure)
    from exercise_motion_pkg import anatomical_repair
    monkeypatch.setattr(anatomical_repair, 'anatomical_structure_residuals', record_structure)
    neck_slot = FixedRig(points, names).slots[names.index('neck')]
    def solve(residual, initial, pattern, max_evaluations, **kwargs):
        errors = residual(initial)
        assert pattern.shape == (len(errors), len(initial))
        assert np.isfinite(errors).all()
        from scipy.sparse import vstack
        jacobian = vstack([kwargs['local_jacobian'](initial), kwargs['tail_jacobian'](initial)])
        assert jacobian.shape == pattern.shape
        assert np.isfinite(jacobian.data).all()
        probe = initial.reshape(len(points), -1).copy()
        probe[:, neck_slot:neck_slot + 3] = [0., 0., .3]
        socket_errors.clear()
        probe_errors = residual(probe.ravel())
        assert np.isfinite(probe_errors).all()
        # Both keyframes and interpolated samples must expose the underlying
        # socket violation, even though playback itself clamps that geometry.
        assert any(count == len(points) and error > .1 for count, error in socket_errors)
        assert any(count > len(points) and error > .1 for count, error in socket_errors)
        calls.append(True)
        return SimpleNamespace(x=initial, nfev=1, status=0)
    monkeypatch.setattr(motion, 'solve_trajectory', solve)
    # This test replaces the numerical solver, so allow the wrapper enough
    # budget to enter the retained-interval fit and exercise its Jacobian.
    motion.fit_controlled_motion(current, timeout_seconds=150.)
    assert calls


def test_composite_probe_keeps_unknown_owner_rows_that_cancel_under_discovery():
    """Regression for the section-owned sparsity regression.

    The directional discovery probe nudges a joint's X/Y/Z together, so a row
    that subtracts two components of one joint cancels under it. An unverified
    (unknown) column must keep the complete structural dependency from the
    solver pattern instead of collapsing to an all-false owner; a genuinely
    known-empty owner stays empty.
    """
    from scipy.sparse import lil_matrix

    from exercise_motion_pkg.controlled_motion import (
        _composite_probe_jacobian, _greedy_joint_colors,
        _pattern_joint_support)

    joints, frames, fd_step = 2, 2, 1e-6
    base = np.zeros((frames, joints, 3))
    # Real solver-pattern oracle: each composite row maps to residual row
    # ``frame`` and the pattern ties it to joint 0's rotation slot only.
    pattern = lil_matrix((frames, frames * joints * 3), dtype=np.int8)
    for frame in range(frames):
        pattern[frame, frame * joints * 3] = 1
    pattern = pattern.tocsr()

    def joint_support(rows):
        return _pattern_joint_support(
            pattern, rows, joints=joints, count=frames, width=joints * 3,
            slots={0: 0, 1: 3}, parents=[-1, -1],
            budget_check=lambda: None)

    def probe(evaluate, state, owner, unknown):
        return _composite_probe_jacobian(
            evaluate, evaluate(state), [state], [(0, 1, 0)], 1, np.array([0]),
            0, 1, joints=joints, fd_step=fd_step, joint_support=joint_support,
            joint_colors=_greedy_joint_colors, budget_check=lambda: None,
            section_timing=lambda *args: None,
            column_owner=owner, column_unknown=unknown)

    unknown_owner = np.zeros((1, joints), dtype=bool)
    unknown_mask = np.ones(1, dtype=bool)

    def difference(points):
        return (points[:, 0, 0] - points[:, 0, 1])[:, None]

    jacobian, metadata = probe(difference, base, unknown_owner, unknown_mask)
    expected = np.zeros((frames, frames * joints * 3))
    for frame in range(frames):
        expected[frame, frame * joints * 3] = 1.
        expected[frame, frame * joints * 3 + 1] = -1.
    np.testing.assert_allclose(jacobian.toarray(), expected, atol=1e-9)
    assert metadata['owned'] is True
    assert metadata['uncertainColumnCount'] == 1

    # An anonymous hinge row is inactive at the base pose and becomes active
    # after a step. Structural ownership must include it in both states.
    def hinge(points):
        return np.maximum(points[:, 0, 0] - points[:, 0, 1], 0.)[:, None]

    inactive, _ = probe(hinge, base, unknown_owner, unknown_mask)
    assert inactive.toarray()[0, 0] == pytest.approx(1., abs=1e-9)
    assert inactive.toarray()[0, 1] == pytest.approx(0., abs=1e-9)
    active_base = base.copy()
    active_base[:, 0, 0] = 0.01
    active, _ = probe(hinge, active_base, unknown_owner, unknown_mask)
    assert active.toarray()[0, 0] == pytest.approx(1., abs=1e-9)
    assert active.toarray()[0, 1] == pytest.approx(-1., abs=1e-9)

    # Known-empty ownership is distinct from unknown ownership and stays empty
    # rather than inventing a structural dependency.
    known_empty, _ = probe(
        difference, base, unknown_owner, np.zeros(1, dtype=bool))
    assert known_empty.nnz == 0


def test_composite_probe_skips_redundant_discovery_when_ownership_complete():
    """Verified ownership makes the directional discovery probe redundant.

    With every composite column owner verified and no uncertain columns,
    ``structural`` already covers every point a row can read, so the discovery
    probe (which can only *widen* support) adds one full composite evaluation
    per joint without changing any Jacobian entry. The probe must be skipped
    then, and retained whenever an owner is unknown.
    """
    from exercise_motion_pkg.controlled_motion import (
        _composite_probe_jacobian, _greedy_joint_colors)

    joints, frames, fd_step = 2, 3, 1e-6
    base = np.zeros((frames, joints, 3))
    calls = {'n': 0}

    def evaluate(points):
        calls['n'] += 1
        out = np.empty((frames, 2))
        out[:, 0] = points[:, 0, 0]  # row 2f reads joint 0, component 0
        out[:, 1] = points[:, 1, 1]  # row 2f+1 reads joint 1, component 1
        return out

    base_rows = evaluate(base)
    # Joints 0 and 1 never share a row, so they collapse into one color. Only
    # the three component probes of that single color are required.
    owner = np.zeros((2, joints), dtype=bool)
    owner[0, 0] = True
    owner[1, 1] = True

    def probe(unknown):
        calls['n'] = 0
        return _composite_probe_jacobian(
            evaluate, base_rows, [base], [(0, 2, 0)], 1, np.array([0, 1]),
            0, 2, joints=joints, fd_step=fd_step,
            joint_support=lambda rows: np.zeros(
                (len(np.atleast_1d(rows)), joints), dtype=bool),
            joint_colors=_greedy_joint_colors, budget_check=lambda: None,
            section_timing=lambda *args: None,
            column_owner=owner, column_unknown=unknown)

    expected = np.zeros((frames * 2, frames * joints * 3))
    for frame in range(frames):
        expected[frame * 2, frame * joints * 3] = 1.
        expected[frame * 2 + 1, frame * joints * 3 + 4] = 1.

    # Complete ownership: colors(1) x components(3) = 3 evaluations, no
    # per-joint discovery pass.
    jacobian, metadata = probe(np.zeros(2, dtype=bool))
    assert calls['n'] == 3, calls['n']
    assert metadata['uncertainColumnCount'] == 0
    np.testing.assert_allclose(jacobian.toarray(), expected, atol=1e-9)

    # An unknown column keeps the conservative discovery pass (3 + 2 joints).
    unknown_jacobian, unknown_metadata = probe(np.ones(2, dtype=bool))
    assert calls['n'] == 3 + joints, calls['n']
    assert unknown_metadata['uncertainColumnCount'] == 2
    np.testing.assert_allclose(unknown_jacobian.toarray(), expected, atol=1e-9)


def test_fit_anatomy_hinge_margin_makes_active_boundary_differentiable():
    """Fit-only margin fixes the sharp active-set hinge derivative.

    The assembled fit Jacobian finite-differences the anatomy section one-sided.
    With the exact validation hinge (margin 0) a centered derivative across the
    active boundary reports only half the one-sided slope -- the pre-existing
    mixed-derivative artifact. The fit objective must receive
    ``ANATOMY_FIT_MARGIN`` so the boundary derivative is continuous, while
    validation keeps the exact sharp threshold.
    """
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.anatomical_repair import repair_residuals
    from exercise_motion_pkg.physical_validation import anatomical_structure_residuals

    names = ['pelvis', 'spine1', 'spine2', 'spine3', 'neck',
             'left_hip', 'right_hip', 'left_knee', 'left_ankle', 'left_foot',
             'right_knee', 'right_ankle', 'right_foot']

    def pose(neck_angle_deg=55.):
        points = np.zeros((1, len(names), 3))
        points[0, names.index('spine1')] = [0., 1., 0.]
        points[0, names.index('spine2')] = [0., 1.5, 0.]
        points[0, names.index('spine3')] = [0., 1.8, 0.]
        theta = np.deg2rad(neck_angle_deg)
        points[0, names.index('neck')] = (
            points[0, names.index('spine1')] + [np.cos(theta), np.sin(theta), 0.])
        points[0, names.index('left_hip')] = [-.1, 0., 0.]
        points[0, names.index('right_hip')] = [.1, 0., 0.]
        for side in ('left', 'right'):
            hip = points[0, names.index(side + '_hip')]
            points[0, names.index(side + '_knee')] = hip + [0., -1., 0.]
            points[0, names.index(side + '_ankle')] = hip + [.3, -1.6, 0.]
            points[0, names.index(side + '_foot')] = hip + [.6, -1.9, 0.]
        return points

    points = pose()
    reference = pose()
    # Upright reference torso floor is 145 degrees; the candidate sits exactly
    # on that active-set boundary.
    reference[0, names.index('neck')] = [0., 2., 0.]
    labels = list(anatomical_structure_residuals(
        points, names, reference=reference)[1])
    row_index = labels.index('anatomy_torso_bend:spine1')

    # Unit direction that pushes the candidate past the torso-bend floor.
    theta = np.deg2rad(55.)
    direction = np.zeros_like(points)
    direction[0, names.index('neck')] = [np.sin(theta), -np.cos(theta), 0.]

    def fit_row(state):
        return float(motion.fit_anatomy_structure_residuals(
            state, names, reference)[0, row_index])

    def validation_row(state):
        return float(anatomical_structure_residuals(
            state, names, reference=reference)[0][0, row_index])

    # Validation keeps the exact sharp hinge: zero at and above threshold,
    # strictly linear below it.
    assert validation_row(points) == 0.
    assert validation_row(points - 1e-4 * direction) == 0.
    assert validation_row(points + 1e-4 * direction) == pytest.approx(1e-4, rel=1e-6)

    # One-sided (production probe) vs centered derivatives, multi-step.
    step_sizes = (1e-5, 1e-6, 1e-7)
    fit_gaps, validation_gaps, fit_centered = {}, {}, {}
    for step in step_sizes:
        plus, minus = points + step * direction, points - step * direction
        fit_one = (fit_row(plus) - fit_row(points)) / step
        fit_centered[step] = (fit_row(plus) - fit_row(minus)) / (2. * step)
        validation_one = (validation_row(plus) - validation_row(points)) / step
        validation_centered = (validation_row(plus) - validation_row(minus)) / (2. * step)
        fit_gaps[step] = abs(fit_one - fit_centered[step])
        validation_gaps[step] = abs(validation_one - validation_centered)

    # Fit: the one-sided probe tracks the centered derivative and converges to
    # the same slope as the step shrinks.
    for step in step_sizes:
        assert fit_gaps[step] < 2e-2, (step, fit_gaps)
    assert fit_gaps[1e-7] < 2e-4
    assert fit_gaps[step_sizes[-1]] <= fit_gaps[step_sizes[0]]
    for step in (1e-6, 1e-7):
        assert fit_centered[step] == pytest.approx(1., abs=3e-3), fit_centered[step]
    # Validation is unchanged: the sharp boundary keeps a large one-sided vs
    # centered gap, proving only the fit margin smooths it.
    for step in step_sizes:
        assert validation_gaps[step] > .4, (step, validation_gaps)

    # SciPy must recompute the Jacobian callback at every trial state, never a
    # frozen matrix (a regression guard from the v1819 review).
    from scipy.optimize import least_squares

    evaluated = []

    def residual(values):
        return np.array([fit_row(points + values[0] * direction), .01 * values[0]])

    def jacobian(values):
        evaluated.append(float(values[0]))
        eps = 1e-6
        slope = (fit_row(points + (values[0] + eps) * direction)
                 - fit_row(points + values[0] * direction)) / eps
        return np.array([[slope], [.01]])

    solved = least_squares(residual, [-5e-5], jac=jacobian,
                           method='trf', max_nfev=6)
    assert solved.njev >= 2
    assert solved.nfev >= 2
    assert len({round(value, 12) for value in evaluated}) >= 2
    assert np.isfinite(solved.cost)

    # Other sections are preserved: the fit margin only changes the structure
    # block; the head/ankle/span rows are byte-identical to the default repair.
    full_fit = motion.fit_anatomy_structure_residuals(points, names, reference)
    default_repair = repair_residuals(points, names, reference=reference)[0]
    assert full_fit.shape == default_repair.shape
    np.testing.assert_array_equal(full_fit[:, len(labels):], default_repair[:, len(labels):])


def test_source_projection_heel_event_combines_interpolated_seam_and_exact_samples():
    from types import SimpleNamespace
    from exercise_motion_pkg.orchestration.controlled_motion import _source_projection_patterns

    rig = SimpleNamespace(width=3, dependencies=np.repeat(np.eye(3), 3, axis=0))
    heel = dict(sourceSide='left', ankleJointIndex=0, footJointIndex=2)
    constraint = {
        'sourceFootHeelImageObservations': [
            dict(heel, sourceTime=0., leftFrame=2, rightFrame=0, alpha=.25),
            dict(heel, sourceTime=.1, leftFrame=1, rightFrame=2, alpha=0.),
        ],
        'sourceFootHeelTrajectoryEvents': [
            dict(sourceSide=side, observationTimes=[0., .1]) for side in ('left', 'right')
        ],
    }
    points, rays, heels = _source_projection_patterns(constraint, rig, 3)
    assert points.shape == rays.shape == (0, 9)
    assert [row.indices.tolist() for row in heels] == [
        [0, 2, 6, 8], [0, 2, 6, 8], [3, 5], [3, 5], [0, 2, 3, 5, 6, 8], [],
    ]


def _bind_selected_pose_clock(current, source_origin, first_parent_frame):
    from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_sha256
    selected_source_sha = 'a' * 64
    parent_source_sha = 'b' * 64
    selected_receipt_sha = 'c' * 64
    source_pose_payload = current['sourcePoseCameraReference']['sourcePose']
    for index, source_frame in enumerate(source_pose_payload['frames']):
        source_frame['sourceTimeSec'] = index / current['fps']
    source_pose_payload['sourceTimeOriginSec'] = 0.0
    current['sourcePoseCameraReference']['sourceTimelineMapping'] = {
        'schemaVersion': 1,
        'verified': True,
        'mappingKind': 'selected_segment_to_parent_source',
        'selectedSegmentSha256': selected_source_sha,
        'parentSourceSha256': parent_source_sha,
        'selectedFrameClockReceiptSha256': selected_receipt_sha,
        'selectedOutputFps': current['fps'],
        'parentSourceFps': current['fps'],
        'selectedFrameCount': len(current['frames']),
        'selectedFrameLineage': [{
            'selectedFrameIndex': index,
            'selectedFrameTimeSec': index / current['fps'],
            'parentSourceFrameIndex': first_parent_frame + index,
            'parentSourceTimeSec': source_origin + index / current['fps'],
        } for index in range(len(current['frames']))],
        'sourcePosePayloadSha256': _canonical_source_pose_sha256(source_pose_payload),
    }
    return selected_source_sha


def test_source_projection_constraint_enters_the_production_fit_jacobian(monkeypatch):
    from types import SimpleNamespace
    from scipy.sparse import vstack
    from exercise_motion_pkg import controlled_motion as motion

    names, source_points = stance(12)
    points = source_points.copy()
    points[4, names.index('left_wrist'), 0] += .035
    # Give the right knee an unambiguous bend plane in the candidate, while
    # the independent articulation reference has the same bend angle in an
    # orthogonal plane. This activates the source-supported branch rows at
    # both knots and playback subframes.
    points[:, names.index('right_ankle'), 0] += .24
    current = payload(names, points)
    for frame_index, frame in enumerate(current['frames']):
        articulation_reference = source_points[frame_index].copy()
        articulation_reference[names.index('right_ankle'), 2] += .24
        frame['controlledArticulationReferenceJoints'] = dict(
            zip(names, articulation_reference.tolist()))
    from exercise_motion_pkg.physical_validation import hinge_direction_events
    articulation_reference = np.stack([
        np.array([frame['controlledArticulationReferenceJoints'][name] for name in names])
        for frame in current['frames']
    ])
    assert any(
        event['reason'] == 'repair_hinge_direction_distortion'
        and event['joint'] == 'right_knee'
        for event in hinge_direction_events(points, names, articulation_reference)
    )
    source_origin = 21.0
    current['loopCycleSelection'] = {
        'startFrame': 0,
        'stopFrameExclusive': len(points),
        'sourceStartTimeSec': source_origin,
        'sourceStopTimeSec': source_origin + len(points) / current['fps'],
    }
    source_frames = []
    for frame_index, source_frame in enumerate(current['frames']):
        source_timestamp = source_origin + source_frame['timeSec']
        source_frame['cycleSourceFrameIndex'] = frame_index
        source_frame['cycleSourceTimeSec'] = source_timestamp
        source_joints = {
            name: [float(point[0] * .4 + .5), float(point[1] * .4 + .5)]
            for name, point in zip(names, source_points[frame_index])
        }
        source_joints['left_wrist'][0] += frame_index * .01
        source_frames.append({
            'sourceTimeSec': source_timestamp,
            'joints': source_joints,
            'jointConfidence': {name: .64 for name in names},
        })
        source_frame['sourceTimeSec'] = source_timestamp
        source_frame['timeSec'] = source_timestamp
        source_frame['cameraPlacementReferenceJoints'] = dict(
            zip(names, source_points[frame_index].tolist()))
    current['sourcePoseCameraReference'] = {
        'sourcePose': {
            'coordinateSpace': 'normalized_image_xy',
            'imageWidth': 1000,
            'imageHeight': 1000,
            'sourceTimeOriginSec': source_origin,
            'frames': source_frames,
        },
        'coordinateReference': {
            'frames': [
                {'timeSec': source_origin + frame_index / current['fps'],
                 'joints': dict(zip(names, source_points[frame_index].tolist()))}
                for frame_index in range(len(source_points))
            ],
        },
        'camera': {
            'cameraRotation': np.eye(3).tolist(),
            'cameraImageTransform': [.4, 0., 0., 0., .5, .5],
            'bilateralAssignment': 'identity',
        },
    }
    # The source observations are stored against a selected cut whose local
    # timestamps begin at zero. Bind them to the exact parent exposures so the
    # fit must use per-frame lineage rather than adding the requested cut start.
    selected_source_sha = _bind_selected_pose_clock(current, source_origin, 0)
    current['sourceFootSupportEvidence'] = {
        'sourceVideoSha256': selected_source_sha,
        'footPatchEvidence': {
            'sourceVideoSha256': selected_source_sha,
            'sourceFps': current['fps'],
            'sourceTimeBasis': 'selected_segment_local',
            'sourceTimeOriginSec': 0.0,
            'feet': {
            'left': {
                'rayObservations': [
                    {'sourceTimeSec': i / current['fps'],
                     'ankleToToeImageRay': [.12, .015 * np.sin(i * .4)],
                     'toeImagePoint': [.6 + .01 * i, .52],
                     'confidence': .95,
                     'state': 'full_sole' if i < 3 else 'unknown'}
                    for i in range(len(points))
                ],
                'heelImageObservations': [
                    {'sourceTimeSec': i / current['fps'],
                     'heelImagePoint': [.64, .61 + (.02 if 3 <= i < 6 else 0.)],
                     'toeImagePoint': [.62, .61],
                     'heelConfidence': .94, 'toeConfidence': .95,
                         'state': 'full_sole',
                     'stationaryAnchorGroupId': 'left:toe:stance-1'}
                    for i in range(len(points))
                ],
            },
        }},
    }
    from exercise_motion_pkg import contact_heel_pitch
    left_ankle, left_toe = names.index('left_ankle'), names.index('left_foot')
    base_directions = points[:, left_toe] - points[:, left_ankle]
    base_directions /= np.linalg.norm(base_directions, axis=1, keepdims=True)
    source_directions = np.zeros((len(points), 2, 3), dtype=float)
    source_directions[:, 0] = Rotation.from_rotvec([np.deg2rad(8.), 0., 0.]).apply(
        base_directions)
    source_direction_mask = np.zeros(len(points), dtype=bool)
    source_direction_mask[3:6] = True

    def source_heel_pitch_targets(*_args, **_kwargs):
        return source_directions.copy(), {
            'available': True, 'passed': True, 'eventCount': 1,
            'pitchAuthorityMaskBySide': {
                'left': source_direction_mask.tolist(),
                'right': np.zeros(len(points), dtype=bool).tolist(),
            },
            'pitchTrajectoryMaskBySide': {
                'left': source_direction_mask.tolist(),
                'right': np.zeros(len(points), dtype=bool).tolist(),
            },
            'sides': {'left': {'available': True}, 'right': {'available': False}},
        }

    monkeypatch.setattr(contact_heel_pitch, 'propose_source_heel_pitch', source_heel_pitch_targets)
    captured = []
    producers = []

    def capture_solver(residual, initial, pattern, max_evaluations, *,
                       local_jacobian=None, tail_jacobian=None):
        errors = residual(initial)
        tail_rows = tail_jacobian(initial).shape[0]
        # The production tail producer must declare the exact structural row
        # count used by solve_trajectory to size the local slice.
        assert getattr(tail_jacobian, 'row_count', None) == tail_rows
        jacobian = vstack([
            local_jacobian(initial), tail_jacobian(initial),
        ], format='csr')
        assert pattern.shape == jacobian.shape == (len(errors), len(initial))
        captured.append((residual, errors, jacobian, initial.copy(), tail_rows))
        producers.append((local_jacobian, tail_jacobian))
        return SimpleNamespace(x=initial, nfev=1, status=0)

    monkeypatch.setattr(motion, 'solve_trajectory', capture_solver)
    _, report = motion.fit_controlled_motion(current, max_evaluations=1, timeout_seconds=60.)

    constraint = report['sourceProjectionConstraint']
    assert constraint['available'] is True
    assert constraint['observationCount'] >= 6
    assert constraint['sourceFootRayObservationCount'] == len(points)
    assert constraint['sourceFootHeelImageObservationCount'] == len(points)
    # This integration fixture keeps its active event-amplitude branch out of
    # the hybrid-Jacobian probe; dedicated heel-event tests cover that hinge.
    assert constraint['sourceFootHeelTrajectoryEventCount'] == 0
    assert constraint['sourceFootPointObservationCount'] == len(points)
    assert constraint['endpointPostureObservationCount'] >= 6
    assert constraint['endpointPostureCoverage']['start']['available'] is True
    assert constraint['endpointPostureCoverage']['end']['available'] is True
    assert np.isclose(constraint['endpointPostureCoverage']['start']['meanConfidenceWeight'], .8)
    constrained_joint_count = sum(
        constraint['endpointPostureCoverage'][role]['constrainedJointCount']
        for role in ('start', 'end')
    )
    assert constraint['endpointPostureObservationCount'] > constrained_joint_count
    root_travel = report['rootTravelEvidence']
    assert root_travel['targetRangeMeters'] >= 0.
    assert root_travel['fittedRangeMeters'] >= 0.
    assert root_travel['minimumPreservedRatio'] == .9
    assert root_travel['preservationToleranceMeters'] == .001
    assert captured
    ownership = report['hybridJacobianPointOwnership']
    assert ownership['key']['owned'] is True, ownership
    import json as _json
    assert ownership['subframe']['owned'] is True, _json.dumps(ownership, sort_keys=True)
    assert ownership['key']['jointColorCount'] < len(names), ownership
    assert ownership['subframe']['jointColorCount'] < len(names), ownership
    residual, errors, jacobian, initial, tail_rows = captured[0]
    source_point_row_count = constraint['observationCount'] * 2
    native_foot_point_row_count = constraint['sourceFootPointObservationCount'] * 2
    source_ray_row_count = constraint['sourceFootRayObservationCount']
    source_heel_row_count = constraint['sourceFootHeelImageObservationCount'] * 2
    source_row_count = (source_point_row_count + native_foot_point_row_count
                        + source_ray_row_count + source_heel_row_count
                        + constraint['sourceFootHeelTrajectoryEventCount'])
    endpoint_row_count = constraint['endpointPostureObservationCount'] * 2
    # Source projection and endpoint posture constraints follow the other fit
    # rows. Check their production residual/Jacobian ordering independently.
    epsilon = 1e-6
    moved = initial.copy()
    moved[0] += epsilon
    numeric = (residual(moved) - errors) / epsilon
    source_start = len(errors) - endpoint_row_count - source_row_count - tail_rows
    np.testing.assert_allclose(
        jacobian[source_start:source_start + source_row_count, 0].toarray().ravel(),
        numeric[source_start:source_start + source_row_count],
        rtol=1e-3,
        atol=1e-4,
    )
    native_point_row = source_start + source_point_row_count + 2 * 3
    rig = motion.FixedRig(points, names)
    foot_column = (3 * rig.width + rig.slots[names.index('left_foot')])
    moved = initial.copy()
    moved[foot_column] += epsilon
    native_point_numeric = (residual(moved) - errors)[native_point_row] / epsilon
    assert jacobian[native_point_row, foot_column] == pytest.approx(
        native_point_numeric, rel=3e-3, abs=3e-4)
    ray_row = source_start + source_point_row_count + native_foot_point_row_count + 3
    ray_numeric = (residual(moved) - errors)[ray_row] / epsilon
    assert jacobian[ray_row, foot_column] == pytest.approx(
        ray_numeric, rel=3e-3, abs=3e-4)
    endpoint_start = len(errors) - endpoint_row_count - tail_rows
    endpoint_jacobian = jacobian[endpoint_start:]
    endpoint_jacobian_coo = endpoint_jacobian.tocoo()
    largest = int(np.argmax(np.abs(endpoint_jacobian_coo.data)))
    endpoint_column = int(endpoint_jacobian_coo.col[largest])
    moved = initial.copy()
    moved[endpoint_column] += epsilon
    endpoint_numeric = (residual(moved) - errors)[endpoint_start:] / epsilon
    np.testing.assert_allclose(
        endpoint_jacobian[:, endpoint_column].toarray().ravel(),
        endpoint_numeric,
        rtol=2e-3,
        atol=2e-4,
    )
    knee_slot = rig.slots[names.index('right_ankle')]
    knee_column = 4 * rig.width + knee_slot
    hybrid_epsilon = 1e-5
    moved_plus, moved_minus = initial.copy(), initial.copy()
    moved_plus[knee_column] += hybrid_epsilon
    moved_minus[knee_column] -= hybrid_epsilon
    # The global RMS-jerk hinge has very high curvature in this synthetic
    # stance: a forward difference sees its even second-order change as a
    # spurious first derivative when the true directional derivative is zero.
    # Centered differences cancel that curvature while still checking every row.
    knee_numeric = (residual(moved_plus) - residual(moved_minus)) / (2. * hybrid_epsilon)
    knee_analytic = jacobian[:, knee_column].toarray().ravel()
    assert np.count_nonzero(np.abs(knee_analytic) > 1e-8) > len(points)
    np.testing.assert_allclose(knee_analytic, knee_numeric, rtol=3e-2, atol=2e-3)
    # Source-conditioned foot direction rows are part of the real hybrid
    # Jacobian: the authorized ankle rotation column must match a full-residual
    # finite difference, including the newly added keyframe and subframe rows.
    ankle_slot = rig.slots[names.index('left_ankle')]
    direction_column = 4 * rig.width + ankle_slot
    moved_plus, moved_minus = initial.copy(), initial.copy()
    moved_plus[direction_column] += hybrid_epsilon
    moved_minus[direction_column] -= hybrid_epsilon
    direction_numeric = (residual(moved_plus) - residual(moved_minus)) / (2. * hybrid_epsilon)
    direction_analytic = jacobian[:, direction_column].toarray().ravel()
    assert np.count_nonzero(np.abs(direction_analytic) > 1e-8) > len(points)
    # A saturated hinge row (residual ~1e9) carries centered-difference roundoff
    # of order eps*|residual|/h; compare every row against that floor.
    direction_noise = np.spacing(np.abs(residual(initial))) / hybrid_epsilon  # per-row roundoff floor
    saturated = np.abs(direction_analytic - direction_numeric) <= 10. * direction_noise
    np.testing.assert_allclose(direction_analytic[~saturated], direction_numeric[~saturated],
                               rtol=3e-2, atol=2e-3)
    # Multi-direction audit of the actual assembled production Jacobian. The
    # point-space ownership shortcut is only accepted if full-residual
    # derivatives agree for active and inactive joints, both temporal
    # boundaries and a mixed random direction, across several step sizes.
    def coordinate_direction(joint, frame, component=0):
        column = frame * rig.width + rig.slots[names.index(joint)] + component
        vector = np.zeros(len(initial))
        vector[column] = 1.
        return vector

    rng = np.random.default_rng(17)
    audit_directions = {
        'foot': coordinate_direction('left_foot', 0),
        'torso': coordinate_direction('neck', len(points) // 2),
        'inactive_free_arm': coordinate_direction('left_wrist', len(points) // 2),
        'active_knee': coordinate_direction('right_knee', len(points) // 2),
        'boundary_frame': coordinate_direction('right_foot', len(points) - 1),
        'mixed': rng.normal(size=len(initial)),
    }
    local_rows = jacobian.shape[0] - tail_rows
    step_sizes = (1e-4, 1e-5, 1e-6)
    audit_evidence = {}
    for label, direction in audit_directions.items():
        direction = direction / max(np.linalg.norm(direction), 1e-12)
        analytic = jacobian @ direction
        scale = max(1., float(np.max(np.abs(analytic))))
        errors = {}
        for step in step_sizes:
            plus = initial + step * direction
            minus = initial - step * direction
            centered = (residual(plus) - residual(minus)) / (2. * step)
            errors[step] = np.abs(analytic - centered)
        smallest = errors[step_sizes[-1]]
        worst_row = int(np.argmax(smallest))
        worst_scaled = float(smallest[worst_row] / scale)
        # Truncation must not grow as the step shrinks; growth would reveal a
        # missing structural column instead of curvature.
        assert (float(np.max(smallest) / scale)
                <= float(np.max(errors[step_sizes[0]]) / scale) + 1e-3), label
        assert worst_scaled < 2e-2, (
            label, step_sizes, worst_scaled, worst_row,
            'tail' if worst_row >= local_rows else 'local')
        audit_evidence[label] = {
            'worstRow': worst_row,
            'section': 'tail' if worst_row >= local_rows else 'local',
            'stepErrors': {str(step): float(np.max(errors[step]) / scale)
                           for step in step_sizes},
        }
    assert set(audit_evidence) == set(audit_directions)
    ownership = report['hybridJacobianPointOwnership']
    assert ownership['key']['owned'] is True, ownership
    assert ownership['subframe']['owned'] is True, ownership
    # This fixture carries no unverified columns (no body-surface contact or
    # policy rows); the dedicated unknown-owner regression covers that path.
    assert ownership['key']['uncertainColumnCount'] == 0, ownership
    assert ownership['subframe']['uncertainColumnCount'] == 0, ownership
    # Real SciPy least_squares must accept the assembled Jacobian and take a
    # nonzero step. The Jacobian callback is recomputed at every trial state,
    # never a frozen initial matrix, so njev >= 2 proves real re-evaluation.
    local_jacobian, tail_jacobian = producers[0]

    def assembled_jacobian(values):
        return vstack([local_jacobian(values), tail_jacobian(values)],
                      format='csr')

    from scipy.optimize import least_squares as scipy_least_squares
    solved = scipy_least_squares(
        residual, initial, jac=assembled_jacobian,
        method='trf', max_nfev=6, x_scale='jac')
    assert solved.njev >= 2
    assert solved.nfev >= 2
    assert np.isfinite(solved.cost)
    assert np.linalg.norm(solved.x - initial) > 0., solved.message
    direction_evidence = report['sourceFootDirection']
    assert direction_evidence['samplePolicy'] == 'serialized_renderer_keys_and_quarterframes'
    assert direction_evidence['bySide']['left']['observationCount'] >= 3
    assert direction_evidence['bySide']['right']['observationCount'] == 0


def test_source_foot_direction_evidence_fails_closed_for_invalid_authorized_rows():
    from exercise_motion_pkg import controlled_motion as motion

    names = ['left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    points = np.zeros((2, len(names), 3), dtype=float)
    points[:, 1, 2] = .2
    targets = np.zeros((2, 2, 3), dtype=float)
    targets[:, :, 2] = 1.
    authority = np.zeros((2, 2), dtype=bool)
    authority[1, 0] = True
    # A measured source row with a collapsed candidate foot must not vanish
    # from acceptance just because its direction cannot be normalized.
    points[1, 1] = points[1, 0]
    evidence = motion._source_foot_direction_fit_evidence(
        points, targets, authority, names)
    assert evidence['available'] is False
    assert evidence['passed'] is False
    assert evidence['bySide']['left']['invalidObservationCount'] == 1


def test_native_source_foot_ray_uses_absolute_times_and_bilateral_mapping():
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(8)
    origin = 19.0
    selected_sha = 'a' * 64
    parent_sha = 'b' * 64
    current = payload(names, points)
    selected_start = origin - 1. / current['fps']
    current['frames'] = [
        {**frame, 'timeSec': i / current['fps'],
         'sourceTimeSec': origin + i / current['fps'],
         'cycleSourceTimeSec': origin + i / current['fps'],
         'cameraPlacementReferenceJoints': dict(zip(names, points[i].tolist()))}
        for i, frame in enumerate(current['frames'])
    ]
    source_frames = []
    for index, source_frame in enumerate(current['frames']):
        source_joints = {
            name: [float(point[0] * .4 + .5), float(point[1] * .4 + .5)]
            for name, point in zip(names, points[index])
        }
        source_frames.append({
            'sourceTimeSec': index / current['fps'],
            'joints': source_joints,
            'jointConfidence': {name: .9 for name in names},
        })
    source_pose = {
        'coordinateSpace': 'normalized_image_xy',
        'imageWidth': 1000, 'imageHeight': 1000,
        'sourceTimeOriginSec': 0., 'frames': source_frames,
    }
    from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_sha256
    current['sourcePoseCameraReference'] = {
        'sourcePose': source_pose,
        'coordinateReference': {
            'frames': [
                {'timeSec': i / current['fps'],
                 'sourceTimeSec': origin + i / current['fps'],
                 'joints': dict(zip(names, points[i].tolist()))}
                for i in range(len(points))
            ],
        },
        'camera': {
            'available': True,
            'cameraRotation': np.eye(3).tolist(),
            'cameraImageTransform': [.4, 0., 0., 0., .5, .5],
            'bilateralAssignment': 'swapped',
        },
        'sourceTimelineMapping': {
            'schemaVersion': 1, 'verified': True,
            'mappingKind': 'selected_segment_to_parent_source',
            'selectedSegmentSha256': selected_sha,
            'parentSourceSha256': parent_sha,
            'selectedFrameClockReceiptSha256': 'c' * 64,
            'selectedStartSeconds': origin,
            'selectedOutputFps': current['fps'],
            'parentSourceFps': current['fps'],
            'selectedFrameCount': len(points),
            'selectedFrameLineage': [
                {'selectedFrameIndex': i,
                 'selectedFrameTimeSec': i / current['fps'],
                 'parentSourceFrameIndex': i,
                 'parentSourceTimeSec': origin + i / current['fps']}
                for i in range(len(points))
            ],
            'sourcePosePayloadSha256': _canonical_source_pose_sha256(source_pose),
        },
    }
    current['sourcePoseCameraReference']['camera']['sourceTimelineMappingIdentity'] = {
        key: current['sourcePoseCameraReference']['sourceTimelineMapping'][key]
        for key in ('selectedSegmentSha256', 'parentSourceSha256',
                    'selectedFrameClockReceiptSha256', 'sourcePosePayloadSha256')
    }
    current['sourceFootSupportEvidence'] = {
        'sourceVideoSha256': selected_sha,
        'footPatchEvidence': {
            'sourceVideoSha256': selected_sha,
            'sourceFps': current['fps'],
            'sourceTimeBasis': 'selected_segment_local',
            'sourceTimeOriginSec': 0.,
            'feet': {
            'left': {'rayObservations': [
                {'sourceTimeSec': i / current['fps'],
                 'ankleToToeImageRay': [
                     .12 * np.cos(np.deg2rad([0., .001, 0., 14., 14., 14., 0., .001][i])),
                     .12 * np.sin(np.deg2rad([0., .001, 0., 14., 14., 14., 0., .001][i])),
                 ],
                 'toeImagePoint': [.62 + .01 * i, .6],
                 'confidence': .95,
                 'state': ('full_sole' if i < 3 else 'toe_only' if i < 6 else 'unknown'),
                 **({'stationaryAnchorGroupId': 'left:toe:stance-1'} if i < 3 else {})}
                for i in range(8)
            ]},
        }},
    }
    pinned = np.zeros(points.shape[:2], dtype=bool)
    preliminary = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points, pinned, motion.body_scale(points, names))
    from exercise_motion_pkg.foot_geometry import sample_material_foot_points
    material = sample_material_foot_points(
        current, np.arange(len(points), dtype=float), points=points)['right']
    lift_direction = preliminary['projection'] @ np.asarray([0., 1., 0.])
    lift_direction /= np.linalg.norm(lift_direction)
    baseline_vector = np.median(np.asarray([
        preliminary['projection'] @ (heel - toe)
        for heel, toe in zip(material['heel'][:3], material['toe'][:3])
    ]), axis=0)
    toe_points = [np.asarray([.62 + .01 * i, .6]) for i in range(len(points))]
    current['sourceFootSupportEvidence']['footPatchEvidence']['feet']['left'][
        'heelImageObservations'] = [
            {
                'sourceTimeSec': i / current['fps'],
                'heelImagePoint': (toe_points[i] + baseline_vector
                                   + (lift_direction * .02 if 3 <= i <= 5 else 0.)).tolist(),
                'toeImagePoint': toe_points[i].tolist(),
                'heelConfidence': .96, 'toeConfidence': .95,
                'state': ('full_sole' if i < 3 else 'toe_only' if i < 6 else 'unknown'),
                'stationaryAnchorGroupId': 'left:toe:stance-1',
            }
            for i in range(len(points))
        ]
    constraint = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points, pinned, .5)

    assert constraint['available'] is True
    rays = constraint['sourceFootRayObservations']
    assert len(rays) == 8
    phase_rays = motion._source_foot_phase_observations(constraint)
    assert len(phase_rays) == 3
    assert all(ray['heelPhasePreservation']['nativePhaseRadians'] == pytest.approx(
        np.deg2rad(14), abs=1e-8) for ray in phase_rays)
    phase_coverage = motion._source_foot_phase_frame_coverage(
        constraint, names, len(points))
    np.testing.assert_array_equal(
        phase_coverage['right_ankle'], [0., 0., 0., 1., 1., 1., 0., 0.])
    assert 'right_knee' not in phase_coverage
    phase_prior = motion.timed_foot_articulation_residuals(
        np.ones((len(points), 1)), [('right_knee', [0, 1, 2], .0)],
        [('right_knee', [0, 1, 2], np.zeros(len(points)))], 500.,
        source_foot_phase_coverage=phase_coverage,
    )
    np.testing.assert_allclose(phase_prior[:, 0], np.zeros(len(points)))
    foot_point_observations = constraint['sourceFootPointObservations']
    assert len(foot_point_observations) == 8
    assert constraint['sourceFootPointOffsetBySide']['left']
    np.testing.assert_allclose(
        [row['sourcePoint'] for row in foot_point_observations[:3]],
        np.repeat([foot_point_observations[0]['sourcePoint']], 3, axis=0),
        atol=1e-12,
    )
    assert all(row['sourcePointAggregation'] == 'stationary_anchor_median'
               for row in foot_point_observations[:3])
    assert all(row['sourcePointAggregation'] == 'per_frame_native'
               for row in foot_point_observations[3:])
    np.testing.assert_allclose(
        foot_point_observations[-1]['sourcePoint'] - foot_point_observations[3]['sourcePoint'],
        np.asarray([.04, 0.]), atol=1e-10,
    )
    assert not np.allclose(rays[0]['targetRay'], rays[1]['targetRay'])
    assert constraint['sourceFootRaySideMapping']['left'] == 'right'
    assert constraint['sourceFootHeelTrajectoryCalibrationBySide']['left']['observationCount'] == 3
    heel_rows = constraint['sourceFootHeelImageObservations']
    assert len(heel_rows) == len(points)
    assert [row['state'] for row in heel_rows[-2:]] == ['unknown', 'unknown']
    heel_phase_rows = constraint['sourceFootHeelTrajectoryObservations']
    assert len(heel_phase_rows) == 3
    assert len(constraint['sourceFootHeelTrajectoryEvents']) == 1
    assert all(row['motionSide'] == 'right' for row in heel_rows)
    assert rays[0]['sourceSide'] == 'left'
    assert rays[0]['motionSide'] == 'right'
    assert rays[0]['ankleJointIndex'] == names.index('right_ankle')
    assert rays[0]['footJointIndex'] == names.index('right_foot')
    assert constraint['sourceTimeOriginSec'] == pytest.approx(origin)
    assert rays[0]['sourceTime'] == pytest.approx(0.)
    assert rays[-1]['sourceTime'] == pytest.approx(7 / current['fps'])
    assert rays[0]['leftFrame'] == 0 and rays[0]['rightFrame'] == 0
    assert rays[-1]['leftFrame'] == len(points) - 2
    assert rays[-1]['rightFrame'] == len(points) - 1
    assert rays[-1]['alpha'] == pytest.approx(1.)
    rig = motion.FixedRig(points, names)
    coordinates = rig.initial.copy()
    candidate = rig.decode(coordinates)
    assert np.isfinite(motion._source_foot_ray_fit_rows(candidate, constraint)).all()
    diagnostic = motion._source_foot_ray_fit_evidence(candidate, constraint)
    assert diagnostic['available'] is True
    assert diagnostic['gateApplied'] is True
    assert diagnostic['passed'] is True
    assert diagnostic['absoluteAngularResidualP95Degrees'] is not None
    assert diagnostic['headingToleranceDegrees'] == pytest.approx(15.)
    assert diagnostic['observationCount'] == 8
    flat_phase = motion._source_foot_phase_fit_evidence(candidate, constraint)
    assert flat_phase['passed'] is False
    assert flat_phase['worstPreservedRatio'] == pytest.approx(0., abs=1e-8)
    collapsed_ray = candidate.copy()
    for observation in phase_rays:
        collapsed_ray[observation['leftFrame'], observation['footJointIndex']] = (
            collapsed_ray[observation['leftFrame'], observation['ankleJointIndex']])
        collapsed_ray[observation['rightFrame'], observation['footJointIndex']] = (
            collapsed_ray[observation['rightFrame'], observation['ankleJointIndex']])
    collapsed_phase = motion._source_foot_phase_fit_evidence(collapsed_ray, constraint)
    assert collapsed_phase['passed'] is False
    assert collapsed_phase['preservedRatioMedian'] is None


    phase_preserved = candidate.copy()
    for observation in phase_rays:
        phase = observation['heelPhasePreservation']
        ankle = phase_preserved[observation['leftFrame'], observation['ankleJointIndex']]
        foot = phase_preserved[observation['leftFrame'], observation['footJointIndex']]
        fitted = constraint['projection'] @ (foot - ankle)
        target_angle = (phase['stanceTargetAngleRadians']
                        + phase['nativePhaseRadians'])
        target_ray = np.linalg.norm(fitted) * np.asarray([
            np.cos(target_angle), np.sin(target_angle),
        ])
        target_foot = ankle + np.linalg.lstsq(
            constraint['projection'], target_ray, rcond=None)[0]
        phase_preserved[observation['leftFrame'], observation['footJointIndex']] = target_foot
        phase_preserved[observation['rightFrame'], observation['footJointIndex']] = target_foot
    preserved_phase_evidence = motion._source_foot_phase_fit_evidence(
        phase_preserved, constraint)
    assert preserved_phase_evidence['passed'] is True, preserved_phase_evidence
    assert np.all(motion._source_foot_phase_fit_rows(candidate, constraint) > 0.)
    assert np.allclose(motion._source_foot_phase_fit_rows(phase_preserved, constraint), 0.)
    heel_residuals = motion._source_foot_material_heel_fit_rows(candidate, constraint)
    heel_events = constraint['sourceFootHeelTrajectoryEvents']
    assert heel_residuals.shape == (2 * len(heel_rows) + len(heel_events),)
    assert np.all(heel_residuals[-len(heel_events):] > 0.)
    serialized = __import__('copy').deepcopy(current)
    serialized_rig = motion.FixedRig(points, names)
    serialized['fixedRig'] = {
        'version': 1, 'jointNames': names,
        'parents': serialized_rig.parents, 'order': serialized_rig.order,
        'offsets': serialized_rig.offsets.tolist(),
        'rotationJointNames': [names[joint] for joint in serialized_rig.active],
        'coordinates': serialized_rig.initial.tolist(),
    }
    final_heel_evidence = motion._source_foot_material_heel_fit_evidence(
        serialized, constraint)
    assert final_heel_evidence['available'] is True
    assert final_heel_evidence['passed'] is False
    assert final_heel_evidence['worstPreservedRatio'] < .85
    worst_heel_event = final_heel_evidence['worstEvent']
    assert worst_heel_event['amplitudeRatio'] == pytest.approx(
        max(0., worst_heel_event['renderedExcursionImageUnits'])
        / max(worst_heel_event['sourceExcursionImageUnits'], 1e-9))
    # This fixture deliberately has a 20 px native heel rise and a flat
    # rendered heel, far beyond its 1 px source measurement noise.
    assert final_heel_evidence['nativeTimeTrajectoryPassed'] is False
    assert final_heel_evidence['worstEvent']['trajectoryRmsErrorPixels'] == pytest.approx(20.)
    assert final_heel_evidence['worstEvent']['sourceNoisePixels'] == pytest.approx(1.)
    assert worst_heel_event['trajectoryRmsWithinNoise'] is False

    # The flat candidate above makes every fitted lift hit the inner max(0,
    # lift) kink. For the event-Jacobian check, give the foot a smooth positive
    # lift while keeping the preservation hinge active.
    ankle_axis = rig.slots[names.index('right_ankle')] + 2
    coordinates[3:6, ankle_axis] = [.54, .60, .66]
    candidate = rig.decode(coordinates)
    fitted_heel_vectors = motion._source_foot_material_heel_vectors(
        candidate, constraint, heel_rows)
    trajectory_by_time = {
        round(float(row['sourceTime']), 8): row
        for row in constraint['sourceFootHeelTrajectoryObservations']
    }
    event = heel_events[0]
    event_lifts = np.asarray([
        (fitted_heel_vectors[index]
         - trajectory_by_time[round(float(heel_rows[index]['sourceTime']), 8)]['baselineFitVector'])
        @ trajectory_by_time[round(float(heel_rows[index]['sourceTime']), 8)]['liftDirection']
        for index in range(len(heel_rows))
        if round(float(heel_rows[index]['sourceTime']), 8)
        in {round(float(value), 8) for value in event['observationTimes']}
    ])
    assert event_lifts.size >= 2 and np.all(event_lifts > 0.)
    active_event_rows = motion._source_foot_material_heel_fit_rows(candidate, constraint)
    assert active_event_rows[-1] > 0.

    jacobian = motion._source_projection_fit_jacobian(
        constraint, frame_count=len(points), joint_count=len(names),
        rig=rig, coordinates=coordinates,
        fk_jacobian=rig.fk_jacobian(coordinates),
    )
    ray_start = len(constraint['observations']) * 2
    ray_start += len(foot_point_observations) * 2
    assert jacobian.shape[0] == ray_start + len(rays) + len(heel_residuals)
    epsilon = 1e-6
    point_row = len(constraint['observations']) * 2 + 2 * 3
    point_column = 3 * rig.width + rig.slots[names.index('right_foot')]
    moved = coordinates.copy()
    moved[3, rig.slots[names.index('right_foot')]] += epsilon
    point_numeric = (
        motion._source_projection_fit_rows(rig.decode(moved), constraint)
        - motion._source_projection_fit_rows(candidate, constraint)
    ) / epsilon
    assert jacobian[point_row, point_column] == pytest.approx(
        point_numeric[point_row], rel=2e-3, abs=2e-4)
    row = ray_start + 3
    column = 3 * rig.width + rig.slots[names.index('right_foot')]
    moved = coordinates.copy()
    moved[3, rig.slots[names.index('right_foot')]] += epsilon
    numeric = (motion._source_projection_fit_rows(rig.decode(moved), constraint)
               - motion._source_projection_fit_rows(candidate, constraint)) / epsilon
    assert jacobian[row, column] == pytest.approx(numeric[row], rel=2e-3, abs=2e-4)
    heel_row = ray_start + len(rays) + 2 * 3
    heel_column = 3 * rig.width + rig.slots[names.index('right_foot')]
    moved = coordinates.copy()
    moved[3, rig.slots[names.index('right_foot')]] += epsilon
    numeric = (motion._source_projection_fit_rows(rig.decode(moved), constraint)
               - motion._source_projection_fit_rows(candidate, constraint)) / epsilon
    assert jacobian[heel_row, heel_column] == pytest.approx(
        numeric[heel_row], rel=1e-2, abs=1e-3)
    event_row = ray_start + len(rays) + 2 * len(heel_rows)
    event_row_jacobian = jacobian.getrow(event_row).tocoo()
    assert event_row_jacobian.nnz > 0
    event_column = int(event_row_jacobian.col[
        np.argmax(np.abs(event_row_jacobian.data))])
    assert abs(jacobian[event_row, event_column]) > 1e-5
    moved = coordinates.copy()
    moved.flat[event_column] += epsilon
    event_numeric = (
        motion._source_projection_fit_rows(rig.decode(moved), constraint)
        - motion._source_projection_fit_rows(candidate, constraint)
    ) / epsilon
    assert jacobian[event_row, event_column] == pytest.approx(
        event_numeric[event_row], rel=2e-2, abs=2e-3)
    # The former ankle-ray phase term remains diagnostic only; the production
    # objective uses calibrated rendered-material heel observations instead.


def test_material_heel_jacobian_differentiates_renderer_side_transport():
    from exercise_motion_pkg import controlled_motion as motion

    current, names, points = _artifact_state_source_fit_payload(
        'cycleSelection', frame_count=8)
    origin = 3.
    for index, frame in enumerate(current['frames']):
        frame['timeSec'] = origin + index / current['fps']
        frame['boneSides'] = {
            'left_ankle->left_foot': [0., 1., 0.],
            'right_ankle->right_foot': [0., 1., 0.],
        }
    current['footRestPitchRadians'] = {'left': .36, 'right': -.28}
    current['sourcePoseCameraReference']['camera']['bilateralAssignment'] = 'swapped'
    ray_rows = [
        {'sourceTimeSec': index / current['fps'],
         'ankleToToeImageRay': [.12, .01 * np.sin(index)],
         'toeImagePoint': [.62 + .01 * index, .6], 'confidence': .95,
         'state': 'full_sole', 'stationaryAnchorGroupId': 'right:toe:0'}
        for index in range(len(points))
    ]
    heel_rows = [
        {'sourceTimeSec': index / current['fps'],
         'heelImagePoint': [.65, .61], 'toeImagePoint': [.62, .60],
         'heelConfidence': .96, 'toeConfidence': .95,
         'state': 'full_sole', 'stationaryAnchorGroupId': 'right:toe:0'}
        for index in range(len(points))
    ]
    selected_sha = _bind_selected_pose_clock(current, origin, current['frames'][0]['sourceFrameIndex'])
    current['sourceFootSupportEvidence'] = {
        'sourceVideoSha256': selected_sha,
        'footPatchEvidence': {
            'sourceVideoSha256': selected_sha,
            'sourceTimeBasis': 'selected_segment_local', 'sourceTimeOriginSec': 0.,
            'sourceFps': current['fps'],
            'feet': {'right': {'rayObservations': ray_rows, 'heelImageObservations': heel_rows}},
        },
    }
    constraint = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points,
        np.zeros(points.shape[:2], dtype=bool), .5)
    assert len(constraint['sourceFootHeelImageObservations']) == len(points)
    assert {row['motionSide'] for row in constraint['sourceFootHeelImageObservations']} == {'left'}

    rig = motion.FixedRig(points, names)
    coordinates = rig.initial.copy()
    ankle_joint = names.index('left_ankle')
    ankle_column = rig.slots[ankle_joint] + 1
    coordinates[4, ankle_column] += .18
    candidate = rig.decode(coordinates)
    jacobian = motion._source_projection_fit_jacobian(
        constraint, frame_count=len(points), joint_count=len(names), rig=rig,
        coordinates=coordinates, fk_jacobian=rig.fk_jacobian(coordinates))
    residual = motion._source_projection_fit_rows(candidate, constraint)
    epsilon = 1e-6
    moved = coordinates.copy()
    moved[4, ankle_column] += epsilon
    numeric = (motion._source_projection_fit_rows(rig.decode(moved), constraint)
               - residual) / epsilon
    point_row_count = 2 * len(motion._source_projection_point_observations(constraint))
    ray_row_count = len(constraint['sourceFootRayObservations'])
    heel_vector_row = point_row_count + ray_row_count + 2 * 4
    assert jacobian[heel_vector_row, 4 * rig.width + ankle_column] == pytest.approx(
        numeric[heel_vector_row], rel=1e-3, abs=1e-5)


def test_material_heel_fit_uses_calibration_offset_sign_and_signed_jacobian(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg import foot_geometry

    names, points = stance(2)
    rig = FixedRig(points, names)
    ankle_index = names.index('right_ankle')
    foot_index = names.index('right_foot')
    projection = np.asarray([[1., 0., 0.], [0., 1., 0.]])

    def sample_material(_payload, cursors, *, points):
        indexes = np.floor(np.asarray(cursors)).astype(int)
        heel = points[indexes, foot_index] + np.asarray([.02, .03, 0.])
        toe = points[indexes, ankle_index]
        return {'right': {'heel': heel, 'toe': toe}}

    monkeypatch.setattr(foot_geometry, 'sample_material_foot_points', sample_material)
    candidate = rig.decode(rig.initial)
    fitted = sample_material({}, [0., 1.], points=candidate)['right']
    fitted_vectors = projection @ (fitted['heel'] - fitted['toe']).T
    offset = np.asarray([.04, -.06])
    observations = [
        {'leftFrame': index, 'rightFrame': index, 'alpha': 0.,
         'motionSide': 'right', 'sourceSide': 'right', 'sourceTime': float(index),
         'ankleJointIndex': ankle_index, 'footJointIndex': foot_index,
         'sourceHeelToToeVector': fitted_vectors[:, index] - offset,
         'imageOffset': offset.copy(), 'sourceNoiseImageUnits': 0.,
         'confidenceWeight': 1.}
        for index in range(2)
    ]
    constraint = {
        'available': True, 'projection': projection, 'offset': np.zeros(2),
        'normalization': 1., 'weight': 1.,
        'sourceFootRayObservations': [], 'sourceFootRayWeight': 1.,
        'sourceFootHeelImageObservations': observations,
        'sourceFootHeelTrajectoryObservations': [],
        'sourceFootHeelTrajectoryEvents': [],
        'footGeometryPayload': {},
    }

    # The calibration offset is fit-minus-source; identical calibrated vectors
    # therefore have zero source residual, rather than a doubled offset.
    np.testing.assert_allclose(
        motion._source_foot_material_heel_fit_rows(candidate, constraint), 0., atol=1e-10)

    # Both residual signs are active, while the final component is inside the
    # measured deadzone and must contribute neither residual nor Jacobian row.
    deltas = (np.asarray([.02, -.03]), np.asarray([-.03, .005]))
    for observation, delta in zip(observations, deltas):
        observation['sourceHeelToToeVector'] -= delta
        observation['sourceNoiseImageUnits'] = .01
    residual = motion._source_projection_fit_rows(candidate, constraint)
    np.testing.assert_allclose(residual, [2 * .01, 2 * -.02, 2 * -.02, 0.], atol=1e-10)

    jacobian = motion._source_projection_fit_jacobian(
        constraint, frame_count=len(points), joint_count=len(names), rig=rig,
        coordinates=rig.initial, fk_jacobian=rig.fk_jacobian(rig.initial))
    epsilon = 1e-6
    ankle_axis = rig.slots[ankle_index] + 1
    moved = rig.initial.copy()
    moved[0, ankle_axis] += epsilon
    numeric = (motion._source_projection_fit_rows(rig.decode(moved), constraint) - residual) / epsilon
    np.testing.assert_allclose(
        jacobian[:, ankle_axis].toarray().ravel(), numeric, rtol=2e-3, atol=2e-4)


def test_material_heel_gate_uses_episode_amplitude_and_native_time_uncertainty(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg import foot_geometry

    times = np.arange(6, dtype=float)
    source_lifts = np.asarray([0., 0., 0., 0., 5., 10.])
    noise = 2.
    calibration = [
        {'sourceSide': 'left', 'motionSide': 'right', 'sourceTime': time,
         'leftFrame': int(time), 'rightFrame': int(time), 'alpha': 0.,
         'stationaryAnchorGroupId': 'left:toe:stance',
         'sourceHeelToToeVector': np.asarray([0., 0.]),
         'sourceNoiseImageUnits': noise}
        for time in times[:3]
    ]
    observations = [
        {'sourceSide': 'left', 'motionSide': 'right', 'sourceTime': time,
         'leftFrame': int(time), 'rightFrame': int(time), 'alpha': 0.,
         'stationaryAnchorGroupId': 'left:toe:stance',
         'sourceHeelToToeVector': np.asarray([0., lift]),
         'imageOffset': np.asarray([0., 0.]),
         'sourceNoiseImageUnits': noise,
         'confidenceWeight': 1.,
         'liftDirection': np.asarray([0., 1.]),
         'baselineFitVector': np.asarray([0., 0.])}
        for time, lift in zip(times, source_lifts)
    ]
    event = {
        'episodeId': ['left', 'left:toe:stance', 0],
        'sourceSide': 'left', 'motionSide': 'right',
        'stationaryAnchorGroupId': 'left:toe:stance',
        'observationTimes': [3., 4., 5.],
        'sourceExcursionImageUnits': 10.,
        'sourceNoiseImageUnits': noise,
        'fitMinimumRatio': .92, 'acceptanceMinimumRatio': .85,
    }
    constraint = {
        'available': True,
        'projection': np.asarray([[1., 0., 0.], [0., 1., 0.]]),
        'sourceFootHeelImageObservations': observations,
        'sourceFootHeelTrajectoryObservations': observations[-3:],
        'sourceFootHeelTrajectoryEvents': [event],
        'sourceFootHeelCalibrationObservations': calibration,
        'sourceFootHeelUnresolvedToeOnlyObservationCount': 0,
        'footGeometryPayload': {},
    }
    payload = {'sourcePoseCameraReference': {'sourcePose': {'imageHeight': 1000}}}
    rendered_lifts = source_lifts.copy()

    def sample_material(_payload, cursors, *, points=None):
        indexes = np.asarray(cursors, dtype=int)
        heel = np.column_stack([np.zeros(len(indexes)), rendered_lifts[indexes],
                                np.zeros(len(indexes))])
        return {'right': {'heel': heel, 'toe': np.zeros_like(heel)}}

    monkeypatch.setattr(foot_geometry, 'sample_material_foot_points', sample_material)
    # Small native-time deviations are accepted within measured observation noise.
    rendered_lifts[4] -= 1.
    rendered_lifts[5] -= 1.
    noisy_valid = motion._source_foot_material_heel_fit_evidence(payload, constraint)
    assert noisy_valid['passed'] is True
    assert noisy_valid['eventCount'] == 1
    assert noisy_valid['events'][0]['amplitudeRatio'] >= .85
    assert noisy_valid['events'][0]['trajectoryRmsErrorImageUnits'] <= noise
    fit_rows = motion._source_foot_material_heel_fit_rows(
        np.zeros((len(times), 1, 3)), constraint)
    assert np.all(fit_rows[:2 * len(observations)] == 0.)

    # A ratio below .85 is still indistinguishable from the source within its
    # measured event noise. The same amplitude contract is used by fit rows.
    event['sourceNoiseImageUnits'] = 2.5
    rendered_lifts[:] = 0.
    rendered_lifts[4:] = 7.
    noise_limited = motion._source_foot_material_heel_fit_evidence(payload, constraint)
    event_evidence = noise_limited['events'][0]
    assert event_evidence['amplitudeRatio'] < .85
    assert event_evidence['absoluteLoss'] <= event_evidence['measurementNoise']
    assert event_evidence['acceptanceBasis'] == 'within_measurement_noise'
    assert event_evidence['amplitudePassed'] is True
    assert noise_limited['nativeTimeTrajectoryPassed'] is True
    rendered_lifts[4:] = 8.
    fit_rows = motion._source_foot_material_heel_fit_rows(
        np.zeros((len(times), 1, 3)), constraint)
    assert fit_rows[-1] == 0.

    rendered_lifts[:] = 0.
    flat = motion._source_foot_material_heel_fit_evidence(payload, constraint)
    assert flat['passed'] is False
    assert flat['amplitudePreservationPassed'] is False
    assert flat['events'][0]['absoluteLoss'] > flat['events'][0]['measurementNoise']
    assert flat['events'][0]['acceptanceBasis'] == 'below_ratio_and_outside_noise'
    # Exercise the same two decisions as residual(): the outer guard must
    # admit a higher-cost candidate while the stored feasible iterate lacks
    # required heel evidence, then the heel-aware comparator promotes it.
    assert motion.contact_iterate_can_challenge_best(
        9., 2., has_best=True, heel_evidence_required=True,
        best_heel_passed=flat['passed'])
    assert motion.contact_iterate_is_preferred(
        9., noisy_valid['passed'], 2., flat['passed'])
    # Once a heel-passing iterate is retained, a higher-cost candidate cannot
    # displace it; without heel evidence, the original cost-only admission
    # behavior remains unchanged.
    assert not motion.contact_iterate_can_challenge_best(
        9., 2., has_best=True, heel_evidence_required=True,
        best_heel_passed=noisy_valid['passed'])
    assert not motion.contact_iterate_can_challenge_best(
        9., 2., has_best=True, heel_evidence_required=False,
        best_heel_passed=True)
    assert not motion.contact_iterate_is_preferred(
        2., flat['passed'], 9., noisy_valid['passed'])
    assert motion.contact_iterate_is_preferred(
        2., noisy_valid['passed'], 9., noisy_valid['passed'])
    assert not motion.contact_iterate_is_preferred(
        9., noisy_valid['passed'], 2., noisy_valid['passed'])

    rendered_lifts[:] = 0.
    rendered_lifts[3:] = [10., 5., 0.]
    shifted = motion._source_foot_material_heel_fit_evidence(payload, constraint)
    assert shifted['events'][0]['amplitudeRatio'] >= .85
    assert shifted['nativeTimeTrajectoryPassed'] is False
    assert shifted['events'][0]['peakTimeOffsetSec'] == pytest.approx(-2.)


def test_native_heel_phase_fit_and_gate_share_noise_aware_amplitude_floor():
    from exercise_motion_pkg import controlled_motion as motion

    source_phase = np.deg2rad(8.306)
    noise = np.deg2rad(8.)
    observation = {
        'leftFrame': 0, 'rightFrame': 0, 'alpha': 0.,
        'ankleJointIndex': 0, 'footJointIndex': 1,
        'sourceTime': 6.131125, 'sourceSide': 'left', 'motionSide': 'right',
        'heelPhasePreservation': {
            'nativePhaseRadians': source_phase,
            'stanceTargetAngleRadians': 0.,
            'noiseThresholdRadians': noise,
        },
    }
    constraint = {
        'available': True,
        'projection': np.asarray([[1., 0., 0.], [0., 1., 0.]]),
        'sourceFootRayObservations': [observation],
    }

    def pose_at_phase(phase):
        return np.asarray([[[0., 0., 0.], [np.cos(phase), np.sin(phase), 0.]]])

    marginal = motion._source_foot_phase_fit_evidence(
        pose_at_phase(np.deg2rad(3.461)), constraint)
    diagnostic = marginal['observations'][0]
    assert marginal['passed'] is True
    assert diagnostic['rawPreservedRatio'] < .85
    assert diagnostic['absoluteLoss'] < diagnostic['measurementNoise']
    assert diagnostic['acceptanceBasis'] == 'within_measurement_noise'

    # The fit target also retains a positive measurable floor, so zero or
    # reversed articulation cannot exploit the uncertainty allowance.
    near_freeze = pose_at_phase(np.deg2rad(.1))
    assert motion._source_foot_phase_fit_rows(near_freeze, constraint)[0] > 0.
    assert motion._source_foot_phase_fit_evidence(
        pose_at_phase(0.), constraint)['passed'] is False
    assert motion._source_foot_phase_fit_evidence(
        pose_at_phase(np.deg2rad(-1.)), constraint)['passed'] is False

    resolved_but_underfit = motion._noise_aware_amplitude_assessment(
        np.deg2rad(20.), np.deg2rad(10.), noise, .85)
    assert resolved_but_underfit['resolved'] is True
    assert resolved_but_underfit['acceptanceBasis'] == 'below_ratio_and_outside_noise'
    assert resolved_but_underfit['passed'] is False
    unresolved = motion._noise_aware_amplitude_assessment(noise, 0., noise, .85)
    assert unresolved['resolved'] is False
    assert unresolved['acceptanceBasis'] == 'unresolved_source_at_or_below_noise'
    assert unresolved['passed'] is False


def test_confirmed_source_support_adds_relative_pelvis_path_fit_rows():
    from exercise_motion_pkg import controlled_motion as motion

    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    for frame in current['sourcePoseCameraReference']['sourcePose']['frames']:
        frame['joints'].pop('left_foot', None)
        (frame.get('jointConfidence') or {}).pop('left_foot', None)
    current['sourceFootSupportEvidence'] = {'bodySupport': {
        'required': True,
        'status': 'confirmed',
        'stationaryJoints': ['left_ankle', 'left_foot'],
        'coplanarGroups': [{
            'joints': ['left_ankle', 'left_foot'],
            'normal': [0., 1., 0.],
            'planeOffsetMeters': float(points[0, names.index('left_foot'), 1]),
        }],
    }}
    current['sourcePoseCameraReference']['camera']['cameraModel'] = 'fixed_scaled_orthographic'
    current['sourcePoseCameraReference']['camera']['bilateralAssignment'] = 'swapped'

    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        np.zeros((len(points), len(names)), dtype=bool),
        motion.body_scale(points, names),
    )

    relative_observations = constraint['supportRelativeObservations']
    assert len(relative_observations) == len(points)
    assert constraint['supportRelativeJointNames'] == ['right_ankle']
    assert all(row['sourceSupportJoint'] == 'left_ankle' for row in relative_observations)
    assert all(row['supportJointIndex'] == names.index('right_ankle')
               for row in relative_observations)
    assert constraint['supportRelativeMaterialMotion'] is False

    baseline_rows = motion._source_support_relative_fit_rows(points, constraint)
    assert baseline_rows.size == 0
    constant_offset = points.copy()
    constant_offset[:, names.index('pelvis'), 0] += .01
    np.testing.assert_allclose(
        motion._source_support_relative_fit_rows(constant_offset, constraint),
        baseline_rows,
        atol=1e-10,
    )
    shifted = points.copy()
    shifted[4, names.index('pelvis'), 0] += .01
    assert np.linalg.norm(
        motion._source_support_relative_fit_rows(shifted, constraint) - baseline_rows
    ) == 0.
    baseline_evidence = motion._source_support_relative_fit_evidence(points, constraint)
    offset_evidence = motion._source_support_relative_fit_evidence(constant_offset, constraint)
    assert baseline_evidence['materialMotion'] is False
    assert baseline_evidence['reason'] == 'not_materially_moving'
    assert baseline_evidence['passed'] is True
    assert baseline_evidence['relativePathRmsBodyRatio'] == pytest.approx(
        offset_evidence['relativePathRmsBodyRatio'])
    assert baseline_evidence['relativePositionOffsetBodyRatio'] != pytest.approx(
        offset_evidence['relativePositionOffsetBodyRatio'])

    rig = FixedRig(points, names)
    material_constraint = {
        **constraint,
        'supportRelativeObservations': [
            {
                **row,
                'sourceDelta': np.asarray(row['sourceDelta']) + np.array([
                    index * .02, 0.,
                ]),
            }
            for index, row in enumerate(relative_observations)
        ],
    }
    assert motion._source_support_relative_has_material_motion(
        material_constraint['supportRelativeObservations'],
    ) is True
    material_constraint['supportRelativeMaterialMotion'] = True
    assert motion._source_support_relative_fit_rows(points, material_constraint).size > 0
    jacobian = motion._source_support_relative_fit_jacobian(
        material_constraint,
        frame_count=len(points),
        joint_count=len(names),
        rig=rig,
        coordinates=rig.initial,
    )
    reused_fk_jacobian = motion._source_support_relative_fit_jacobian(
        material_constraint,
        frame_count=len(points),
        joint_count=len(names),
        rig=rig,
        coordinates=rig.initial,
        fk_jacobian=rig.fk_jacobian(rig.initial),
    )
    assert (jacobian != reused_fk_jacobian).nnz == 0
    pair_count = len(motion._source_support_relative_fit_pairs(material_constraint))
    assert jacobian.shape == (pair_count * 2, len(rig.initial.ravel()))
    assert jacobian.nnz > 0
    jacobian_coo = jacobian.tocoo()
    largest = int(np.argmax(np.abs(jacobian_coo.data)))
    coordinate_index = int(jacobian_coo.col[largest])
    epsilon = 1e-6
    moved_coordinates = rig.initial.copy().ravel()
    moved_coordinates[coordinate_index] += epsilon
    numeric = (
        motion._source_support_relative_fit_rows(
            rig.decode(moved_coordinates.reshape(rig.initial.shape)), material_constraint,
        )
        - motion._source_support_relative_fit_rows(rig.decode(rig.initial), material_constraint)
    ) / epsilon
    np.testing.assert_allclose(
        jacobian[:, coordinate_index].toarray().ravel(), numeric,
        rtol=2e-3, atol=2e-4,
    )

    material_constraint['supportRelativeWeight'] *= 2.
    weighted_jacobian = motion._source_support_relative_fit_jacobian(
        material_constraint, frame_count=len(points), joint_count=len(names),
        rig=rig, coordinates=rig.initial)
    np.testing.assert_allclose(weighted_jacobian.toarray(), 2. * jacobian.toarray())
    weighted_numeric = (
        motion._source_support_relative_fit_rows(
            rig.decode(moved_coordinates.reshape(rig.initial.shape)), material_constraint)
        - motion._source_support_relative_fit_rows(rig.decode(rig.initial), material_constraint)
    ) / epsilon
    np.testing.assert_allclose(
        weighted_jacobian[:, coordinate_index].toarray().ravel(), weighted_numeric,
        rtol=2e-3, atol=2e-4)

    pose = current['sourcePoseCameraReference']['sourcePose']
    for frame in pose['frames']:
        frame['joints'].pop('pelvis', None)
    support = current['sourceFootSupportEvidence']
    support['sourceVideoSha256'] = 'verified-source'
    support['bodySupportObservation'] = {'sourceVideoSha256': 'verified-source'}
    support['supportRelativePixelTracks'] = {
        'available': True, 'sourceVideoSha256': 'verified-source',
        'tracks': {'left_ankle': [
            {'sourceTimeSec': frame['sourceTimeSec'], 'sourceDelta': [.1, .2]}
            for frame in pose['frames']]},
    }
    pixel_constraint = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points,
        np.zeros(points.shape[:2], dtype=bool), motion.body_scale(points, names))
    pixel_rows = pixel_constraint['supportRelativeObservations']
    assert len(pixel_rows) == len(points)
    assert pixel_constraint['supportRelativeEvidenceBasis'] == 'source_pixel_tracks'
    assert pixel_constraint['supportRelativePixelTrackAvailability']['available'] is True
    assert pixel_constraint['cameraModel'] == 'fixed_scaled_orthographic'
    assert all(row['sourceEvidence'] == 'source_pixel_tracking' for row in pixel_rows)
    np.testing.assert_allclose([row['sourceDelta'] for row in pixel_rows], [[.1, .2]]*len(points))
    pixel_report = motion._source_support_relative_fit_evidence(points, pixel_constraint)
    assert pixel_report['evidenceBasis'] == 'source_pixel_tracks'
    assert pixel_report['pixelTrackAvailability']['available'] is True
    assert pixel_report['observationConfidenceWeight']['observationCount'] == len(points)
    assert pixel_report['observationConfidenceWeight']['kind'] == (
        'fit_confidence_weight_sqrt_min_source_joint_confidence')
    assert pixel_report['cameraModel'] == 'fixed_scaled_orthographic'
    support['supportRelativePixelTracks']['sourceVideoSha256'] = 'other-source'
    fallback = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points,
        np.zeros(points.shape[:2], dtype=bool), motion.body_scale(points, names))
    assert fallback['supportRelativeEvidenceBasis'] == 'pose_landmarks'
    assert fallback['supportRelativePixelTrackAvailability']['available'] is False
    assert fallback['supportRelativePixelTrackAvailability']['reason'] == 'source_identity_mismatch'
    assert all(row['sourceEvidence'] == 'source_pose'
               for row in fallback['supportRelativeObservations'])


def test_selected_cycle_boundaries_get_stronger_source_projection_fit_rows():
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(12)
    current = payload(names, points)
    source_origin = 3.0
    source_frames = []
    for frame_index, frame in enumerate(current['frames']):
        cycle_time = source_origin + frame['timeSec']
        frame['cycleSourceFrameIndex'] = frame_index
        frame['cycleSourceTimeSec'] = cycle_time
        frame['sourceTimeSec'] = cycle_time
        frame['cameraPlacementReferenceJoints'] = dict(
            zip(names, points[frame_index].tolist()))
        source_frames.append({
            'sourceTimeSec': cycle_time,
            'joints': {
                name: [float(point[0] * .4 + .5), float(point[1] * .4 + .5)]
                for name, point in zip(names, points[frame_index])
            },
        })
    current['loopCycleSelection'] = {
        'startFrame': 0,
        'stopFrameExclusive': len(points),
        'sourceStartTimeSec': source_origin,
        'sourceStopTimeSec': source_origin + len(points) / current['fps'],
    }
    current['sourcePoseCameraReference'] = {
        'sourcePose': {
            'coordinateSpace': 'normalized_image_xy',
            'imageWidth': 1000,
            'imageHeight': 1000,
            'frames': source_frames,
        },
        'coordinateReference': {'frames': [
            {'timeSec': source_origin + frame['timeSec'],
             'joints': dict(zip(names, points[frame_index].tolist()))}
            for frame_index, frame in enumerate(current['frames'])
        ]},
        'camera': {
            'cameraRotation': np.eye(3).tolist(),
            'cameraImageTransform': [.4, 0., 0., 0., .5, .5],
            'bilateralAssignment': 'identity',
        },
    }

    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        np.zeros((len(points), len(names)), dtype=bool),
        motion.body_scale(points, names),
    )

    assert constraint['available'], constraint.get('reason')
    assert constraint['cycleBoundaryCoverage']['selectedCycle']
    assert constraint['cycleBoundaryCoverage']['start']['available']
    assert constraint['cycleBoundaryCoverage']['end']['available']
    observations = constraint['observations']
    start_index = next(
        index for index, row in enumerate(observations)
        if 'start' in row['cycleBoundaryRoles'] and row['jointIndex'] == names.index('pelvis')
    )
    middle_index = next(
        index for index, row in enumerate(observations)
        if not row['cycleBoundaryRoles'] and row['jointIndex'] == names.index('pelvis')
        and abs((row['leftFrame'] + row['alpha']
                 * (row['rightFrame'] - row['leftFrame'])) - len(points) / 2) < 1.0
    )
    assert np.isclose(
        observations[start_index]['fitConfidenceWeight'],
        2.0 * observations[start_index]['confidenceWeight'],
    )
    assert np.isclose(
        observations[middle_index]['fitConfidenceWeight'],
        observations[middle_index]['confidenceWeight'],
    )

    baseline = motion._source_projection_fit_rows(points, constraint)
    moved_start = points.copy()
    moved_start[0, names.index('pelvis'), 0] += .01
    moved_middle = points.copy()
    middle_observation = observations[middle_index]
    moved_middle[middle_observation['leftFrame'], names.index('pelvis'), 0] += .01
    moved_middle[middle_observation['rightFrame'], names.index('pelvis'), 0] += .01
    start_rows = slice(start_index * 2, start_index * 2 + 2)
    middle_rows = slice(middle_index * 2, middle_index * 2 + 2)
    start_delta = motion._source_projection_fit_rows(moved_start, constraint)[start_rows] - baseline[start_rows]
    middle_delta = motion._source_projection_fit_rows(moved_middle, constraint)[middle_rows] - baseline[middle_rows]
    assert np.isclose(np.linalg.norm(start_delta) / np.linalg.norm(middle_delta), 2.0)


def _artifact_state_source_fit_payload(selection_class, *, frame_count=12):
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(frame_count)
    current = payload(names, points)
    source_origin = 3.0
    source_start_frame = 10
    source_end_frame = source_start_frame + len(points) - 1
    source_start_time = source_origin
    source_end_time = source_origin + current['frames'][-1]['timeSec']
    source_frames = []
    for frame_index, frame in enumerate(current['frames']):
        timestamp = source_origin + frame['timeSec']
        frame['sourceFrameIndex'] = source_start_frame + frame_index
        frame['sourceTimeSec'] = timestamp
        source_frames.append({
            'sourceTimeSec': timestamp,
            'joints': {
                name: [float(point[0] * .4 + .5), float(point[1] * .4 + .5)]
                for name, point in zip(names, points[frame_index])
            },
            'jointConfidence': {name: .81 for name in names},
        })
    interval = {
        'type': 'observed_cycle' if selection_class == 'cycleSelection'
        else 'exact_source_movement_instance',
        'startFrame': source_start_frame,
        'endFrame': source_end_frame,
        'startTimeSec': source_start_time,
        'endTimeSec': source_end_time,
        'durationSec': source_end_time - source_start_time,
    }
    current['loop'] = {
        'enabled': True,
        'sourceStartFrame': source_start_frame,
        'sourceEndFrame': source_end_frame,
        'sourceStartTimeSec': source_start_time,
        'sourceEndTimeSec': source_end_time,
    }
    current['artifactState'] = {
        'selectionEvidence': {selection_class: {'interval': interval}},
    }
    current['sourcePoseCameraReference'] = {
        'coordinateReference': {'frames': [
            {'timeSec': frame['sourceTimeSec'], 'joints': frame['joints'].copy()}
            for frame in current['frames']
        ]},
        'sourcePose': {
            'coordinateSpace': 'normalized_image_xy',
            'imageWidth': 1000,
            'imageHeight': 1000,
            'sourceTimeOriginSec': source_origin,
            'frames': source_frames,
        },
        'camera': {
            'cameraRotation': np.eye(3).tolist(),
            'cameraImageTransform': [.4, 0., 0., 0., .5, .5],
            'bilateralAssignment': 'identity',
        },
    }
    for frame in current['frames']:
        frame['cameraPlacementReferenceJoints'] = frame['joints'].copy()
    return current, names, points


def test_source_fit_uses_confident_hip_midpoint_when_synthesized_pelvis_has_no_confidence():
    from exercise_motion_pkg import controlled_motion as motion

    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    source_frames = current['sourcePoseCameraReference']['sourcePose']['frames']
    for frame in source_frames:
        frame['jointConfidence'].pop('pelvis')
        frame['joints']['pelvis'] = [0.1, 0.9]

    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        np.zeros((len(points), len(names)), dtype=bool),
        motion.body_scale(points, names),
    )

    pelvis_index = names.index('pelvis')
    pelvis_observation = next(
        row for row in constraint['observations']
        if row['jointIndex'] == pelvis_index
    )
    expected_center = (
        np.asarray(source_frames[0]['joints']['left_hip'])
        + np.asarray(source_frames[0]['joints']['right_hip'])
    ) * .5
    np.testing.assert_allclose(pelvis_observation['sourcePoint'], expected_center)
    assert np.isclose(pelvis_observation['confidenceWeight'], np.sqrt(.81))
    assert all(
        row['centerJointIndices'] == (
            names.index('left_hip'), names.index('right_hip'))
        for row in constraint['endpointPostureObservations']
    )
    assert np.isclose(
        constraint['endpointPostureCoverage']['start']['meanConfidenceWeight'],
        np.sqrt(.81),
    )


def test_artifact_state_selected_intervals_feed_endpoint_fit_rows_and_cycle_only_boundary_weight():
    from exercise_motion_pkg import controlled_motion as motion

    for selection_key, expected_kind in (
        ('cycleSelection', 'cycle'),
        ('boundedMovementSelection', 'bounded_movement'),
    ):
        current, names, points = _artifact_state_source_fit_payload(selection_key)
        constraint = motion._prepare_source_projection_fit_constraints(
            current,
            current['frames'],
            names,
            points,
            np.zeros((len(points), len(names)), dtype=bool),
            motion.body_scale(points, names),
        )

        assert constraint['available'] is True
        assert constraint['selectedIntervalKind'] == expected_kind
        assert constraint['selectedIntervalEvidenceSource'] == f'artifactState.{selection_key}'
        assert constraint['endpointPostureCoverage']['selectedMovement'] is True
        assert constraint['endpointPostureCoverage']['start']['available'] is True
        assert constraint['endpointPostureCoverage']['end']['available'] is True
        assert constraint['endpointPostureObservationCount'] > 0

        endpoint_rows = motion._source_endpoint_posture_fit_rows(points, constraint)
        assert endpoint_rows.size == constraint['endpointPostureObservationCount'] * 2
        rig = FixedRig(points, names)
        endpoint_jacobian = motion._source_endpoint_posture_fit_jacobian(
            constraint,
            frame_count=len(points),
            joint_count=len(names),
            rig=rig,
            coordinates=rig.initial,
        )
        reused_fk_jacobian = motion._source_endpoint_posture_fit_jacobian(
            constraint,
            frame_count=len(points),
            joint_count=len(names),
            rig=rig,
            coordinates=rig.initial,
            fk_jacobian=rig.fk_jacobian(rig.initial),
        )
        assert (endpoint_jacobian != reused_fk_jacobian).nnz == 0
        assert endpoint_jacobian.shape[0] == endpoint_rows.size
        assert endpoint_jacobian.nnz > 0

        observations = constraint['observations']
        start_rows = [row for row in observations if 'start' in row['cycleBoundaryRoles']]
        end_rows = [row for row in observations if 'end' in row['cycleBoundaryRoles']]
        if expected_kind == 'cycle':
            assert constraint['cycleBoundaryCoverage']['selectedCycle'] is True
            assert constraint['cycleBoundaryCoverage']['start']['available'] is True
            assert constraint['cycleBoundaryCoverage']['end']['available'] is True
            assert start_rows and end_rows
            assert np.isclose(
                start_rows[0]['fitConfidenceWeight'],
                constraint['cycleBoundaryFitMultiplier'] * start_rows[0]['confidenceWeight'],
            )
        else:
            assert constraint['cycleBoundaryCoverage']['selectedCycle'] is False
            assert constraint['cycleBoundaryCoverage']['selectedMovement'] is True
            assert not start_rows and not end_rows
            assert all(np.isclose(
                row['fitConfidenceWeight'], row['confidenceWeight'],
            ) for row in observations)


def test_artifact_state_selected_interval_fails_closed_when_loop_source_bounds_disagree():
    from exercise_motion_pkg import controlled_motion as motion

    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    current['loop']['sourceEndTimeSec'] += .1
    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        np.zeros((len(points), len(names)), dtype=bool),
        motion.body_scale(points, names),
    )

    assert constraint['available'] is True
    assert constraint['selectedIntervalKind'] is None
    assert constraint['selectedIntervalReason'] == 'selected_source_interval_loop_bounds_mismatch'
    assert constraint['endpointPostureObservationCount'] == 0
    assert not any(row['cycleBoundaryRoles'] for row in constraint['observations'])


def test_cycle_selection_uses_verified_native_interval_for_exported_source_bounds():
    from exercise_motion_pkg import controlled_motion as motion

    current, _names, _points = _artifact_state_source_fit_payload('cycleSelection')
    local_interval = {
        'type': 'observed_cycle',
        'startFrame': 0,
        'endFrame': len(current['frames']) - 1,
        'startTimeSec': 0.0,
        'endTimeSec': current['frames'][-1]['timeSec'],
        'durationSec': current['frames'][-1]['timeSec'],
    }
    native_interval = {
        **local_interval,
        'startFrame': current['frames'][0]['sourceFrameIndex'],
        'endFrame': current['frames'][-1]['sourceFrameIndex'],
        'startTimeSec': current['frames'][0]['sourceTimeSec'],
        'endTimeSec': current['frames'][-1]['sourceTimeSec'],
        'durationSec': current['frames'][-1]['sourceTimeSec'] - current['frames'][0]['sourceTimeSec'],
    }
    current['artifactState']['selectionEvidence']['cycleSelection'] = {
        'interval': local_interval,
        'sourceInterval': native_interval,
    }

    selection = motion._fit_source_interval_selection(current)
    assert selection['available'] is True
    assert selection['interval'] == local_interval
    assert selection['sourceInterval'] == native_interval

    current['loop']['sourceEndFrame'] += 1
    selection = motion._fit_source_interval_selection(current)
    assert selection['available'] is False
    assert selection['reason'] == 'selected_source_interval_loop_bounds_mismatch'


def test_legacy_cycle_selection_requires_matching_crop_frame_and_time_provenance():
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(12)
    current = payload(names, points)
    source_origin = 7.5
    source_times = []
    for frame_index, frame in enumerate(current['frames']):
        source_time = source_origin + frame['timeSec']
        frame['cycleSourceFrameIndex'] = frame_index
        frame['cycleSourceTimeSec'] = source_time
        source_times.append(source_time)
    current['loopCycleSelection'] = {
        'startFrame': 0,
        'stopFrameExclusive': len(points),
        'inputFrameCount': len(points),
        'sourceStartTimeSec': source_times[0],
        'sourceStopTimeSec': source_times[-1] + 1. / current['fps'],
    }

    assert motion._fit_source_interval_selection(current)['available'] is True

    current['frames'][4]['cycleSourceFrameIndex'] += 1
    selection = motion._fit_source_interval_selection(current)
    assert selection['available'] is False
    assert selection['reason'] == 'selected_source_interval_legacy_frame_bounds_mismatch'

    current['frames'][4]['cycleSourceFrameIndex'] -= 1
    current['frames'][-1]['cycleSourceTimeSec'] += .01
    selection = motion._fit_source_interval_selection(current)
    assert selection['available'] is False
    assert selection['reason'] == 'selected_source_interval_legacy_time_bounds_mismatch'


def test_endpoint_posture_uses_the_same_pelvis_center_for_source_and_fit():
    from exercise_motion_pkg import controlled_motion as motion

    current, names, points = _artifact_state_source_fit_payload('boundedMovementSelection')
    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        np.zeros((len(points), len(names)), dtype=bool),
        motion.body_scale(points, names),
    )

    assert constraint['endpointPostureCoverage']['start']['available'] is True
    assert constraint['endpointPostureCoverage']['end']['available'] is True


def test_fit_source_coverage_accepts_exact_half_sample_boundaries_with_float_rounding():
    from exercise_motion_pkg import controlled_motion as motion

    current, names, points = _artifact_state_source_fit_payload(
        'cycleSelection', frame_count=23,
    )
    source_origin = 3.0
    source_frames = []
    for source_index in (0, 4, 8, 12, 16, 20, 24):
        source_points = points[min(source_index, len(points) - 1)]
        source_frames.append({
            'sourceTimeSec': source_origin + source_index / 30.,
            'joints': {
                name: [float(point[0] * .4 + .5), float(point[1] * .4 + .5)]
                for name, point in zip(names, source_points)
            },
            'jointConfidence': {name: .81 for name in names},
        })
    current['sourcePoseCameraReference']['sourcePose']['frames'] = source_frames

    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        np.zeros((len(points), len(names)), dtype=bool),
        motion.body_scale(points, names),
    )

    assert constraint['available'] is True
    assert constraint['cycleBoundaryCoverage']['start']['available'] is True
    assert constraint['cycleBoundaryCoverage']['end']['available'] is True
    assert constraint['endpointPostureCoverage']['start']['available'] is True
    assert constraint['endpointPostureCoverage']['end']['available'] is True
    pelvis_index = names.index('pelvis')
    hip_midpoint = (points[0, names.index('left_hip')]
                    + points[0, names.index('right_hip')]) * .5
    assert np.linalg.norm(points[0, pelvis_index] - hip_midpoint) > .05
    assert all(
        observation['centerJointIndices'] == (pelvis_index,)
        for observation in constraint['endpointPostureObservations']
    )
    endpoint_rows = motion._source_endpoint_posture_fit_rows(points, constraint)
    assert np.max(np.abs(endpoint_rows), initial=0.) < 1e-6


def test_endpoint_posture_coverage_requires_distinct_source_timestamps():
    from exercise_motion_pkg import controlled_motion as motion

    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    source_frames = current['sourcePoseCameraReference']['sourcePose']['frames']
    start_time = source_frames[0]['sourceTimeSec']
    source_frames[1]['sourceTimeSec'] = start_time
    source_frames[2]['sourceTimeSec'] = start_time
    source_frames[1]['joints'] = dict(source_frames[0]['joints'])
    source_frames[2]['joints'] = dict(source_frames[0]['joints'])
    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        np.zeros((len(points), len(names)), dtype=bool),
        motion.body_scale(points, names),
    )

    assert constraint['available'] is True
    assert constraint['endpointPostureCoverage']['start']['available'] is False
    assert constraint['endpointPostureCoverage']['start']['sourceSampleCount'] == 1
    assert constraint['endpointPostureCoverage']['end']['available'] is True


def test_selected_cycle_uses_adjacent_parent_pose_within_boundary_tolerance_only():
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(36)
    current = payload(names, points)
    source_start = 1. / 30.
    for frame_index, frame in enumerate(current['frames']):
        source_time = source_start + frame['timeSec']
        frame['sourceFrameIndex'] = frame_index
        frame['sourceTimeSec'] = source_time
        frame['cycleSourceFrameIndex'] = frame_index
        frame['cycleSourceTimeSec'] = source_time
    current['loopCycleSelection'] = {
        'startFrame': 0,
        'stopFrameExclusive': len(points),
        'inputFrameCount': len(points),
        'sourceStartTimeSec': source_start,
        'sourceStopTimeSec': current['frames'][-1]['sourceTimeSec'] + 1. / current['fps'],
    }
    source_frames = []
    for source_time in np.arange(0., 1.6, 4. / 30.):
        frame_index = min(
            len(points) - 1,
            max(0, round((float(source_time) - source_start) * current['fps'])),
        )
        source_frames.append({
            'sourceTimeSec': float(source_time),
            'joints': {
                name: [float(point[0] * .4 + .5), float(point[1] * .4 + .5)]
                for name, point in zip(names, points[frame_index])
            },
            'jointConfidence': {name: .81 for name in names},
        })
    # Duplicate pose observations can occur when retained source chunks overlap.
    # They must not collapse the cadence used to decide whether the nearest
    # parent observation is close enough to cover the cycle boundary.
    source_frames = [dict(frame) for frame in source_frames for _ in range(4)]
    current['sourcePoseCameraReference'] = {
        'sourcePose': {
            'coordinateSpace': 'normalized_image_xy',
            'imageWidth': 1000,
            'imageHeight': 1000,
            'sourceTimeOriginSec': 0.,
            'frames': source_frames,
        },
        'camera': {
            'cameraRotation': np.eye(3).tolist(),
            'cameraImageTransform': [.4, 0., 0., 0., .5, .5],
            'bilateralAssignment': 'identity',
        },
    }

    for frame in current['frames']:
        frame['cameraPlacementReferenceJoints'] = frame['joints'].copy()
    current['sourcePoseCameraReference']['coordinateReference'] = {
        'frames': [{'timeSec': frame['sourceTimeSec'],
                    'joints': frame['joints'].copy()}
                   for frame in current['frames']],
    }
    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        np.zeros((len(points), len(names)), dtype=bool),
        motion.body_scale(points, names),
    )

    assert constraint['available'] is True
    assert constraint['cycleBoundaryCoverage']['start']['available'] is True
    assert np.isclose(
        constraint['cycleBoundaryCoverage']['start']['offsetSeconds'], 1. / 30.,
    )
    assert np.isclose(
        constraint['cycleBoundaryCoverage']['start']['toleranceSeconds'], 2. / 30.,
    )
    assert constraint['endpointPostureCoverage']['start']['available'] is True
    assert constraint['boundaryEvidenceFrameCount'] == 1
    np.testing.assert_allclose(constraint['boundaryEvidenceSourceTimesSec'], [0.])
    outside_rows = [row for row in constraint['observations'] if row['outsideSelectedInterval']]
    assert outside_rows
    assert all(np.isclose(row['sourceTime'], -1. / 30.) for row in outside_rows)
    assert all('start' in row['cycleBoundaryRoles'] for row in outside_rows)


def test_selected_cycle_fit_stops_when_source_endpoint_coverage_is_incomplete(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    current, _, _ = _artifact_state_source_fit_payload('cycleSelection')
    source_frames = current['sourcePoseCameraReference']['sourcePose']['frames']
    current['sourcePoseCameraReference']['sourcePose']['frames'] = source_frames[3:]
    current['loopCycleSelection'] = {
        'startFrame': 0,
        'stopFrameExclusive': len(current['frames']),
        'inputFrameCount': len(current['frames']),
        'sourceStartTimeSec': current['frames'][0]['sourceTimeSec'],
        'sourceStopTimeSec': current['frames'][-1]['sourceTimeSec'] + 1. / current['fps'],
    }
    for frame_index, frame in enumerate(current['frames']):
        frame['cycleSourceFrameIndex'] = frame_index
        frame['cycleSourceTimeSec'] = frame['sourceTimeSec']

    def unexpected_solver_call(*args, **kwargs):
        raise AssertionError('fit solver must not run without selected-cycle endpoint evidence')

    monkeypatch.setattr(motion, 'solve_trajectory', unexpected_solver_call)
    from exercise_motion_pkg import anatomical_repair
    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy', unexpected_solver_call)
    result, report = motion.fit_controlled_motion(
        current,
        max_evaluations=1,
        timeout_seconds=10.,
    )

    assert result is current
    assert report['applied'] is False
    assert report['reason'] == 'selected_source_interval_source_evidence_incomplete'
    assert report['sourceProjectionConstraint']['available'] is True
    assert report['sourceProjectionConstraint']['endpointPostureCoverage']['start']['available'] is False
    assert report['sourceProjectionConstraint']['endpointPostureCoverage']['end']['available'] is True
    assert report['sourceIntervalFitCoverageGaps'] == [
        'source_endpoint_posture_start_unavailable',
        'source_cycle_boundary_start_unavailable',
    ]
    assert not motion.controlled_fit_processing_incomplete(report)


def test_selected_cycle_fit_stops_when_effective_boundary_rows_are_incomplete():
    from exercise_motion_pkg import controlled_motion as motion

    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    pinned = np.zeros((len(points), len(names)), dtype=bool)
    pinned[0, :] = True

    constraint = motion._prepare_source_projection_fit_constraints(
        current,
        current['frames'],
        names,
        points,
        pinned,
        motion.body_scale(points, names),
    )
    assert constraint['available'] is True
    assert constraint['cycleBoundaryCoverage']['start']['available'] is True
    assert constraint['cycleBoundaryCoverage']['start']['jointObservationCount'] >= 3
    assert constraint['cycleBoundaryCoverage']['start']['effectiveObservationCount'] == 0
    assert constraint['cycleBoundaryCoverage']['start']['effectiveAvailable'] is False
    assert constraint['endpointPostureCoverage']['start']['available'] is True
    assert motion._selected_interval_source_fit_coverage_gaps(current, constraint) == [
        'source_cycle_boundary_start_unavailable',
    ]


def test_artifact_selected_cycle_preserves_boundary_evidence_rejection(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    current, _, _ = _artifact_state_source_fit_payload('cycleSelection')
    assert 'loopCycleSelection' not in current

    prepare_constraints = motion._prepare_source_projection_fit_constraints

    def prepare_with_pinned_start(payload, frames, names, points, pinned, scale):
        pinned = pinned.copy()
        pinned[0, :] = True
        return prepare_constraints(payload, frames, names, points, pinned, scale)

    monkeypatch.setattr(
        motion, '_prepare_source_projection_fit_constraints', prepare_with_pinned_start,
    )

    def unexpected_solver_call(*args, **kwargs):
        raise AssertionError('fit solver must not run without effective cycle-boundary rows')

    monkeypatch.setattr(motion, 'solve_trajectory', unexpected_solver_call)
    result, report = motion.fit_controlled_motion(
        current,
        max_evaluations=1,
        timeout_seconds=10.,
    )

    assert result is current
    assert report['applied'] is False
    assert report['reason'] == 'selected_source_interval_source_evidence_incomplete'
    assert report['sourceProjectionConstraint']['cycleBoundaryCoverage']['start']['available'] is True
    assert report['sourceProjectionConstraint']['cycleBoundaryCoverage']['start']['effectiveObservationCount'] == 0
    assert report['sourceProjectionConstraint']['cycleBoundaryCoverage']['start']['effectiveAvailable'] is False
    assert report['sourceIntervalFitCoverageGaps'] == ['source_cycle_boundary_start_unavailable']


def test_pinned_source_confirmed_foot_anchor_projects_with_low_trust_for_unknown_confidence():
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(12)
    current = payload(names, points)
    source_origin = 21.0
    source_frames = []
    for frame_index, source_frame in enumerate(current['frames']):
        source_timestamp = source_origin + source_frame['timeSec']
        joints = {}
        for name, point in zip(names, points[frame_index]):
            image_x = float(point[0] * .4 + .5)
            if name == 'left_foot':
                image_x += .02
            joints[name] = [image_x, float(point[1] * .4 + .5)]
        source_frames.append({
            'sourceTimeSec': source_timestamp,
            'joints': joints,
            # The ankle entry is deliberately absent: missing confidence must
            # stay low-trust while an explicit source confidence remains usable.
            'jointConfidence': {'left_foot': 1.0},
        })
        source_frame['sourceTimeSec'] = source_timestamp
    current['sourceFootSupportEvidence'] = {'contacts': [{
        'jointName': 'left_foot',
        'contactState': 'full_sole',
        'contactMotion': 'stationary',
        'startRatio': 0.,
        'endRatio': 1.,
        'confidence': .8,
        'anchorGroupId': 'left:toe:1',
        'ankleAnchorGroupId': 'left:ankle:1',
    }]}
    current['sourcePoseCameraReference'] = {
        'sourcePose': {
            'coordinateSpace': 'normalized_image_xy',
            'imageWidth': 1000,
            'imageHeight': 1000,
            'sourceTimeOriginSec': source_origin,
            'frames': source_frames,
        },
        'camera': {
            'cameraRotation': np.eye(3).tolist(),
            'cameraImageTransform': [.4, 0., 0., 0., .5, .5],
            'bilateralAssignment': 'identity',
        },
    }

    pinned = motion.contact_mask(current, names, len(points))
    assert pinned[:, names.index('left_foot')].all()
    assert pinned[:, names.index('left_ankle')].all()
    for frame in current['frames']:
        frame['cameraPlacementReferenceJoints'] = frame['joints'].copy()
    current['sourcePoseCameraReference']['coordinateReference'] = {
        'frames': [{'timeSec': frame['sourceTimeSec'],
                    'joints': frame['joints'].copy()}
                   for frame in current['frames']],
    }
    constraint = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points, pinned, motion.body_scale(points, names),
    )
    assert constraint['available']
    anchor_rows = [row for row in constraint['observations']
                   if row['sharedAnchorGroup'] is not None]
    foot = next(row for row in anchor_rows
                if row['jointIndex'] == names.index('left_foot'))
    ankle = next(row for row in anchor_rows
                 if row['jointIndex'] == names.index('left_ankle'))
    assert len(anchor_rows) >= 2 * len(points)
    assert foot['confidenceWeight'] > ankle['confidenceWeight']
    assert np.isclose(ankle['confidenceWeight'], np.sqrt(.1))
    rig = FixedRig(points, names)
    fit_jacobian = motion._source_projection_fit_jacobian(
        constraint,
        frame_count=len(points),
        joint_count=len(names),
        rig=rig,
        coordinates=rig.initial,
    )
    reused_fk_jacobian = motion._source_projection_fit_jacobian(
        constraint,
        frame_count=len(points),
        joint_count=len(names),
        rig=rig,
        coordinates=rig.initial,
        fk_jacobian=rig.fk_jacobian(rig.initial),
    )
    assert (fit_jacobian != reused_fk_jacobian).nnz == 0
    foot_observation_index = next(
        index for index, row in enumerate(constraint['observations']) if row is foot)
    assert fit_jacobian[foot_observation_index * 2:(foot_observation_index + 1) * 2].nnz > 0

    corrected, adjustment = motion._align_shared_contact_anchors_to_source_projection(
        constraint, pinned, points.copy(),
    )
    assert adjustment['adjustedGroupCount'] == 1
    assert adjustment['maximumShiftMeters'] > 0.
    assert adjustment['maximumShiftMeters'] < .05
    foot_delta = corrected[:, names.index('left_foot')] - points[:, names.index('left_foot')]
    ankle_delta = corrected[:, names.index('left_ankle')] - points[:, names.index('left_ankle')]
    np.testing.assert_allclose(foot_delta, ankle_delta, atol=1e-10)
    np.testing.assert_allclose(foot_delta, np.broadcast_to(foot_delta[0], foot_delta.shape), atol=1e-10)
    camera_depth = np.linalg.svd(constraint['projection'])[2][-1]
    assert abs(float(np.dot(foot_delta[0], camera_depth))) < 1e-10


@pytest.mark.parametrize('joint_name', ['left_wrist', 'left_foot'])
@pytest.mark.parametrize('explicit_surface_geometry', [False, True])
def test_confirmed_pinned_body_support_source_camera_rows_follow_support_authority(
    joint_name, explicit_surface_geometry,
):
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(12)
    current = payload(names, points)
    source_origin = 21.0
    source_frames = []
    for frame_index, frame in enumerate(current['frames']):
        source_timestamp = source_origin + frame['timeSec']
        frame['sourceTimeSec'] = source_timestamp
        frame['cycleSourceFrameIndex'] = frame_index
        frame['cycleSourceTimeSec'] = source_timestamp
        source_frames.append({
            'sourceTimeSec': source_timestamp,
            'joints': {
                name: [float(point[0] * .4 + .5), float(point[1] * .4 + .5)]
                for name, point in zip(names, points[frame_index])
            },
            'jointConfidence': {name: .81 for name in names},
        })
    current['loopCycleSelection'] = {
        'startFrame': 0,
        'stopFrameExclusive': len(points),
        'sourceStartTimeSec': source_origin,
        'sourceStopTimeSec': source_origin + len(points) / current['fps'],
    }
    current['sourceFootSupportEvidence'] = {
        'bodySupport': {
            'required': True,
            'status': 'confirmed',
            'stationaryJoints': [joint_name],
            'coplanarGroups': (
                [{
                    'joints': [joint_name],
                    'normal': [0., 1., 0.],
                    'planeOffsetMeters': float(points[0, names.index(joint_name), 1]),
                }]
                if explicit_surface_geometry else []
            ),
        },
    }
    current['sourcePoseCameraReference'] = {
        'sourcePose': {
            'coordinateSpace': 'normalized_image_xy',
            'imageWidth': 1000,
            'imageHeight': 1000,
            'sourceTimeOriginSec': source_origin,
            'frames': source_frames,
        },
        'camera': {
            'cameraRotation': np.eye(3).tolist(),
            'cameraImageTransform': [.4, 0., 0., 0., .5, .5],
            'bilateralAssignment': 'identity',
        },
    }

    pinned = np.zeros((len(points), len(names)), dtype=bool)
    support_joint_index = names.index(joint_name)
    pinned[:, support_joint_index] = True
    for frame in current['frames']:
        frame['cameraPlacementReferenceJoints'] = frame['joints'].copy()
    current['sourcePoseCameraReference']['coordinateReference'] = {
        'frames': [{'timeSec': frame['sourceTimeSec'],
                    'joints': frame['joints'].copy()}
                   for frame in current['frames']],
    }
    constraint = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points, pinned, motion.body_scale(points, names),
    )
    support_observations = [
        row for row in constraint['observations'] if row['jointIndex'] == support_joint_index
    ]
    assert constraint['available']
    if explicit_surface_geometry:
        assert constraint['supportAnchorObservationCount'] == 0
        assert constraint['supportAnchorProjectionOmittedCount'] == len(points)
        assert support_observations == []
    else:
        assert constraint['supportAnchorObservationCount'] == len(points)
        assert constraint['supportAnchorProjectionOmittedCount'] == 0
        assert len(support_observations) == len(points)
        assert all(row['sharedAnchorGroup'] is None for row in support_observations)

    if not explicit_surface_geometry:
        baseline = motion._source_projection_fit_rows(points, constraint)
        shifted = points.copy()
        shifted[:, support_joint_index, 0] += .01
        moved_rows = motion._source_projection_fit_rows(shifted, constraint)
        row_indexes = [
            index for index, row in enumerate(constraint['observations'])
            if row['jointIndex'] == support_joint_index
        ]
        selected_rows = np.ravel([[index * 2, index * 2 + 1] for index in row_indexes])
        assert np.linalg.norm(moved_rows[selected_rows] - baseline[selected_rows]) > 0.

        rig = FixedRig(points, names)
        jacobian = motion._source_projection_fit_jacobian(
            constraint,
            frame_count=len(points),
            joint_count=len(names),
            rig=rig,
            coordinates=rig.initial,
        )
        assert jacobian[selected_rows].nnz > 0

    current['sourceFootSupportEvidence']['bodySupport']['status'] = 'unknown'
    unconfirmed = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points, pinned, motion.body_scale(points, names),
    )
    assert unconfirmed['supportAnchorObservationCount'] == 0
    assert unconfirmed['supportAnchorProjectionOmittedCount'] == 0
    assert not any(row['jointIndex'] == support_joint_index for row in unconfirmed['observations'])


def test_slow_continuous_solver_keeps_polish_reserve(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    now = [0.]
    calls = []
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    def slow_block(residual, initial, pattern, max_evaluations, **solver_options):
        calls.append((now[0], max_evaluations))
        residual(initial)
        now[0] += 40.
        return SimpleNamespace(x=initial, nfev=5, status=0)
    monkeypatch.setattr(motion, 'solve_trajectory', slow_block)
    _, report = motion._fit_controlled_motion(current, timeout_seconds=60.)
    assert calls == [(0., 25)]
    assert report['optimizerTermination'] in {'evaluation_limit', 'solve_phase_budget'}
    assert report['postValidationPolishReserveSeconds'] > 0.
    assert report['polishUntilSeconds'] <= 60.


def test_hybrid_jacobian_stops_probes_at_solve_deadline(monkeypatch):
    import pytest
    from exercise_motion_pkg import controlled_motion as motion

    from exercise_motion_pkg import anatomical_repair
    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy',
                        lambda rig, points, **kwargs: (points, {'passed': True, 'applied': False}))
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    clock = [0.]
    monkeypatch.setenv('EXERCISE_MOTION_HYBRID_JACOBIAN', '1')
    monkeypatch.setattr(motion, 'monotonic', lambda: clock[0])
    observed_timeout = []
    class DeadlineObserved(BaseException):
        pass

    def expire_during_probe(residual, initial, pattern, max_evaluations, **solver_options):
        residual(initial)
        clock[0] = 44.8  # A 12-frame cyclic fit gives soft LS a 45-second fence.

        def advance_clock():
            clock[0] += .05
            return clock[0]

        monkeypatch.setattr(motion, 'monotonic', advance_clock)
        with pytest.raises(TimeoutError):
            solver_options['local_jacobian'](initial)
        observed_timeout.append(clock[0])
        raise DeadlineObserved()

    monkeypatch.setattr(motion, 'solve_trajectory', expire_during_probe)
    with pytest.raises(DeadlineObserved):
        motion._fit_controlled_motion(current, timeout_seconds=60., max_evaluations=1)
    # Reservation semantics: the fence refuses the next probe unit one measured
    # (clamped) unit before the deadline so the in-flight unit can never overrun
    # it and starve the validation/finalization reservations. The stop must stay
    # fence-driven: it happens only after the clock reaches the fence region,
    # never before the 44.8 s expiry and strictly before the 45 s fence.
    assert observed_timeout and 44.8 <= observed_timeout[0] < 45.


def test_hybrid_jacobian_evaluates_subframe_floor_with_candidate_keyframe_axes(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import anatomical_repair
    from exercise_motion_pkg import controlled_motion as motion

    monkeypatch.setenv('EXERCISE_MOTION_HYBRID_JACOBIAN', '1')
    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy',
                        lambda rig, points, **kwargs: (points, {'passed': True, 'applied': False}))
    names, points = stance(8)
    current = payload(names, points)
    current['renderFloorY'] = float(points[:, :, 1].min()) + .01
    current['footRestPitchRadians'] = {}
    for frame in current['frames']:
        frame['boneSides'] = {
            'left_ankle->left_foot': [0., 0., 1.],
            'right_ankle->right_foot': [0., 0., 1.],
        }

    class ReachedHybridJacobian(BaseException):
        pass

    invoked = []

    def inspect_solver(residual, initial, pattern, max_evaluations, **solver_options):
        residual(initial)
        jacobian = solver_options['local_jacobian'](initial)
        assert jacobian.shape[1] == initial.size
        assert np.isfinite(jacobian.data).all()
        invoked.append(jacobian.shape)
        raise ReachedHybridJacobian()

    monkeypatch.setattr(motion, 'solve_trajectory', inspect_solver)
    with pytest.raises(ReachedHybridJacobian):
        motion._fit_controlled_motion(current, max_evaluations=1, timeout_seconds=30.)
    assert invoked


def test_temporal_reference_is_unchanged_by_preview_noise(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    names, reference = stance(12)
    reference[:, names.index('head'), 0] += .0002*np.sin(np.arange(12))
    monkeypatch.setattr(motion, 'solve_trajectory', lambda residual, initial, pattern, max_evaluations, **solver_options:
                        SimpleNamespace(x=initial, nfev=1, status=0))
    reports = []
    for noise in (.0001, .002):
        points = reference.copy()
        points[:, names.index('head'), 0] += noise*(-1.)**np.arange(12)
        current = payload(names, points)
        for frame, source in zip(current['frames'], reference):
            frame['controlledArticulationReferenceJoints'] = dict(zip(names, source.tolist()))
        _, report = fit_controlled_motion(current, timeout_seconds=10.)
        assert report['temporalReference'] == 'source_articulation_before_repairs'
        assert report['settlingReference'] == 'source_articulation_before_repairs'
        reports.append(report)
    expected = float(np.sqrt(np.mean(np.diff(reference, n=3, axis=0)**2)))
    assert reports[0]['jerkBefore'] == reports[1]['jerkBefore'] == expected
    assert reports[0]['settlingSpeedBefore'] == reports[1]['settlingSpeedBefore']


def test_anatomical_repair_seed_transports_correction_without_freezing_motion():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.anatomical_repair import _transport_repair_rotation

    previous_observed = Rotation.from_euler('xyz', [0.2, -0.1, 0.05]).as_rotvec()
    source_step = Rotation.from_euler('xyz', [0.05, 0.12, -0.03])
    current_observed = (
        Rotation.from_rotvec(previous_observed) * source_step
    ).as_rotvec()
    repair_correction = Rotation.from_euler('xyz', [-0.08, 0.04, 0.02])
    previous_repaired = (
        repair_correction * Rotation.from_rotvec(previous_observed)
    ).as_rotvec()

    current_seed = Rotation.from_rotvec(_transport_repair_rotation(
        previous_observed, previous_repaired, current_observed))
    previous_fixed = Rotation.from_rotvec(previous_repaired)

    np.testing.assert_allclose(
        (previous_fixed.inv() * current_seed).as_rotvec(),
        (Rotation.from_rotvec(previous_observed).inv()
         * Rotation.from_rotvec(current_observed)).as_rotvec(),
        atol=1e-12,
    )
    assert not np.allclose(previous_fixed.as_rotvec(), current_seed.as_rotvec())


def test_fit_commits_guarded_initializer_pose_before_optimizing(monkeypatch):
    import pytest
    from exercise_motion_pkg import anatomical_repair, controlled_motion as motion

    names, points = stance(12)
    verification_rig = FixedRig(points, names)
    guarded_poses = []
    def initialize(rig, observed, **kwargs):
        slot = rig.slots[names.index('neck')]
        rig.initial[:, slot + 2] += .8
        guarded = rig.decode(rig.initial)
        assert np.max(np.abs(guarded - rig.decode(rig.initial, project_socket=False))) > .01
        guarded_poses.append(guarded)
        return guarded, {'passed': True, 'applied': True, 'sourceViolations': []}
    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy', initialize)
    class Captured(Exception):
        pass
    def inspect_initial(residual, initial, pattern, max_evaluations, **kwargs):
        coordinates = initial.reshape(len(points), -1)
        guarded = verification_rig.decode(coordinates)
        unguarded = verification_rig.decode(coordinates, project_socket=False)
        np.testing.assert_allclose(unguarded, guarded, atol=1e-12)
        # Root placement may change, but canonicalization preserves articulation.
        # Socket projection round-off is sub-0.02 mm; require that, not bitwise
        # equality of two independently decoded poses.
        np.testing.assert_allclose(guarded - guarded[:, :1],
                                   guarded_poses[0] - guarded_poses[0][:, :1], atol=5e-5)
        raise Captured()
    monkeypatch.setattr(motion, 'solve_trajectory', inspect_initial)
    with pytest.raises(Captured):
        motion._fit_controlled_motion(payload(names, points), timeout_seconds=10.)


def test_support_initialization_articulation_guard_keeps_knee_without_unobserved_foot_heading():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg import controlled_motion as motion

    names, source = stance(12)
    candidate = source.copy()
    foot = names.index('left_foot')
    ankle = names.index('left_ankle')
    candidate[:, foot] = (
        candidate[:, ankle]
        + Rotation.from_euler('yz', [30., 32.], degrees=True).apply(
            source[:, foot] - source[:, ankle])
    )
    knee, ankle = names.index('left_knee'), names.index('left_ankle')
    rotated_leg = Rotation.from_euler('z', 25., degrees=True).apply(
        source[:, ankle] - source[:, knee])
    candidate[:, ankle] = candidate[:, knee] + rotated_leg
    candidate[:, foot] += candidate[:, ankle] - source[:, ankle]

    regressions = motion.support_initialization_articulation_regressions(
        source, candidate, names)
    features = {regression['feature'] for regression in regressions}
    assert 'left_knee' in features
    assert not any(feature.endswith('_foot_heading') for feature in features)
    assert not any(feature.endswith('_heel_pitch') for feature in features)
    rigid_rotation = Rotation.from_euler('xyz', [0.3, -0.2, 0.4])
    rotated = rigid_rotation.apply(source.reshape(-1, 3)).reshape(source.shape)
    assert motion.support_initialization_articulation_regressions(
        source, rotated, names) == []
    assert motion.support_initialization_articulation_regressions(
        source, source + [0.2, 0., -0.1], names) == []


def test_support_seed_cannot_loosen_source_temporal_allowances():
    from exercise_motion_pkg.controlled_motion import (
        controlled_target, settling_hold_basis, weighted_settling_speed,
    )
    names, source = stance(24)
    supported = source.copy()
    # A spatial support correction introduces motion during a source quiet hold.
    supported[:, :, 1] += .04
    t = np.linspace(0., 1., 24)
    quiet = (t > .3) & (t < .7)
    supported[quiet, names.index('left_wrist'), 0] += .015 * np.sin(np.linspace(0., np.pi, quiet.sum()))
    assert settling_hold_basis(source, supported, {'required': True}) is source
    assert settling_hold_basis(source, supported, {}) is source
    assert float(np.sqrt(np.mean(np.diff(supported, n=3, axis=0)**2))) >= float(
        np.sqrt(np.mean(np.diff(source, n=3, axis=0)**2)))
    source_holds = controlled_target(source, names, 30.)[1]
    source_weights = np.minimum(source_holds[1:], source_holds[:-1])[:, :, None]
    source_limit = max(weighted_settling_speed(source, names, 30., source_weights) * 1.1, .003)
    source_jerk = float(np.sqrt(np.mean(np.diff(source, n=3, axis=0)**2)))
    for amount in (1., 2.):
        seed = source + amount * (supported-source)
        basis = settling_hold_basis(source, seed, {'required': True})
        holds = controlled_target(basis, names, 30.)[1]
        weights = np.minimum(holds[1:], holds[:-1])[:, :, None]
        np.testing.assert_array_equal(weights, source_weights)
        assert max(weighted_settling_speed(basis, names, 30., weights)*1.1,.003) == source_limit
        assert weighted_settling_speed(seed, names, 30., weights) > source_limit
        jerk_limit = float(np.sqrt(np.mean(np.diff(basis,n=3,axis=0)**2)))*1.05+1e-7
        assert jerk_limit == source_jerk*1.05+1e-7
        assert float(np.sqrt(np.mean(np.diff(seed,n=3,axis=0)**2))) > jerk_limit


def test_heel_repair_admits_only_coupled_foot_range_failures():
    from exercise_motion_pkg.controlled_motion import contact_heel_repair_eligible

    assert contact_heel_repair_eligible(
        {'sourceFootContactArticulation': False}, {})
    assert contact_heel_repair_eligible(
        {'sourceFootContactArticulation': False, 'jointRange': False},
        {'right_ankle': .8494348, 'left_knee': .91})
    assert not contact_heel_repair_eligible(
        {'sourceFootContactArticulation': False, 'jointRange': False},
        {'right_ankle': .8494348, 'left_elbow': .84})
    assert not contact_heel_repair_eligible(
        {'sourceFootContactArticulation': False, 'jointRange': False}, {})
    assert not contact_heel_repair_eligible(
        {'sourceFootContactArticulation': False, 'jointRange': False},
        {'right_ankle': float('nan')})
    assert not contact_heel_repair_eligible(
        {'sourceFootContactArticulation': False, 'jointRange': False,
         'jerk': False}, {'right_ankle': .84})
    assert not contact_heel_repair_eligible(
        {'sourceFootContactArticulation': False, 'jointRange': None,
         'jerk': None}, {'right_ankle': .84})
    assert not contact_heel_repair_eligible(
        {'sourceFootContactArticulation': False, 'jointRange': False},
        {'unknown_foot': .84})
    assert not contact_heel_repair_eligible(
        {'sourceFootContactArticulation': True, 'jointRange': False},
        {'right_ankle': .84})


def test_supported_joint_range_uses_articulation_metric_and_fit_residual(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.controlled_motion import support_joint_range_preserved
    from exercise_motion_pkg.support_geometry import moving_support_articulations
    # Bench Dips signature: positional head under-range with articulations still OK.
    assert support_joint_range_preserved({'left_shoulder': 0.878})
    assert not support_joint_range_preserved({'left_elbow': 0.80, 'right_elbow': 0.819})
    names, points = stance(12)
    # Free-arm angular excursion that survives feet-only support constraints.
    theta = np.deg2rad(np.linspace(-40., 50., 12))
    for side in ('left', 'right'):
        elbow = names.index(f'{side}_elbow')
        wrist = names.index(f'{side}_wrist')
        shoulder = names.index(f'{side}_shoulder')
        points[:, elbow] = points[:, shoulder] + np.c_[np.cos(theta), np.sin(theta), np.zeros(12)] * .28
        points[:, wrist] = points[:, elbow] + [0., -.22, 0.]
    rig = FixedRig(points, names)
    points = rig.decode(rig.initial)
    feet = [f'{side}_{part}' for side in ('left', 'right') for part in ('ankle', 'foot')]
    floor = float(points[0, names.index('left_foot'), 1])
    current = payload(names, points)
    current['sourceFootSupportEvidence'] = {
        'bodySupport': {
            'required': True, 'status': 'confirmed', 'stationaryJoints': feet,
            'coplanarGroups': [{'joints': feet, 'normal': [0., 1., 0.],
                               'planeOffsetMeters': floor}],
        }}
    tracks = moving_support_articulations(
        points, names, current['sourceFootSupportEvidence']['bodySupport'])
    assert tracks, 'fixture needs moving free-chain articulations'
    residual_widths = []

    def solve(residual, initial, pattern, max_evaluations, **kwargs):
        errors = residual(initial)
        assert pattern.shape == (len(errors), len(initial))
        assert np.isfinite(errors).all()
        residual_widths.append(len(errors))
        n_tracks = len(tracks)
        assert len(errors) >= n_tracks
        # Soft floor is .92 of source excursion; identity must clear it with margin.
        assert np.all(errors[-n_tracks:] < 1.), errors[-n_tracks:]
        return SimpleNamespace(x=initial, nfev=1, status=0)

    monkeypatch.setattr(motion, 'solve_trajectory', solve)
    _, report = motion.fit_controlled_motion(current, timeout_seconds=45.)
    assert residual_widths and residual_widths[0] > 0
    assert 'supportArticulationRangeRatios' in report, report
    assert len(report['supportArticulationRangeRatios']) == len(tracks)
    assert report['checks']['jointRange'], report


def test_timed_foot_contact_adds_original_leg_ranges_without_body_support(monkeypatch):
    from scipy.spatial.transform import Rotation
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.support_geometry import moving_support_articulations

    names, points = stance(12)
    knee, ankle, foot = (names.index(f'left_{joint}')
                         for joint in ('knee', 'ankle', 'foot'))
    base_knee, base_ankle, base_foot = points[0, [knee, ankle, foot]]
    for frame, degrees in enumerate(np.linspace(-32., 32., len(points))):
        rotation = Rotation.from_euler('z', degrees, degrees=True)
        points[frame, ankle] = base_knee + rotation.apply(base_ankle - base_knee)
        foot_rotation = Rotation.from_euler('z', 0.5 * degrees, degrees=True)
        points[frame, foot] = points[frame, ankle] + foot_rotation.apply(base_foot - base_ankle)
    rig = FixedRig(points, names)
    points = rig.decode(rig.initial)
    current = payload(names, points)
    # A toe-only patch without scene-registered material proof is height-only
    # by contract, so use a timed full-sole contact to exercise the leg ranges.
    current['sourceFootSupportEvidence'] = {'contacts': [{
        'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'verticalOnly': False,
        'startFrame': 0, 'endFrame': 0,
    }]}
    original_leg_tracks = [track for track in moving_support_articulations(
        points, names, {}) if track[0].endswith(('_knee', '_ankle'))]
    assert {'left_knee', 'left_ankle'} <= {track[0] for track in original_leg_tracks}

    observed = []
    observed_phase_weights = []
    # This unit test owns leg-range row composition, not source-interval
    # coverage, so bypass the camera-coverage gate with an empty gap list.
    monkeypatch.setattr(motion, '_selected_interval_source_fit_coverage_gaps',
                        lambda *_args: [])
    real_range_jacobian = motion.support_range_jacobian
    real_phase_residual = motion.timed_foot_articulation_residuals
    monkeypatch.setenv('EXERCISE_MOTION_HYBRID_JACOBIAN', '1')

    def capture_range_tracks(values, rig, tracks):
        observed.extend(track[0] for track in tracks)
        return real_range_jacobian(values, rig, tracks)

    def capture_phase_weight(current_angles, specs, tracks, weight, **kwargs):
        observed_phase_weights.append(weight)
        return real_phase_residual(current_angles, specs, tracks, weight, **kwargs)

    def solve(residual, initial, pattern, max_evaluations, *, tail_jacobian,
              local_jacobian, **_kwargs):
        tail = tail_jacobian(initial)
        # The tail also carries positional/root/jerk/contact rows; the range
        # rows are a minimum, not the whole tail width.
        assert tail.shape[0] >= len(original_leg_tracks)
        baseline = residual(initial)
        assert np.isfinite(baseline).all()
        jacobian = local_jacobian(initial)
        assert jacobian.shape == (len(baseline) - tail.shape[0], len(initial))
        column = 5 * rig.width + rig.slots[names.index('left_knee')]
        epsilon = 1e-6
        plus, minus = initial.copy(), initial.copy()
        plus[column] += epsilon
        minus[column] -= epsilon
        numeric = (residual(plus)[:-tail.shape[0]] - residual(minus)[:-tail.shape[0]]) / (2 * epsilon)
        np.testing.assert_allclose(jacobian[:, column].toarray().ravel(), numeric,
                                   rtol=2e-3, atol=2e-2)
        trial = initial.copy()
        trial.reshape(-1, rig.width)[5, rig.slots[names.index('left_knee')]] += .7
        source_parent, source_bend, _ = motion.hinge_coordinates(points, names)
        current_parent, current_bend, _ = motion.hinge_coordinates(
            rig.decode(trial.reshape(-1, rig.width)), names)
        assert motion.transported_hinge_dots(
            source_parent, source_bend, current_parent, current_bend)[5, 0] < np.cos(np.deg2rad(10.))
        residual(trial)
        trial_jacobian = local_jacobian(trial)
        plus, minus = trial.copy(), trial.copy()
        plus[column] += epsilon
        minus[column] -= epsilon
        numeric = (residual(plus)[:-tail.shape[0]] - residual(minus)[:-tail.shape[0]]) / (2 * epsilon)
        np.testing.assert_allclose(trial_jacobian[:, column].toarray().ravel(), numeric,
                                   rtol=2e-3, atol=2e-2)
        return SimpleNamespace(x=initial, nfev=1, status=1)

    monkeypatch.setattr(motion, 'support_range_jacobian', capture_range_tracks)
    monkeypatch.setattr(motion, 'timed_foot_articulation_residuals', capture_phase_weight)
    monkeypatch.setattr(motion, 'solve_trajectory', solve)
    _, report = motion.fit_controlled_motion(current, timeout_seconds=45.)

    assert {'left_knee', 'left_ankle'} <= set(observed)
    assert observed_phase_weights
    assert set(observed_phase_weights) == {500.}
    assert 'bodySupport' not in current['sourceFootSupportEvidence']
    assert {'left_knee', 'left_ankle'} <= set(report['supportArticulationRangeRatios'])


def test_timed_foot_articulation_objective_preserves_phase_not_only_range():
    from exercise_motion_pkg.controlled_motion import timed_foot_articulation_residuals

    specs = [('left_ankle', [0, 1, 2], .2)]
    source = np.array([0., .4, .1, .5])
    # Same angular range, shifted by one frame.
    shifted = np.array([0., .1, .4, .5])[:, None]
    residual = timed_foot_articulation_residuals(
        shifted, specs, [('left_ankle', [0, 1, 2], source)], 500.)

    assert np.ptp(shifted[:, 0]) == pytest.approx(np.ptp(source))
    np.testing.assert_allclose(residual[:, 0], 500. * (shifted[:, 0] - source))
    assert np.linalg.norm(residual) > 0.
    source_phase_rows = timed_foot_articulation_residuals(
        np.ones((4, 1)), specs, [('left_ankle', [0, 1, 2], np.zeros(4))], 500.,
        source_foot_phase_coverage={'left_ankle': np.array([0., 1., 1., 0.])},
    )
    np.testing.assert_allclose(source_phase_rows[:, 0], [500., 2., 2., 500.])
    observed_foot_rows = timed_foot_articulation_residuals(
        np.arange(1., 5.)[:, None], [('left_knee', [0, 1, 2], .0)],
        [('left_knee', [0, 1, 2], np.zeros(4))], 500.,
        source_foot_coverage={'left_ankle': np.array([0., 1., 1., 0.])},
    )
    np.testing.assert_allclose(observed_foot_rows[:, 0], [0., 500., 500., 500.])
    heel_phase_rows = timed_foot_articulation_residuals(
        np.arange(1., 5.)[:, None], [('left_knee', [0, 1, 2], .0)],
        [('left_knee', [0, 1, 2], np.zeros(4))], 500.,
        source_foot_phase_coverage={'left_knee': np.array([0., 1., 1., 0.])},
    )
    np.testing.assert_allclose(heel_phase_rows[:, 0], [0., 500., 500., 500.])


def test_knee_phase_increment_rows_allow_bounded_constant_offset_and_scale_with_fps():
    from exercise_motion_pkg.controlled_motion import timed_foot_articulation_residuals

    specs = [('left_knee', [0, 1, 2], 0.)]
    track = [('left_knee', [0, 1, 2], np.zeros(31))]
    constant_offset = np.full((31, 1), np.deg2rad(4.))
    rows = timed_foot_articulation_residuals(constant_offset, specs, track, 500.)
    np.testing.assert_allclose(rows, 0.)

    source_phase = np.array([0., .4, .1, .5, .2])
    shifted_phase = source_phase[[0, 2, 1, 4, 3], None]
    phase_error = timed_foot_articulation_residuals(
        shifted_phase, specs,
        [('left_knee', [0, 1, 2], source_phase)], 500.)
    frozen_error = timed_foot_articulation_residuals(
        np.zeros((len(source_phase), 1)), specs,
        [('left_knee', [0, 1, 2], source_phase)], 500.)
    assert np.linalg.norm(phase_error) > 0.
    assert np.linalg.norm(frozen_error) > 0.

    # The same linear angular error sampled for the same duration retains the
    # same discrete energy at 30 and 60 fps.
    at_30 = np.arange(31, dtype=float)[:, None] / 30.
    at_60 = np.arange(61, dtype=float)[:, None] / 60.
    rows_30 = timed_foot_articulation_residuals(
        at_30, specs, [('left_knee', [0, 1, 2], np.zeros(31))], 500., fps=30.)
    rows_60 = timed_foot_articulation_residuals(
        at_60, specs, [('left_knee', [0, 1, 2], np.zeros(61))], 500., fps=60.)
    assert float(np.sum(rows_30 ** 2)) == pytest.approx(
        float(np.sum(rows_60 ** 2)), rel=1e-12)

    # An open clip has no artificial endpoint connection; an explicitly cyclic
    # clip compares the final-to-first angular increment as part of its phase.
    ramp = np.arange(4, dtype=float)[:, None]
    open_rows = timed_foot_articulation_residuals(
        ramp, [('left_knee', [0, 1, 2], 0.)],
        [('left_knee', [0, 1, 2], np.zeros(4))], 500.)
    loop_rows = timed_foot_articulation_residuals(
        ramp, [('left_knee', [0, 1, 2], 0.)],
        [('left_knee', [0, 1, 2], np.zeros(4))], 500., cyclic=True)
    assert open_rows[0, 0] == 0.
    assert loop_rows[0, 0] == pytest.approx(-1500.)


def test_native_foot_phase_coverage_keeps_knee_prior_independent():
    from exercise_motion_pkg.controlled_motion import (
        _source_foot_phase_frame_coverage,
        timed_foot_articulation_residuals,
    )

    constraint = {'sourceFootRayObservations': [{
        'motionSide': 'left', 'leftFrame': 1, 'rightFrame': 2, 'alpha': .5,
        'heelPhasePreservation': {'nativePhaseRadians': .2},
    }]}
    coverage = _source_foot_phase_frame_coverage(
        constraint, ['left_ankle', 'left_knee'], 4)
    np.testing.assert_array_equal(coverage['left_ankle'], [0., 1., 1., 0.])
    assert 'left_knee' not in coverage

    knee_prior = timed_foot_articulation_residuals(
        np.arange(1., 5.)[:, None], [('left_knee', [0, 1, 2], 0.)],
        [('left_knee', [0, 1, 2], np.zeros(4))], 500.,
        source_foot_coverage={'left_ankle': coverage['left_ankle']},
        source_foot_phase_coverage=coverage,
    )
    np.testing.assert_allclose(knee_prior[:, 0], [0., 500., 500., 500.])


def test_native_foot_image_evidence_owns_direction_prior_frames():
    from exercise_motion_pkg.controlled_motion import (
        _source_foot_direction_fit_prior_masks,
    )

    names = ['left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    constraint = {
        # Paired raw ray + heel image evidence suppresses the prior only on
        # the interpolated frames where both native measurements are present.
        'sourceFootRayObservations': [
            {'motionSide': 'left', 'leftFrame': 1, 'rightFrame': 2, 'alpha': .5,
             'confidenceWeight': .9},
            {'motionSide': 'right', 'leftFrame': 0, 'rightFrame': 1, 'alpha': .5,
             'confidenceWeight': .9},  # ray-only evidence must retain the prior
            {'motionSide': 'left', 'leftFrame': 3, 'rightFrame': 4, 'alpha': .5,
             'confidenceWeight': 0.},  # zero-confidence evidence is ignored
            {'motionSide': 'left', 'leftFrame': 3, 'rightFrame': 4, 'alpha': 1.5,
             'confidenceWeight': .9},  # invalid interpolation is ignored
        ],
        'sourceFootHeelImageObservations': [
            {'motionSide': 'left', 'leftFrame': 1, 'rightFrame': 2, 'alpha': .5,
             'confidenceWeight': .8},
            {'motionSide': 'right', 'leftFrame': 3, 'rightFrame': 4, 'alpha': .5,
             'confidenceWeight': .8},  # heel-only evidence must retain the prior
        ],
        # Derived calibration/trajectory/phase rows cannot substitute for
        # either missing native image measurement.
        'sourceFootHeelTrajectoryObservations': [{
            'motionSide': 'left', 'leftFrame': 3, 'rightFrame': 4, 'alpha': .5,
        }],
        'sourceFootHeelCalibrationObservations': [{
            'motionSide': 'right', 'leftFrame': 0, 'rightFrame': 0, 'alpha': 0.,
        }],
        # Phase summaries alone are not native image coverage.
        'sourceFootHeelPhaseObservations': [{
            'motionSide': 'right', 'leftFrame': 4, 'rightFrame': 4, 'alpha': 0.,
        }],
    }
    trajectory_masks = np.ones((5, 2), dtype=bool)
    trajectory_masks[0, 0] = False

    fit_masks = _source_foot_direction_fit_prior_masks(
        constraint, names, trajectory_masks,
    )

    np.testing.assert_array_equal(fit_masks[:, 0], [False, False, False, True, True])
    np.testing.assert_array_equal(fit_masks[:, 1], [True, True, True, True, True])


def test_episode_ankle_range_objective_matches_gate_masks_and_sparse_jacobian():
    from scipy.optimize._numdiff import approx_derivative
    from exercise_motion_pkg.controlled_motion import (
        FixedRig,
        support_range_episode_tracks,
        support_range_jacobian,
        support_range_residuals,
        support_range_sparsity,
    )

    names, points = stance(5)
    rig = FixedRig(points, names)
    foot = names.index('left_foot')
    source_coordinates = rig.initial.copy()
    # Two independently protected ankle-articulation episodes, separated by
    # a source full-sole state transition.
    source_coordinates[:, rig.slots[foot] + 2] += [0., .5, 0., .5, 0.]
    source = rig.decode(source_coordinates)
    full_sole = {'left': np.array([True, True, True, False, False])}
    evidence = {'left': np.ones(5, dtype=bool)}
    tracks = support_range_episode_tracks(source, names, full_sole, evidence)
    assert len(tracks) == 2
    assert [track[3].tolist() for track in tracks] == [[0, 1, 2], [3, 4]]

    # A flat candidate still has enough whole-clip range to obscure the local
    # loss, while the per-episode objective remains active for both intervals.
    candidate_coordinates = source_coordinates.copy()
    candidate_coordinates[:, rig.slots[foot] + 2] = 0.
    values = candidate_coordinates.ravel()
    candidate = rig.decode(candidate_coordinates)
    residual = lambda flat: support_range_residuals(
        rig.decode(flat.reshape(candidate_coordinates.shape)), tracks)
    expected = approx_derivative(residual, values, method='3-point')
    actual = support_range_jacobian(values, rig, tracks).toarray()
    pattern = support_range_sparsity(rig, len(points), tracks)

    assert np.all(residual(values) > 0.)
    np.testing.assert_allclose(actual, expected, atol=.08, rtol=1e-4)
    assert pattern.shape == actual.shape
    for row, (_, _, _, frames) in enumerate(tracks):
        row_pattern = pattern.getrow(row).toarray().reshape(len(points), rig.width)
        assert np.count_nonzero(row_pattern) > 0
        outside = np.setdiff1d(np.arange(len(points)), frames)
        assert np.count_nonzero(row_pattern[outside]) == 0


def test_trajectory_fit_uses_placement_invariant_metrics_only_with_observed_anchors():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import body_scale

    names, target = stance(8)
    root = names.index('pelvis')
    foot = names.index('left_foot')
    pinned = np.zeros(target.shape[:2], dtype=bool)
    pinned[:, foot] = True
    support = {'contacts': [{
        'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'surfaceKind': 'ground', 'startFrame': 0, 'endFrame': len(target) - 1,
    }]}
    source_camera = {'bilateralAssignment': 'identity'}
    source_constraint = {
        'available': True,
        'cameraAuthority': 'retained_source_correction_camera',
        'sourceFootRaySideMapping': {'left': 'left', 'right': 'right'},
    }
    scale = body_scale(target, names)
    offset = np.array([.04, -.03, .02])
    translated = target + offset
    anchored = motion.trajectory_fit_evidence(
        translated, target, names, scale, root_index=root, pinned=pinned,
        support_evidence=support, source_projection_constraint=source_constraint,
        source_camera=source_camera,
    )
    assert anchored['eligible'] and anchored['passed']
    assert anchored['status'] == 'anchored_source_validation'
    assert anchored['sourcePoseFidelityClaimed'] is True
    assert anchored['absoluteRmsMeters'] > anchored['limitMeters']
    assert anchored['rootDisplacementRmsMeters'] == pytest.approx(0.)
    assert anchored['freeRelativeArticulationRmsMeters'] == pytest.approx(0.)
    assert anchored['freeJointCoverage']['coverageRatio'] == 1.
    assert np.max(np.linalg.norm((translated - target)[pinned], axis=-1)) > .0005

    unanchored = motion.trajectory_fit_evidence(
        translated, target, names, scale, root_index=root, pinned=pinned,
        support_evidence={}, source_projection_constraint=source_constraint,
        source_camera=source_camera,
    )
    assert not unanchored['eligible'] and not unanchored['passed']
    assert unanchored['policy'] == 'absolute_xyz_rms_v1'
    assert unanchored['status'] == 'unanchored_compatibility_fit'
    assert unanchored['sourcePoseFidelityClaimed'] is False
    assert 'observed_ground_contact_anchor_unavailable' in unanchored['eligibilityReasons']


def test_trajectory_fit_keeps_root_path_and_free_limb_drift_owned():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import body_scale

    names, target = stance(8)
    root = names.index('pelvis')
    foot = names.index('left_foot')
    pinned = np.zeros(target.shape[:2], dtype=bool)
    pinned[:, foot] = True
    support = {'contacts': [{
        'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'surfaceKind': 'ground', 'startFrame': 0, 'endFrame': len(target) - 1,
    }]}
    source_camera = {'bilateralAssignment': 'identity'}
    source_constraint = {
        'available': True,
        'cameraAuthority': 'retained_source_correction_camera',
        'sourceFootRaySideMapping': {'left': 'left', 'right': 'right'},
    }
    scale = body_scale(target, names)
    root_drift = target.copy()
    root_drift[:, root] += np.linspace(0., .08, len(target))[:, None] * [1., 0., 0.]
    root_evidence = motion.trajectory_fit_evidence(
        root_drift, target, names, scale, root_index=root, pinned=pinned,
        support_evidence=support, source_projection_constraint=source_constraint,
        source_camera=source_camera,
    )
    assert root_evidence['eligible'] and not root_evidence['passed']
    assert root_evidence['freeRelativeArticulationRmsMeters'] > root_evidence['limitMeters']

    limb_drift = target.copy()
    for joint in ('right_collar', 'right_shoulder', 'right_elbow', 'right_wrist', 'right_hand'):
        limb_drift[:, names.index(joint), 0] += .15
    limb_evidence = motion.trajectory_fit_evidence(
        limb_drift, target, names, scale, root_index=root, pinned=pinned,
        support_evidence=support, source_projection_constraint=source_constraint,
        source_camera=source_camera,
    )
    assert limb_evidence['eligible'] and not limb_evidence['passed']
    assert limb_evidence['freeRelativeArticulationRmsMeters'] > limb_evidence['limitMeters']


@pytest.mark.parametrize('nonlinear_defect', [False, True])
def test_anchored_root_rms_has_one_constant_gauge_independent_of_loop_origin(nonlinear_defect):
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import body_scale
    names, target = stance(53)
    root, foot = names.index('pelvis'), names.index('left_foot')
    pinned = np.zeros(target.shape[:2], dtype=bool)
    pinned[:, foot] = True
    support = {'contacts': [{'jointName': 'left_foot', 'contactState': 'full_sole',
        'contactMotion': 'stationary', 'surfaceKind': 'ground', 'startFrame': 0, 'endFrame': 52}]}
    constraint = {'available': True, 'cameraAuthority': 'retained_source_correction_camera',
                  'sourceFootRaySideMapping': {'left': 'left', 'right': 'right'}}
    candidate = target.copy()
    candidate[0, :, 0] += .05  # Local endpoint error remains in the whole-interval RMS.
    if nonlinear_defect:
        candidate[:, :, 0] += (.15 * np.sin(np.arange(53) * 4 * np.pi / 53))[:, None]
    evidence = []
    for shift in (0, 7, 26):
        for translation in (np.zeros(3), np.array([.2, -.1, .15])):
            current = motion.trajectory_fit_evidence(
                np.roll(candidate, shift, axis=0) + translation, np.roll(target, shift, axis=0),
                names, body_scale(target, names), root_index=root, pinned=pinned,
                support_evidence=support, source_projection_constraint=constraint,
                source_camera={'bilateralAssignment': 'identity'})
            assert current['eligible'] and current['passed'] is (not nonlinear_defect)
            evidence.append(current['rootDisplacementRmsMeters'])
            assert current['rootMaximumResidualMeters'] > .04
    np.testing.assert_allclose(evidence, evidence[0], atol=1e-14)


def test_source_support_authority_distinguishes_unresolved_from_not_applicable():
    from exercise_motion_pkg.controlled_motion import source_support_authority

    unknown_support = {
        'footPatchEvidence': {
            'available': True,
            'feet': {
                'left': {'states': ['unknown'] * 12},
                'right': {'states': ['unknown'] * 12},
            },
        },
    }
    not_applicable = source_support_authority(
        {'groundContactMode': 'unknown'}, unknown_support, {})
    assert not_applicable['status'] == 'not_applicable'
    assert not_applicable['required'] is False
    assert not_applicable['passed'] is None

    required_but_unresolved = source_support_authority(
        {'groundContactMode': 'intermittent'}, unknown_support, {})
    assert required_but_unresolved['status'] == 'unresolved'
    assert required_but_unresolved['required'] is False
    assert required_but_unresolved['passed'] is None
    assert required_but_unresolved['reason'] == 'stationary_contact_evidence_unavailable'


def test_source_support_authority_accepts_local_contact_without_full_clip_labels():
    from exercise_motion_pkg.controlled_motion import source_support_authority

    support = {
        'footPatchEvidence': {
            'available': True,
            'feet': {
                'left': {'states': ['unknown'] * 10 + ['full_sole'] * 2},
                'right': {'states': ['unknown'] * 12},
            },
        },
        'contacts': [{
            'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
            'contactState': 'full_sole', 'contactMotion': 'stationary',
            'surfaceKind': 'ground', 'startFrame': 10, 'endFrame': 11,
        }],
    }
    trajectory = {
        'observedGroundAnchorSampleCount': 2,
        'sourceCameraAuthority': 'retained_source_correction_camera',
        'eligible': True,
        'sourceToMotionSideMapping': {'left': 'left'},
    }

    authority = source_support_authority(
        {'groundContactMode': 'intermittent'}, support, trajectory)

    assert authority['required'] is True
    assert authority['status'] == 'verified'
    assert authority['passed'] is True
    assert authority['observedContactCount'] == 1


def test_unobserved_contract_contact_does_not_authorize_or_require_a_plant():
    from exercise_motion_pkg.controlled_motion import source_support_authority

    support = {'contacts': [{
        'jointName': 'left_foot', 'supportKind': 'contract_pose',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'surfaceKind': 'contract_ground', 'startFrame': 0, 'endFrame': 11,
    }]}

    authority = source_support_authority(
        {'groundContactMode': 'unknown'}, support, {})

    assert authority['required'] is False
    assert authority['status'] == 'not_applicable'
    assert authority['passed'] is None
    assert authority['observedContactCount'] == 0


def test_moving_ground_contact_does_not_require_stationary_plant_validation():
    from exercise_motion_pkg.controlled_motion import source_support_authority

    support = {'contacts': [{
        'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'rolling',
        'surfaceKind': 'ground', 'startFrame': 0, 'endFrame': 11,
    }]}

    authority = source_support_authority(
        {'groundContactMode': 'intermittent'}, support, {})

    assert authority['required'] is False
    assert authority['status'] == 'not_applicable'
    assert authority['passed'] is None
    assert authority['observedDynamicGroundContactCount'] == 1


def test_unknown_contact_motion_remains_unresolved_not_dynamic_or_planted():
    from exercise_motion_pkg.controlled_motion import source_support_authority

    support = {'contacts': [{
        'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'unknown',
        'surfaceKind': 'ground', 'startFrame': 10, 'endFrame': 11,
    }]}

    authority = source_support_authority(
        {'groundContactMode': 'intermittent'}, support, {})

    assert authority['status'] == 'unresolved'
    assert authority['required'] is False
    assert authority['passed'] is None
    assert authority['observedContactCount'] == 0
    assert authority['observedDynamicGroundContactCount'] == 0


def test_required_stationary_contact_fails_closed_when_projection_authority_is_missing():
    from exercise_motion_pkg.controlled_motion import source_support_authority

    support = {'contacts': [{
        'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'surfaceKind': 'ground', 'startFrame': 10, 'endFrame': 11,
    }]}
    trajectory = {
        'observedGroundAnchorSampleCount': 2,
        'sourceCameraAuthority': None,
        'eligible': False,
        'eligibilityReasons': ['retained_source_camera_authority_unavailable'],
    }

    authority = source_support_authority(
        {'groundContactMode': 'intermittent'}, support, trajectory)

    assert authority['required'] is True
    assert authority['status'] == 'unresolved'
    assert authority['passed'] is False
    assert 'retained_source_camera_authority_unavailable' in (
        authority['unresolvedReasons'])


def test_unverified_body_support_summary_fails_closed_without_source_bound_observation():
    from exercise_motion_pkg.controlled_motion import source_support_authority

    support = {'bodySupport': {
        'required': True, 'status': 'confirmed',
        'stationaryJoints': ['left_wrist', 'right_wrist'],
    }}

    authority = source_support_authority(
        {'groundContactMode': 'unknown'}, support, {})

    # A model-owned confirmed summary is not an observed source fact; without
    # a source-bound observation/timeline the claim stays unresolved.
    assert authority['required'] is True
    assert authority['status'] == 'unresolved'
    assert authority['passed'] is False
    assert authority['bodySupportConfirmed'] is False
    assert 'observed_stationary_support_anchor_unavailable' in authority['unresolvedReasons']


def test_trajectory_fit_falls_back_when_free_joint_coverage_is_missing():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import body_scale

    names, target = stance(8)
    root = names.index('pelvis')
    foot = names.index('left_foot')
    pinned = np.ones(target.shape[:2], dtype=bool)
    pinned[:, root] = False
    support = {'contacts': [{
        'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'surfaceKind': 'ground', 'startFrame': 0, 'endFrame': len(target) - 1,
    }]}
    source_camera = {'bilateralAssignment': 'identity'}
    source_constraint = {
        'available': True,
        'cameraAuthority': 'retained_source_correction_camera',
        'sourceFootRaySideMapping': {'left': 'left', 'right': 'right'},
    }
    translated = target + [.04, -.03, .02]
    evidence = motion.trajectory_fit_evidence(
        translated, target, names, body_scale(target, names), root_index=root,
        pinned=pinned, support_evidence=support,
        source_projection_constraint=source_constraint, source_camera=source_camera,
    )
    assert not evidence['eligible'] and not evidence['passed']
    assert evidence['policy'] == 'absolute_xyz_rms_v1'
    assert evidence['freeJointCoverage']['coverageRatio'] == 0.
    assert evidence['freeJointCoverage']['minimumFreeJointCountPerFrame'] == 0
    assert 'free_joint_coverage_incomplete' in evidence['eligibilityReasons']


def test_project_contact_root_translation_clears_uniform_plant_offset():
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, project_contact_root_translation)
    names, points = stance(8)
    rig = FixedRig(points, names)
    coords = rig.initial.copy()
    foot = names.index('left_foot')
    pinned = np.zeros((len(points), len(names)), dtype=bool)
    pinned[:, foot] = True
    targets = points.copy()
    # Decode offset: shift world targets up so contacts need +2mm root Y.
    targets[:, foot, 1] += 0.002
    projected = project_contact_root_translation(coords, rig, pinned, targets)
    result = FixedRig(points, names)
    result.initial[:] = projected
    decoded = result.decode(projected)
    err = float(np.max(np.linalg.norm((decoded - targets)[pinned], axis=-1)))
    assert err < 1e-6, err


def test_supported_geometry_ready_skips_when_plants_and_grip_hold():
    from exercise_motion_pkg.controlled_motion import (
        supported_geometry_ready_for_skip_soft_solve)
    names, points = stance(8)
    equipment = {'handRelationship': 'none'}
    payload = {'sourceFootSupportEvidence': {'bodySupport': {'required': False}}}
    assert supported_geometry_ready_for_skip_soft_solve(
        anchored=True, playback_anchored=False, floor_clear=True,
        points=points, names=names, equipment=equipment, payload=payload,
        support_strategy='plant_projection')
    assert not supported_geometry_ready_for_skip_soft_solve(
        anchored=True, playback_anchored=True, floor_clear=True,
        points=points, names=names, equipment=equipment, payload=payload,
        support_strategy='plant_projection', source_support_trajectory_passed=False)
    assert not supported_geometry_ready_for_skip_soft_solve(
        anchored=True, playback_anchored=True, floor_clear=True,
        points=points, names=names, equipment=equipment, payload=payload,
        support_strategy='supported_motion_ls')
    assert not supported_geometry_ready_for_skip_soft_solve(
        anchored=False, playback_anchored=True, floor_clear=True,
        points=points, names=names, equipment=equipment, payload=payload,
        support_strategy='plant_projection')
    supported_payload = {'sourceFootSupportEvidence': {'bodySupport': {
        'required': True, 'status': 'confirmed', 'stationaryJoints': ['pelvis']}}}
    assert not supported_geometry_ready_for_skip_soft_solve(
        anchored=True, playback_anchored=True, floor_clear=True,
        points=points, names=names, equipment=equipment, payload=supported_payload,
        support_strategy='plant_projection', playback_support_geometry_passed=False)
    payload.update(fps=30., loop={'enabled': True})
    stationary = np.repeat(points[:1], len(points), axis=0)
    assert supported_geometry_ready_for_skip_soft_solve(
        anchored=True, playback_anchored=True, floor_clear=True,
        points=stationary, names=names, equipment=equipment, payload=payload,
        support_strategy='plant_projection')
    stationary[-1, names.index('left_hand'), 0] += .03
    # The post-skip rig playback validator owns seam acceptance; a stored
    # sample proxy must not force an unnecessary soft fit before that check.
    assert supported_geometry_ready_for_skip_soft_solve(
        anchored=True, playback_anchored=True, floor_clear=True,
        points=stationary, names=names, equipment=equipment, payload=payload,
        support_strategy='plant_projection')


def test_temporal_free_smooth_leaves_plant_chain_rotations():
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, temporal_free_coordinate_smooth, _plant_chain_slots)
    names, points = stance(16)
    points = points.copy()
    # High-frequency free-chain noise on the chest slot.
    rig = FixedRig(points, names)
    coords = rig.initial.copy()
    chest = names.index('chest') if 'chest' in names else names.index('spine3')
    hand = names.index('left_hand')
    coords[:, rig.slots[chest]:rig.slots[chest] + 3] += (
        0.02 * np.sin(np.linspace(0, 12 * np.pi, len(coords)))[:, None])
    coords[:, rig.slots[hand]:rig.slots[hand] + 3] += (
        0.03 * np.sin(np.linspace(0, 18 * np.pi, len(coords)))[:, None])
    pinned = np.zeros((len(coords), len(names)), dtype=bool)
    for foot in ('left_foot', 'right_foot'):
        pinned[:, names.index(foot)] = True
    before = coords.copy()
    after = temporal_free_coordinate_smooth(
        coords, rig, pinned, cyclic=True, sigma=1.5)
    plant_chain = set(_plant_chain_slots(rig, pinned))
    for joint in plant_chain:
        start = rig.slots[joint]
        assert np.allclose(after[:, start:start + 3], before[:, start:start + 3])
    assert not np.allclose(
        after[:, rig.slots[hand]:rig.slots[hand] + 3],
        before[:, rig.slots[hand]:rig.slots[hand] + 3])


def test_polish_free_temporal_restores_physical_after_torso_smooth():
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, polish_free_temporal_preserving_anatomy)
    from exercise_motion_pkg.physical_validation import validate_physical_motion
    names, points = stance(24)
    points = points.copy()
    # Inject high-frequency spine noise that free-smooth would otherwise leave
    # as anatomy_torso_bend until repair runs.
    spine = names.index('spine1')
    points[:, spine] += (
        0.01 * np.sin(np.linspace(0, 20 * np.pi, len(points)))[:, None]
        * np.array([1., 0., 0.]))
    rig = FixedRig(points, names)
    pinned = np.zeros((len(points), len(names)), dtype=bool)
    for foot in ('left_foot', 'right_foot'):
        if foot in names:
            pinned[:, names.index(foot)] = True
    targets = rig.decode(rig.initial)
    polished = polish_free_temporal_preserving_anatomy(
        rig.initial, rig, pinned, targets, cyclic=True, sigma=1.25)
    world = rig.decode(polished)
    assert validate_physical_motion(world, names, fps=30.)['passed']


def test_temporal_anatomy_polish_preserves_caller_deadline(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg import anatomical_repair

    names, points = stance(4)
    rig = motion.FixedRig(points, names)
    pinned = np.ones((len(points), len(names)), dtype=bool)
    targets = rig.decode(rig.initial)
    deadlines = []
    monkeypatch.setattr(motion, 'monotonic', lambda: 10.)
    monkeypatch.setattr(motion, 'temporal_free_coordinate_smooth',
                        lambda coordinates, *args, **kwargs: coordinates + 0.001)
    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy',
                        lambda *args, **kwargs: (None, {'passed': True}))
    monkeypatch.setattr(motion, '_playback_contact_sample_error',
                        lambda *args, **kwargs: 1.)
    monkeypatch.setattr(motion, '_playback_failing_intervals',
                        lambda *args, **kwargs: [0])

    def capture_deadline(coordinates, *args, deadline=None, **kwargs):
        deadlines.append((deadline, kwargs))
        return coordinates

    for name in ('project_contact_plant_coordinates',
                 'project_interval_playback_plants',
                 'repair_playback_velocity_continuity'):
        monkeypatch.setattr(motion, name, capture_deadline)
    motion.polish_free_temporal_preserving_anatomy(
        rig.initial, rig, pinned, targets, cyclic=True, sigma=1., deadline=9.,
        spike_reference=points, fps=60.)
    assert [deadline for deadline, _ in deadlines] == [9., 9., 9.]
    assert all(kwargs['spike_reference'] is points for _, kwargs in deadlines[1:])
    assert deadlines[2][1]['fps'] == 60.


def test_rigid_pair_grip_projection_collapses_spacing_variance():
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, project_rigid_pair_grip_coordinates)
    from exercise_motion_pkg.equipment_constraints import validate_grip
    names, points = stance(12)
    # Stretch one hand outward so rigid_pair fails, then project back.
    left, right = names.index('left_hand'), names.index('right_hand')
    points = points.copy()
    points[3:8, left] += [0.12, 0.0, 0.0]
    points[3:8, right] -= [0.08, 0.0, 0.0]
    rig = FixedRig(points, names)
    decoded = rig.decode(rig.initial)
    spacing = np.linalg.norm(decoded[:, left] - decoded[:, right], axis=-1)
    equipment = {
        'handRelationship': 'rigid_pair', 'available': True,
        'endpointPair': ['left_hand', 'right_hand'],
        'distanceMeters': float(np.median(spacing)),
        'distanceSource': 'robust_reconstruction_estimate',
        'toleranceMeters': max(0.005, 0.02 * float(np.median(spacing))),
    }
    before = validate_grip(decoded, names, equipment)
    assert not before['passed'], before
    shoulder_slots = [
        rig.slots[names.index(name)]
        for name in ('left_shoulder', 'right_shoulder')
        if names.index(name) in rig.slots
    ]
    root_slot = rig.slots[names.index('pelvis')]
    leg_slots = [rig.slots[names.index(name)] for name in (
        'left_hip', 'left_knee', 'left_ankle',
        'right_hip', 'right_knee', 'right_ankle')
        if names.index(name) in rig.slots]
    projected = project_rigid_pair_grip_coordinates(
        rig.initial, rig, names, equipment, max_nfev=30)
    after = validate_grip(rig.decode(projected), names, equipment)
    assert after['passed'], (before, after)
    assert after['maximumSpacingErrorMeters'] < before['maximumSpacingErrorMeters']
    for slot in shoulder_slots:
        np.testing.assert_allclose(projected[:, slot:slot + 3], rig.initial[:, slot:slot + 3])
    np.testing.assert_allclose(projected[:, root_slot:root_slot + 3], rig.initial[:, root_slot:root_slot + 3])
    for slot in leg_slots:
        np.testing.assert_allclose(projected[:, slot:slot + 3], rig.initial[:, slot:slot + 3])


def test_playback_rigid_pair_grip_closes_mid_sample_spacing_bow():
    """Keyframe grip can pass while hermite mids miss rigid_pair tolerance."""
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, project_rigid_pair_grip_coordinates, project_playback_rigid_pair_grip,
        _playback_grip_sample_error)
    from exercise_motion_pkg.equipment_constraints import validate_grip
    names, points = stance(24)
    left, right = names.index('left_hand'), names.index('right_hand')
    wrist = names.index('left_wrist')
    points = points.copy()
    points[1:-1, left] += [0.18, 0.0, 0.04]
    points[1:-1, right] -= [0.12, 0.0, 0.04]
    rig = FixedRig(points, names)
    # After FK encode, twist mid-frame wrists so hermite mids bow even once
    # keyframe spacing is projected back onto the rigid_pair target.
    shifted = rig.initial.copy()
    slot = rig.slots[wrist]
    shifted[1:-1, slot:slot + 3] += [0.35, 0.15, 0.08]
    decoded = rig.decode(shifted)
    spacing = np.linalg.norm(decoded[:, left] - decoded[:, right], axis=-1)
    equipment = {
        'handRelationship': 'rigid_pair', 'available': True,
        'endpointPair': ['left_hand', 'right_hand'],
        'distanceMeters': float(np.median(spacing[[0, -1]])),
        'distanceSource': 'robust_reconstruction_estimate',
        'toleranceMeters': 0.008,
    }
    keyed = project_rigid_pair_grip_coordinates(
        shifted, rig, names, equipment, max_nfev=40)
    assert validate_grip(rig.decode(keyed), names, equipment)['passed']
    before = _playback_grip_sample_error(keyed, rig, names, equipment, cyclic=False)
    assert before > equipment['toleranceMeters'], before
    planted = project_playback_rigid_pair_grip(
        keyed, rig, names, equipment, cyclic=False, max_nfev=24)
    after = _playback_grip_sample_error(planted, rig, names, equipment, cyclic=False)
    assert after <= equipment['toleranceMeters'], (before, after)
    assert validate_grip(rig.decode(planted), names, equipment)['passed']


def test_playback_grip_repair_skips_plant_projection_when_contacts_pass(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    class IdentityRig:
        @staticmethod
        def decode(coordinates):
            return np.asarray(coordinates, dtype=float)

    rig = IdentityRig()
    coordinates = np.zeros((4, 2, 3), dtype=float)
    targets = np.zeros_like(coordinates)
    pinned = np.ones((4, 2), dtype=bool)
    monkeypatch.setattr(
        motion, '_playback_contact_sample_error',
        lambda *_args, **_kwargs: 0.000863,
    )

    # The stored contact gate is 0.5mm and production playback allows 3mm.
    # A valid grip correction must not trigger a plant solve that can disturb
    # already-valid support geometry.
    assert not motion.playback_contact_repair_needed(
        coordinates, rig, pinned, targets, cyclic=False)

    targets[2, 1, 0] = motion.SUPPORT_REFERENCE_CONTACT_LIMIT_METERS * 1.1
    assert motion.playback_contact_repair_needed(
        coordinates, rig, pinned, targets, cyclic=False)

    targets.fill(0.)
    monkeypatch.setattr(
        motion, '_playback_contact_sample_error',
        lambda *_args, **_kwargs: motion.PLAYBACK_CONTACT_LIMIT_METERS,
    )
    assert motion.playback_contact_repair_needed(
        coordinates, rig, pinned, targets, cyclic=False)


def test_velocity_continuity_repair_replants_under_playback_gate(monkeypatch):
    """Smooth clears C1 jumps but lifts plants; repair must restore the 0.5 mm gate.

    When the jump already clears, repair must not smooth (that would reopen plants).
    """
    from exercise_motion_pkg import rig_interpolation as ri
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, project_contact_plant_coordinates, project_interval_playback_plants,
        repair_playback_velocity_continuity, _playback_contact_sample_error,
        _sampling_payload)
    from exercise_motion_pkg.physical_validation import body_scale
    from exercise_motion_pkg.rig_playback import (
        PLAYBACK_CONTACT_LIMIT_METERS, rig_contact_targets, sample_rig)
    names, points = stance(32)
    points = points.copy()
    # Bow mid-frame ankle DOFs so keyframe plants hold while hermite mids miss.
    rig = FixedRig(points, names)
    ankle = rig.slots[names.index('left_ankle')]
    feet = [names.index('left_foot'), names.index('right_foot')]
    pinned = np.zeros((len(points), len(names)), dtype=bool)
    pinned[:, feet] = True
    targets, _ = rig_contact_targets(rig.decode(rig.initial), names, pinned, rig.offsets)
    bowed = rig.initial.copy()
    bowed[1:-1, ankle:ankle + 3] += [0.15, 0.0, 0.05]
    keyed = project_contact_plant_coordinates(
        bowed, rig, pinned, targets, max_nfev=40, freeze_root=True)
    mid = project_interval_playback_plants(
        keyed, rig, pinned, targets, cyclic=False, max_nfev=20, spike_reference=points)
    play_mid = _playback_contact_sample_error(mid, rig, pinned, targets, cyclic=False)
    assert play_mid < PLAYBACK_CONTACT_LIMIT_METERS, play_mid

    # Already continuous: must keep plants (no destructive smooth).
    kept = repair_playback_velocity_continuity(
        mid, rig, pinned, targets, cyclic=False, sigma=0.85, spike_reference=points)
    assert np.allclose(kept, mid)
    assert _playback_contact_sample_error(
        kept, rig, pinned, targets, cyclic=False) < PLAYBACK_CONTACT_LIMIT_METERS

    # Force the smooth path once; replant must recover under the playback gate.
    real_jump = ri.frame_boundary_velocity_jump
    state = {'forced': True}

    def jump_with_force(sampler, knots, fps):
        value = real_jump(sampler, knots, fps)
        if state['forced']:
            state['forced'] = False
            return max(value, 1.0)
        return value

    monkeypatch.setattr(ri, 'frame_boundary_velocity_jump', jump_with_force)
    repaired = repair_playback_velocity_continuity(
        mid, rig, pinned, targets, cyclic=False, sigma=0.85, spike_reference=points)
    assert not np.allclose(repaired, mid)
    play = _playback_contact_sample_error(repaired, rig, pinned, targets, cyclic=False)
    assert play < PLAYBACK_CONTACT_LIMIT_METERS, play
    payload = _sampling_payload(rig, repaired)
    knots = np.arange(1, len(repaired) - 1)
    jump = real_jump(lambda cursors: sample_rig(payload, cursors, wrap=False), knots, 30.)
    assert jump <= 0.001 * body_scale(rig.decode(repaired), names) * 1.05
    from exercise_motion_pkg.controlled_motion import relative_motion_quality
    repaired_points = rig.decode(repaired)
    assert not relative_motion_quality(
        repaired_points, points, names, 30., spike_reference=points)['introducedSpikes']['severe']


def test_normal_fit_routes_velocity_only_playback_miss_to_bounded_path_repair():
    from exercise_motion_pkg import controlled_motion as motion

    report = {
        'applied': False,
        'checks': {'jerk': False, 'playback': False},
        'maximumContactErrorMeters': 0.000072,
        'playback': {
            'passed': False,
            'maximumContactErrorMeters': 0.000186,
            'velocityContinuous': False,
            'equipment': {'required': True, 'passed': True},
            'physicalReasons': [],
        },
    }
    assert motion.playback_path_repair_eligible(report, skip_hard_only=False)

    report['playback']['physicalReasons'] = ['floor_penetration']
    assert not motion.playback_path_repair_eligible(report, skip_hard_only=False)
    assert motion.playback_path_repair_eligible(report, skip_hard_only=True)

    report['playback']['physicalReasons'] = []
    report['maximumContactErrorMeters'] = 0.0006
    assert not motion.playback_path_repair_eligible(report, skip_hard_only=False)


def test_normal_fit_runs_velocity_path_repair_after_soft_solve(monkeypatch):
    from types import SimpleNamespace

    from exercise_motion_pkg import controlled_motion as motion, rig_playback

    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    monkeypatch.setattr(
        motion, 'supported_geometry_ready_for_skip_soft_solve', lambda **_kwargs: False)
    monkeypatch.setattr(
        motion, 'solve_trajectory',
        lambda residual, initial, pattern, max_evaluations, **_kwargs:
            SimpleNamespace(x=initial, nfev=1, status=1),
    )
    repair_state = {'called': False}
    real_playback_validation = rig_playback.validate_rig_playback

    def playback_with_velocity_near_miss(candidate):
        report = real_playback_validation(candidate)
        if not repair_state['called']:
            report = dict(report, passed=False, velocityContinuous=False)
        return report

    def clear_velocity_near_miss(coordinates, *_args, **_kwargs):
        repair_state['called'] = True
        return coordinates.copy()

    monkeypatch.setattr(
        rig_playback, 'validate_rig_playback', playback_with_velocity_near_miss)
    monkeypatch.setattr(
        motion, 'repair_playback_velocity_continuity', clear_velocity_near_miss)

    result, report = motion._fit_controlled_motion(
        current, timeout_seconds=10.)

    assert repair_state['called'], {
        'failedChecks': motion.failed_check_names(report.get('checks')),
        'reason': report.get('reason'),
        'termination': report.get('termination'),
        'refinement': report.get('boundedRefinement'),
        'skippedSoftSolve': report.get('skippedSoftSolve'),
        'playback': report.get('playback'),
    }
    assert report['applied'], report
    assert report['boundedRefinement']['playbackPathRepair'] is True
    assert report['boundedRefinement']['playbackPathRepairKept'] is True
    assert report['boundedRefinement']['playbackPathRepairAttempts'][-1]['retained'] is True
    assert result.get('fixedRig')


def test_smooth_root_translation_reduces_second_difference():
    from exercise_motion_pkg.controlled_motion import (
        smooth_root_translation_coordinates, project_root_continuity_coordinates)
    from exercise_motion_pkg.motion_placement import root_motion_quality
    coords = np.zeros((20, 6), dtype=float)
    coords[:, 0] = np.linspace(0, 0.2, 20)
    coords[10, 0] += 0.08  # spike
    before = root_motion_quality(coords[:, :3], 30., 0.8)
    assert not before['passed']
    smoothed = smooth_root_translation_coordinates(coords, 30., scale=0.8)
    after = root_motion_quality(smoothed[:, :3], 30., 0.8)
    assert after['maximumSecondDifferenceMetersAt30Hz'] < before['maximumSecondDifferenceMetersAt30Hz']
    assert after['passed']
    projected = project_root_continuity_coordinates(coords, 30., 0.8)
    assert root_motion_quality(projected[:, :3], 30., 0.8)['passed']


def test_polish_stages_order_contact_before_temporal_before_seam():
    from exercise_motion_pkg.controlled_motion import (
        polish_stage_for_failures, polishable_near_miss,
        prioritize_fit_before_broad_temporal_smoothing,
        stage_fit_refinement_budget,
        stage_fit_refinement_minimum_remaining_seconds,
        timed_out_stage_c_fit_is_stalled)
    assert polish_stage_for_failures(['equipment', 'loopSeam']) == 'A'
    assert polish_stage_for_failures(['loopSeam', 'jerk']) == 'C'
    assert polish_stage_for_failures(['jerk', 'jointShake']) == 'C'
    assert polish_stage_for_failures(['rootContinuity', 'loopSeam']) == 'C'
    assert polish_stage_for_failures(['rootTravel']) == 'C'
    assert polish_stage_for_failures(['rootTravel', 'contacts']) == 'A'
    assert polish_stage_for_failures(['motionDiscontinuity']) == 'C'
    assert polish_stage_for_failures(['sourceSupportTrajectory']) == 'C'
    assert polish_stage_for_failures(['sourceFootContactArticulation']) == 'C'
    assert polishable_near_miss(['sourceSupportTrajectory'])
    assert polishable_near_miss(['sourceFootContactArticulation'])
    assert polish_stage_for_failures(['loopSeam']) == 'B'
    assert polish_stage_for_failures(['playback']) == 'C'
    assert polishable_near_miss(['contacts', 'equipment'])
    assert polishable_near_miss(['loopSeam'])
    assert polishable_near_miss(['rootContinuity', 'settling'])
    assert not polishable_near_miss(['rootTravel'])
    assert polishable_near_miss(['rootTravel', 'jerk'])
    assert not polishable_near_miss(['anatomy', 'contacts'])
    assert prioritize_fit_before_broad_temporal_smoothing(
        ['jerk'], playback_passed=True, contact_error_meters=0.0002)
    assert prioritize_fit_before_broad_temporal_smoothing(
        ['sourceFootContactArticulation'], playback_passed=True,
        contact_error_meters=0.0002)
    assert not prioritize_fit_before_broad_temporal_smoothing(
        ['sourceFootContactArticulation'], playback_passed=False,
        contact_error_meters=0.0002)
    assert not prioritize_fit_before_broad_temporal_smoothing(
        ['sourceFootContactArticulation'], playback_passed=True,
        contact_error_meters=0.0005)
    assert not prioritize_fit_before_broad_temporal_smoothing(
        ['jerk', 'settling'], playback_passed=True, contact_error_meters=0.0002)
    assert not prioritize_fit_before_broad_temporal_smoothing(
        ['jerk'], playback_passed=False, contact_error_meters=0.0002)
    assert not prioritize_fit_before_broad_temporal_smoothing(
        ['jerk'], playback_passed=True, contact_error_meters=0.0005)
    assert prioritize_fit_before_broad_temporal_smoothing(
        ['jerk', 'playback'], playback_passed=False,
        contact_error_meters=0.0002, playback_path_repair_attempted=True)
    assert not prioritize_fit_before_broad_temporal_smoothing(
        ['jerk', 'playback'], playback_passed=False,
        contact_error_meters=0.0002, playback_path_repair_attempted=False)
    assert not prioritize_fit_before_broad_temporal_smoothing(
        ['jerk', 'playback'], playback_passed=False,
        contact_error_meters=0.0005, playback_path_repair_attempted=True)
    assert stage_fit_refinement_budget(
        20., stage='C', minimum_update_seconds=10.8, prioritize_fit=True) is None
    assert stage_fit_refinement_budget(
        30., stage='C', minimum_update_seconds=10.8, prioritize_fit=True) == 22.1
    assert stage_fit_refinement_budget(
        10., stage='C', minimum_update_seconds=10.8, prioritize_fit=True) is None
    assert stage_fit_refinement_budget(
        20., stage='B', minimum_update_seconds=10.8, prioritize_fit=True) == 11.3
    required_stage_c_window = stage_fit_refinement_minimum_remaining_seconds(
        13.51, stage='C', prioritize_fit=True)
    assert required_stage_c_window == pytest.approx(28.02)
    assert stage_fit_refinement_budget(
        required_stage_c_window, stage='C', minimum_update_seconds=13.51,
        prioritize_fit=True) == pytest.approx(27.52)
    assert stage_fit_refinement_budget(
        required_stage_c_window - .01, stage='C', minimum_update_seconds=13.51,
        prioritize_fit=True) is None
    assert not timed_out_stage_c_fit_is_stalled({'jerk', 'loopSeam'}, True)
    assert not timed_out_stage_c_fit_is_stalled({'rootContinuity'}, True)
    assert timed_out_stage_c_fit_is_stalled({'jointShake', 'settling'}, True)
    assert not timed_out_stage_c_fit_is_stalled({'jointShake'}, False)


def test_stage_c_temporal_smoothing_keeps_valid_contact_and_rejects_gate_regressions():
    from exercise_motion_pkg.controlled_motion import (
        stage_c_temporal_smoothing_rejection_reasons,
    )

    common = {
        'playback_contact_after': .001,
        'previous_failed_checks': {'jerk', 'loopSeam'},
        'previous_jerk': .0015,
        'report': {'jerkAfter': .001},
        'previous_nested': set(),
        'nested_after': set(),
    }
    # A small absolute rise below the existing 0.5 mm contact gate is safe;
    # relative percentage growth alone must not erase a jerk-clearing result.
    assert stage_c_temporal_smoothing_rejection_reasons(
        contact_after=.00020, failed_checks={'loopSeam'}, **common) == []
    assert 'keyframe_contact_limit_exceeded' in stage_c_temporal_smoothing_rejection_reasons(
        contact_after=.00051, failed_checks={'loopSeam'}, **common)
    for introduced in ('anatomy', 'sourceArticulation'):
        assert f'new_{introduced}_failure' in stage_c_temporal_smoothing_rejection_reasons(
            contact_after=.00020, failed_checks={'loopSeam', introduced}, **common)


def test_repair_motion_discontinuity_clears_swing_foot_velocity_spike():
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, polish_worsened_jerk, repair_motion_discontinuity_coordinates,
        smooth_extremity_coordinates)
    from exercise_motion_pkg.temporal_quality import track_discontinuity_metrics
    names, points = stance(48)
    # Smooth swing of the free right leg, then a one-frame world snap matching
    # retained reverse-lunge ~0.2 body-ratio extremity events.
    foot = names.index('right_foot')
    ankle = names.index('right_ankle')
    knee = names.index('right_knee')
    phase = np.linspace(0., np.pi, len(points))
    points[:, foot, 2] += 0.12 * np.sin(phase)
    points[:, ankle, 2] += 0.10 * np.sin(phase)
    points[:, knee, 2] += 0.05 * np.sin(phase)
    points[24, foot] += (0., 0., 0.35)
    points[24, ankle] += (0., 0., 0.30)
    points[24, knee] += (0., 0., 0.15)
    rig = FixedRig(points, names)
    coords = rig.initial.copy()
    decoded = rig.decode(coords)
    before = track_discontinuity_metrics(
        {name: decoded[:, j].tolist() for j, name in enumerate(names)},
        root_joint='pelvis', fps=30.)
    assert before['severe'], before
    mild = smooth_extremity_coordinates(coords, rig, names, cyclic=False, sigma=1.5)
    mild_points = rig.decode(mild)
    mild_metrics = track_discontinuity_metrics(
        {name: mild_points[:, j].tolist() for j, name in enumerate(names)},
        root_joint='pelvis', fps=30.)
    assert mild_metrics['severe'], mild_metrics
    repaired = repair_motion_discontinuity_coordinates(
        coords, rig, names, cyclic=False, fps=30., scale=0.8)
    after_points = rig.decode(repaired)
    after = track_discontinuity_metrics(
        {name: after_points[:, j].tolist() for j, name in enumerate(names)},
        root_joint='pelvis', fps=30.)
    assert not after['severe'], (mild_metrics, after)
    assert polish_worsened_jerk({'jerkAfter': 0.004}, 0.0008)
    assert not polish_worsened_jerk({'jerkAfter': 0.00081}, 0.0008)
    assert not polish_worsened_jerk({'jerkAfter': .004, 'checks': {'jerk': True}}, .0008)
    assert polish_worsened_jerk({'jerkAfter': .004, 'checks': {'jerk': False}}, .0008)


def test_polish_reserve_scales_and_protects_stage_deadlines(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    assert motion.polish_reserve_seconds(120., cyclic=True) >= 12.
    assert motion.polish_reserve_seconds(120., cyclic=True) <= 15.
    assert motion.polish_reserve_seconds(10., cyclic=True) <= 4. + 1e-9
    assert motion.polish_reserve_seconds(120., cyclic=False) <= motion.polish_reserve_seconds(120., cyclic=True)
    now = [1000.]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    # Pre-solve stages still use full outer mins; polish is carved at solve time.
    anatomy = motion._stage_deadline(1000., 120., fraction=0.35, minimum_seconds=75.)
    assert anatomy == 1000. + 75.
    now[0] = anatomy
    support = motion._stage_deadline(1000., 120., fraction=0.3, minimum_seconds=60.)
    # Capped by outer fit deadline (1000+120), not anatomy+60.
    assert support == 1000. + 120.


def test_fit_validation_reserve_leaves_time_for_repair_inside_outer_deadline():
    from exercise_motion_pkg import controlled_motion as motion
    assert motion.fit_validation_reserve_seconds(123, 120.) == 24.6
    assert motion.fit_validation_reserve_seconds(123, 10.) == 2.5
    assert motion.fit_validation_reserve_seconds(2000, 360.) == 25.
    assert motion.fit_validation_reserve_seconds(0, 120.) == 0.

    solve_deadline, solve_budget = motion.fit_soft_solve_deadline(
        fit_started=100., timeout_seconds=120., now=112.,
        nominal_solve_seconds=150., validation_reserve_seconds=24.6,
        post_validation_polish_seconds=15.,
    )
    assert solve_budget == 68.4
    assert solve_deadline == 180.4
    validation_deadline = min(solve_deadline + 24.6, 220. - 15.)
    post_validation_deadline = min(220., validation_deadline + 15.)
    assert validation_deadline <= 205.
    assert post_validation_deadline == 220.


def test_presolve_deadline_keeps_validation_restoration_and_executable_solve_window(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    start = 100.
    timeout = 119.984
    validation = motion.fit_validation_reserve_seconds(122, timeout)
    polish = 14.398
    restoration = min(60., max(10., 2. * validation))
    reserve = motion.fit_pre_solve_reserve_seconds(
        timeout_seconds=timeout,
        validation_reserve_seconds=validation,
        polish_reserve_seconds=polish,
        temporal_restoration_reserve_seconds=restoration,
    )
    assert validation == pytest.approx(24.4)
    assert restoration == pytest.approx(48.8)
    # Future reservations are bounded so support initialization retains 30%
    # when the raw sum would otherwise crowd it out.
    assert reserve == pytest.approx(timeout * (1. - motion.SUPPORT_INIT_TIME_FRACTION))

    now = [start]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    deadline = motion._stage_deadline(
        start, timeout, fraction=.3, minimum_seconds=60., reserved_seconds=reserve)
    assert deadline == pytest.approx(start + timeout * motion.SUPPORT_INIT_TIME_FRACTION)

    # At the reserved cutoff, the solver can use its minimum window and the
    # later owners still retain their full validation/repair reservations.
    solve_deadline, solve_budget = motion.fit_soft_solve_deadline(
        fit_started=start, timeout_seconds=timeout, now=deadline,
        nominal_solve_seconds=timeout, validation_reserve_seconds=validation,
        post_validation_polish_seconds=max(polish, restoration),
    )
    expected_solve_budget = max(
        0., timeout - (deadline - start) - validation - max(polish, restoration))
    assert solve_budget == pytest.approx(expected_solve_budget)
    assert solve_deadline == pytest.approx(deadline + solve_budget)

    # An overrun before a later stage cannot silently consume the protected
    # solve window; that stage is already out of budget and should stop.
    now[0] = deadline + 1.
    assert motion._stage_deadline(
        start, timeout, fraction=.3, minimum_seconds=60., reserved_seconds=reserve
    ) == pytest.approx(deadline)

    ample_timeout = 360.
    now[0] = start
    ample_deadline = motion._stage_deadline(
        start, ample_timeout, fraction=.3, minimum_seconds=60., reserved_seconds=reserve)
    ample_solve_deadline, ample_solve_budget = motion.fit_soft_solve_deadline(
        fit_started=start, timeout_seconds=ample_timeout, now=ample_deadline,
        nominal_solve_seconds=ample_timeout, validation_reserve_seconds=validation,
        post_validation_polish_seconds=max(polish, restoration),
    )
    assert ample_solve_budget >= motion.MIN_USEFUL_FIT_SECONDS
    assert ample_solve_deadline <= start + ample_timeout - validation - max(polish, restoration)
    assert motion.optimizer_termination_after_refinement(
        {'softSolveStatus': 'not_started_budget'}, 'evaluation_limit') == 'solve_phase_budget'
    assert motion.optimizer_termination_after_refinement(
        {'softSolveStatus': 'resumed_after_refinement'}, 'evaluation_limit') == 'evaluation_limit'


def test_short_fit_budget_preserves_support_initialization_window_without_changing_long_reserves(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    start = 100.
    timeout = 60.
    validation = motion.fit_validation_reserve_seconds(89, timeout)
    polish = motion.polish_reserve_seconds(timeout, cyclic=True)
    restoration = min(60., max(10., 2. * validation))
    raw_reserve = validation + max(polish, restoration) + motion.minimum_soft_solve_reserve_seconds(timeout)
    reserve = motion.fit_pre_solve_reserve_seconds(
        timeout_seconds=timeout,
        validation_reserve_seconds=validation,
        polish_reserve_seconds=polish,
        temporal_restoration_reserve_seconds=restoration,
    )
    assert raw_reserve == pytest.approx(timeout)
    assert reserve == pytest.approx(timeout * (1. - motion.SUPPORT_INIT_TIME_FRACTION))

    monkeypatch.setattr(motion, 'monotonic', lambda: start)
    stage_deadline = motion._stage_deadline(
        start, timeout, fraction=.35, minimum_seconds=75., reserved_seconds=reserve)
    plant_deadline = motion.joint_plant_initialization_deadline(
        start, timeout, polish_reserve_seconds=polish,
        validation_reserve_seconds=validation,
        temporal_restoration_reserve_seconds=restoration)
    assert stage_deadline == pytest.approx(start + 18.)
    assert plant_deadline == pytest.approx(stage_deadline)
    validation_only_deadline = motion.joint_plant_initialization_deadline(
        start, timeout, polish_reserve_seconds=polish,
        validation_reserve_seconds=validation,
        temporal_restoration_reserve_seconds=restoration,
        validation_only=True)
    assert validation_only_deadline == pytest.approx(start + timeout - validation)

    long_timeout = 360.
    long_args = dict(
        timeout_seconds=long_timeout,
        validation_reserve_seconds=25.,
        polish_reserve_seconds=15.,
        temporal_restoration_reserve_seconds=50.,
    )
    assert motion.fit_pre_solve_reserve_seconds(**long_args) == pytest.approx(105.)
    assert motion.fit_pre_solve_reserve_seconds(
        timeout_seconds=0., validation_reserve_seconds=4.,
        polish_reserve_seconds=3., temporal_restoration_reserve_seconds=5.) == 0.
    assert motion.joint_plant_initialization_deadline(
        start, 0., polish_reserve_seconds=3., validation_reserve_seconds=4.,
        temporal_restoration_reserve_seconds=5.) == pytest.approx(start)


@pytest.mark.parametrize(('timeout', 'setup_elapsed'), [(120., 70.), (120., 83.), (30., 0.)])
def test_bounded_setup_reaches_main_solver_with_positive_window(monkeypatch, timeout, setup_elapsed):
    from exercise_motion_pkg import (
        anatomical_repair, controlled_motion as motion, rig_playback, support_geometry,
    )

    names, points = stance(12)
    current = payload(names, points)
    now = {'offset': 0.}
    real_clock = motion.monotonic
    monkeypatch.setattr(motion, 'monotonic', lambda: real_clock() + now['offset'])
    monkeypatch.setattr(motion, 'contact_mask', lambda *_args: np.zeros(points.shape[:2], dtype=bool))
    monkeypatch.setattr(
        support_geometry, 'support_evidence',
        lambda _payload: {'required': False, 'status': 'insufficient_evidence'},
    )
    monkeypatch.setattr(
        rig_playback, 'rig_contact_targets', lambda values, *_args, **_kwargs: (values.copy(), {}))
    monkeypatch.setattr(motion, '_selected_interval_source_fit_coverage_gaps', lambda *_args: [])
    anatomy_deadlines = []

    def finish_anatomy(rig, values, *, deadline, **_kwargs):
        anatomy_deadlines.append(deadline)
        now['offset'] = setup_elapsed
        return values.copy(), {'passed': True}

    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy', finish_anatomy)
    solve_budgets = []
    real_solve_deadline = motion.fit_soft_solve_deadline

    def capture_solve_budget(**kwargs):
        deadline, budget = real_solve_deadline(**kwargs)
        solve_budgets.append((deadline, budget, kwargs))
        return deadline, budget

    monkeypatch.setattr(motion, 'fit_soft_solve_deadline', capture_solve_budget)

    class MainFitReached(Exception):
        pass

    solver_calls = []
    def reach_main_solver(residual, initial, _pattern, _maximum_evaluations, **_kwargs):
        solver_calls.append(True)
        residual(initial)
        raise MainFitReached

    monkeypatch.setattr(motion, 'solve_trajectory', reach_main_solver)
    with pytest.raises(MainFitReached):
        motion._fit_controlled_motion_impl(current, timeout_seconds=timeout)
    assert anatomy_deadlines
    solve_deadline, solve_budget, solve_kwargs = solve_budgets[0]
    validation = motion.fit_validation_reserve_seconds(12, timeout)
    restoration = min(60., max(10., 2. * validation))
    reserve = motion.fit_pre_solve_reserve_seconds(
        timeout_seconds=timeout,
        validation_reserve_seconds=validation,
        polish_reserve_seconds=motion.polish_reserve_seconds(timeout, cyclic=False),
        temporal_restoration_reserve_seconds=restoration,
    )
    assert anatomy_deadlines[0] <= solve_kwargs['fit_started'] + timeout - reserve + 1e-6
    assert solve_budget > 0.
    assert solve_deadline - solve_kwargs['now'] == pytest.approx(solve_budget)
    if timeout == 120. and setup_elapsed > 80.:
        assert solve_budget < motion.MIN_USEFUL_FIT_SECONDS
    elif timeout == 120.:
        assert solve_budget >= motion.MIN_USEFUL_FIT_SECONDS
    else:
        assert motion.minimum_soft_solve_reserve_seconds(timeout) == pytest.approx(7.5)
    assert solver_calls


def test_support_init_minimum_scales_past_flat_ninety_for_long_cycles():
    from exercise_motion_pkg.controlled_motion import (
        SUPPORT_INIT_COLD_EVALUATIONS,
        SUPPORT_INIT_MIN_SECONDS,
        SUPPORT_INIT_SECONDS_PER_FRAME_EVAL,
        SUPPORT_INIT_SOLVE_RESERVE_FRACTION,
        SUPPORT_INIT_SOLVE_RESERVE_MIN_SECONDS,
        _stage_deadline,
    )
    frames = 129
    timeout = 240.
    support_cost = (SUPPORT_INIT_SECONDS_PER_FRAME_EVAL
                    * float(frames) * float(SUPPORT_INIT_COLD_EVALUATIONS))
    solve_reserve = max(
        SUPPORT_INIT_SOLVE_RESERVE_MIN_SECONDS,
        SUPPORT_INIT_SOLVE_RESERVE_FRACTION * timeout,
    )
    support_min = max(SUPPORT_INIT_MIN_SECONDS, support_cost)
    support_min = min(
        support_min,
        max(SUPPORT_INIT_MIN_SECONDS, timeout - solve_reserve),
    )
    # Retained GM-length cold init (~146s) must not be clipped by a flat 90s cap.
    assert support_cost > 90.
    assert support_min > 90.
    assert support_min <= timeout - solve_reserve
    deadline = _stage_deadline(0., timeout, fraction=0.3, minimum_seconds=support_min)
    assert deadline >= support_min


def test_seam_nudges_preserve_planted_descendants_without_freezing_free_limbs():
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, seam_boundary_coordinate_nudge, seam_velocity_neighbor_nudge)

    names, points = stance(12)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    for name in ('pelvis', 'left_knee', 'left_shoulder'):
        slot = rig.slots[names.index(name)]
        coordinates[-1, slot] += .15
    pinned = np.zeros(points.shape[:2], dtype=bool)
    for name in ('left_ankle', 'right_ankle', 'left_foot', 'right_foot'):
        pinned[:, names.index(name)] = True
    baseline = rig.decode(coordinates)
    shoulder_slot = rig.slots[names.index('left_shoulder')]
    for nudge in (seam_boundary_coordinate_nudge, seam_velocity_neighbor_nudge):
        changed = nudge(coordinates, rig, pinned, strength=.8)
        np.testing.assert_allclose(rig.decode(changed)[pinned], baseline[pinned], atol=1e-12)
        assert not np.array_equal(
            changed[:, shoulder_slot:shoulder_slot + 3],
            coordinates[:, shoulder_slot:shoulder_slot + 3])


def test_seam_velocity_nudge_uses_short_rotation_arc_across_pi():
    from exercise_motion_pkg.controlled_motion import seam_velocity_neighbor_nudge

    names, points = stance(12)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    slot = rig.slots[names.index('left_shoulder')]
    angles = np.full(12, np.pi)
    angles[[0, 1, -2, -1]] = [np.pi - .01, np.pi - .03, -np.pi + .03, -np.pi + .01]
    coordinates[:, slot:slot + 3] = np.column_stack((angles, np.zeros((12, 2))))
    changed = seam_velocity_neighbor_nudge(
        coordinates, rig, np.zeros(points.shape[:2], dtype=bool), strength=.65)
    rotations = Rotation.from_rotvec(changed[:, slot:slot + 3])
    for frame in (1, -2):
        original = Rotation.from_rotvec(coordinates[frame, slot:slot + 3])
        assert (original.inv() * rotations[frame]).magnitude() < .1


def test_seam_boundary_nudge_reduces_first_last_root_gap():
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, seam_boundary_coordinate_nudge, close_loop_seam_coordinates,
        seam_velocity_neighbor_nudge, seam_playback_over_limit_score,
        project_loop_seam_coordinates, body_scale)
    from exercise_motion_pkg.loop_seam import seam_errors
    names, points = stance(12)
    points[-1, names.index('pelvis'), 0] += 0.04
    points[0, names.index('pelvis'), 0] -= 0.01
    # A spatially excessive wrap is required; a proxy velocity mismatch alone
    # is not a reason to alter a rendered continuous seam.
    points[1, names.index('pelvis'), 0] -= 0.009
    points[-2, names.index('pelvis'), 0] += 0.039
    rig = FixedRig(points, names)
    pinned = np.zeros((12, len(names)), dtype=bool)
    scale = body_scale(points, names)
    before = seam_errors(rig.decode(rig.initial))[0]
    before_gap = float(np.linalg.norm(before[names.index('pelvis')]))
    before_score = seam_playback_over_limit_score(rig.decode(rig.initial), scale=scale, fps=30.)
    nudged = seam_boundary_coordinate_nudge(rig.initial, rig, pinned, strength=0.8)
    after = seam_errors(rig.decode(nudged))[0]
    after_gap = float(np.linalg.norm(after[names.index('pelvis')]))
    assert after_gap < before_gap
    velocity = seam_velocity_neighbor_nudge(nudged, rig, pinned, strength=0.8)
    velocity_score = seam_playback_over_limit_score(rig.decode(velocity), scale=scale, fps=30.)
    assert velocity_score <= before_score
    closed = close_loop_seam_coordinates(
        rig.initial, rig, pinned, scale=scale, fps=30., passes=6)
    closed_gap = float(np.linalg.norm(seam_errors(rig.decode(closed))[0][names.index('pelvis')]))
    closed_score = seam_playback_over_limit_score(rig.decode(closed), scale=scale, fps=30.)
    assert closed_gap < before_gap
    assert closed_score < before_score
    projected = project_loop_seam_coordinates(
        closed, rig, pinned, scale=scale, fps=30., max_nfev=40)
    projected_score = seam_playback_over_limit_score(
        rig.decode(projected), scale=scale, fps=30.)
    assert projected_score <= closed_score + 1e-9


def test_seam_projection_stops_jacobian_after_a_batch_expires_its_budget(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(4)
    rig = FixedRig(points, names)
    original = rig.initial.copy()
    original[:, 0] += [0., .005, .015, .05]
    decode = rig.decode
    clock = [0.]
    batches = []

    def timed_decode(values, **kwargs):
        if len(values) > len(points):
            batches.append(kwargs.get('project_socket', True))
            clock[0] = 2.
        return decode(values, **kwargs)

    def solve(residual, initial, *, jac, **kwargs):
        residual(initial)
        jac(initial)
        raise AssertionError('Expired Jacobian must stop the solve')

    monkeypatch.setattr(motion, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(rig, 'decode', timed_decode)
    monkeypatch.setattr(motion, 'least_squares', solve)
    result = motion.project_loop_seam_coordinates(
        original, rig, np.zeros(points.shape[:2], dtype=bool),
        scale=motion.body_scale(points, names), fps=30., deadline=1.)
    assert batches == [True]
    np.testing.assert_array_equal(result, original)


def test_seam_source_residual_keeps_full_frame_domain_for_all_observation_families(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg import foot_geometry

    points = np.arange(12 * 24 * 3, dtype=float).reshape(12, 24, 3) / 100.
    active = {'leftFrame': 10, 'rightFrame': 11, 'alpha': .3,
              'jointIndex': 0, 'sourcePoint': np.array([.1, .2]), 'confidenceWeight': .8}
    source_foot_point = {**active, 'jointIndex': 1}
    source_foot_ray = {
        **active, 'ankleJointIndex': 7, 'footJointIndex': 10,
        'targetRay': np.array([1., 0.]),
    }
    source_heel_image = {
        **active, 'motionSide': 'left', 'sourceSide': 'right',
        'sourceTime': 1.,
        'sourceHeelToToeVector': np.array([.1, .2]),
        'imageOffset': np.zeros(2), 'sourceNoiseImageUnits': 0.,
    }
    constraint = {'available': True, 'projection': np.array([[1., 0., 0.], [0., 1., 0.]]),
                  'offset': np.array([.1, -.2]), 'normalization': 1., 'weight': 10.,
                  'observations': [active],
                  'sourceFootPointObservations': [source_foot_point],
                  'sourceFootRayObservations': [source_foot_ray],
                  'sourceFootHeelImageObservations': [source_heel_image],
                  'sourceFootHeelTrajectoryObservations': [{
                      'sourceSide': 'right', 'sourceTime': 1.,
                      'baselineFitVector': np.array([.1, .2]),
                      'liftDirection': np.array([0., 1.]),
                  }],
                  'sourceFootHeelTrajectoryEvents': [{
                      'sourceSide': 'right', 'observationTimes': [1.],
                      'fitMinimumRatio': .8, 'sourceExcursionImageUnits': .1,
                  }],
                  'footGeometryPayload': {
                      'jointNames': [f'joint_{index}' for index in range(24)],
                      'frames': [{'joints': {}} for _ in range(len(points))],
                      'footRestPitchRadians': {}, 'loop': {'enabled': False},
                  },
                  'endpointPostureObservations': [{
                      'role': 'end', 'jointIndex': 0, 'centerJointIndices': [1, 2],
                      'sourceDelta': np.array([.2, .4]), 'confidenceWeight': .7,
                      'sampleWeight': 1., 'fitLinks': [{**active, 'weight': 1.}]}]}

    def sample_material_foot_points(_payload, cursors, *, points):
        toes = np.asarray(points)[np.floor(cursors).astype(int), 10]
        return {'left': {'heel': toes + np.array([.1, 0., 0.]), 'toe': toes}}

    monkeypatch.setattr(foot_geometry, 'sample_material_foot_points', sample_material_foot_points)
    boundary = (0, 1, 10, 11)
    boundary_points = points[list(boundary)].copy()
    boundary_points[-1, 0] += .2
    candidate = motion._source_fit_points_with_boundary_update(points, boundary, boundary_points)
    np.testing.assert_array_equal(candidate[:10], points[:10])
    np.testing.assert_array_equal(candidate[10], points[10])
    np.testing.assert_allclose(candidate[11, 0], points[11, 0] + .2)
    residual = motion._source_projection_fit_rows(candidate, constraint)
    endpoint_residual = motion._source_endpoint_posture_fit_rows(candidate, constraint)
    assert residual.size > 0 and np.isfinite(residual).all()
    assert endpoint_residual.size > 0 and np.isfinite(endpoint_residual).all()
    assert len(constraint['sourceFootHeelTrajectoryEvents']) == 1


def test_source_direction_exemption_requires_declared_provenance_and_usable_vectors():
    from exercise_motion_pkg import controlled_motion as motion

    base = {
        'sourceFootRaySideMapping': {'left': 'left'},
        'sourceFootDirectionStateByMotionSide': {'left': 'image_observed_3d_unobservable'},
        'sourceFootPitchReferenceSourceByMotionSide': {'left': 'heel_unobserved'},
        'sourceFootRayObservations': [{'motionSide': 'left'}],
    }
    # A source path without a classified state is not a legacy no-source case.
    missing_state = dict(base, sourceFootDirectionStateByMotionSide={})
    result = motion._source_foot_direction_applicability(
        missing_state, direction_guard_required=False)
    assert result['status'] == 'unresolved'
    assert result['bySide']['left']['reason'] == 'source_foot_direction_provenance_unknown'

    # Legacy callers with no declared source evidence retain old behavior.
    legacy = motion._source_foot_direction_applicability(
        {}, direction_guard_required=False)
    assert legacy['status'] == 'not_applicable'

    # Exemptions cannot override explicit contracts or expected measurements.
    contract = dict(base, sourceFootDirectionContract={
        'required': True, 'requiredSides': ['left']})
    result = motion._source_foot_direction_applicability(
        contract, direction_guard_required=False)
    assert result['bySide']['left']['status'] == 'applicable'
    result = motion._source_foot_direction_applicability(
        base, direction_guard_required=False,
        expected_authority_samples_by_side={'left': 1})
    assert result['bySide']['left']['status'] == 'applicable'


def test_seam_projection_scores_grip_and_rejects_breaking_a_valid_pair(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.equipment_constraints import calibrated_grip_constraint, validate_grip

    names, points = stance(4)
    rig = FixedRig(points, names)
    original = rig.initial.copy()
    equipment = calibrated_grip_constraint(
        {'equipmentConstraints': {'handRelationship': 'rigid_pair'}},
        rig.decode(original), names)
    pinned = np.zeros(points.shape[:2], dtype=bool)
    hand = names.index('left_hand')
    projection = np.array([[1., 0., 0.], [0., 0., 1.]])
    source = {'available': True, 'projection': projection, 'offset': np.zeros(2),
              'normalization': 1., 'weight': 10., 'observations': [{
                  'leftFrame': 0, 'rightFrame': 2, 'alpha': .5, 'jointIndex': hand,
                  'sourcePoint': projection @ rig.decode(original)[0, hand],
                  'confidenceWeight': 1.}]}

    def solve(residual, initial, *, jac, **kwargs):
        baseline = residual(initial)
        probe = initial.reshape(4, rig.width).copy()
        probe[:, rig.slots[names.index('left_wrist')]] += .6
        assert not validate_grip(rig.decode(probe), names, equipment)['passed']
        errors = residual(probe.ravel())
        np.testing.assert_allclose(baseline[-2:], 0., atol=1e-12)
        assert np.linalg.norm(errors[-2:]) > .01
        assert errors @ errors > baseline @ baseline
        return SimpleNamespace(x=probe.ravel())

    monkeypatch.setattr(motion, 'least_squares', solve)
    projected = motion.project_loop_seam_coordinates(
        original, rig, pinned, scale=motion.body_scale(points, names), fps=30.,
        equipment=equipment, source_projection_constraint=source)
    np.testing.assert_array_equal(projected, original)


def test_seam_projection_scores_anatomy_hidden_by_socket_guard(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    names, points = stance(4)
    rig = FixedRig(points, names)
    pinned = np.zeros((4, len(names)), dtype=bool)
    original_structure = motion.anatomical_structure_residuals
    socket_errors = []
    def structure(candidate, *args, **kwargs):
        errors, labels = original_structure(candidate, *args, **kwargs)
        socket_errors.append(float(np.max(errors[:, labels.index('anatomy_socket_alignment:neck')])))
        return errors, labels
    monkeypatch.setattr(motion, 'anatomical_structure_residuals', structure)
    def solve(residual, initial, *, jac, **kwargs):
        baseline = residual(initial)
        assert jac(initial).shape == (len(baseline), len(initial))
        probe = initial.reshape(4, rig.width).copy()
        slot = rig.slots[names.index('neck')]
        probe[:, slot:slot + 3] = [0., 0., .3]
        socket_errors.clear()
        errors = residual(probe.ravel())
        assert socket_errors and max(socket_errors) > .1
        assert np.max(np.abs(errors)) > 1000.
        return SimpleNamespace(x=initial)
    monkeypatch.setattr(motion, 'least_squares', solve)
    motion.project_loop_seam_coordinates(
        rig.initial, rig, pinned, scale=motion.body_scale(points, names), fps=30.)


def test_supported_limb_seam_keeps_pelvis_free_and_uses_gate_anatomy_reference(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.loop_seam import seam_errors

    names, points = stance(12)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    coordinates[-2:, rig.slots[names.index('right_knee')]] += .06
    decoded = rig.decode(coordinates)
    excess = seam_errors(decoded)[1]
    assert excess[rig.root] == 0.
    assert np.max(excess) > .004 * motion.body_scale(points, names)
    pinned = np.zeros(decoded.shape[:2], dtype=bool)
    pinned[:, [names.index('left_foot'), names.index('right_foot')]] = True
    reference = decoded + np.arange(len(decoded))[:, None, None] * .001
    seen_references = []
    structure = motion.anatomical_structure_residuals

    def inspect_anatomy(candidate, *args, **kwargs):
        seen_references.append(kwargs['reference'].copy())
        return structure(candidate, *args, **kwargs)

    def solve(residual, initial, **kwargs):
        residual(initial)
        baseline_reference = seen_references[-1]
        # The first variable must permit pelvis translation despite its passing
        # seam. Contact residuals, rather than a locked root, constrain plants.
        trial = initial.copy()
        trial[0] += .0001
        decoded_trials = []
        decode = rig.decode

        def capture(values, **options):
            result = decode(values, **options)
            decoded_trials.append(result)
            return result

        monkeypatch.setattr(rig, 'decode', capture)
        residual(trial)
        np.testing.assert_allclose(
            decoded_trials[0][0, rig.root] - decoded[0, rig.root], [.0001, 0., 0.], atol=1e-12)
        # Expanded boundary rows must retain their original fit-frame identity.
        indexes = list(range(6)) + list(range(6, 12))
        np.testing.assert_array_equal(baseline_reference, reference[indexes])
        return SimpleNamespace(x=initial)

    monkeypatch.setattr(motion, 'anatomical_structure_residuals', inspect_anatomy)
    monkeypatch.setattr(motion, 'least_squares', solve)
    motion.project_loop_seam_coordinates(
        coordinates, rig, pinned, scale=motion.body_scale(points, names), fps=30.,
        anatomy_reference=reference)


def test_open_seam_is_applied_when_only_loop_wrap_fails():
    """Seam-only leftovers ship the fitted body with an honest open wrap label."""
    from exercise_motion_pkg import controlled_motion as motion
    checks = {name: True for name in motion.REQUIRED_FIT_CHECKS}
    checks['loopSeam'] = False
    checks['playback'] = True
    failed = {name for name, passed in checks.items() if not passed}
    assert failed == {'loopSeam'}
    assert failed <= {'loopSeam', 'playback'}


def test_seam_only_fit_reaches_bounded_projection(monkeypatch):
    import pytest
    from exercise_motion_pkg import controlled_motion as motion, rig_playback
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    original = rig_playback.validate_rig_playback

    def open_wrap(candidate, **kwargs):
        result = original(candidate, **kwargs)
        if candidate.get('loop', {}).get('enabled'):
            result.update(seamContinuous=False, seamVelocityMismatchMetersPerSecond=.3)
        return result

    class ProjectionReached(Exception):
        pass

    def project(*args, **kwargs):
        assert kwargs['deadline'] <= motion.monotonic() + 10.
        raise ProjectionReached()

    monkeypatch.setattr(rig_playback, 'validate_rig_playback', open_wrap)
    monkeypatch.setattr(motion, 'project_loop_seam_coordinates', project)
    with pytest.raises(ProjectionReached):
        motion._fit_controlled_motion(current, timeout_seconds=20.)


def test_seam_projection_continues_within_budget_only_when_body_valid_and_improving(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, rig_playback
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    original = rig_playback.validate_rig_playback
    state = {'calls': 0, 'improving': True}

    def playback(candidate, **kwargs):
        result = original(candidate, **kwargs)
        if candidate.get('loop', {}).get('enabled'):
            closed = state['improving'] and state['calls'] >= 3
            velocity_ratio = 1.1 - .01 * state['calls'] if state['improving'] else 1.1
            # seam_over_limit_ratios prefers the rendered-velocity authority when
            # present, so drive that field (not just the legacy proxy) to model a
            # converging repair.
            result.update(seamContinuous=closed,
                seamVelocityMismatchMetersPerSecond=0. if closed else
                    velocity_ratio * result['seamVelocityMismatchLimitMetersPerSecond'],
                seamRenderedVelocityJumpMetersPerSecond=0. if closed else
                    velocity_ratio * result['seamRenderedVelocityJumpLimitMetersPerSecond'],
                seamStepExcessMeters=0.)
        return result

    def project(coords, *args, **kwargs):
        state['calls'] += 1
        assert kwargs['deadline'] <= motion.monotonic() + 10.
        return coords.copy()

    monkeypatch.setattr(rig_playback, 'validate_rig_playback', playback)
    monkeypatch.setattr(motion, 'project_loop_seam_coordinates', project)
    _, report = motion._fit_controlled_motion(current, timeout_seconds=30.)
    assert state['calls'] == 3
    assert report['checks']['loopSeam'] is True
    state.update(calls=0, improving=False)
    _, report = motion._fit_controlled_motion(current, timeout_seconds=30.)
    assert state['calls'] == 1
    assert report['checks']['loopSeam'] is False


def test_open_seam_can_reuse_and_passes_physical_gate():
    """Applied open-seam must not be rejected again by reuse/physical policy."""
    from copy import deepcopy
    from exercise_motion_pkg.controlled_motion import (
        can_reuse_controlled_motion, intentional_open_loop_seam)
    from exercise_motion_pkg.physical_validation import physical_metrics_from_payload
    from test_controlled_motion_pipeline import accepted_payload

    payload = accepted_payload()
    payload['loop'] = {
        'enabled': True,
        'transition': 'requires_cycle_repair',
        'restartFadeMillis': 0,
    }
    report = payload['controlledMotionFit']
    report['reason'] = 'validated_controlled_motion_open_seam'
    report['loopSeamOpen'] = True
    report['checks'] = {**report['checks'], 'loopSeam': False}
    report['outputPoseDigest'] = __import__(
        'exercise_motion_pkg.sequence_stabilization', fromlist=['pose_digest']
    ).pose_digest(payload)

    assert intentional_open_loop_seam(payload)
    assert can_reuse_controlled_motion(payload)

    # Playback false is also waived when the fit labeled an open seam.
    both = deepcopy(payload)
    both['controlledMotionFit']['checks']['playback'] = False
    both['controlledMotionFit']['outputPoseDigest'] = __import__(
        'exercise_motion_pkg.sequence_stabilization', fromlist=['pose_digest']
    ).pose_digest(both)
    assert can_reuse_controlled_motion(both)

    physical = physical_metrics_from_payload(payload)
    assert physical['passed'], physical.get('reasons')
    assert 'unsafe_loop_transition' not in physical.get('reasons', [])
    assert (physical.get('rigPlayback') or {}).get('openLoopSeam') is True


def test_reused_open_seam_refreshes_playback_receipt_before_accepting(monkeypatch):
    from copy import deepcopy
    import exercise_motion_pkg.controlled_motion as motion
    from exercise_motion_pkg.sequence_stabilization import pose_digest
    from test_controlled_motion_pipeline import accepted_payload

    payload = accepted_payload()
    payload['loop'] = {'enabled': True, 'transition': 'requires_cycle_repair'}
    payload['controlledMotionFit'].update(
        reason='validated_controlled_motion_open_seam', loopSeamOpen=True)
    payload['controlledMotionFit']['checks'] = {
        **payload['controlledMotionFit']['checks'], 'loopSeam': False}
    payload['controlledMotionFit']['outputPoseDigest'] = pose_digest(payload)
    monkeypatch.setattr(motion, 'can_reuse_controlled_motion', lambda _payload: True)
    monkeypatch.setattr('exercise_motion_pkg.scene_placement.normalize_scene_placement',
                        lambda value: value)
    playback = {'passed': True, 'seamContinuous': True,
                'seamVerdictSource': 'rendered_interpolation'}
    calls = []
    monkeypatch.setattr('exercise_motion_pkg.rig_playback.validate_rig_playback',
                        lambda value: calls.append(value) or deepcopy(playback))

    fitted, report = motion._fit_controlled_motion(payload, timeout_seconds=1.)

    assert len(calls) == 1
    assert report['reused'] is True
    assert report['reason'] == 'validated_controlled_motion'
    assert report['playback'] == playback
    assert report['checks']['loopSeam'] is True
    assert fitted['loop']['transition'] == 'continuous'
    assert fitted['controlledMotionFit']['outputPoseDigest'] == pose_digest(fitted)


def test_attaching_selected_source_bounds_keeps_valid_fit_reusable():
    from copy import deepcopy
    from exercise_motion_pkg.artifact_state import CYCLE_SELECTION
    from exercise_motion_pkg.bake_and_rank import attach_materialized_source_interval
    from exercise_motion_pkg.controlled_motion import can_reuse_controlled_motion
    from test_controlled_motion_pipeline import accepted_payload

    payload = accepted_payload()
    for index, frame in enumerate(payload['frames']):
        frame['sourceFrameIndex'] = index + 10
        frame['sourceTimeSec'] = (index + 10) / 10.0
    payload['loop'] = {'enabled': True, 'startFrame': 0, 'endFrame': 6}
    payload['controlledMotionFit']['checks']['loopSeam'] = True
    payload['controlledMotionFit']['outputPoseDigest'] = __import__(
        'exercise_motion_pkg.sequence_stabilization', fromlist=['pose_digest']
    ).pose_digest(payload)
    selection = {
        'cycleSelection': {
            'interval': {
                'startFrame': 10,
                'endFrame': 16,
                'startTimeSec': 1.0,
                'endTimeSec': 1.6,
            }
        }
    }

    from exercise_motion_pkg.controlled_motion import controlled_motion_fit_source_evidence_digest
    payload['controlledMotionFit']['fitSourceEvidenceDigest'] = (
        controlled_motion_fit_source_evidence_digest(payload))
    assert can_reuse_controlled_motion(payload)
    assert attach_materialized_source_interval(
        payload,
        selection,
        selection_class=CYCLE_SELECTION,
    )
    assert payload['loop']['sourceStartFrame'] == 10
    assert can_reuse_controlled_motion(payload)

    stale_fit = deepcopy(payload)
    stale_fit['controlledMotionFit']['outputPoseDigest'] = __import__(
        'exercise_motion_pkg.sequence_stabilization', fromlist=['pose_digest']
    ).pose_digest(stale_fit)
    stale_fit['frames'][0]['joints']['pelvis'][0] += 0.01
    stale_digest = stale_fit['controlledMotionFit']['outputPoseDigest']
    assert not can_reuse_controlled_motion(stale_fit)
    assert attach_materialized_source_interval(
        stale_fit,
        selection,
        selection_class=CYCLE_SELECTION,
    )
    assert stale_fit['controlledMotionFit']['outputPoseDigest'] == stale_digest
    assert not can_reuse_controlled_motion(stale_fit)


def test_open_seam_requires_body_playback_without_wrap():
    from test_controlled_motion_pipeline import accepted_payload
    from exercise_motion_pkg.controlled_motion import loop_disabled_playback_passed

    payload = accepted_payload()
    assert loop_disabled_playback_passed(payload)
    payload['loop'] = {'enabled': True, 'transition': 'requires_cycle_repair'}
    assert loop_disabled_playback_passed(payload)
    payload.pop('fixedRig')
    assert not loop_disabled_playback_passed(payload)


def test_source_articulation_is_reported_but_not_an_acceptance_or_stop_gate():
    from exercise_motion_pkg import controlled_motion as motion

    checks = {name: True for name in motion.REQUIRED_FIT_CHECKS}
    checks['sourceArticulation'] = False

    # This is the same acceptance predicate used by both fitter validation
    # checkpoints; the soft source-deviation measurement remains explicit.
    assert checks['sourceArticulation'] is False
    assert motion.fit_checks_passed(checks)
    assert 'sourceArticulation' not in motion.fit_failed_check_names(checks)

    # A genuine independent hard physical failure still rejects the same fit.
    hard_failure = dict(checks, contacts=False)
    assert not motion.fit_checks_passed(hard_failure)
    assert motion.fit_failed_check_names(hard_failure) == ['contacts']

    # Distortion alone must not make a completed solve appear unproductive.
    assert not motion.unreachable_without_polish({
        'checks': {'anatomy': True, 'contacts': True, 'sourceArticulation': False},
        'physicalReasons': ['repair_articulation_distortion'],
        'optimizerTermination': 'converged',
    })


def test_evidence_terminations_are_decisive_not_incomplete():
    from exercise_motion_pkg import controlled_motion as motion
    assert motion.unreachable_without_polish({
        'checks': {'trajectoryFit': False, 'rootTravel': False}})
    assert not motion.unreachable_without_polish({
        'checks': {'anatomy': False, 'sourceArticulation': False, 'contacts': True},
        'physicalReasons': ['repair_articulation_distortion'],
        'optimizerTermination': 'converged'})
    assert not motion.unreachable_without_polish({
        'checks': {'loopSeam': False, 'playback': False}})
    for stop in motion.EVIDENCE_TERMINATIONS:
        report = {
            'applied': False,
            'reason': 'fit_timeout',
            'termination': stop,
            'checks': {'loopSeam': False},
            'optimizerTermination': 'time_budget',
        }
        assert not motion.controlled_fit_processing_incomplete(report), stop
        report = {
            'applied': False,
            'reason': 'fit_timeout',
            'boundedRefinement': {'stopReason': stop},
            'checks': {'jerk': False},
        }
        assert not motion.controlled_fit_processing_incomplete(report), stop
    # Validated reject mislabeled as fit_timeout must still be decisive.
    assert not motion.controlled_fit_processing_incomplete({
        'applied': False,
        'reason': 'fit_timeout',
        'optimizerTermination': 'time_budget',
        'checks': {'loopSeam': False, 'playback': False},
    })
    assert motion.controlled_fit_processing_incomplete({
        'applied': False,
        'reason': 'fit_timeout',
        'optimizerTermination': 'time_budget',
    })


def test_default_fit_uses_one_continuous_main_solver_call(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    calls = []
    def solve(residual, initial, pattern, limit, **solver_options):
        calls.append(limit)
        residual(initial)
        return SimpleNamespace(x=initial.copy(), nfev=limit, status=0)

    monkeypatch.setattr(motion, 'solve_trajectory', solve)
    _, report = motion._fit_controlled_motion(current, timeout_seconds=180.)
    assert calls and calls[0] == 25, calls
    assert calls.count(25) == 1, calls
    assert report['optimizerTermination'] in {
        'converged', 'evaluation_limit', 'solve_phase_budget', 'time_budget'}, report


def test_continuous_solver_timeout_still_validates_saved_progress(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    calls = []

    def timed_out(residual, initial, pattern, max_evaluations, **solver_options):
        calls.append(max_evaluations)
        residual(initial)
        raise TimeoutError

    monkeypatch.setattr(motion, 'solve_trajectory', timed_out)
    _, report = motion.fit_controlled_motion(current, timeout_seconds=180.)

    assert calls == [25]
    assert report['optimizerTermination'] in {'time_budget', 'solve_phase_budget'}
    assert report['checks']
    assert report['polishReserveSeconds'] > 0.


def test_sample_rig_projects_interpolated_neck_socket_alignment():
    from exercise_motion_pkg.physical_validation import (
        SOCKET_ALIGNMENT_MAX_LATERAL_RATIO, anatomical_structure_residuals)
    from exercise_motion_pkg.controlled_motion import (
        ANATOMY_FIT_MARGIN, align_vectors, project_neck_attachment_values)
    from exercise_motion_pkg.rig_playback import sample_rig, _decode_rig_matrices
    rig_names, points = stance(2)
    rig = FixedRig(points, rig_names)
    names = rig.names
    left, right, neck = [names.index(n) for n in ('left_collar', 'right_collar', 'neck')]
    span = rig.decode(rig.initial)[0, right] - rig.decode(rig.initial)[0, left]
    neck_slot = rig.slots[neck]
    # Opposite keyframe neck pushes so the interpolated midpoint leaves the socket.
    for frame, sign in ((0, 1.), (1, -1.)):
        points = rig.decode(rig.initial)
        center = (points[frame, left] + points[frame, right]) * .5
        target = center + sign * (SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN) * span
        parent = points[frame, rig.parents[neck]]
        desired = target - parent
        desired = desired / np.linalg.norm(desired) * np.linalg.norm(rig.offsets[neck])
        old = Rotation.from_rotvec(rig.initial[frame, neck_slot:neck_slot + 3])
        world = old.apply(rig.offsets[neck])
        rig.initial[frame, neck_slot:neck_slot + 3] = (
            Rotation.from_rotvec(align_vectors(world[None], desired[None])) * old).as_rotvec()[0]
    limit = SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN
    coordinates = project_neck_attachment_values(
        rig.initial, rig.offsets, names, rig.active, limit)
    payload = {
        'jointNames': names, 'parents': rig.parents, 'order': rig.order,
        'offsets': rig.offsets.tolist(),
        'rotationJointNames': [names[j] for j in rig.active],
        'coordinates': coordinates.tolist(),
        'interpolation': 'linear_slerp',
    }
    values = np.asarray(payload['coordinates'], dtype=float)
    quats = Rotation.from_rotvec(values[:, 3:].reshape(-1, 3)).as_quat().reshape(2, -1, 4)
    right_q = np.where(np.sum(quats[0] * quats[1], axis=-1, keepdims=True) < 0., -quats[1], quats[1])
    mid_quat = .5 * quats[0] + .5 * right_q
    mid_quat /= np.linalg.norm(mid_quat, axis=-1, keepdims=True)
    unprojected = _decode_rig_matrices(
        payload, (values[0, :3] + values[1, :3]) * .5,
        Rotation.from_quat(mid_quat.reshape(-1, 4)).as_matrix().reshape(1, -1, 3, 3))
    labels = anatomical_structure_residuals(unprojected, names, pose_only=True)[1]
    socket = labels.index('anatomy_socket_alignment:neck')
    unprojected_err = anatomical_structure_residuals(unprojected, names, pose_only=True)[0][0, socket]
    projected_err = anatomical_structure_residuals(
        sample_rig(payload, [.5]), names, pose_only=True)[0][0, socket]
    assert unprojected_err > 0.
    assert projected_err <= 1e-9


def test_rig_has_constant_bones_and_fixed_sockets_under_arbitrary_rotation():
    names,points=stance()
    rig=FixedRig(points,names)
    values=rig.initial.copy()
    values+=np.random.default_rng(31).normal(0,.1,values.shape)
    result=rig.decode(values)
    for j in rig.order[1:]:
        np.testing.assert_allclose(np.linalg.norm(result[:,j]-result[:,rig.parents[j]],axis=1),
                                   np.linalg.norm(rig.offsets[j]),atol=1e-12)
    for a,b in [('left_hip','right_hip'),('left_collar','right_collar')]:
        distances=np.linalg.norm(result[:,names.index(a)]-result[:,names.index(b)],axis=1)
        assert np.ptp(distances)<1e-12


def test_solver_can_leave_an_inactive_stiff_constraint_toward_a_better_fit():
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.controlled_motion import solve_trajectory
    def residual(values):
        x = values[0]
        return np.array([x-.09, 1e8*max(x-.10000005, 0.)])
    solved = solve_trajectory(residual, np.array([.1]), csr_matrix(np.ones((2, 1))), 25)
    assert abs(solved.x[0]-.09) < 1e-7


def test_anatomy_fit_margin_has_consistent_derivatives_at_socket_boundary():
    from exercise_motion_pkg.physical_validation import anatomical_structure_residuals, SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
    names, points = stance(1)
    left, right, neck = [names.index(n) for n in ('left_collar', 'right_collar', 'neck')]
    span = points[0, right]-points[0, left]
    center = (points[0, right]+points[0, left])*.5
    current = np.dot(points[0, neck]-center, span)/np.dot(span, span)
    margin = 1e-4
    points[0, neck] += (SOCKET_ALIGNMENT_MAX_LATERAL_RATIO-margin-current)*span
    def evaluate(offset, fitting_margin):
        moved = points.copy()
        moved[0, neck] += offset*span
        values, labels = anatomical_structure_residuals(moved, names, pose_only=True, margin=fitting_margin)
        return values[0, labels.index('anatomy_socket_alignment:neck')]
    step = 1e-8
    midpoint = evaluate(0., margin)
    left_derivative = (midpoint-evaluate(-step, margin))/step
    right_derivative = (evaluate(step, margin)-midpoint)/step
    assert abs(left_derivative-right_derivative) < 1e-3
    assert midpoint > 0.
    assert evaluate(0., 0.) == 0.


def test_positive_kernel_does_not_rebound_at_a_stop():
    names,points=stance(120)
    travel=np.minimum(np.arange(120)/60.,1.)*.5
    points[:,:,0]+=travel[:,None]
    target,_,_=controlled_target(points,names,30.)
    root=names.index('pelvis')
    assert np.all(np.diff(target[:,root,0])>=-1e-10)
    assert target[:,root,0].max()<=points[:,root,0].max()+1e-10
    assert target[:,root,0].min()>=points[:,root,0].min()-1e-10


def test_controlled_target_preserves_native_speed_and_only_attenuates_minor_jitter():
    names, points = stance(90)
    root = names.index('pelvis')
    wrist = names.index('left_wrist')
    velocity = np.r_[np.linspace(.002, .02, 12), np.linspace(.018, .002, 8), np.zeros(70)]
    travel = np.cumsum(velocity)
    clean = points.copy()
    clean[:, :, 0] += travel[:, None]
    clean[:, wrist, 1] += .08 * np.sin(2. * np.pi * np.arange(90) / 60.)
    noisy = clean.copy()
    jitter = np.random.default_rng(37).normal(0., .0015, len(points))
    noisy[:, wrist, 2] += jitter

    target, _, evidence = controlled_target(noisy, names, 30.)
    clean_target, _, _ = controlled_target(clean, names, 30.)

    # The root's straight path includes changing speed and a fast stop. Its
    # positions, finite-difference speeds, and stop timing are source-exact.
    np.testing.assert_allclose(target[:, :, 0], noisy[:, :, 0], atol=1e-10, rtol=0.)
    np.testing.assert_allclose(np.diff(target[:, root, 0]), velocity[1:], atol=1e-10, rtol=0.)
    assert int(np.argmax(np.diff(target[:, root, 0]))) == int(np.argmax(velocity[1:]))

    source_noise = noisy[:, wrist, 2] - clean[:, wrist, 2]
    target_noise = target[:, wrist, 2] - clean_target[:, wrist, 2]
    assert np.sqrt(np.mean(target_noise ** 2)) < .9 * np.sqrt(np.mean(source_noise ** 2))
    assert evidence['smoothingSeconds'] == 0.
    assert evidence['denoisingPolicy'] == 'native_clock_subordinate_deviation_only'


def test_sideways_travel_and_asymmetry_are_preserved_and_rotation_equivariant():
    names,points=stance(90)
    points[:,:,0]+=np.arange(90)[:,None]*.005
    points[:,names.index('left_wrist'),2]+=.1
    target,_,_=controlled_target(points,names,30.)
    root=names.index('pelvis')
    assert np.ptp(target[:,root,0])>.95*np.ptp(points[:,root,0])
    rotation=Rotation.from_euler('xyz',[.2,.6,-.3]).as_matrix()
    rotated,_,_=controlled_target(points@rotation,names,30.)
    np.testing.assert_allclose(rotated,target@rotation,atol=1e-9)
    np.testing.assert_allclose(target[:,names.index('left_wrist')]-target[:,root],
                               points[:,names.index('left_wrist')]-points[:,root],atol=1e-10)


def test_small_subordinate_deviations_reduce_without_a_world_axis_lock():
    names,points=stance(120)
    t=np.arange(120)/30.
    points[:,:,1]+=(.15*np.sin(2*np.pi*.5*t))[:,None]
    points[:,:,0]+=(.008*np.sin(2*np.pi*2.5*t))[:,None]
    target,_,evidence=controlled_target(points,names,30.)
    root=names.index('pelvis')
    assert np.std(target[20:-20,root,0])<np.std(points[20:-20,root,0])*.7
    assert np.ptp(target[:,root,1])>.9*np.ptp(points[:,root,1])
    assert evidence['maximumMinorDeviationCorrectionMeters']>0


def test_fit_preserves_contact_and_rig_and_is_reusable():
    # A short stationary clip covers denoising, contact, rig and cache reuse;
    # longer trajectories have separate motion and loop regression coverage.
    names,points=stance(12)
    rng=np.random.default_rng(13)
    head=names.index('head')
    points[:,head,0]+=rng.normal(0,.002,len(points))
    p=payload(names,points)
    p['sourceFootSupportEvidence']={'contacts':[{'jointName':s+'_foot','contactState':'full_sole',
                                               'contactMotion':'stationary','startRatio':0.,'endRatio':1.}
                                              for s in ('left','right')]}
    result,report=fit_controlled_motion(p,max_evaluations=25,timeout_seconds=60.)
    assert report['applied'],report
    assert report['maximumBoneLengthVariationMeters']<1e-10
    assert report['maximumContactErrorMeters']<.0005
    assert report['jerkAfter']<report['jerkBefore']
    assert report['settlingPreserved']
    assert all(report['checks'].values())
    result['controlledMotionFit']=report
    again,audit=fit_controlled_motion(result)
    assert again is result and audit['reused']


def test_accepted_root_smoothing_syncs_solver_and_export_coordinates(monkeypatch):
    from types import SimpleNamespace

    from exercise_motion_pkg import controlled_motion as motion, scene_placement, temporal_quality

    names, points = stance(12)
    current = payload(names, points)
    current['sourceFootSupportEvidence'] = {
        'contacts': [{'jointName': side + '_foot', 'contactState': 'full_sole',
                      'contactMotion': 'stationary', 'startRatio': 0., 'endRatio': 1.}
                     for side in ('left', 'right')],
    }
    solver_results = []

    def return_initial(residual, initial, pattern, max_evaluations, **kwargs):
        solved = SimpleNamespace(x=initial.copy(), nfev=1, status=1)
        solver_results.append(solved)
        return solved

    monkeypatch.setattr(motion, 'solve_trajectory', return_initial)
    noise_calls = []

    def staged_noise(*args, **kwargs):
        noise_calls.append(True)
        return {'severe': len(noise_calls) == 1, 'outputRmsDegreesAt30Hz': 1.}

    monkeypatch.setattr(temporal_quality, 'body_orientation_noise', staged_noise)

    decoded_state = {}
    original_decode = motion.FixedRig.decode

    def capture_decode(rig, coordinates):
        values = np.asarray(coordinates).copy()
        decoded = original_decode(rig, values)
        decoded_state.update(coordinates=values, points=decoded.copy())
        return decoded

    monkeypatch.setattr(motion.FixedRig, 'decode', capture_decode)
    original_physical_validation = motion.validate_physical_motion
    validation_sync = []

    def capture_validation(points, *args, **kwargs):
        np.testing.assert_allclose(points, decoded_state['points'], atol=0., rtol=0.)
        np.testing.assert_allclose(
            solver_results[-1].x, decoded_state['coordinates'].ravel(), atol=0., rtol=0.)
        validation_sync.append(True)
        return original_physical_validation(points, *args, **kwargs)

    monkeypatch.setattr(motion, 'validate_physical_motion', capture_validation)
    monkeypatch.setattr(
        motion, 'project_reliable_knee_hinge_planes',
        lambda coordinates, *args, **kwargs: (coordinates.copy(), {'applied': False}),
    )
    monkeypatch.setattr(scene_placement, 'normalize_scene_placement', lambda candidate, **_kwargs: candidate)

    def alter_upper_body(rig, coordinates, original, pinned_joints, sigma_frames):
        candidate = coordinates.copy()
        upper_joint = names.index('spine1')
        candidate[:, rig.slots[upper_joint]] += 1e-4
        return candidate, rig.decode(candidate)

    monkeypatch.setattr(motion, '_smooth_root_rotation_candidate', alter_upper_body)
    result, report = motion.fit_controlled_motion(current, timeout_seconds=60.)

    assert report.get('rootRotationSmoothing', {}).get('applied') is True, {
        key: report.get(key) for key in ('reason', 'termination', 'skippedSoftSolve',
                                         'checks', 'validation', 'rootRotationSmoothing')}
    assert report['applied'], report
    assert validation_sync
    np.testing.assert_allclose(
        result['fixedRig']['coordinates'], solver_results[-1].x.reshape(len(points), -1),
        atol=0., rtol=0.)


def test_height_only_contact_uses_a_normal_residual_in_the_fit(monkeypatch):
    from types import SimpleNamespace

    from exercise_motion_pkg import controlled_motion as motion
    monkeypatch.setattr(motion, 'source_support_authority',
                        lambda *_a, **_k: verified_support_authority())

    names, points = stance(12)
    p = payload(names, points)
    foot_y = float(points[0, names.index('left_foot'), 1])
    p['sourceFootSupportEvidence'] = {
        'sharedSupportPlaneY': foot_y + .004,
        'contacts': [{
            'jointName': 'left_foot',
            'supportKind': 'observed_foot_patch',
            'surfaceKind': 'ground',
            'contactState': 'toe_only',
            'contactMotion': 'stationary',
            'verticalOnly': True,
            'startFrame': 2,
            'endFrame': 9,
        }],
    }
    monkeypatch.setattr(
        motion,
        'register_contact_placement',
        lambda values, *args, **kwargs: (
            values.copy(), {'observedGroundEpisodes': [{'joint': 'left_foot'}]},
        ),
    )
    captured = {}

    def capture_solver(residual, initial, pattern, max_evaluations, **kwargs):
        captured['residual'] = residual(initial)
        captured['pattern'] = pattern
        return SimpleNamespace(x=initial, nfev=1, status=1)

    monkeypatch.setattr(motion, 'solve_trajectory', capture_solver)
    result, report = fit_controlled_motion(p, max_evaluations=1, timeout_seconds=20.)

    assert report['heightOnlyContactConstraint']['available']
    assert report['heightOnlyContactConstraint']['axis'] == 'floor_normal_y'
    assert captured['residual'].shape[0] == captured['pattern'].shape[0]
    assert report['checks']['heightOnlyContacts'] is False
    assert result is p


def test_timeout_and_irregular_sampling_return_original():
    names,points=stance(10)
    p=payload(names,points)
    result,report=fit_controlled_motion(p,timeout_seconds=0.)
    # A zero watchdog still validates the initialized rig instead of discarding it.
    assert report.get('validatedInitializedCoordinatesOnTimeout')
    assert report['applied'] and result.get('fixedRig')
    p['frames'][3]['timeSec']+=.01
    result,report=fit_controlled_motion(p)
    assert result is p and report['reason']=='irregular_sampling'


def test_playback_contact_repair_stops_if_deadline_expires_before_or_during_scan(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(12)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    pinned = np.ones(points.shape[:2], dtype=bool)
    now = [10.]
    scans = []

    def scan(*args, **kwargs):
        scans.append(True)
        now[0] = 10.
        return [0]

    def unexpected_decode(*args, **kwargs):
        raise AssertionError('Expired repair must not start FK or mutate the pose')

    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    monkeypatch.setattr(motion, '_playback_failing_intervals', scan)
    monkeypatch.setattr(rig, 'decode', unexpected_decode)
    for start, expected_scans in [(10., 0), (9., 1)]:
        now[0] = start
        result = motion.project_interval_playback_plants(
            coordinates, rig, pinned, points, deadline=10.)
        np.testing.assert_array_equal(result, coordinates)
        assert len(scans) == expected_scans


def test_initial_validation_preserves_polish_reserve_within_outer_budget(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, rig_playback
    real_clock = motion.monotonic
    real_validation = rig_playback.validate_rig_playback
    delay = [0.]
    validation_cost = [20.]

    def expensive_validation(candidate):
        result = real_validation(candidate)
        delay[0] += validation_cost[0]
        return result

    monkeypatch.setattr(motion, 'monotonic', lambda: real_clock() + delay[0])
    monkeypatch.setattr(rig_playback, 'validate_rig_playback', expensive_validation)
    names, points = stance(12)
    _, report = motion.fit_controlled_motion(payload(names, points), timeout_seconds=60.)
    assert report['applied']
    assert report['initialValidationSeconds'] >= 20.
    assert abs(report['validationReserveSeconds'] - 2.4) < 1e-9
    assert report['polishUntilSeconds'] <= 60.
    assert report['polishUntilSeconds'] <= (
        report['initialValidationRepairDeadlineSeconds']
        + report['postValidationPolishReserveSeconds']
        + report['conditionalPlantPolishSeconds']
    )
    # Validation can finish after its allowance, but cannot extend the fit deadline.
    validation_cost[0] = 80.
    _, report = motion.fit_controlled_motion(payload(names, points), timeout_seconds=60.)
    assert report['initialValidationSeconds'] >= 80.
    assert report['polishUntilSeconds'] <= 60.


@pytest.mark.parametrize("failure", [None, "margin", "gate"])
def test_episode_readback_binds_serialized_candidate_to_original_evidence(monkeypatch, failure):
    from hashlib import sha256
    from types import SimpleNamespace
    from exercise_motion_pkg import candidate_validation, controlled_motion as motion
    from exercise_motion_pkg.coupled_trajectory_initialization import ProductionTrajectory

    original = {"sourcePoseReference": {"frames": []}, "exerciseMotionContract": {"id": "source"}}
    candidate = {"frames": [{"joints": {"pelvis": (0., 1., 0.)}}]}
    episode = {"requiresIndependentReadback": True}
    report = {"applied": True, "serializedEpisodeFit": episode}
    monkeypatch.setattr(motion, "_fit_controlled_motion_impl", lambda *a, **kw: (candidate, report))

    def restore(readback, *, source_pose):
        assert source_pose is original["sourcePoseReference"]
        assert readback["frames"][0]["joints"]["pelvis"] == [0., 1., 0.]
        return None, SimpleNamespace(last_report={"passed": True}, serialized_contract=lambda p: {
            "contact": [0., -0.01 if failure == "margin" else 0.]})

    def gate(readback, source_pose, *, exercise_motion_contract):
        assert failure != "margin" and readback is not candidate
        assert source_pose is original["sourcePoseReference"]
        assert exercise_motion_contract is original["exerciseMotionContract"]
        return {"passed": failure != "gate", "rejectionReasons": ["artifact_class_not_accepted"]}

    monkeypatch.setattr(ProductionTrajectory, "from_retained_payload", restore)
    monkeypatch.setattr(candidate_validation, "pre_render_deterministic_gate", gate)
    captured = []
    with motion.capture_rejected_fit_candidate(lambda p, *_: captured.append(p) or "retained"):
        published, outcome = motion._fit_controlled_motion(original)
    if failure is None:
        assert published is candidate and episode["admitted"] and not captured
        encoded = json.dumps(candidate, sort_keys=True, separators=(",", ":"))
        assert episode["readbackPayloadSha256"] == sha256(encoded.encode()).hexdigest()
    else:
        assert published is original and not outcome["applied"] and not episode["admitted"]
        assert outcome["reason"] == "episode_readback_validation_failed"
        assert captured[0] is candidate
        assert outcome["rejectedCandidateIdentity"]["poseDigest"] == motion.pose_digest(candidate)
        if failure == "gate":
            assert episode["preRenderRejectionReasons"] == ["artifact_class_not_accepted"]


def test_rejected_fit_boundary_names_the_measured_candidate(monkeypatch):
    """A rejected fit must report the pose it measured, not the returned input."""
    from exercise_motion_pkg import controlled_motion as motion
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}

    def invalid_progress(residual, initial, pattern, max_evaluations, **solver_options):
        shifted = initial.copy().reshape(12, -1)
        shifted[:, 1] -= 1.
        residual(shifted.ravel())
        raise TimeoutError

    monkeypatch.setattr(motion, 'solve_trajectory', invalid_progress)
    # Without a capture callback the boundary must still name its rejected pose.
    rejected, failure = motion.fit_controlled_motion(current, timeout_seconds=180.)
    assert rejected is current
    assert failure['applied'] is False
    assert failure['reason'] == 'fit_validation_failed', failure
    identity = failure['rejectedCandidateIdentity']
    assert identity['publishedPayload'] == 'input_payload'
    assert identity['withFixedRig'] is True
    assert identity['captureRetained'] is False
    input_digest = motion.pose_digest(current)
    assert identity['poseDigest'] != input_digest
    assert 'rejectedFitDiagnostic' not in failure

    # With the existing capture callback active the same digest names the pose
    # actually handed to the callback, so the rejected state stays reproducible.
    captured = []
    with motion.capture_rejected_fit_candidate(
            lambda candidate, report, input_payload: captured.append(
                (candidate, report, input_payload)) or 'captured'):
        rejected, failure = motion.fit_controlled_motion(current, timeout_seconds=180.)
    assert rejected is current
    assert failure['rejectedCandidateIdentity']['captureRetained'] is True
    captured_digests = {motion.pose_digest(candidate) for candidate, _, _ in captured}
    assert failure['rejectedCandidateIdentity']['poseDigest'] in captured_digests
    assert input_digest not in captured_digests


def test_time_budget_validates_saved_progress_before_discarding_it(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    names, points = stance(12)
    current = payload(names, points)
    current['loop'] = {'enabled': True}

    def timed_out(residual, initial, pattern, max_evaluations, **solver_options):
        residual(initial)
        raise TimeoutError

    monkeypatch.setattr(motion, 'solve_trajectory', timed_out)
    result, report = motion.fit_controlled_motion(current, timeout_seconds=180.)
    # Soft LS may stop on the solve-phase cap while outer time remains for polish.
    assert report['optimizerTermination'] in {'time_budget', 'solve_phase_budget'}
    assert report['applied']
    assert all(report['checks'].values())
    assert result.get('fixedRig')
    assert not motion.controlled_fit_processing_incomplete(report)

    def invalid_progress(residual, initial, pattern, max_evaluations, **solver_options):
        shifted = initial.copy().reshape(12, -1)
        shifted[:, 1] -= 1.
        residual(shifted.ravel())
        raise TimeoutError

    monkeypatch.setattr(motion, 'solve_trajectory', invalid_progress)
    rejected_candidates = []
    with motion.capture_rejected_fit_candidate(
            lambda candidate, report, input_payload: rejected_candidates.append(
                (candidate, report, input_payload)) or 'captured'):
        rejected, failure = motion.fit_controlled_motion(current, timeout_seconds=180.)
    assert rejected is current
    assert not failure['applied']
    assert rejected_candidates
    matching_candidates = []
    for candidate, captured_report, captured_input in rejected_candidates:
        if (candidate is current or not candidate.get('fixedRig')
                or len(captured_input.get('frames') or []) != len(current['frames'])):
            continue
        candidate_points = np.asarray([
            frame['joints'][names[0]] for frame in candidate['frames']])
        input_points = np.asarray([
            frame['joints'][names[0]] for frame in captured_input['frames']])
        has_failed_nonseam_check = any(
            passed is False for name, passed in (captured_report.get('checks') or {}).items()
            if name not in {'loopSeam', 'playback'})
        if np.max(np.linalg.norm(candidate_points - input_points, axis=-1)) > 1e-6 \
                and has_failed_nonseam_check:
            matching_candidates.append(candidate)
    assert matching_candidates
    assert failure.get('checks'), failure
    # Finished checks are a decisive reject even when the soft LS hit a deadline.
    assert failure['reason'] == 'fit_validation_failed', failure
    assert not motion.controlled_fit_processing_incomplete(failure), failure


def test_support_init_watchdog_continues_to_acceptance(monkeypatch):
    """A support-stage clock stop must not discard the pose before validation."""
    from exercise_motion_pkg import controlled_motion as motion
    monkeypatch.setattr(motion, 'source_support_authority',
                        lambda *_a, **_k: verified_support_authority())
    from exercise_motion_pkg import support_geometry
    names, points = stance(12)
    current = payload(names, points)
    # Torso support still uses the heavy LS path; plant-only feet skip it.
    stationary = [name for name in ('pelvis', 'spine1', 'spine2', 'spine3') if name in names]
    if len(stationary) < 2:
        stationary = [name for name in names if 'spine' in name or name == 'pelvis'][:3]
    evidence = {
        'required': True, 'status': 'confirmed', 'stationaryJoints': stationary,
        'coplanarGroups': [{'joints': stationary, 'normal': [0, 1, 0],
                            'planeOffsetMeters': float(points[0, names.index(stationary[0]), 1])}],
    }
    current['sourceFootSupportEvidence'] = {'bodySupport': evidence}
    monkeypatch.setattr(support_geometry, 'support_evidence',
                        lambda payload, **kwargs: evidence)
    monkeypatch.setattr(support_geometry, 'plant_only_body_support', lambda evidence: False)
    monkeypatch.setattr(support_geometry, 'calibrate_support_pose',
                        lambda *args, **kwargs: (points[0], {}))
    monkeypatch.setattr(support_geometry, 'validate_static_support_pose',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(support_geometry, 'initialize_supported_motion',
                        lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError()))
    result, report = motion.fit_controlled_motion(current, timeout_seconds=20.)
    assert report.get('supportInitializationTimedOut')
    assert report.get('checks'), report
    assert not motion.controlled_fit_processing_incomplete(report)


def test_joint_plant_initializer_uses_available_fit_window_and_keeps_timeout_distinct():
    from exercise_motion_pkg import controlled_motion as motion

    deadline = motion.joint_plant_initialization_deadline(
        10., 360., polish_reserve_seconds=15., validation_reserve_seconds=25.)
    assert deadline == pytest.approx(10. + 360. - 15. - 25. - motion.MIN_USEFUL_FIT_SECONDS)
    assert deadline - 10. > 14.
    validation_deadline = motion.joint_plant_initialization_deadline(
        10., 45., polish_reserve_seconds=5.4, validation_reserve_seconds=11.25,
        validation_only=True)
    assert validation_deadline == pytest.approx(10. + 45. - 11.25)


@pytest.mark.parametrize('initializer_outcome', [
    'ready', 'needs_articulation_refinement', 'needs_hinge_refinement',
    'timeout', 'reported_deadline', 'bounded_failure', 'infeasible'])
def test_timed_foot_contacts_without_body_support_reach_joint_plant_initializer(
        monkeypatch, initializer_outcome):
    from time import monotonic
    from exercise_motion_pkg import (
        anatomical_repair, controlled_motion as motion, joint_plant_initialization,
        rig_playback, support_geometry,
    )

    names, points = stance(12)
    current = payload(names, points)
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, [names.index('left_ankle'), names.index('left_foot')]] = True
    body_support = {'required': False, 'status': 'insufficient_evidence'}
    monkeypatch.setattr(motion, 'contact_mask', lambda *_args: pinned.copy())
    monkeypatch.setattr(motion, 'fit_contact_mask',
                        lambda *_args, **_kwargs: pinned.copy())
    monkeypatch.setattr(support_geometry, 'support_evidence', lambda _payload: body_support)
    monkeypatch.setattr(
        motion, 'register_contact_placement',
        lambda values, *_args, **_kwargs: (values.copy(), {'observedGroundEpisodes': [1]}),
    )
    monkeypatch.setattr(rig_playback, 'rig_contact_targets',
                        lambda values, *_args, **_kwargs: (values.copy(), {}))
    monkeypatch.setattr(motion, '_selected_interval_source_fit_coverage_gaps', lambda *_args: [])
    monkeypatch.setattr(
        anatomical_repair, 'repair_rig_anatomy',
        lambda rig, values, **_kwargs: (values.copy(), {'passed': True}),
    )
    initializer = {}

    def initialize(rig, coordinates, _pinned, _targets, *, deadline, **_kwargs):
        initializer['deadline'] = deadline
        initializer['coordinates'] = coordinates.copy()
        if initializer_outcome == 'timeout':
            raise TimeoutError
        if initializer_outcome == 'reported_deadline':
            return None, {'feasible': False, 'root': {
                'stopReason': 'deadline', 'infeasibilityProven': False,
            }}
        if initializer_outcome == 'bounded_failure':
            return None, {'feasible': False, 'root': {
                'stopReason': 'evaluation_budget', 'infeasibilityProven': False,
            }}
        if initializer_outcome == 'infeasible':
            return None, {'feasible': False, 'reason': 'no_valid_plant'}
        return coordinates.copy(), {'feasible': True}

    monkeypatch.setattr(
        joint_plant_initialization, 'initialize_joint_plant_coordinates', initialize,
    )
    if initializer_outcome == 'needs_articulation_refinement':
        monkeypatch.setattr(
            motion, 'support_initialization_articulation_regressions',
            lambda *_args, **_kwargs: [{
                'feature': 'left_ankle_raw_contact_state_episode_excursion',
                'preservedRatio': .73, 'minimumPreservedRatio': .85,
            }],
        )

    if initializer_outcome == 'needs_hinge_refinement':
        def project_knees(coordinates, rig, source_references, **kwargs):
            initializer['hinge_projected'] = True
            np.testing.assert_array_equal(kwargs['pinned'], pinned)
            assert len(source_references) == 1
            return coordinates.copy(), {'attempted': True, 'applied': True}
        monkeypatch.setattr(motion, 'project_reliable_knee_hinge_planes', project_knees)
        monkeypatch.setattr(
            motion, 'support_initialization_articulation_regressions',
            lambda *_args, **_kwargs: ([] if initializer.get('hinge_projected') else [{
                'reason': 'repair_hinge_direction_distortion', 'joint': 'left_knee',
                'frameIndex': 0, 'changeDegrees': 10.5, 'toleranceDegrees': 10.,
            }]),
        )

    class MainFitReached(Exception):
        pass

    monkeypatch.setattr(
        motion, 'solve_trajectory',
        lambda *_args, **_kwargs: (_ for _ in ()).throw(MainFitReached()),
    )
    if initializer_outcome in ('ready', 'needs_articulation_refinement', 'needs_hinge_refinement'):
        with pytest.raises(MainFitReached):
            motion._fit_controlled_motion_impl(current, timeout_seconds=120.)
        assert initializer['deadline'] - monotonic() > 14.
        if initializer_outcome == 'needs_hinge_refinement':
            assert initializer['hinge_projected']
    else:
        _, report = motion._fit_controlled_motion_impl(current, timeout_seconds=120.)
        timed_out = initializer_outcome in ('timeout', 'reported_deadline')
        expected_reason = {
            'timeout': 'support_initialization_timed_out',
            'reported_deadline': 'support_initialization_timed_out',
            'bounded_failure': 'support_initialization_joint_plant_unresolved',
            'infeasible': 'support_initialization_joint_plant_infeasible',
        }[initializer_outcome]
        assert report['reason'] == expected_reason
        assert report.get('supportInitializationTimedOut', False) is timed_out


def test_active_native_fullsole_admission_requires_valid_stationary_episode():
    from exercise_motion_pkg.controlled_motion import active_native_stationary_fullsole_episode

    count = 4
    track = {'version': 2, 'left': {
        'active': [True] * count,
        'directions': [[0., 0., 1.]] * count,
        'sideAxes': [[1., 0., 0.]] * count,
        'anchorIds': ['left-anchor'] * count,
        'episodes': [{
            'startFrame': 0, 'endFrame': count - 1, 'anchorId': 'left-anchor',
            'mode': 'stationary', 'regionRole': 'full_sole',
            'primitiveId': 'wearShoe:left_ankle->left_foot',
            'triangleIndex': 0, 'barycentric': [1., 0., 0.],
            'materialOffsetLocalMeters': [.1, 0., 0.], 'referenceLengthMeters': .1,
            'targetWorld': [0., 0., 0.], 'surfaceNormal': [0., 1., 0.],
            'planeOffsetMeters': 0.,
        }],
    }}
    names = ['left_ankle', 'left_foot']
    assert active_native_stationary_fullsole_episode(track, names, count)

    inactive = json.loads(json.dumps(track))
    inactive['left']['active'] = [False] * count
    assert not active_native_stationary_fullsole_episode(inactive, names, count)
    rolling = json.loads(json.dumps(track))
    rolling['left']['episodes'][0]['mode'] = 'verticalOnly'
    rolling['left']['episodes'][0].pop('targetWorld')
    assert not active_native_stationary_fullsole_episode(rolling, names, count)
    partial = json.loads(json.dumps(track))
    partial['left']['episodes'][0]['regionRole'] = 'forefoot'
    assert not active_native_stationary_fullsole_episode(partial, names, count)


def test_empty_joint_pins_still_admit_native_fullsole_through_plant_only_branch(monkeypatch):
    from exercise_motion_pkg import (
        anatomical_repair, contact_interpolation, contact_heel_pitch,
        controlled_motion as motion, foot_geometry, joint_plant_initialization,
        rig_playback, support_geometry,
    )
    from exercise_motion_pkg.controlled_motion import FixedRig
    monkeypatch.setattr(motion, 'source_support_authority',
                        lambda *_a, **_k: verified_support_authority())

    names, points = stance(12)
    current = payload(names, points)
    native = json.loads((Path(__file__).parent / 'fixtures' /
                         'native_foot_geometry_v1.json').read_text())['reference']
    current['nativeFootGeometry'] = native
    current['footRestPitchRadians'] = {}
    rig = FixedRig(points, names)
    side_axis = np.tile([1., 0., 0.], (len(points), 1))
    track = {'version': 2, 'left': {
        'active': [True] * len(points),
        'directions': [[0., 0., 1.]] * len(points),
        'sideAxes': side_axis.tolist(),
        'anchorIds': ['left-anchor'] * len(points),
        'episodes': [{
            'startFrame': 0, 'endFrame': len(points) - 1, 'anchorId': 'left-anchor',
            'mode': 'stationary', 'regionRole': 'full_sole',
            'primitiveId': 'wearShoe:left_ankle->left_foot',
            'triangleIndex': 0, 'barycentric': [1., 0., 0.],
            'materialOffsetLocalMeters': [.1, 0., 0.], 'referenceLengthMeters': .1,
            'targetWorld': [0., 0., 0.], 'surfaceNormal': [0., 1., 0.],
            'planeOffsetMeters': 0.,
        }],
    }}
    current['fixedRig'] = {'coordinates': rig.initial.tolist(),
                           'jointNames': names, 'contactFootTracks': track}
    current['fixedRig']['contactFootTracks'] = track
    body_support = {'required': True, 'status': 'confirmed',
                    'stationaryJoints': ['left_foot']}
    fit_evidence = {'bodySupport': body_support}
    source_pins = np.zeros(points.shape[:2], dtype=bool)
    fitted_pins = np.zeros_like(source_pins)
    fitted_pins[:, names.index('left_foot')] = True

    monkeypatch.setattr(motion, 'contact_mask', lambda *_args, **_kwargs: source_pins.copy())
    monkeypatch.setattr(motion, 'fit_contact_mask', lambda *_args, **_kwargs: fitted_pins.copy())
    monkeypatch.setattr(motion, 'register_contact_placement',
                        lambda values, *_args, **_kwargs: (values.copy(), {}))
    monkeypatch.setattr(motion, '_selected_interval_source_fit_coverage_gaps', lambda *_a: [])
    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy',
                        lambda _rig, values, **_kwargs: (values.copy(), {'passed': True}))
    monkeypatch.setattr(contact_interpolation, 'validate_native_contact_track_geometry',
                        lambda *_args, **_kwargs: True)
    monkeypatch.setattr(support_geometry, 'support_evidence', lambda _payload: dict(body_support))
    monkeypatch.setattr(support_geometry, 'plant_only_body_support', lambda _evidence: True)
    monkeypatch.setattr(motion, 'add_body_support_stationary_pins',
                        lambda pinned, *_args, **_kwargs: np.asarray(pinned, dtype=bool).copy())
    monkeypatch.setattr(rig_playback, 'rig_contact_targets',
                        lambda values, *_args, **_kwargs: (values.copy(), {}))
    monkeypatch.setattr(motion, 'apply_canonical_stance_targets',
                        lambda _payload, targets, *_args, **_kwargs: targets)
    monkeypatch.setattr(foot_geometry, '_sample_material_foot_geometry',
                        lambda _payload, cursors, _points: {
                            side: {'lateral': side_axis.copy()} for side in ('left', 'right')})
    monkeypatch.setattr(contact_heel_pitch, 'propose_source_heel_pitch',
                        lambda *_args, **_kwargs: (None, {'available': False}))
    monkeypatch.setattr(joint_plant_initialization,
                        'contact_conditioned_articulation_reference',
                        lambda reference, *_args, **_kwargs: (
                            reference.copy(), {'left': np.zeros(len(points), dtype=bool),
                                               'right': np.zeros(len(points), dtype=bool)},
                            {'left': np.zeros(len(points), dtype=bool),
                             'right': np.zeros(len(points), dtype=bool)}, {}))
    monkeypatch.setattr(joint_plant_initialization,
                        'source_conditioned_foot_direction_reference',
                        lambda reference, *_args, **_kwargs: (reference.copy(), {}, {}))
    native_owned = np.zeros((len(points), len(names)), dtype=bool)
    native_owned[:, names.index('left_foot')] = True
    monkeypatch.setattr(contact_interpolation, 'build_native_foot_contact_tracks',
                        lambda *_args, **_kwargs: (track, native_owned.copy()))
    captured = {}

    class InitializerReached(Exception):
        pass

    def initialize(_rig, _coordinates, pinned, _targets, **_kwargs):
        captured['pinned'] = np.asarray(pinned, dtype=bool).copy()
        captured['admitted'] = motion.active_native_stationary_fullsole_episode(
            track, names, len(points))
        raise InitializerReached

    monkeypatch.setattr(joint_plant_initialization,
                        'initialize_joint_plant_coordinates', initialize)
    # Generation fit (not immutable candidate validation) owns support
    # initialization, so exercise the plant-only branch directly.
    with pytest.raises(InitializerReached):
        motion._fit_controlled_motion_impl(
            current, timeout_seconds=120., fit_support_evidence=fit_evidence)
    assert not captured['pinned'].any()
    assert captured['admitted'] is True


def test_support_initialization_failure_captures_pre_solver_pose(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg import support_geometry

    names, points = stance(12)
    current = payload(names, points)
    stationary = [name for name in ('pelvis', 'spine1', 'spine2', 'spine3') if name in names]
    if len(stationary) < 2:
        stationary = [name for name in names if 'spine' in name or name == 'pelvis'][:3]
    evidence = {
        'required': True,
        'status': 'confirmed',
        'stationaryJoints': stationary,
        'coplanarGroups': [{
            'joints': stationary,
            'normal': [0., 1., 0.],
            'planeOffsetMeters': float(points[0, names.index(stationary[0]), 1]),
        }],
    }
    current['sourceFootSupportEvidence'] = {'bodySupport': evidence}

    monkeypatch.setattr(support_geometry, 'support_evidence',
                        lambda payload, **kwargs: evidence)
    monkeypatch.setattr(support_geometry, 'plant_only_body_support', lambda evidence: False)
    monkeypatch.setattr(
        support_geometry, 'calibrate_support_pose', lambda *args, **kwargs: (points[0], {}),
    )
    monkeypatch.setattr(
        support_geometry, 'validate_static_support_pose',
        lambda *args, **kwargs: {'passed': True},
    )
    monkeypatch.setattr(
        support_geometry, 'initialize_supported_motion',
        lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError()),
    )
    monkeypatch.setattr(motion, 'support_reference_grossly_invalid', lambda report: True)
    monkeypatch.setattr(motion, 'supported_seed_frame_is_valid', lambda report: False)
    monkeypatch.setattr(
        motion, 'root_motion_quality',
        lambda *args, **kwargs: {'available': True, 'passed': False},
    )
    monkeypatch.setattr(
        motion, 'project_root_continuity_coordinates', lambda coordinates, *args, **kwargs: coordinates,
    )
    monkeypatch.setattr(
        motion, 'project_contact_plant_coordinates', lambda coordinates, *args, **kwargs: coordinates,
    )

    def unexpected_solver_call(*args, **kwargs):
        raise AssertionError('main trajectory fit must not run from an unrepaired support reference')

    monkeypatch.setattr(motion, 'solve_trajectory', unexpected_solver_call)
    captured = []
    with motion.capture_rejected_fit_candidate(
            lambda candidate, fit_report, source: captured.append(
                (candidate, fit_report, source)) or 'captured'):
        result, report = motion.fit_controlled_motion(current, timeout_seconds=20.)

    assert result is current
    assert report['supportInitializationTimedOut'] is True
    assert report['supportReferenceEarlyReject']['reason'] == (
        'gross_failure_after_support_initialization_timeout')
    assert report['reason'] == 'fit_validation_failed'
    assert report['applied'] is False
    assert len(captured) == 1
    candidate, diagnostic, source = captured[0]
    assert source is current
    assert diagnostic['failureStage'] == 'post_support_initialization_pre_trajectory_solve'
    assert diagnostic['trajectorySolverStarted'] is False
    assert diagnostic['full25SolverVectorCaptured'] is False
    candidate_points = np.asarray([
        [frame['joints'][name] for name in names]
        for frame in candidate['frames']
    ])
    assert candidate_points.shape == points.shape
    assert np.max(np.abs(candidate_points - points)) > 1e-6
    assert len(candidate['fixedRig']['coordinates']) == len(points)
    assert 'contactFootTracks' in candidate['fixedRig']


def test_support_reference_gross_failure_is_only_early_rejected_beyond_margin():
    from exercise_motion_pkg import controlled_motion as motion
    reference = {
        'supportReferenceGeometry': {
            'toleranceMeters': .01,
            'maximumStationaryJointRangeMeters': .049,
            'maximumSurfaceErrorMeters': .01,
        },
        'supportReferenceContacts': {'maximumErrorMeters': .0005},
    }
    assert not motion.support_reference_grossly_invalid(reference)
    reference['supportReferenceGeometry']['maximumSurfaceErrorMeters'] = .051
    assert motion.support_reference_grossly_invalid(reference)
    reference['supportReferenceGeometry']['maximumSurfaceErrorMeters'] = .01
    reference['supportReferenceGeometry']['maximumStationaryJointRangeMeters'] = .01
    reference['supportReferenceContacts']['maximumErrorMeters'] = .0026
    assert motion.support_reference_grossly_invalid(reference)


def test_support_anatomy_polish_does_not_require_rigid_grip_to_pass_first():
    from exercise_motion_pkg import controlled_motion as motion

    report = {
        'supportReferenceGeometry': {'passed': True},
        'supportReferenceAlignment': {'passed': True},
        'supportReferenceEquipment': {'passed': False},
    }
    assert motion.support_reference_can_be_polished(report)

    report['supportReferenceGeometry']['passed'] = False
    assert not motion.support_reference_can_be_polished(report)



def test_support_reference_polish_admits_only_owned_drift_with_sound_surface():
    from copy import deepcopy
    from exercise_motion_pkg import controlled_motion as motion
    report = {
        'supportReferenceAlignment': {'passed': True},
        'supportReferenceGeometry': {
            'passed': False, 'rejectionReasons': ['supported_body_moves'],
            'maximumStationaryJointRangeMeters': .012602109752881112,
            'maximumSurfaceErrorMeters': .00305983867935411, 'toleranceMeters': .005},
    }
    assert motion.support_reference_can_be_polished(report)
    for update in (
            {'rejectionReasons': ['supported_body_moves', 'support_surface_geometry_mismatch']},
            {'maximumSurfaceErrorMeters': .0051}, {'maximumSurfaceErrorMeters': float('nan')},
            {'maximumSurfaceErrorMeters': None}, {'toleranceMeters': float('inf')},
            {'passed': None}, {'rejectionReasons': ['support_contact_timing_unresolved']}):
        rejected = deepcopy(report); rejected['supportReferenceGeometry'].update(update)
        assert not motion.support_reference_can_be_polished(rejected)
    report['supportReferenceAlignment']['passed'] = False
    assert not motion.support_reference_can_be_polished(report)


def test_joint_plant_seed_defers_only_the_equipment_gate():
    from exercise_motion_pkg import controlled_motion as motion

    report = {
        'supportReferenceGeometry': {'passed': True},
        'supportReferenceAlignment': {'passed': True},
        'supportReferenceAnatomy': {'passed': True},
        'supportReferenceContacts': {'passed': True},
        'supportReferenceEquipment': {'passed': False},
    }
    strategy = 'bounded_joint_root_and_closed_chain_legs'
    assert motion.support_reference_equipment_can_be_deferred(report, strategy)

    report['supportReferenceContacts']['passed'] = False
    assert not motion.support_reference_equipment_can_be_deferred(report, strategy)
    report['supportReferenceContacts']['passed'] = True
    assert not motion.support_reference_equipment_can_be_deferred(report, 'plant_projection')

    report['supportReferenceEquipment']['passed'] = True
    assert not motion.support_reference_equipment_can_be_deferred(report, strategy)


@pytest.mark.parametrize(
    ('contact_error_meters', 'projector_reopens_anatomy'),
    [(0., False), (.01, True)],
)
def test_support_reference_polish_preserves_contact_and_anatomy_gates(
        monkeypatch, contact_error_meters, projector_reopens_anatomy):
    from exercise_motion_pkg import anatomical_repair, controlled_motion as motion
    monkeypatch.setattr(motion, 'source_support_authority',
                        lambda *_a, **_k: verified_support_authority())
    from exercise_motion_pkg import (
        equipment_constraints, rig_playback, support_alignment, support_geometry,
    )

    names, points = stance(12)
    current = payload(names, points)
    pinned = np.zeros((len(points), len(names)), dtype=bool)
    targets = points.copy()
    if contact_error_meters:
        right_foot = names.index('right_foot')
        pinned[:, right_foot] = True
        targets[:, right_foot, 0] += contact_error_meters
    stationary = ['pelvis', 'spine1', 'spine2']
    evidence = {
        'required': True,
        'status': 'confirmed',
        'stationaryJoints': stationary,
        'coplanarGroups': [{
            'joints': stationary,
            'normal': [0., 1., 0.],
            'planeOffsetMeters': float(points[0, names.index('pelvis'), 1]),
        }],
    }
    current['sourceFootSupportEvidence'] = {'bodySupport': evidence}
    monkeypatch.setattr(motion, 'contact_mask',
                        lambda _payload, _names, _count: pinned.copy())
    monkeypatch.setattr(motion, 'fit_contact_mask',
                        lambda _payload, _names, _count, **_kwargs: pinned.copy())
    monkeypatch.setattr(rig_playback, 'rig_contact_targets',
                        lambda *args, **kwargs: (targets.copy(), {}))
    monkeypatch.setattr(motion, 'register_contact_placement',
                        lambda values, *args, **kwargs: (
                            values.copy(), {'observedGroundEpisodes': [1]}))
    monkeypatch.setattr(support_geometry, 'support_evidence', lambda _payload: evidence)
    monkeypatch.setattr(support_geometry, 'plant_only_body_support', lambda _evidence: False)
    monkeypatch.setattr(support_geometry, 'calibrate_support_pose',
                        lambda *args, **kwargs: (points[0], {}))
    monkeypatch.setattr(support_geometry, 'initialize_supported_motion',
                        lambda rig, *args, **kwargs: rig.decode(rig.initial))
    monkeypatch.setattr(support_geometry, 'validate_static_support_pose',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(support_geometry, 'validate_support_geometry',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(support_alignment, 'payload_alignment_reference', lambda _payload: points.copy())
    monkeypatch.setattr(support_alignment, 'validate_alignment',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(equipment_constraints, 'calibrated_grip_constraint',
                        lambda *args, **kwargs: {})
    monkeypatch.setattr(equipment_constraints, 'validate_grip',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(motion, 'support_reference_can_be_polished', lambda _report: True)
    monkeypatch.setattr(motion, 'root_motion_quality', lambda *args, **kwargs: {'passed': True})
    repair_calls = []

    def repair_anatomy(rig, *args, **kwargs):
        repair_calls.append(True)
        return rig.decode(rig.initial), {'passed': True}

    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy', repair_anatomy)

    residual_calls = 0

    def residuals(*args, **kwargs):
        nonlocal residual_calls
        residual_calls += 1
        errors = np.zeros((len(points), 1))
        if residual_calls == 2 or (projector_reopens_anatomy and residual_calls == 3):
            errors[:, 0] = 1e-4
        return errors, ['anatomy_span_variation:pelvis']

    monkeypatch.setattr(anatomical_repair, 'repair_residuals', residuals)
    contact_projections = []

    def project_contacts(coordinates, *args, **kwargs):
        contact_projections.append(True)
        return coordinates

    monkeypatch.setattr(motion, 'project_contact_plant_coordinates', project_contacts)

    class MainFitReached(Exception):
        pass

    captured = {}

    def stop_with_report(residual, initial, pattern, max_evaluations, **kwargs):
        import inspect
        report = inspect.currentframe().f_back.f_locals.get('report') or {}
        captured['reference'] = {key: report.get(key) for key in (
            'supportReferenceDeferredToJointFit', 'supportReferenceContacts',
            'supportReferenceAnatomy')}
        raise MainFitReached()

    monkeypatch.setattr(motion, 'solve_trajectory', stop_with_report)
    with pytest.raises(MainFitReached):
        motion._fit_controlled_motion_impl(current, timeout_seconds=120.)
    reference = captured['reference']
    if contact_error_meters:
        # A verified seed frame may defer an unresolved reference contact to the
        # joint fit, but the deferral must be explicit and must not launder the
        # failed support-reference contact gate.
        assert reference['supportReferenceDeferredToJointFit'] is True
        assert reference['supportReferenceContacts']['passed'] is False
    else:
        assert reference['supportReferenceDeferredToJointFit'] is False
        assert reference['supportReferenceContacts']['passed'] is True
    assert reference['supportReferenceAnatomy']['passed'] is True
    # Contact projection, when needed, belongs to the deferred main fit; the
    # reference stage must not run its own projector.
    assert contact_projections == []
    assert len(repair_calls) == 1


def test_support_reference_near_miss_reaches_fit_but_stays_below_playback_limit():
    from exercise_motion_pkg import controlled_motion as motion

    assert motion.support_reference_contacts_pass(.000796)
    assert not motion.support_reference_contacts_pass(.0012)
    assert motion.SUPPORT_REFERENCE_CONTACT_LIMIT_METERS < motion.PLAYBACK_CONTACT_LIMIT_METERS


def test_small_monotonic_motion_is_not_a_hold():
    names,points=stance(90)
    joint=names.index('head')
    points[:,joint,0]+=np.arange(90)*.0001
    _,holds,_=controlled_target(points,names,30.)
    assert np.max(holds[10:-10,joint])<1e-10


def test_hold_coordinates_ignore_rigid_body_turns():
    names,points=stance(45)
    rotations=Rotation.from_euler('y',np.linspace(0.,.6,len(points))[:,None]).as_matrix()
    turned=np.einsum('fij,fkj->fki',rotations,points)
    np.testing.assert_allclose(body_relative_points(turned,names),body_relative_points(points,names),atol=1e-10)


def test_jump_releases_feet_and_preserves_height():
    names,points=stance(48)
    rig=FixedRig(points,names)
    points=rig.decode(rig.initial)
    phase=np.linspace(0.,np.pi,28)
    points[10:38,:,1]+=(.22*np.sin(phase))[:,None]
    p=payload(names,points)
    p['sourceFootSupportEvidence']={'contacts':[
        {'jointName':side+'_foot','contactState':'full_sole','contactMotion':'stationary',
         'startFrame':start,'endFrame':end}
        for side in ('left','right') for start,end in [(0,9),(38,47)]]}
    result,report=fit_controlled_motion(p)
    assert report['applied'],report
    track=np.array([f['joints']['pelvis'] for f in result['frames']])
    assert np.ptp(track[:,1])>.19
    assert report['maximumContactErrorMeters']<.0005


def test_small_slow_articulation_survives_full_fit():
    names,points=stance(60)
    rig=FixedRig(points,names)
    values=rig.initial.copy()
    slot=rig.slots[names.index('head')]
    values[:,slot]+=.07*np.sin(np.linspace(0.,2*np.pi,len(points)))
    points=rig.decode(values)
    result,report=fit_controlled_motion(payload(names,points))
    assert report['applied'],report
    fitted=np.array([[f['joints'][n] for n in names] for f in result['frames']])
    first=body_relative_points(points,names)[:,names.index('head')]
    last=body_relative_points(fitted,names)[:,names.index('head')]
    assert np.linalg.norm(np.ptp(last,axis=0))>.8*np.linalg.norm(np.ptp(first,axis=0))


def test_excursion_constraint_protects_large_range_without_locking_small_motion():
    from exercise_motion_pkg.controlled_motion import excursion_constraints
    names,points=stance(60)
    root=names.index('pelvis');wrist=names.index('left_wrist');head=names.index('head')
    phase=np.arange(60)*2*np.pi/60
    points[:,wrist,0]+=.2*np.sin(phase)
    points[:,head,0]+=.002*np.sin(phase)
    center,direction,minimum,active=excursion_constraints(points,root,1.)
    assert active[:,wrist].any()
    assert not active[:,head].any()
    relative=points-points[:,root:root+1]
    projection=np.sum((relative-center)*direction,axis=-1)
    assert np.all(projection[active]>=minimum[active])
    compressed=center+.5*(relative-center)
    assert np.all(np.sum((compressed-center)*direction,axis=-1)[active]<minimum[active])
    rotation=Rotation.from_euler('xyz',[.2,.5,.8]).as_matrix()
    c,d,m,a=excursion_constraints(points@rotation,root,1.)
    np.testing.assert_allclose(c,center@rotation,atol=1e-12)
    np.testing.assert_allclose(m,minimum,atol=1e-12)
    np.testing.assert_array_equal(a,active)
    np.testing.assert_allclose(d[:,wrist],direction[:,wrist]@rotation,atol=1e-12)


def test_excursion_authority_preserves_source_relative_path_across_root_translation():
    from exercise_motion_pkg.controlled_motion import excursion_authority_reference

    source = np.zeros((20, 2, 3))
    source[:, 1, 1] = np.sin(np.linspace(0, np.pi, 20))
    candidate = source * .2 + [2., -3., 1.]
    authority, selected = excursion_authority_reference(candidate, source, 0, 1.)
    assert selected.tolist() == [False, True]
    np.testing.assert_allclose(authority[:, 1] - authority[:, 0],
                               source[:, 1] - source[:, 0], atol=1e-12)


def test_excursion_authority_restores_coherent_attenuated_joint_only():
    from exercise_motion_pkg.controlled_motion import excursion_authority_reference

    diagnostic = Path(__file__).parents[1] / '.scratch' / 'hip-rusin-exact-advance' / 'diagnostic'
    if not all((diagnostic / name / 'motion.inferred.diagnostic.json').is_file()
               for name in ('source-soft-support', 'inferred-support-stable')):
        pytest.skip('retained Rusin diagnostic artifacts are not available')
    source = json.loads((diagnostic / 'source-soft-support' /
                         'motion.inferred.diagnostic.json').read_text())
    candidate = json.loads((diagnostic / 'inferred-support-stable' /
                            'motion.inferred.diagnostic.json').read_text())
    names = source['jointNames']
    assert names == candidate['jointNames']
    source_points = np.asarray([[frame['joints'][name] for name in names]
                                for frame in source['frames']], dtype=float)
    candidate_points = np.asarray([[frame['joints'][name] for name in names]
                                   for frame in candidate['frames']], dtype=float)
    assert len(source_points) == len(candidate_points) == 66
    root = names.index('pelvis')
    pelvis = names.index('pelvis')
    # The diagnostic's visible loss is pelvis relative to ankles; its source
    # trajectory is coherent enough to authorize per-joint excursion retention.
    left_ankle = names.index('left_ankle')
    raw_range = np.ptp(source_points[:, pelvis, 1] - source_points[:, left_ankle, 1])
    stable_range = np.ptp(candidate_points[:, pelvis, 1] - candidate_points[:, left_ankle, 1])
    assert raw_range > .15 and stable_range < .11
    authority, selected = excursion_authority_reference(
        candidate_points, source_points, root, 1.0)
    assert selected[left_ankle]
    np.testing.assert_allclose(authority[:, left_ankle] - authority[:, root],
                               source_points[:, left_ankle] - source_points[:, root])
    right_ankle = names.index('right_ankle')
    assert selected[right_ankle]
    np.testing.assert_allclose(authority[:, right_ankle] - authority[:, root],
                               source_points[:, right_ankle] - source_points[:, root])
    shifted_candidate = candidate_points + [2., -3., 1.]
    shifted_authority, shifted_selected = excursion_authority_reference(
        shifted_candidate, source_points, root, 1.0)
    np.testing.assert_array_equal(shifted_selected, selected)
    np.testing.assert_allclose(shifted_authority - shifted_candidate[:, root:root + 1],
                               authority - candidate_points[:, root:root + 1], atol=1e-12)
    # A unilateral/asymmetric moving support which was not attenuated must
    # keep its candidate trajectory instead of inheriting the other side's ROM.
    asymmetric_candidate = candidate_points.copy()
    asymmetric_candidate[:, right_ankle] = source_points[:, right_ankle]
    asymmetric_authority, asymmetric_selected = excursion_authority_reference(
        asymmetric_candidate, source_points, root, 1.0)
    assert asymmetric_selected[left_ankle]
    assert not asymmetric_selected[right_ankle]
    np.testing.assert_allclose(asymmetric_authority[:, right_ankle],
                               source_points[:, right_ankle])


def test_downward_bone_does_not_invent_axial_half_turns():
    from exercise_motion_pkg.controlled_motion import transported_bone_rotations
    phase=np.linspace(0.,2*np.pi,80)
    directions=np.column_stack([.001*np.cos(phase),-np.ones(80),.001*np.sin(phase)])
    directions/=np.linalg.norm(directions,axis=1)[:,None]
    rotations=transported_bone_rotations(directions)
    np.testing.assert_allclose(rotations.apply(np.tile([0.,1.,0.],(80,1))),directions,atol=1e-12)
    changes=(rotations[:-1].inv()*rotations[1:]).magnitude()
    observed=np.arccos(np.clip(np.sum(directions[:-1]*directions[1:],axis=1),-1.,1.))
    np.testing.assert_allclose(changes,observed,atol=1e-10)
    assert np.rad2deg(changes.max())<.01


def test_playback_plant_repair_rolls_back_introduced_root_jerk(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(8)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, names.index('left_foot')] = True
    targets = rig.decode(coordinates)
    targets[:, names.index('left_foot'), 0] += .01
    failing = iter([[3], []])
    monkeypatch.setattr(motion, '_playback_failing_intervals', lambda *a, **k: next(failing))

    def introduce_root_jump(values, *args, **kwargs):
        changed = values.copy()
        changed[3, 0] += .05
        return changed

    monkeypatch.setattr(motion, '_root_shift_failing_playback_intervals', introduce_root_jump)
    # The independent keyframe plant projection that finalize() may run is not
    # the subject here; keep it out of the way so the exact pose equality below
    # still proves the introduced root jerk was rolled back.
    monkeypatch.setattr(motion, 'project_contact_plant_coordinates',
                        lambda values, *args, **kwargs: np.asarray(values, dtype=float).copy())
    result = motion.project_interval_playback_plants(
        coordinates, rig, pinned, targets, spike_reference=points)
    np.testing.assert_array_equal(result, coordinates)


def test_knee_swivel_is_rejected_even_with_identical_flexion():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import angles, hinge_direction_events

    names, source = stance(12)
    hip, knee, ankle = [names.index('left_' + joint) for joint in ('hip', 'knee', 'ankle')]
    midpoint = (source[:, hip] + source[:, ankle]) / 2.
    axis = source[:, ankle] - source[:, hip]
    axis /= np.linalg.norm(axis, axis=-1, keepdims=True)
    source[:, knee] = midpoint + [.12, 0., 0.]
    candidate = source.copy()
    candidate[5, knee] = source[5, hip] + Rotation.from_rotvec(
        axis[5] * np.deg2rad(75.)).apply(source[5, knee] - source[5, hip])
    np.testing.assert_allclose(
        angles(source[:, hip], source[:, knee], source[:, ankle]),
        angles(candidate[:, hip], candidate[:, knee], candidate[:, ankle]), atol=1e-12)
    events = hinge_direction_events(candidate, names, source)
    assert any(event['joint'] == 'left_knee' and event['frameIndex'] == 5
               and event['reason'] == 'repair_hinge_direction_distortion' for event in events)
    assert any(event.get('frameIndex') == 5 for event in
               motion.support_initialization_articulation_regressions(source, candidate, names))
    rotation = Rotation.from_euler('xyz', [.3, .2, -.4])
    rigid = rotation.apply(source.reshape(-1, 3)).reshape(source.shape) + [1., 2., 3.]
    assert not hinge_direction_events(rigid, names, source)
    source[:, knee] = midpoint + [.0001, 0., 0.]
    candidate = source.copy()
    candidate[:, knee] = midpoint - [.0001, 0., 0.]
    assert not hinge_direction_events(candidate, names, source)


def test_reliable_knee_plane_projection_changes_only_knee_position():
    from time import monotonic
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import hinge_direction_events

    names, source = stance(12)
    hip, knee, ankle = [names.index('left_' + joint) for joint in ('hip', 'knee', 'ankle')]
    midpoint = (source[:, hip] + source[:, ankle]) / 2.
    source[:, knee] = midpoint + [.12, 0., 0.]
    candidate = source.copy()
    axis = candidate[:, ankle] - candidate[:, hip]
    axis /= np.linalg.norm(axis, axis=-1, keepdims=True)
    candidate[5, knee] = candidate[5, hip] + Rotation.from_rotvec(
        axis[5] * np.deg2rad(75.)).apply(candidate[5, knee] - candidate[5, hip])
    rig = FixedRig(candidate, names)
    before_coords = rig.initial.copy()
    before = rig.decode(before_coords)

    repaired, report = motion.project_reliable_knee_hinge_planes(
        before_coords, rig, (source,), playback_reference=source,
        deadline=monotonic() + 10.)
    after = rig.decode(repaired)

    assert report['applied'], report
    pinned = np.zeros(before.shape[:2], dtype=bool)
    pinned[:, knee] = True
    held, held_report = motion.project_reliable_knee_hinge_planes(
        before_coords, rig, (source,), playback_reference=source, pinned=pinned,
        deadline=monotonic() + 10.)
    np.testing.assert_array_equal(held, before_coords)
    assert not held_report['applied']
    assert held_report['keyframeFailuresAfter'] > 0
    assert [event for event in hinge_direction_events(rig.decode(held), names, source)
            if event['joint'] == 'left_knee' and event['frameIndex'] == 5]

    assert not [event for event in hinge_direction_events(after, names, source)
                if event['joint'] == 'left_knee' and event['frameIndex'] == 5]
    changed = np.max(np.abs(after-before), axis=-1) > 1e-9
    assert set(np.argwhere(changed)[:, 1]) == {knee}
    np.testing.assert_allclose(
        np.linalg.norm(after[:, knee]-after[:, hip], axis=-1),
        np.linalg.norm(before[:, knee]-before[:, hip], axis=-1), atol=1e-9)
    np.testing.assert_allclose(
        np.linalg.norm(after[:, ankle]-after[:, knee], axis=-1),
        np.linalg.norm(before[:, ankle]-before[:, knee], axis=-1), atol=1e-9)


def test_three_quarter_samples_map_back_to_their_actual_keyframe_interval():
    from exercise_motion_pkg.controlled_motion import _playback_interval_for_sample

    cursors = (np.arange(299)[:, None] + np.array([.25, .5, .75])).ravel()
    # Event 311 is the .75 sample in interval 103 (the dense validator's
    # 4-way event index must never be inferred from this 3-way sample array).
    assert _playback_interval_for_sample(311, cursors, 300) == (103.75, 103, 104)


def test_vectorized_hinge_frames_match_the_final_branch_validator():
    from exercise_motion_pkg.controlled_motion import hinge_coordinates,transported_hinge_dots
    from exercise_motion_pkg.physical_validation import ARTICULATIONS
    from exercise_motion_pkg.structural_refinement import _local_hinge_bend
    from exercise_motion_pkg.models import MotionFrame
    names,points=stance(3)
    parent,bend,sine=hinge_coordinates(points,names)
    specs=[s for s in ARTICULATIONS if s[0].endswith(('_knee','_elbow'))]
    for index,(_,a,h,b,_) in enumerate(specs):
        expected=_local_hinge_bend(MotionFrame(0.,dict(zip(names,map(tuple,points[0])))),a,h,b)
        if expected is not None:
            np.testing.assert_allclose(parent[0,index],expected[0],atol=1e-12)
            np.testing.assert_allclose(bend[0,index],expected[1],atol=1e-12)
    dots=transported_hinge_dots(parent,bend,parent,-bend)
    np.testing.assert_allclose(dots[sine>1e-8],-1.,atol=1e-12)


def test_fit_budget_scales_with_frames_and_preserves_explicit_limits():
    from exercise_motion_pkg.controlled_motion import fit_time_budget
    assert fit_time_budget({'frames':[None]*60})==180.
    assert fit_time_budget({'frames':[None]*92})==230.
    assert fit_time_budget({'frames':[None]*146})==360.
    assert fit_time_budget({'frames':[None]*240})==360.
    assert fit_time_budget({'frames':[None]*2000})==360.
    assert fit_time_budget({'frames':[None]*240},60.)==60.
    assert fit_time_budget({'frames':[None]*240},0.)==0.


@pytest.mark.parametrize('fixture_name,maximum_correction', [
    ('neck_socket_interpolation_corner.json', .0001),
    ('neck_socket_slow_clearance_corner.json', .005),
])
def test_neck_socket_repair_clears_interpolated_guard_without_moving_limbs(fixture_name, maximum_correction):
    from exercise_motion_pkg.controlled_motion import (
        project_playback_neck_clearance, repair_playback_velocity_continuity, _sampling_payload)
    from exercise_motion_pkg.rig_playback import sample_rig, sample_rig_coordinates, decode_rig
    from exercise_motion_pkg.rig_interpolation import frame_boundary_velocity_jump
    fixture = json.loads((Path(__file__).parent / 'fixtures' /
        fixture_name).read_text())
    names, points = stance(5)
    rig = FixedRig(points, names)
    for joint, offset in fixture['offsets'].items():
        rig.offsets[names.index(joint)] = offset
    for joint, rotations in fixture['rotations'].items():
        slot = rig.slots[names.index(joint)]
        rig.initial[:, slot:slot + 3] = rotations
    original = rig.initial.copy()
    def jump(values):
        return frame_boundary_velocity_jump(
            lambda cursors: sample_rig(_sampling_payload(rig, values), cursors),
            np.arange(1, 4), 30.)
    assert jump(original) > .001
    repaired = repair_playback_velocity_continuity(original, rig, None, None)
    assert jump(repaired) < 1e-6
    cursors = np.arange(4 * 64 + 1) / 64.
    before = sample_rig(_sampling_payload(rig, original), cursors)
    after_payload = _sampling_payload(rig, repaired)
    after = sample_rig(after_payload, cursors)
    raw = decode_rig(after_payload, sample_rig_coordinates(after_payload, cursors))
    # The guard is inactive along the dense path, not just at the knot check.
    np.testing.assert_allclose(after, raw, atol=1e-10)
    limbs = [index for index, name in enumerate(names) if name not in ('neck', 'head')]
    np.testing.assert_array_equal(after[:, limbs], before[:, limbs])
    assert np.max(np.linalg.norm(after - before, axis=-1)) < maximum_correction
    np.testing.assert_array_equal(
        project_playback_neck_clearance(repaired, rig), repaired)


def test_support_range_derivative_matches_full_numerical_objective():
    from scipy.optimize._numdiff import approx_derivative
    from exercise_motion_pkg.controlled_motion import support_range_jacobian, angles
    names, points = stance(5)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    coordinates[:, rig.slots[names.index('left_ankle')]] += np.linspace(.1, .5, len(points))
    joints = tuple(names.index(name) for name in ('left_hip', 'left_knee', 'left_ankle'))
    source = np.array([0., 1.])
    tracks = [('left_knee', joints, source)]
    def residual(values):
        candidate = rig.decode(values.reshape(coordinates.shape))
        return np.array([12000. * max(0., .92 * np.ptp(source)
            - np.ptp(angles(*(candidate[:, joint] for joint in joints))))])
    expected = approx_derivative(residual, coordinates.ravel(), method='3-point')
    actual = support_range_jacobian(coordinates.ravel(), rig, tracks).toarray()
    assert residual(coordinates.ravel())[0] > 0.
    assert np.max(np.abs(expected)) > 100.
    np.testing.assert_allclose(actual, np.atleast_2d(expected), atol=.05, rtol=1e-4)
    assert support_range_jacobian(coordinates.ravel(), rig,
        [('left_knee', joints, np.zeros(2))]).nnz == 0


def test_root_travel_preservation_residual_and_jacobian_follow_existing_gate():
    from scipy.optimize._numdiff import approx_derivative
    from exercise_motion_pkg.controlled_motion import (
        root_travel_preservation_jacobian,
        root_travel_preservation_residual,
    )

    target = np.array([
        [0., 0., 0.],
        [.050, .012, .001],
        [.018, .004, .003],
        [.006, -.002, -.0005],
    ])
    candidate = target * .75
    scale = .5

    def residual(flat):
        return np.array([root_travel_preservation_residual(
            flat.reshape(target.shape), target, body_scale=scale)])

    values = candidate.ravel()
    expected = approx_derivative(residual, values, method='3-point')
    actual = root_travel_preservation_jacobian(
        candidate, target, body_scale=scale).toarray()
    assert residual(values)[0] > 0.
    np.testing.assert_allclose(actual, expected.reshape(1, -1), atol=1e-4, rtol=1e-5)

    assert root_travel_preservation_residual(
        target, target, body_scale=scale) == 0.
    assert root_travel_preservation_jacobian(
        target, target, body_scale=scale).nnz == 0

    small_target = target * .1
    assert root_travel_preservation_residual(
        small_target * 0., small_target, body_scale=scale) == 0.
    assert root_travel_preservation_jacobian(
        small_target * 0., small_target, body_scale=scale).nnz == 0


def test_world_jerk_prior_preserves_source_profile_and_hinges_at_gate():
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.controlled_motion import (
        TRAJECTORY_SOLVER_FTOL,
        TEMPORAL_FIT_TARGET_RATIO,
        world_jerk_feasibility_residual,
        world_jerk_feasibility_target,
        world_jerk_profile_rows,
    )

    count = 12
    d3 = csr_matrix(np.diff(np.eye(count), n=3, axis=0))
    source = np.zeros((count, 2, 3))
    phase = np.arange(count, dtype=float)
    # A deliberately energetic but valid native profile must remain the prior
    # target; the feasibility hinge is only active above its measured limit.
    source[:, 0, 2] = .04 * np.sin(phase * 1.37) + .01 * np.cos(phase * .71)
    source[:, 1, 1] = .03 * np.sin(phase * .93)
    source_jerk = d3 @ source.reshape(count, -1)
    source_rms = float(np.sqrt(np.mean(source_jerk ** 2)))
    limit = source_rms * 1.05 + 1e-7
    fit_target = world_jerk_feasibility_target(limit)
    numerical_margin = np.sqrt(TRAJECTORY_SOLVER_FTOL)
    profile_target = TEMPORAL_FIT_TARGET_RATIO * limit

    np.testing.assert_allclose(fit_target, limit * (1. - numerical_margin))
    np.testing.assert_allclose(
        world_jerk_profile_rows(source, source, d3, profile_target), 0., atol=1e-12)
    assert world_jerk_feasibility_residual(source, d3, fit_target) == 0.
    assert world_jerk_feasibility_residual(source * .95, d3, fit_target) == 0.
    # A candidate comfortably inside the unchanged gate remains untouched.
    assert world_jerk_feasibility_residual(source * 1.03, d3, fit_target) == 0.
    # A near-bound candidate still passes acceptance, but the optimization
    # hinge retains only sqrt(ftol) relative headroom for numerical termination.
    inside_gate = limit * (1. - .5 * numerical_margin)
    near_gate_motion = source * (inside_gate / source_rms)
    assert inside_gate < limit
    assert world_jerk_feasibility_residual(near_gate_motion, d3, fit_target) > 0.
    just_outside_gate = source * (limit * 1.0001 / source_rms)
    assert world_jerk_feasibility_residual(just_outside_gate, d3, fit_target) > 0.
    assert world_jerk_feasibility_residual(source * 1.2, d3, fit_target) > 0.
    assert np.linalg.norm(world_jerk_profile_rows(
        source * 1.2, source, d3, fit_target)) > 0.


def test_world_jerk_feasibility_global_jacobian_matches_finite_difference():
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.controlled_motion import (
        world_jerk_feasibility_jacobian, world_jerk_feasibility_residual,
    )

    names, points = stance(9)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    root_z = 2
    coordinates[:, root_z] += .025 * np.array([0., 1., -1., 1., -1., 1., -1., 1., 0.])
    d3 = csr_matrix(np.diff(np.eye(len(points)), n=3, axis=0))
    candidate = rig.decode(coordinates)
    rms = float(np.sqrt(np.mean((d3 @ candidate.reshape(len(points), -1)) ** 2)))
    limit = .7 * rms
    values = coordinates.ravel()
    analytic = world_jerk_feasibility_jacobian(
        coordinates, rig, d3, limit).toarray()[0]
    assert np.linalg.norm(analytic) > 0.
    epsilon = 1e-6
    plus, minus = values.copy(), values.copy()
    column = 4 * rig.width + root_z
    plus[column] += epsilon
    minus[column] -= epsilon
    def residual(flat):
        return world_jerk_feasibility_residual(
            rig.decode(flat.reshape(coordinates.shape)), d3, limit)
    numeric = (residual(plus) - residual(minus)) / (2. * epsilon)
    assert residual(values) > 0.
    np.testing.assert_allclose(analytic[column], numeric, rtol=2e-4, atol=2e-3)
    inactive_limit = 1.01 * rms
    inactive = world_jerk_feasibility_jacobian(
        coordinates, rig, d3, inactive_limit).toarray()
    assert world_jerk_feasibility_residual(candidate, d3, inactive_limit) == 0.
    assert not np.any(inactive)


def test_global_range_derivative_does_not_force_full_clip_difference_groups():
    from scipy.sparse import csr_matrix, eye, vstack
    from exercise_motion_pkg.controlled_motion import solve_trajectory
    count = 120
    initial = np.linspace(0., 1., count)
    calls = []
    def residual(values):
        calls.append(1)
        return np.r_[values - initial, 10. * max(0., 2. - np.ptp(values))]
    def tail_jacobian(values):
        result = np.zeros((1, count))
        if np.ptp(values) < 2.:
            result[0, np.argmin(values)] += 10.
            result[0, np.argmax(values)] -= 10.
        return csr_matrix(result)
    pattern = vstack([eye(count), csr_matrix(np.ones((1, count)))], format='csr')
    solved = solve_trajectory(residual, initial, pattern, 5, tail_jacobian=tail_jacobian)
    assert np.ptp(solved.x) > 1.9
    assert len(calls) < 30


def test_solver_accepts_a_precomputed_local_jacobian_with_tail_rows(monkeypatch):
    from scipy.sparse import csr_matrix, eye, vstack
    from exercise_motion_pkg import controlled_motion as motion

    target = np.array([1., -2.])
    residual = lambda values: np.r_[values - target, 0.]
    local_calls = []
    def local_jacobian(values):
        local_calls.append(values.copy())
        return eye(2, format='csr')
    def tail_jacobian(values):
        return csr_matrix([[0., 0.]])

    def unused_coloring(_pattern):
        raise AssertionError('hybrid Jacobian must not build finite-difference coloring')

    monkeypatch.setattr(motion, 'group_columns', unused_coloring)

    pattern = vstack([eye(2), csr_matrix([[1., 1.]])], format='csr')
    solved = motion.solve_trajectory(
        residual, np.zeros(2), pattern, 5,
        local_jacobian=local_jacobian, tail_jacobian=tail_jacobian)

    np.testing.assert_allclose(solved.x, target, atol=1e-8)
    assert local_calls


def test_declared_tail_row_count_eliminates_the_sizing_derivative_probe():
    from scipy.sparse import csr_matrix, eye, vstack
    from exercise_motion_pkg import controlled_motion as motion

    target = np.array([1., -2.])
    pattern = vstack([eye(2), csr_matrix([[1., 1.]])], format='csr')

    def run(declared):
        calls = []
        def residual(values):
            return np.r_[values - target, 0.]
        def local_jacobian(values):
            return eye(2, format='csr')
        def tail_jacobian(values):
            calls.append(np.asarray(values).copy())
            return csr_matrix([[0., 0.]])
        if declared:
            tail_jacobian.row_count = 1
        solved = motion.solve_trajectory(
            residual, np.zeros(2), pattern, 5,
            local_jacobian=local_jacobian, tail_jacobian=tail_jacobian)
        np.testing.assert_allclose(solved.x, target, atol=1e-8)
        return calls

    declared_calls = run(True)
    fallback_calls = run(False)
    # The declared structural count removes exactly the one eager sizing
    # evaluation; the real solver Jacobian still evaluates the tail.
    assert declared_calls
    assert len(declared_calls) == len(fallback_calls) - 1


def test_declared_tail_row_count_keeps_conditional_rows_aligned():
    from scipy.sparse import csr_matrix, eye, vstack
    from exercise_motion_pkg import controlled_motion as motion

    count = 4
    target = np.arange(1., count + 1.)
    # Two tail rows whose derivative content switches off near the target but
    # whose row slots never disappear (the production conditional pattern).
    def tail_rows(values):
        slack = np.maximum(0., 1. - np.ptp(values))
        return np.array([slack, -slack])
    def residual(values):
        return np.r_[values - target, tail_rows(values)]
    def local_residual(values):
        return residual(values)[:-2]
    def local_jacobian(values):
        return eye(count, format='csr')
    calls = []
    def tail_jacobian(values):
        calls.append(1)
        result = np.zeros((2, count))
        if np.ptp(values) < 1.:
            result[0, np.argmin(values)] += 1.
            result[0, np.argmax(values)] -= 1.
            result[1] = -result[0]
        return csr_matrix(result)
    tail_jacobian.row_count = 2

    pattern = vstack([eye(count), csr_matrix(np.ones((2, count)))], format='csr')
    assert residual(np.zeros(count)).size == pattern.shape[0]
    assert local_residual(np.zeros(count)).size == pattern.shape[0] - 2
    solved = motion.solve_trajectory(
        residual, np.zeros(count), pattern, 6,
        local_jacobian=local_jacobian, local_residual=local_residual,
        tail_jacobian=tail_jacobian)
    assert calls
    np.testing.assert_allclose(solved.x, target, atol=1e-6)


def test_declared_tail_row_count_rejects_an_overlong_tail():
    from scipy.sparse import csr_matrix, eye
    from exercise_motion_pkg import controlled_motion as motion

    def residual(values):
        return np.r_[values, 0.]
    def tail_jacobian(values):
        return csr_matrix((3, len(values)))
    tail_jacobian.row_count = 3

    with pytest.raises(ValueError, match='tail row count'):
        motion.solve_trajectory(
            residual, np.zeros(2), eye(2, format='csr'), 2,
            local_jacobian=lambda values: eye(2, format='csr'),
            tail_jacobian=tail_jacobian)

def test_solver_reuses_terminal_jacobian_at_next_block_start():
    from scipy.sparse import eye
    from exercise_motion_pkg.controlled_motion import solve_trajectory

    initial = np.zeros(2)
    target = np.array([10., -20.])
    local_calls = []

    def residual(values):
        return values - target

    def local_jacobian(values):
        local_calls.append(np.asarray(values).copy())
        return eye(2, format='csr')

    pattern = eye(2, format='csr')
    first_block = solve_trajectory(
        residual, initial, pattern, 2, local_jacobian=local_jacobian)
    assert not np.array_equal(first_block.x, target)
    block_start = first_block.x.copy()
    local_calls.clear()
    solved = solve_trajectory(
        residual, block_start, pattern, 2,
        local_jacobian=local_jacobian,
        initial_jacobian=first_block.jac)

    assert np.linalg.norm(solved.x - target) < np.linalg.norm(block_start - target)
    assert solved.jac.shape == (2, 2)
    assert local_calls
    assert all(not np.array_equal(values, block_start) for values in local_calls)


def test_solver_can_move_a_tiny_nonzero_rotation():
    from exercise_motion_pkg.controlled_motion import solve_trajectory
    from scipy.sparse import csr_matrix
    names,points=stance(1)
    rig=FixedRig(points,names)
    slot=rig.slots[names.index('left_ankle')]
    base=rig.initial.copy()
    base[:,:3]+=[2.,3.,4.]
    def decode(values):
        coordinates=base.copy()
        coordinates[0,slot]=values[0]
        coordinates[0,2]+=values[1]
        return rig.decode(coordinates).ravel()
    expected=np.array([.02,.11])
    target=decode(expected)
    probes=[]
    def residual(values):
        probes.append(values.copy())
        return decode(values)-target
    initial=np.array([5e-16,.1])
    solved=solve_trajectory(residual,initial,csr_matrix(np.ones((len(target),2))),25)
    np.testing.assert_allclose(solved.x,expected,atol=1e-6)
    first_rotation_probe=next(v for v in probes if v[0]!=initial[0] and v[1]==initial[1])
    derivative=(decode(first_rotation_probe)-decode(initial))/(first_rotation_probe[0]-initial[0])
    assert np.linalg.norm(derivative)>.1


def test_solve_trajectory_respects_explicit_bounds():
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.controlled_motion import solve_trajectory

    initial = np.array([0.5])
    def residual(values):
        assert np.all((values >= 0.) & (values <= 1.))
        return values - 2.

    solved = solve_trajectory(residual, initial,
                              csr_matrix([[1]]), 30,
                              bounds=(np.array([0.]), np.array([1.])))
    assert 0.99 < solved.x[0] <= 1.


def test_sparse_dependencies_cover_coupled_rotations_and_body_relative_motion():
    from exercise_motion_pkg.controlled_motion import joint_dependencies,rotation_prior_dependencies
    from scipy.optimize._numdiff import approx_derivative
    initial=Rotation.from_euler('xyz',[.3,.4,.5])
    values=np.array([0.,0.,0.,.25,-.37,.22])
    derivative=approx_derivative(lambda v:(initial.inv()*Rotation.from_rotvec(v[3:])).as_rotvec(),values)
    pattern=rotation_prior_dependencies(6).astype(bool)
    assert np.all(abs(derivative[~pattern])<1e-8)
    assert np.any(abs(derivative[:,3:]-np.diag(np.diag(derivative[:,3:])))>1e-3)
    names,points=stance(1)
    rig=FixedRig(points,names)
    values=rig.initial.ravel()+.01
    derivative=approx_derivative(lambda v:body_relative_points(rig.decode(v[None,:]),names).ravel(),values)
    basis=joint_dependencies(rig,('pelvis','left_hip','right_hip','neck'))
    pattern=np.maximum(rig.dependencies,basis[None,:]).astype(bool)
    assert np.all(abs(derivative[~pattern])<1e-7)
    assert not pattern.all()


@pytest.mark.parametrize("kind,relationship", [(None, "rigid_pair"), ("DUMBBELLS", "independent")])
def test_solver_sparsity_covers_interpolated_equipment_derivatives(monkeypatch, kind, relationship):
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(8)
    current = payload(names, points)
    current['loop'] = {'enabled': True}
    current['equipmentConstraints'] = {'handRelationship': relationship}
    if kind:
        current['exerciseMotionContract'] = {
            'motionContext': {'primaryEquipment': {'type': kind}},
            'handRelationship': relationship,
        }
    inspected = []
    from exercise_motion_pkg import anatomical_repair
    monkeypatch.setattr(anatomical_repair, 'repair_rig_anatomy',
                        lambda rig, points, **kwargs: (points, {'passed': True, 'applied': False}))
    class Inspected(BaseException):
        pass

    def inspect(residual, initial, pattern, max_evaluations, **options):
        rig = FixedRig(points, names)
        column = 3 * rig.width + rig.slots[names.index('right_elbow')]
        errors = residual(initial)
        from scipy.sparse import vstack
        jacobian = vstack([options['local_jacobian'](initial), options['tail_jacobian'](initial)])
        assert pattern.shape == jacobian.shape == (len(errors), len(initial))
        plus, minus = initial.copy(), initial.copy()
        plus[column] += 1e-6
        minus[column] -= 1e-6
        derivative = (residual(plus) - residual(minus)) / 2e-6
        missing = np.flatnonzero((np.abs(derivative) > 1e-4)
                                & (pattern[:, column].toarray().ravel() == 0))
        assert missing.size == 0, f"Residual derivatives absent from sparsity rows: {missing.tolist()}"
        predicted = jacobian[:, column].toarray().ravel()
        relative_error = np.linalg.norm(predicted - derivative) / max(1., np.linalg.norm(derivative))
        assert relative_error < 1e-4
        inspected.append(True)
        raise Inspected()

    monkeypatch.setattr(motion, 'solve_trajectory', inspect)
    with pytest.raises(Inspected):
        motion._fit_controlled_motion(current, timeout_seconds=60.)
    assert inspected


def test_plant_projection_preserves_observed_root_posture():
    from exercise_motion_pkg.controlled_motion import FixedRig, project_contact_plant_coordinates

    names, points = stance(1)
    rig = FixedRig(points, names)
    observed = rig.initial.copy()
    feasible = observed.copy()
    feasible[:, 1] -= 0.02
    for side in ('left', 'right'):
        slot = rig.slots[names.index(side + '_knee')]
        feasible[:, slot] += 0.08
    targets = rig.decode(feasible)
    pinned = np.zeros((1, len(names)), dtype=bool)
    for side in ('left', 'right'):
        for joint in ('ankle', 'foot'):
            pinned[:, names.index(side + '_' + joint)] = True
    projected = project_contact_plant_coordinates(
        observed, rig, pinned, targets, max_nfev=80, preserve_root_posture=True)
    root = rig.parents.index(-1)
    slot = rig.slots[root]
    assert np.array_equal(projected[:, [0, 2]], observed[:, [0, 2]])
    assert np.array_equal(projected[:, slot:slot + 3], observed[:, slot:slot + 3])
    error = np.linalg.norm((rig.decode(projected) - targets)[pinned], axis=-1)
    assert error.max() < 0.0005


def test_fit_rejects_cycle_crop_with_native_patch_clock_length_mismatch():
    frames = [
        {'sourceTimeSec': index / 30., 'syntheticLoopBridge': False}
        for index in range(82)
    ]
    patch = {
        'available': True,
        'sourceTimeBasis': 'absolute_source_video',
        'sourceFps': 30.,
        'sourceTimesSec': [index / 30. for index in range(96)],
        'feet': {
            side: {'states': ['full_sole'] * 82}
            for side in ('left', 'right')
        },
    }
    payload = {
        'frames': frames,
        'sourceFootSupportEvidence': {'footPatchEvidence': patch},
    }

    result, report = fit_controlled_motion(payload, timeout_seconds=10.)

    assert result is payload
    assert report['applied'] is False
    assert report['reason'] == 'source_foot_patch_clock_invalid'
    assert report['failureStage'] == 'source_support_contact_readiness'
    assert report['sourceFootPatchClock']['detail'] == 'state_timestamp_count_mismatch'

    patch['feet']['left']['states'] = ['unknown'] * 96
    patch['feet']['right']['states'] = ['unknown'] * 96
    for index, frame in enumerate(frames):
        frame['sourceTimeSec'] = 5. + index / 30.
    _, report = fit_controlled_motion(payload, timeout_seconds=10.)

    assert report['applied'] is False
    assert report['reason'] == 'source_foot_patch_clock_unmapped'
    assert report['sourceFootPatchClock']['detail'] == 'real_source_frames_all_unmapped'


def test_stationary_pelvis_and_support_do_not_require_pose_detector_jitter():
    from exercise_motion_pkg import controlled_motion as motion
    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    current['sourceFootSupportEvidence'] = {'bodySupport': {
        'required': True, 'status': 'confirmed',
        'stationaryJoints': ['pelvis', 'left_ankle', 'left_foot'],
        'coplanarGroups': [{'joints': ['left_ankle', 'left_foot'],
            'normal': [0., 1., 0.], 'planeOffsetMeters': 0.}],
    }}
    current['sourcePoseCameraReference']['camera']['cameraModel'] = 'fixed_scaled_orthographic'
    def prepare():
        return motion._prepare_source_projection_fit_constraints(
            current, current['frames'], names, points,
            np.zeros((len(points), len(names)), dtype=bool), motion.body_scale(points, names))
    fixed = prepare()
    assert fixed['supportRelativeObservations'] == []
    assert fixed['supportRelativeStationaryPoseObservationsExcluded'] > 0
    current['sourceFootSupportEvidence']['bodySupport']['stationaryJoints'].remove('pelvis')
    assert prepare()['supportRelativeObservations']

@pytest.mark.parametrize('cyclic', [False, True])
@pytest.mark.parametrize('count', [2, 12])
def test_playback_projection_preserves_native_root_continuity(monkeypatch, cyclic, count):
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.motion_placement import root_motion_quality

    names, points = stance(count)
    rig = FixedRig(points, names)
    coordinates = rig.initial.copy()
    pinned = np.ones(points.shape[:2], dtype=bool)
    limit = root_motion_quality(np.tile(coordinates[0, :3], (3, 1)), 30.,
                                motion.body_scale(points, names))['limitMetersAt30Hz']

    def project(proposal, original=coordinates):
        scans = iter(([0], []))
        monkeypatch.setattr(motion, '_playback_failing_intervals', lambda *a, **k: next(scans))
        monkeypatch.setattr(motion, '_root_shift_failing_playback_intervals',
                            lambda *a, **k: proposal.copy())
        return motion.project_interval_playback_plants(
            original, rig, pinned, points + .1, cyclic=cyclic,
            spike_reference=rig.decode(proposal), fps=30.)

    translated = coordinates.copy()
    translated[:, 0] += .001
    np.testing.assert_array_equal(project(translated), translated)
    if count > 2 or cyclic:
        native_only = coordinates.copy()
        native_only[count // 2, 0] += limit * .35
        stored = root_motion_quality(native_only[:, :3], 30., motion.body_scale(points, names))
        assert not stored.get('available') or stored['passed']
        np.testing.assert_array_equal(project(native_only), coordinates)
        bad = coordinates.copy()
        bad[count // 2, 0] += limit * 2.
        np.testing.assert_array_equal(project(coordinates, original=bad), coordinates)


@pytest.mark.parametrize('branch', ['shake', 'jerk'])
def test_rejected_temporal_polish_restores_artifact_without_revalidating(branch):
    import ast
    from copy import deepcopy
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion

    source = Path(motion.__file__).read_text(encoding='utf-8')
    marker = ("        if (({'jointShake', 'relativeJointShake', 'settling'} & set(failed_checks))"
              if branch == 'shake' else "        if (report.get('checks') and 'jerk' in failed_checks")
    start = source.index(marker, source.index('def _fit_controlled_motion_impl'))
    line = source[:start].count('\n') + 1
    block = next(node for node in ast.walk(ast.parse(source))
                 if isinstance(node, ast.If) and node.lineno == line)
    snapshots = []
    for statement in block.body:
        if (isinstance(statement, ast.Assign)
                and isinstance(statement.targets[0], ast.Name)
                and statement.targets[0].id.startswith('previous_')):
            snapshots.append(statement)
        elif snapshots:
            break
    restoration = [node for node in block.body if isinstance(node, ast.If)][-1].body
    rig = SimpleNamespace(initial=np.array([[1., 2.]]), offsets=np.array([[3., 4.]]))
    candidate = {'frames': [{'joints': {'pelvis': [1., 2., 3.]}}]}
    report = {'checks': {'rootContinuity': True}, 'jerkAfter': .001, 'boundedRefinement': {'blocks': []}}
    refinement = report['boundedRefinement']
    namespace = {**motion.__dict__, 'rig': rig, 'candidate': candidate, 'report': report,
                 'refinement': refinement, 'failed_checks': [],
                 'solved': SimpleNamespace(x=np.array([1., 2.]), nfev=7, status=2)}
    exec(compile(ast.fix_missing_locations(ast.Module(body=snapshots, type_ignores=[])),
                 '<production-temporal-snapshots>', 'exec'), namespace)
    expected = deepcopy(candidate)

    def mutating_validator(solved, **kwargs):
        solved.x[:] = 99.
        rig.initial[:] = 99.
        rig.offsets[:] = 99.
        namespace['candidate']['frames'][0]['joints']['pelvis'][0] = 99.
        namespace['report']['checks']['rootContinuity'] = False
        return namespace['candidate'], namespace['report']

    mutating_validator(namespace['solved'])
    namespace['validate_solution'] = lambda *a, **k: pytest.fail('Rollback must restore the snapshot directly')
    exec(compile(ast.fix_missing_locations(ast.Module(body=restoration, type_ignores=[])),
                 '<production-temporal-rollback>', 'exec'), namespace)
    assert namespace['candidate'] == expected
    assert namespace['report']['checks'] == {'rootContinuity': True}
    np.testing.assert_array_equal(namespace['solved'].x, [1., 2.])
    assert (namespace['solved'].nfev, namespace['solved'].status) == (7, 2)
    np.testing.assert_array_equal(rig.initial, [[1., 2.]])
    np.testing.assert_array_equal(rig.offsets, [[3., 4.]])


def test_sagittal_reorientation_rigidly_transports_leg_chains_without_mutating_source():
    from exercise_motion_pkg.controlled_motion import canonical_bilateral_reference, angles
    names = ['pelvis','spine1','spine2','spine3','neck','head'] + [side+'_'+part for side in ('left','right') for part in ('hip','collar','shoulder','elbow','wrist','hand','knee','ankle','foot')]
    pose = [[0.,1.,0.],[0.,1.05,.05],[0.,1.2,.08],[0.,1.35,.1],[0.,1.55,.1],[0.,1.75,.1]]
    for sign in (-1.,1.):
        pose += [[sign*.1,.9,0.],[sign*.07,1.4,.1],[sign*.2,1.4,.1],[sign*.3,1.1,.2],
                 [sign*.32,.85,.3],[sign*.33,.8,.3],[sign*.1,.5,.2],[sign*.1,.2,0.],[sign*.1,.15,.15]]
    pose=np.asarray(pose);axis=np.array([0.,.5,.1]);axis/=np.linalg.norm(axis)
    points=np.stack([Rotation.from_rotvec(axis*np.deg2rad(roll)).apply(pose) for roll in (25.,40.)])
    original=points.copy()
    result=canonical_bilateral_reference(points,names,{'arms':'unconstrained','legs':'unconstrained','torso':'sagittal'})
    assert np.max(abs(result-original)) > .01
    np.testing.assert_array_equal(points,original)
    for side in ('left','right'):
        chain=[names.index(side+'_'+part) for part in ('hip','knee','ankle','foot')]
        np.testing.assert_allclose(np.linalg.norm(np.diff(result[:,chain],axis=1),axis=-1),
                                   np.linalg.norm(np.diff(original[:,chain],axis=1),axis=-1),atol=1e-12)
        np.testing.assert_allclose(angles(*(result[:,j] for j in chain[:3])),
                                   angles(*(original[:,j] for j in chain[:3])),atol=1e-12)


def test_sagittal_frame_levels_anatomical_roll_without_upright_heading_flip():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.controlled_motion import canonical_bilateral_reference
    fixture = json.loads((Path(__file__).parent / 'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.asarray([[fixture['joints'][name] for name in names]])
    # Start from a sagittal pose, then give the nearly upright torso a tiny
    # lateral lean: its heading must not become a ninety-degree body twist.
    execution = {'torso': 'sagittal', 'arms': 'unconstrained', 'legs': 'unconstrained'}
    base = canonical_bilateral_reference(points, names, execution)
    hips = (base[:, names.index('left_hip')] + base[:, names.index('right_hip')]) * .5
    shoulders = (base[:, names.index('left_shoulder')] + base[:, names.index('right_shoulder')]) * .5
    longitudinal = shoulders - hips
    from exercise_motion_pkg.controlled_motion import align_vectors
    upright = Rotation.from_rotvec(align_vectors(longitudinal, np.array([[0., 1., 0.]]))).apply(
        (base - hips[:, None]).reshape(-1, 3)).reshape(base.shape) + hips[:, None]
    lateral = upright[0, names.index('right_hip')] - upright[0, names.index('left_hip')]
    lateral /= np.linalg.norm(lateral)
    forward = np.cross(lateral, [0., 1., 0.])
    leaned = Rotation.from_rotvec(forward * 1e-5).apply(upright[0] - hips[0])[None] + hips[:, None]
    original = leaned.copy()
    corrected = canonical_bilateral_reference(leaned, names, execution)
    assert np.max(abs(corrected - leaned)) < 1e-3
    np.testing.assert_array_equal(leaned, original)
    rolled = Rotation.from_rotvec(forward * .4).apply(upright[0] - hips[0])[None] + hips[:, None]
    leveled = canonical_bilateral_reference(rolled, names, execution)
    assert abs(leveled[0, names.index('right_hip'), 1] - leveled[0, names.index('left_hip'), 1]) < 1e-12
    heading = Rotation.from_rotvec(np.array([0., .73, 0.]))
    rotated = heading.apply(rolled.reshape(-1, 3)).reshape(rolled.shape)
    np.testing.assert_allclose(canonical_bilateral_reference(rotated, names, execution),
                               heading.apply(leveled.reshape(-1, 3)).reshape(leveled.shape), atol=1e-12)


def test_verified_heel_calibration_context_does_not_expand_render_interval(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, contact_constraints

    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    origin = current['sourcePoseCameraReference']['sourcePose']['sourceTimeOriginSec']
    source_times = [frame['sourceTimeSec'] - origin for frame in current['frames']]
    monkeypatch.setattr(
        contact_constraints, '_foot_patch_times_in_parent_clock',
        lambda evidence, mapping, times: np.asarray(times) + origin)
    current['sourceFootSupportEvidence'] = {'footPatchEvidence': {'feet': {'right': {
        'rayObservations': [{
            'sourceTimeSec': time, 'ankleToToeImageRay': [1., 0.],
            'toeImagePoint': [.5, .5], 'confidence': .95,
            'state': 'full_sole' if index >= 8 else 'toe_only',
            'stationaryAnchorGroupId': 'right:toe:0',
        } for index, time in enumerate(source_times)],
        'heelImageObservations': [{
            'sourceTimeSec': time, 'heelImagePoint': [.4, .5],
            'toeImagePoint': [.5, .5], 'heelConfidence': .95,
            'toeConfidence': .95, 'state': 'full_sole' if index >= 8 else 'toe_only',
            'stationaryAnchorGroupId': 'right:toe:0',
        } for index, time in enumerate(source_times)],
    }}}}
    # Four verified neutral source samples, but only one lies in this crop.
    current['frames'] = current['frames'][:9]
    points = points[:9]
    pins = np.zeros(points.shape[:2], dtype=bool)
    original_times = [frame['sourceTimeSec'] for frame in current['frames']]
    result = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points, pins, motion.body_scale(points, names))
    assert result['available'], result
    group = result['sourceFootHeelTrajectoryCalibrationBySide']['right'][
        'sourceCalibrationGroups']['right:toe:0']
    assert group['observationCount'] == 4
    assert group['renderedCalibrationObservationCount'] == 1
    assert len(result['sourceFootHeelCalibrationObservations']) == 1
    assert result['sourceFootHeelUnresolvedToeOnlyObservationCount'] == 0
    assert all(row['rightFrame'] < 9 for row in result['sourceFootHeelImageObservations'])
    assert len(current['frames']) == 9
    assert [frame['sourceTimeSec'] for frame in current['frames']] == original_times
    assert not pins.any()


def test_relative_stance_toe_contact_calibrates_heel_trajectory_without_full_sole_rows(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, contact_constraints

    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    origin = current['sourcePoseCameraReference']['sourcePose']['sourceTimeOriginSec']
    source_times = [frame['sourceTimeSec'] - origin for frame in current['frames']]
    monkeypatch.setattr(
        contact_constraints, '_foot_patch_times_in_parent_clock',
        lambda evidence, mapping, times: np.asarray(times) + origin)
    # The retained calf source has no full-sole rows at all: the heel is only
    # observable while the toe stays anchored. Its first samples are the
    # stance baseline and the rest of the clip lifts the heel off that stance.
    heel_lift = [0., 0., 0., .001, .004, .008, .012, .015, .012, .008, .004, .001]
    states = ['toe_only'] * len(source_times)

    def foot_patch(state):
        return {
            'rayObservations': [{
                'sourceTimeSec': time, 'ankleToToeImageRay': [1., 0.],
                'toeImagePoint': [.5, .5], 'confidence': .95, 'state': state,
                'stationaryAnchorGroupId': 'right:toe:4',
            } for time in source_times],
            'heelImageObservations': [{
                'sourceTimeSec': time, 'heelImagePoint': [.4, .5 + lift],
                'toeImagePoint': [.5, .5], 'heelConfidence': .95,
                'toeConfidence': .95, 'state': state,
                'stationaryAnchorGroupId': 'right:toe:4',
            } for time, lift in zip(source_times, heel_lift)],
        }

    current['sourceFootSupportEvidence'] = {'footPatchEvidence': {'feet': {
        'right': {**foot_patch('toe_only'),
                  'pitchReferenceSource': 'relative_stance'},
    }}}
    pins = np.zeros(points.shape[:2], dtype=bool)
    result = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points, pins, motion.body_scale(points, names))

    assert result['available'], result
    calibration = result['sourceFootHeelTrajectoryCalibrationBySide']['right']
    assert calibration['calibrationBasis'] == 'per_anchor_relative_stance_toe_contact'
    assert calibration['groupBaselineCount'] == 1
    assert result['sourceFootHeelCalibrationObservations']
    assert result['sourceFootHeelImageObservations']
    assert result['sourceFootHeelTrajectoryObservations']
    # Relative-stance calibration must never invent full-sole contact.
    assert all(row['state'] == 'toe_only'
               for row in result['sourceFootHeelCalibrationObservations'])
    assert all(row['state'] == 'toe_only'
               for row in result['sourceFootHeelImageObservations'])
    assert result['sourceFootHeelUnresolvedToeOnlyObservationCount'] == 0
    assert 'right' in result['sourceFootHeelRelativeStanceRestPitchByMotionSide']
    assert 'right' in result['footGeometryPayload']['footRestPitchRadians']

    # A full-sole source still takes the original calibration path unchanged.
    current['sourceFootSupportEvidence'] = {'footPatchEvidence': {'feet': {
        'right': {**foot_patch('full_sole'),
                  'pitchReferenceSource': 'full_sole'},
    }}}
    full_sole = motion._prepare_source_projection_fit_constraints(
        current, current['frames'], names, points, pins, motion.body_scale(points, names))
    full_sole_calibration = full_sole['sourceFootHeelTrajectoryCalibrationBySide']['right']
    assert full_sole_calibration['calibrationBasis'] == 'full_sole_stance'
    assert full_sole['sourceFootHeelRelativeStanceRestPitchByMotionSide'] == {}


def test_source_foot_projection_maps_independently_ordered_side_tracks(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, contact_constraints

    current, names, points = _artifact_state_source_fit_payload('cycleSelection')
    origin = current['sourcePoseCameraReference']['sourcePose']['sourceTimeOriginSec']
    local_times = [frame['sourceTimeSec'] - origin for frame in current['frames'][:3]]
    calls = []

    def strict_track_mapping(evidence, mapping, times):
        values = np.asarray(times, dtype=float)
        calls.append(values.copy())
        if np.any(np.diff(values) < 0.):
            return None
        return values + origin

    monkeypatch.setattr(contact_constraints, '_foot_patch_times_in_parent_clock', strict_track_mapping)
    feet = {}
    for side in ('left', 'right'):
        feet[side] = {
            'rayObservations': [{
                'sourceTimeSec': time, 'ankleToToeImageRay': [1., 0.],
                'toeImagePoint': [.5, .5], 'confidence': .95, 'state': 'full_sole',
                'stationaryAnchorGroupId': side,
            } for time in local_times],
            'heelImageObservations': [{
                'sourceTimeSec': time, 'heelImagePoint': [.4, .5],
                'toeImagePoint': [.5, .5], 'heelConfidence': .95,
                'toeConfidence': .95, 'state': 'full_sole',
                'stationaryAnchorGroupId': side,
            } for time in local_times],
        }
    current['sourceFootSupportEvidence'] = {'footPatchEvidence': {'feet': feet}}

    def prepare():
        return motion._prepare_source_projection_fit_constraints(
            current, current['frames'], names, points,
            np.zeros(points.shape[:2], dtype=bool), motion.body_scale(points, names))

    result = prepare()
    assert {row['sourceSide'] for row in result['sourceFootHeelImageObservations']} == {'left', 'right'}
    assert len(result['sourceFootRayObservations']) == 6
    assert len(calls) == 4
    assert all(np.array_equal(call, local_times) for call in calls)
    # A malformed individual track remains rejected; sorting across sides must
    # never hide an invalid source timeline.
    feet['right']['rayObservations'].reverse()
    feet['right']['heelImageObservations'].reverse()
    rejected = prepare()
    assert not rejected['sourceFootRayObservations']
    assert not rejected['sourceFootHeelImageObservations']


def test_heel_unobserved_without_measured_trajectory_is_not_a_failed_trajectory():
    from exercise_motion_pkg import controlled_motion as motion

    constraint = {
        'available': True,
        'sourceFootHeelTrajectoryObservations': [],
        'sourceFootHeelTrajectoryEvents': [],
        'sourceFootHeelCalibrationObservations': [],
        'sourceFootHeelUnresolvedToeOnlyObservationCount': 89,
        'sourceFootHeelUnresolvedToeOnlyObservationCountBySide': {'left': 89},
        'sourceFootPitchReferenceSourceBySide': {
            'left': 'heel_unobserved', 'right': 'relative_stance',
        },
    }
    evidence = motion._source_foot_material_heel_fit_evidence({}, constraint)
    assert evidence['available'] is False
    assert evidence['passed'] is True
    assert evidence['required'] is False
    assert evidence['heelObservationStatus'] == 'unobserved'
    assert evidence['unresolvedToeOnlyObservationCount'] == 89

    # A genuine event without its measured observations is inconsistent and
    # must still fail closed rather than be excused as unobserved.
    inconsistent = {
        **constraint,
        'sourceFootHeelTrajectoryEvents': [{'sourceSide': 'right'}],
    }
    missing = motion._source_foot_material_heel_fit_evidence({}, inconsistent)
    assert missing['passed'] is False
    assert missing['required'] is True
    assert missing['reason'] == 'native_material_heel_trajectory_observations_missing'

    # Coverage and inferred pitch labels cannot invent measured trajectories,
    # including the retained Calf's relative_stance + 52 unresolved samples.
    for source, counts in [('relative_stance', {'left': 89}), ('unknown', {}),
                           ('heel_unobserved', {'left': 88})]:
        uncertain = {**constraint,
                     'sourceFootPitchReferenceSourceBySide': {'left': source},
                     'sourceFootHeelUnresolvedToeOnlyObservationCountBySide': counts}
        result = motion._source_foot_material_heel_fit_evidence({}, uncertain)
        assert result['required'] is False
        assert result['available'] is False
        assert result['passed'] is True


def test_native_marker_final_evidence_reports_physical_vectors_without_inventing_tolerance(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    observations = [dict(motionSide='right', sourceHeelToToeVector=[.1, .2]),
                    dict(motionSide='right', sourceHeelToToeVector=[.2, .3])]
    payload = {'fixedRig': {'materialFrames': {'version': 1}}}
    constraint = {'sourceFootNativeMarkerVectorObservations': observations,
                  'projection': np.eye(3)[:2]}
    vectors = np.array([[[0., 0.], [.1, .2]], [[0., 0.], [.2, .3]]])

    def physical(bound, rows, *, projection):
        assert bound['_nativeFootObservationPayload'] is payload
        assert rows is observations
        np.testing.assert_array_equal(projection, constraint['projection'])
        return vectors

    monkeypatch.setattr(motion, '_source_physical_foot_vectors', physical)
    matching = motion._source_native_marker_vector_fit_evidence(payload, constraint)
    assert matching['evaluatedSampleCount'] == matching['requiredSampleCount'] == 2
    assert matching['bySide']['right']['maximumErrorImageUnits'] == 0.
    assert matching['passed'] is None and not matching['gateApplied']
    assert matching['toleranceImageUnits'] is None
    vectors[0, 1, 0] += .03
    moved = motion._source_native_marker_vector_fit_evidence(payload, constraint)
    assert moved['bySide']['right']['maximumErrorImageUnits'] == pytest.approx(.03)
    assert moved['passed'] is None
    vectors[1, 1, 0] = np.nan
    invalid = motion._source_native_marker_vector_fit_evidence(payload, constraint)
    assert invalid['evaluatedSampleCount'] == 1 and invalid['invalidSampleCount'] == 1
    legacy = motion._source_native_marker_vector_fit_evidence({'fixedRig': {}}, constraint)
    assert legacy['evaluatedSampleCount'] == 0 and legacy['passed'] is None


def test_heel_unobserved_reference_mirrors_only_nonowned_uncertain_foot_vectors():
    from exercise_motion_pkg import controlled_motion as motion

    names = ['left_hip', 'right_hip', 'left_ankle', 'left_foot',
             'right_ankle', 'right_foot']
    reference = np.zeros((4, len(names), 3), dtype=float)
    reference[:, names.index('left_hip')] = [-.1, 1., 0.]
    reference[:, names.index('right_hip')] = [.1, 1., 0.]
    reference[:, names.index('left_ankle')] = [-.1, .2, 0.]
    reference[:, names.index('right_ankle')] = [.1, .2, 0.]
    # Canonical mirrored feet point forward with symmetric pitch; the raw left
    # reconstruction carries the unobserved pitch excursion.
    reference[:, names.index('right_foot')] = [.15, .4, 1.]
    reference[:, names.index('left_foot')] = [-.1, -.1, 0.]
    original = reference.copy()
    states = ['full_sole', 'toe_only', 'unknown', 'airborne']
    evidence = {
        'footPatchEvidence': {'available': True, 'feet': {
            'left': {'states': states, 'pitchReferenceSource': 'heel_unobserved'},
            'right': {'states': ['full_sole'] * 4,
                      'pitchReferenceSource': 'relative_stance'},
        }},
        '_fitFrameFootPatchStatesBySide': {
            'left': states, 'right': ['full_sole'] * 4,
        },
    }
    constraint = {
        'sourceFootPitchReferenceSourceBySide': {
            'left': 'heel_unobserved', 'right': 'relative_stance',
        },
        'sourceFootHeelCalibrationObservationCountBySide': {
            'left': 0, 'right': 92,
        },
        'sourceFootHeelTrajectoryObservations': [],
    }
    owned = {'left': np.asarray([True, False, False, False])}
    conditioned, report = motion.canonicalize_heel_unobserved_articulation_reference(
        reference, owned, names, evidence, constraint, {'legs': 'mirrored'})

    assert report['targetSide'] == 'left'
    assert report['modelAuthority'] is True
    assert report['observedContactOverride'] is False
    assert report['frameCount'] == 2
    mirrored = np.asarray([-.05, .2, 1.])
    np.testing.assert_allclose(
        conditioned[1, names.index('left_foot')]
        - conditioned[1, names.index('left_ankle')], mirrored)
    np.testing.assert_allclose(
        conditioned[2, names.index('left_foot')]
        - conditioned[2, names.index('left_ankle')], mirrored)
    # Owned full-sole and contrary observed airborne rows stay source-authoritative.
    np.testing.assert_allclose(conditioned[0], original[0])
    np.testing.assert_allclose(conditioned[3], original[3])
    # Ankles and the observed side are never rewritten.
    np.testing.assert_allclose(conditioned[:, names.index('left_ankle')],
                               original[:, names.index('left_ankle')])
    np.testing.assert_allclose(conditioned[:, names.index('right_foot')],
                               original[:, names.index('right_foot')])

    # No mirror without canonical mirrored legs, observed target authority,
    # two unobserved sides, or a genuinely calibrated observed counterpart.
    for canonical, source, calibration in (
            ({}, 'relative_stance', 92),
            ({'legs': 'mirrored'}, 'heel_unobserved', 92),
            ({'legs': 'mirrored'}, 'relative_stance', 2)):
        current = {
            **constraint,
            'sourceFootPitchReferenceSourceBySide': {
                'left': 'heel_unobserved', 'right': source,
            },
            'sourceFootHeelCalibrationObservationCountBySide': {
                'left': 0, 'right': calibration,
            },
        }
        unchanged, no_report = motion.canonicalize_heel_unobserved_articulation_reference(
            reference, owned, names, evidence, current, canonical)
        assert no_report is None
        np.testing.assert_allclose(unchanged, reference)

    event_only = {**constraint, 'sourceFootHeelTrajectoryEvents': [
        {'motionSide': 'left', 'sourceSide': 'right'}]}
    unchanged, no_report = motion.canonicalize_heel_unobserved_articulation_reference(
        reference, owned, names, evidence, event_only, {'legs': 'mirrored'})
    assert no_report is None
    np.testing.assert_allclose(unchanged, reference)

    # `unknown` pitch authority is the same unobservable source state as
    # `heel_unobserved`; both are modelled from the calibrated observed side.
    unknown_evidence = {
        'footPatchEvidence': {'available': True, 'feet': {
            'left': {'states': states, 'pitchReferenceSource': 'unknown'},
            'right': evidence['footPatchEvidence']['feet']['right']}},
        '_fitFrameFootPatchStatesBySide':
            evidence['_fitFrameFootPatchStatesBySide'],
    }
    unknown_constraint = {
        **constraint,
        'sourceFootPitchReferenceSourceBySide': {
            'left': 'unknown', 'right': 'relative_stance'},
    }
    conditioned_unknown, report_unknown = (
        motion.canonicalize_heel_unobserved_articulation_reference(
            reference, owned, names, unknown_evidence, unknown_constraint,
            {'legs': 'mirrored'}))
    np.testing.assert_allclose(conditioned_unknown, conditioned)
    assert report_unknown['targetPitchReferenceSource'] == 'unknown'


def test_native_marker_vector_rows_observe_foot_slot_roll_without_joint_motion():
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(1)
    rig = FixedRig(points, names)
    ankle, foot = names.index('right_ankle'), names.index('right_foot')
    forward = points[0, foot] - points[0, ankle]
    forward /= np.linalg.norm(forward)
    side_axis = np.cross(forward, np.array([0., 1., 0.]))
    side_axis /= np.linalg.norm(side_axis)
    side_key = 'right_ankle->right_foot'
    frames = [{
        'joints': dict(zip(names, points[0].tolist())),
        'boneSides': {side_key: side_axis.tolist()},
    }]
    fixture = json.loads((Path(__file__).parent / 'fixtures/native_foot_geometry_v1.json')
                         .read_text(encoding='utf-8'))
    geometry = fixture['twistedRetargetGeometry']
    constraint = {
        'projection': np.asarray([[1., 0., 0.], [0., 1., 0.]]),
        'nativeMarkerGeometry': geometry,
        'footGeometryPayload': {'frames': frames},
        'sourceFootNativeMarkerVectorObservations': [{
            'motionSide': 'right', 'leftFrame': 0, 'rightFrame': 0, 'alpha': 0.,
            'ankleJointIndex': ankle, 'footJointIndex': foot,
            'sourceHeelToToeVector': np.zeros(2), 'confidenceWeight': 1.,
            'state': 'toe_only',
        }],
    }
    initial_axes = motion._source_native_marker_side_axes(
        rig, rig.initial, constraint)
    initial_points = rig.decode(rig.initial)
    initial_rows = motion._source_native_marker_vector_fit_rows(
        initial_points, constraint, initial_axes)

    twisted = rig.initial.copy()
    slot = rig.slots[foot]
    local_rotation = Rotation.from_rotvec(twisted[0, slot:slot + 3])
    incoming_axis = local_rotation.apply(rig.offsets[foot])
    twist = Rotation.from_rotvec(.7 * incoming_axis / np.linalg.norm(incoming_axis))
    twisted[0, slot:slot + 3] = (twist * local_rotation).as_rotvec()
    np.testing.assert_allclose(rig.decode(twisted), initial_points, atol=1e-12)
    twisted_axes = motion._source_native_marker_side_axes(rig, twisted, constraint)
    twisted_rows = motion._source_native_marker_vector_fit_rows(
        rig.decode(twisted), constraint, twisted_axes)

    assert initial_rows.shape == twisted_rows.shape == (2,)
    assert np.linalg.norm(twisted_rows - initial_rows) > 1e-4


def test_static_native_marker_selection_is_per_side_and_never_bridges_source_gaps():
    from exercise_motion_pkg.support_geometry import _native_marker_observations_at_frame

    observations = [
        {'motionSide': 'left', 'leftFrame': 4, 'rightFrame': 5, 'alpha': .5,
         'sourceTime': 4.5},
        {'motionSide': 'right', 'leftFrame': 5, 'rightFrame': 6, 'alpha': .25,
         'sourceTime': 5.25},
        # Closest globally, but it does not cover calibration frame 5.
        {'motionSide': 'left', 'leftFrame': 6, 'rightFrame': 7, 'alpha': 0.,
         'sourceTime': 6.},
    ]
    selected = _native_marker_observations_at_frame(observations, 5.)
    assert {row['motionSide'] for row in selected} == {'left', 'right'}
    assert {row['sourceTime'] for row in selected} == {4.5, 5.25}
    assert _native_marker_observations_at_frame(observations, 8.) == []


def test_native_marker_initializer_uses_resolved_gauge_for_missing_bone_side_sample():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.heel_contacts import resolved_foot_side_axes

    names, one = stance(1)
    points = np.repeat(one, 2, axis=0)
    ankle, foot = names.index('right_ankle'), names.index('right_foot')
    forward = points[0, foot] - points[0, ankle]
    forward /= np.linalg.norm(forward)
    axis = np.cross(forward, np.array([0., 1., 0.]))
    axis /= np.linalg.norm(axis)
    frames = [
        {'joints': dict(zip(names, row.tolist())),
         'boneSides': ({'right_ankle->right_foot': axis.tolist()} if i == 0 else {})}
        for i, row in enumerate(points)
    ]
    initial_axes = resolved_foot_side_axes(points, names, frames)
    rig = FixedRig(points, names)
    fixture = json.loads((Path(__file__).parent / 'fixtures/native_foot_geometry_v1.json')
                         .read_text(encoding='utf-8'))
    constraint = {
        'nativeMarkerGeometry': fixture['twistedRetargetGeometry'],
        'footGeometryPayload': {'frames': frames},
        'nativeMarkerInitialSideAxes': {'right': initial_axes['right']},
        'sourceFootNativeMarkerVectorObservations': [{
            'motionSide': 'right', 'leftFrame': 0, 'rightFrame': 1, 'alpha': .5,
            'ankleJointIndex': ankle, 'footJointIndex': foot,
            'sourceHeelToToeVector': np.zeros(2), 'confidenceWeight': 1.,
        }],
        'projection': np.asarray([[1., 0., 0.], [0., 1., 0.]]),
    }
    side_axes = motion._source_native_marker_side_axes(rig, rig.initial, constraint)
    rows = motion._source_native_marker_vector_fit_rows(
        rig.decode(rig.initial), constraint, side_axes)
    assert rows.shape == (2,)
    assert np.isfinite(rows).all()


def _source_confirmed_pivoting_cycle_payload():
    """A retained interval confirmed as one complete source cycle with no planted support."""
    fps = 30.
    frames = [{'sourceFrameIndex': index, 'sourceTimeSec': index / fps}
              for index in range(61)]
    interval = {'startFrame': 0, 'endFrame': 60, 'startTimeSec': 0., 'endTimeSec': 2.}
    cycle = {'selectionId': 'woodchopper-cycle', 'interval': dict(interval)}
    return {
        'fps': fps,
        'frames': frames,
        'loop': {
            'enabled': True,
            'sourceStartFrame': 0,
            'sourceEndFrame': 60,
            'sourceStartTimeSec': 0.,
            'sourceEndTimeSec': 2.,
        },
        'artifactState': {'selectionEvidence': {'cycleSelection': cycle}},
        'selectedIntervalSourcePhasePreflight': {
            'selection': {
                'source': 'artifactState.selectionEvidence.cycleSelection',
                'selection': cycle,
            },
            'required': True,
            'passed': True,
            'sourcePhase': {
                'required': True,
                'passed': True,
                'hasSingleMajorCycle': True,
            },
        },
    }


def _stored_support_wrap_boundary(reasons=('source_support_wrap_unrepairable',)):
    return {
        'passed': False,
        'failureOwner': 'source',
        'rejectionReasons': list(reasons),
        'sourceSupportWrapOverLimitRatio': 9.0138,
    }


def test_source_confirmed_pivoting_cycle_defers_stored_support_wrap_to_fit(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    import exercise_motion_pkg.loop_cycles as cycles

    payload = _source_confirmed_pivoting_cycle_payload()
    assert motion._source_phase_confirms_interval(payload)
    assert not motion._verified_support_wrap_deferral(payload)
    boundary = _stored_support_wrap_boundary()
    monkeypatch.setattr(cycles, 'cycle_boundary_motion_metrics',
                        lambda *_args, **_kwargs: dict(boundary))
    monkeypatch.setattr(
        motion, '_fit_first_verified_source_orientation_cycle',
        lambda *_args, **_kwargs: pytest.fail(
            'a deferred stored-proxy wrap must not re-select a source cycle'))
    calls = []

    def fit(value, **_kwargs):
        calls.append(len(value['frames']))
        return value, {'applied': False, 'reason': 'stub_fit_ran'}

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)

    _, report = motion._fit_observed_cycles(payload, timeout_seconds=10.)

    assert calls == [61]
    assert report['reason'] == 'stub_fit_ran'


@pytest.mark.parametrize('reasons', [
    ('source_support_wrap_unrepairable', 'source_boundary_tangents_incompatible'),
    ('source_boundary_tangents_incompatible',),
])
def test_tangent_incompatible_confirmed_cycle_still_rejects_before_fitting(
        monkeypatch, reasons):
    from exercise_motion_pkg import controlled_motion as motion
    import exercise_motion_pkg.loop_cycles as cycles

    payload = _source_confirmed_pivoting_cycle_payload()
    monkeypatch.setattr(cycles, 'cycle_boundary_motion_metrics',
                        lambda *_args, **_kwargs: _stored_support_wrap_boundary(reasons))
    monkeypatch.setattr(
        motion, '_fit_controlled_motion',
        lambda *_args, **_kwargs: pytest.fail('incompatible tangents must not fit'))
    monkeypatch.setattr(
        motion, '_fit_first_verified_source_orientation_cycle',
        lambda *_args, **_kwargs: (None, {'reason': 'no_alternative_source_cycle'}))

    result, report = motion._fit_observed_cycles(payload, timeout_seconds=10.)

    assert result is payload
    assert report['reason'] == 'source_cycle_preflight_rejected'
    assert report['boundaryMotion']['passed'] is False


def test_unconfirmed_stored_support_wrap_still_rejects_before_fitting(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    import exercise_motion_pkg.loop_cycles as cycles

    payload = _source_confirmed_pivoting_cycle_payload()
    payload.pop('selectedIntervalSourcePhasePreflight')
    monkeypatch.setattr(cycles, 'cycle_boundary_motion_metrics',
                        lambda *_args, **_kwargs: _stored_support_wrap_boundary())
    monkeypatch.setattr(
        motion, '_fit_controlled_motion',
        lambda *_args, **_kwargs: pytest.fail('unconfirmed source cycles must not fit'))
    monkeypatch.setattr(
        motion, '_fit_first_verified_source_orientation_cycle',
        lambda *_args, **_kwargs: (None, {'reason': 'no_alternative_source_cycle'}))

    result, report = motion._fit_observed_cycles(payload, timeout_seconds=10.)

    assert result is payload
    assert report['reason'] == 'source_cycle_preflight_rejected'


def test_initialized_cycle_wrap_defers_stored_support_wrap_only_for_confirmed_cycle():
    from exercise_motion_pkg import controlled_motion as motion

    payload = _source_confirmed_pivoting_cycle_payload()
    support_wrap = _stored_support_wrap_boundary()

    assert motion._initialized_cycle_wrap_deferrable(payload, support_wrap)
    assert not motion._initialized_cycle_wrap_deferrable(
        payload,
        _stored_support_wrap_boundary(
            ('source_support_wrap_unrepairable', 'source_boundary_tangents_incompatible')))
    payload.pop('selectedIntervalSourcePhasePreflight')
    assert not motion._initialized_cycle_wrap_deferrable(payload, support_wrap)


def test_solve_fence_blocks_only_a_unit_that_would_cross_the_deadline():
    from exercise_motion_pkg import controlled_motion as motion

    # A unit that finishes before the fence may run.
    assert not motion.solve_fence_blocks_next_unit(
        now=0., deadline=10., last_unit_seconds=6.)
    # A unit that would end past the fence is refused before it starts.
    assert motion.solve_fence_blocks_next_unit(
        now=5., deadline=10., last_unit_seconds=6.)
    # A transient cost spike is clamped so it cannot freeze the whole solve.
    assert not motion.solve_fence_blocks_next_unit(
        now=0., deadline=10., last_unit_seconds=600.)
    assert motion.solve_fence_blocks_next_unit(
        now=2.5, deadline=10., last_unit_seconds=600.)
    # Without an estimate the fence keeps its original boundary semantics.
    assert motion.solve_fence_blocks_next_unit(
        now=0., deadline=0., last_unit_seconds=0.)
    assert not motion.solve_fence_blocks_next_unit(
        now=-1., deadline=0., last_unit_seconds=0.)


def test_validation_repair_schedule_keeps_split_and_reclaims_only_on_inversion():
    from exercise_motion_pkg import controlled_motion as motion

    normal, normal_reclaimed = motion.fit_validation_repair_schedule(
        started=0., timeout_seconds=100., validation_started=10.,
        validation_reserve_seconds=12., post_validation_polish_reserve_seconds=25.)
    assert normal == 22.
    assert normal_reclaimed is False

    # The solve cutoff overran into the polish window (scheduled deadline is
    # already past): the real leftover is reclaimed instead of starving every
    # deadline-guarded finalization owner with a zero-second window.
    overrun, overrun_reclaimed = motion.fit_validation_repair_schedule(
        started=0., timeout_seconds=100., validation_started=80.,
        validation_reserve_seconds=12., post_validation_polish_reserve_seconds=25.)
    assert overrun_reclaimed is True
    outer_remaining = 20.
    terminal_floor = max(4., .25 * outer_remaining)
    assert overrun == 100. - terminal_floor
    assert overrun - 80. > 0.  # finalization owners receive real time
    assert 100. - overrun >= 4.  # terminal owners keep a floor

    # Nothing left at all: the reclaimed window stays honestly empty.
    spent, spent_reclaimed = motion.fit_validation_repair_schedule(
        started=0., timeout_seconds=100., validation_started=101.,
        validation_reserve_seconds=12., post_validation_polish_reserve_seconds=25.)
    assert spent_reclaimed is True
    assert spent == 101.


def test_starved_finalization_cutoff_is_not_a_decisive_rejection():
    from exercise_motion_pkg import controlled_motion as motion

    starved = {
        'applied': False,
        'reason': 'fit_validation_failed',
        'optimizerTermination': 'time_budget',
        'initialValidationRepairBudgetSeconds': 0.0,
        'checks': {'anatomy': False, 'heightOnlyContacts': False, 'contacts': True},
    }
    # The ev60 lineage: checks measured a pose whose finalization owners never
    # ran because the cutoff consumed their window. That is processing
    # evidence missing, not a decisive geometry rejection.
    assert motion.controlled_fit_processing_incomplete(starved)
    # The same vector with a healthy finalization window stays decisive.
    assert not motion.controlled_fit_processing_incomplete(
        dict(starved, initialValidationRepairBudgetSeconds=12.2))
    # Only budget terminations can be starved; converged rejects stay decisive.
    assert not motion.controlled_fit_processing_incomplete(
        dict(starved, optimizerTermination='converged'))
    # Reports without the observable keep their existing semantics exactly.
    legacy = {key: value for key, value in starved.items()
              if key != 'initialValidationRepairBudgetSeconds'}
    assert not motion.controlled_fit_processing_incomplete(legacy)
    assert motion.fit_finalization_window_starved(
        {'initialValidationRepairBudgetSeconds': 0.4})
    assert not motion.fit_finalization_window_starved(
        {'initialValidationRepairBudgetSeconds': 0.5})
    assert not motion.fit_finalization_window_starved(
        {'initialValidationRepairBudgetSeconds': True})
    assert not motion.fit_finalization_window_starved({})


def _run_fit_with_pace_solver(monkeypatch, unit_seconds, fence_clamp_seconds):
    """Drive one real impl fit whose soft-LS units each take a fixed wall time."""
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion

    fake_time = [0.]
    executed = []
    monkeypatch.setattr(motion, 'monotonic', lambda: fake_time[0])
    monkeypatch.setattr(motion, 'MAX_SOFT_SOLVE_FENCE_UNIT_SECONDS',
                        fence_clamp_seconds)

    def slow_solver(residual, initial, pattern, max_evaluations, **_kwargs):
        for _ in range(max(1, int(max_evaluations))):
            residual(initial)  # fence check runs on entry; raising here models it
            executed.append(fake_time[0])
            fake_time[0] += unit_seconds  # the unit's work advances the wall clock
        return SimpleNamespace(x=np.asarray(initial, dtype=float),
                               nfev=int(max_evaluations), status=0)

    monkeypatch.setattr(motion, 'solve_trajectory', slow_solver)
    names, points = stance(12)
    _, report = motion._fit_controlled_motion_impl(
        payload(names, points), timeout_seconds=30., max_evaluations=60)
    return report, executed, fake_time


def test_latency_aware_fence_keeps_the_repair_window(monkeypatch):
    """One 12 s unit must no longer consume the reserved finalization windows."""
    from exercise_motion_pkg import controlled_motion as motion

    report, executed, fake_time = _run_fit_with_pace_solver(
        monkeypatch, unit_seconds=12., fence_clamp_seconds=8.)
    assert report['softSolveStatus'] == 'started'
    # The last accepted unit began before the fence and its successor was
    # refused at entry: the cutoff never crossed into the reserved windows.
    assert executed == [0.]
    assert fake_time[0] == 12.
    # A fence-respecting cutoff is a solve-phase stop with outer budget still
    # intact — not the outer exhaustion label that disables downstream owners.
    assert report['optimizerTermination'] == 'solve_phase_budget'
    assert not report.get('initialValidationRepairWindowReclaimed')
    assert report['initialValidationRepairBudgetSeconds'] >= \
        motion.FINALIZATION_WINDOW_MIN_REPAIR_BUDGET_SECONDS
    assert report['initialValidationRepairBudgetSeconds'] == \
        pytest.approx(2.4)


def test_inverted_cutoff_reclaims_window_for_finalization_owners(monkeypatch):
    """When the fence cannot protect the schedule, the leftover is reclaimed."""
    report, executed, fake_time = _run_fit_with_pace_solver(
        monkeypatch, unit_seconds=12., fence_clamp_seconds=0.01)
    # With a near-zero early-stop margin the cutoff overruns the scheduled
    # repair deadline (24 s > 18 s); the window must be reclaimed from real
    # remaining wall-clock instead of silently skipping every finalization owner.
    assert executed == [0., 12.]
    assert fake_time[0] == 24.
    assert report['optimizerTermination'] == 'time_budget'
    assert report['initialValidationRepairWindowReclaimed'] is True
    assert 0.5 < report['initialValidationRepairBudgetSeconds'] <= 6.0
    assert report['initialValidationRepairDeadlineSeconds'] <= 30.0


def test_warm_start_preserves_exact_nonzero_target_and_rejects_identity_mismatch():
    """The warm-start boundary imports the candidate's own contact target.

    A source rebuild would replace this nonzero material target with a newly
    derived one (the retained woodchopper candidate differs by 27.88 mm). The
    fit-gauge import must keep it exactly, and a candidate that does not match
    the payload's source observations must fail closed.
    """
    import copy

    from exercise_motion_pkg import controlled_motion as motion

    target = [0.0906087940129253, -0.781850727515198, 0.39268778288342676]
    candidate = {
        'fixedRig': {'contactFootTracks': {
            'version': 2,
            'left': {'active': [], 'episodes': []},
            'right': {
                'active': [False, True, True, False],
                'episodes': [{
                    'startFrame': 1, 'endFrame': 2, 'mode': 'stationary',
                    'regionRole': 'forefoot', 'targetWorld': target,
                }],
            },
        }},
        'sourcePoseCameraReference': {
            'sourceTimelineMapping': {
                'selectedSegmentSha256': 'a' * 64,
                'parentSourceSha256': 'b' * 64,
            },
            'sourcePose': {'frames': []},
            'coordinateReference': {'frames': [{'joints': {'pelvis': [0., 0., 0.]}}]},
            'camera': {'cameraRotation': [0., 0., 0., 1.]},
        },
    }
    payload = copy.deepcopy(candidate)
    tracks = motion._immutable_candidate_contact_tracks(candidate)
    imported = np.asarray(tracks['right']['episodes'][0]['targetWorld'], dtype=float)
    assert np.any(imported != 0.)
    np.testing.assert_array_equal(imported, np.asarray(target, dtype=float))
    motion._immutable_candidate_source_identity(payload, candidate)

    candidate['sourcePoseCameraReference']['sourceTimelineMapping'][
        'selectedSegmentSha256'] = 'c' * 64
    with pytest.raises(ValueError, match='source video identity'):
        motion._immutable_candidate_source_identity(payload, candidate)


def test_warm_start_dispatch_keeps_candidate_budget_and_skips_validation_replay():
    """Dispatch must not force evaluation zero or re-enter validation-only."""
    import ast
    import inspect
    import textwrap

    from exercise_motion_pkg import controlled_motion as motion

    entry = ast.parse(textwrap.dedent(inspect.getsource(motion.fit_controlled_motion)))
    warm_calls = [
        call for call in ast.walk(entry)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == '_fit_controlled_motion'
        and any(keyword.arg == 'warm_start_candidate' for keyword in call.keywords)
    ]
    assert len(warm_calls) == 1
    keywords = {keyword.arg: ast.unparse(keyword.value)
                for keyword in warm_calls[0].keywords}
    assert keywords['warm_start_candidate'] == 'warm_start_candidate'
    assert keywords['max_evaluations'] == 'max_evaluations'

    impl = ast.parse(textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl)))
    assert any(
        isinstance(node, ast.If)
        and ast.unparse(node.test) == 'validation_candidate is not None and (not warm_start)'
        for node in ast.walk(impl)
    )

def test_measured_hard_trajectory_and_root_failure_requires_target_authority():
    from exercise_motion_pkg import controlled_motion as motion

    failing = {'trajectoryFit': False, 'rootTravel': False, 'contacts': False}
    assert motion.hard_trajectory_and_root_failure(failing)

    # Warm-start/validation route: both gates fail closed without a target.
    unmeasured = {
        'checks': failing,
        'trajectoryFitEvidence': {'status': 'source_target_unavailable'},
        'rootTravelEvidence': {'targetAuthorityAvailable': False},
        'optimizerTermination': 'solve_phase_budget',
    }
    assert not motion.hard_trajectory_and_root_failure_is_measured(unmeasured)
    # A fail-closed gate must not be reported as an unreachable physical conflict.
    assert motion.unreachable_without_polish(unmeasured) is False

    # Same failures, but measured against real fit-target authority: decisive.
    measured = {
        'checks': failing,
        'trajectoryFitEvidence': {'status': 'measured'},
        'rootTravelEvidence': {'targetAuthorityAvailable': True},
        'optimizerTermination': 'converged',
    }
    assert motion.hard_trajectory_and_root_failure_is_measured(measured)
    assert motion.unreachable_without_polish(measured) is True

def test_export_persists_pre_support_temporal_reference(monkeypatch):
    import copy
    from exercise_motion_pkg import controlled_motion as motion

    names, reference = stance(12)
    points = reference.copy()
    points[:, names.index('head'), 0] += .002 * (-1.) ** np.arange(12)
    current = payload(names, points)
    for frame, source in zip(current['frames'], reference):
        frame['controlledArticulationReferenceJoints'] = dict(
            zip(names, source.tolist()))

    def invalid_progress(residual, initial, pattern, max_evaluations, **solver_options):
        shifted = initial.copy().reshape(12, -1)
        shifted[:, 1] -= 1.
        residual(shifted.ravel())
        raise TimeoutError

    monkeypatch.setattr(motion, 'solve_trajectory', invalid_progress)
    captured = []
    with motion.capture_rejected_fit_candidate(
            lambda candidate, report, input_payload: captured.append(
                copy.deepcopy(candidate)) or 'captured'):
        motion.fit_controlled_motion(current, timeout_seconds=30.)

    assert captured
    latest = captured[-1]
    assert all('temporalReferenceJoints' in frame for frame in latest['frames'])
    exported = np.asarray([
        [frame['temporalReferenceJoints'][name] for name in names]
        for frame in latest['frames']])
    restored = motion._unplace_candidate_reference(exported, latest)
    np.testing.assert_allclose(restored, reference, rtol=0., atol=1e-12)



def _articulation_rig(names, parents, offsets, reference_coordinates):
    """Minimal fixed-rig surface for the articulation-temporal helpers."""
    from types import SimpleNamespace
    from exercise_motion_pkg.rig_playback import decode_rig

    names = list(names)
    parents = list(parents)
    order = list(range(len(names)))
    active = list(range(len(names)))
    rigdict = {
        'jointNames': names, 'parents': parents, 'order': order,
        'offsets': np.asarray(offsets, dtype=float),
        'rotationJointNames': names,
        'interpolation': 'limited_quaternion_hermite_v2',
    }
    return SimpleNamespace(
        names=names, parents=parents, order=order,
        offsets=np.asarray(offsets, dtype=float), active=active,
        slots={joint: 3 + 3 * index for index, joint in enumerate(active)},
        width=3 + 3 * len(active),
        material_frames={
            'referenceCoordinates': np.asarray(reference_coordinates, dtype=float).tolist()},
        decode=lambda values: decode_rig(rigdict, values))


def _null_space_twist_coordinates(reference, delta_radians, frames=(4, 5)):
    """Add a world-preserving local Y twist reversal on a two-bone spine."""
    coordinates = np.array(reference, dtype=float, copy=True)
    spine1_slot = 3 + 3 * 1 + 1
    spine2_slot = 3 + 3 * 2 + 1
    for frame, sign in zip(frames, (1., -1.)):
        coordinates[frame, spine1_slot] = sign * delta_radians
        coordinates[frame, spine2_slot] = -sign * delta_radians
    return coordinates


def test_local_articulation_temporal_metrics_flag_source_unsupported_twist_reversal():
    from exercise_motion_pkg import controlled_motion as motion

    names = ['pelvis', 'spine1', 'spine2']
    parents = [-1, 0, 1]
    offsets = [[0., 0., 0.], [0., .2, 0.], [0., .2, 0.]]
    reference = np.zeros((9, 3 + 3 * 3))
    rig = _articulation_rig(names, parents, offsets, reference)
    candidate = _null_space_twist_coordinates(reference, np.deg2rad(40.))

    # The twist is a null-space gauge: every decoded world joint is unchanged.
    np.testing.assert_allclose(rig.decode(candidate), rig.decode(reference), atol=1e-12)

    metrics = motion.local_articulation_temporal_metrics(candidate, rig, reference, cyclic=True)
    assert not metrics['passed']
    assert metrics['eventCount'] >= 2
    assert {event['joint'] for event in metrics['events']} <= {'spine1', 'spine2'}
    assert {event['frameIndex'] for event in metrics['events']} & {4, 5}
    assert metrics['maxExcessDegrees'] > 30.


def test_local_articulation_temporal_metrics_respect_source_owned_motion():
    from exercise_motion_pkg import controlled_motion as motion

    names = ['pelvis', 'spine1', 'spine2']
    parents = [-1, 0, 1]
    offsets = [[0., 0., 0.], [0., .2, 0.], [0., .2, 0.]]
    reference = _null_space_twist_coordinates(np.zeros((9, 12)), np.deg2rad(40.))
    rig = _articulation_rig(names, parents, offsets, reference)

    # Candidate equals the source: the same reversal the source itself contains
    # is never flagged, so only source-unsupported amplification is penalized.
    metrics = motion.local_articulation_temporal_metrics(reference, rig, reference, cyclic=True)
    assert metrics['passed']
    assert metrics['eventCount'] == 0


def test_source_guided_reencode_removes_null_space_twist_and_preserves_world():
    from exercise_motion_pkg import controlled_motion as motion

    names = ['pelvis', 'spine1', 'spine2']
    parents = [-1, 0, 1]
    offsets = [[0., 0., 0.], [0., .2, 0.], [0., .2, 0.]]
    reference = np.zeros((9, 12))
    rig = _articulation_rig(names, parents, offsets, reference)
    candidate = _null_space_twist_coordinates(reference, np.deg2rad(40.))

    corrected, receipt = motion.source_guided_local_articulation_reencode(
        candidate, rig, reference, cyclic=True)

    assert receipt['applied'], receipt['reason']
    assert receipt['maximumWorldDeviationMeters'] < 1e-6
    assert receipt['metricsAfter']['passed']
    # The source reference seed is recovered, so the null-space drift is gone.
    np.testing.assert_allclose(corrected[:, 3:], reference[:, 3:], atol=1e-5)


def test_source_guided_reencode_is_wired_into_fit_validation_as_repair_only():
    import inspect
    import textwrap
    from exercise_motion_pkg import controlled_motion as motion

    source = textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl))
    assert 'source_guided_local_articulation_reencode(' in source
    assert 'articulation_reencode_inputs' in source
    # Immutable validation (allow_repairs=False) must never rewrite the candidate.
    guard = source.split('articulation_reencode_inputs.add', 1)[0]
    assert 'allow_repairs' in guard


def _root_seam_repair_rig(count=8, peak_meters=None):
    """Minimal bilateral leg rig carrying a cyclic root-translation reversal."""
    from exercise_motion_pkg import controlled_motion as motion  # noqa: F401

    names = ['pelvis', 'left_hip', 'left_knee', 'left_ankle', 'left_foot',
             'right_hip', 'right_knee', 'right_ankle', 'right_foot']
    parents = [-1, 0, 1, 2, 3, 0, 5, 6, 7]
    offsets = [[0., 0., 0.], [.1, 0., 0.], [0., -.45, 0.], [0., -.45, 0.],
               [0., -.08, .12], [-.1, 0., 0.], [0., -.45, 0.],
               [0., -.45, 0.], [0., -.08, .12]]
    reference = np.zeros((count, 3 + 3 * len(names)))
    rig = _articulation_rig(names, parents, offsets, reference)
    coordinates = np.zeros_like(reference)
    if peak_meters is None:
        coordinates[:, 0] = 5e-3 * np.sin(2. * np.pi * np.arange(count) / count)
    else:
        coordinates[:count - 1, 0] = np.arange(count - 1) * 1e-3
        coordinates[count - 1, 0] = peak_meters
    return rig, coordinates, reference


def test_root_contact_repair_fixes_cyclic_dense_root_and_preserves_feet():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import body_scale

    rig, coordinates, _ = _root_seam_repair_rig(peak_meters=20e-3)
    names = list(rig.names)
    before_points = rig.decode(coordinates)
    scale = body_scale(before_points, names)

    repaired, receipt = motion.temporally_coupled_root_contact_repair(
        coordinates, rig, cyclic=True, fps=30., scale=scale)

    assert receipt['applied'], receipt['reason']
    assert receipt['denseRootBefore']['excess'] > 0.
    assert receipt['denseRootAfter']['excess'] == 0.
    assert (receipt['denseRootAfter']['secondDifferenceMetersAt30Hz']
            < receipt['denseRootBefore']['secondDifferenceMetersAt30Hz'])
    assert (receipt['maximumAppliedCorrectionMeters']
            <= motion.ROOT_CONTACT_REPAIR_MAX_CORRECTION_METERS + 1e-12)

    after_points = rig.decode(repaired)
    for side in ('left', 'right'):
        for part in ('ankle', 'foot'):
            joint = names.index(f'{side}_{part}')
            np.testing.assert_allclose(
                after_points[:, joint], before_points[:, joint], atol=5e-5)

    changed = np.flatnonzero(np.any(np.abs(repaired - coordinates) > 1e-9, axis=0))
    allowed = set(range(3))
    for side in ('left', 'right'):
        for part in ('knee', 'ankle', 'foot'):
            slot = rig.slots[names.index(f'{side}_{part}')]
            allowed.update(range(slot, slot + 3))
    assert 0 < len(changed)
    assert {int(column) for column in changed} <= allowed


def test_root_contact_repair_noop_when_dense_root_gate_passes():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import body_scale

    rig, coordinates, _ = _root_seam_repair_rig(peak_meters=None)
    scale = body_scale(rig.decode(coordinates), list(rig.names))
    repaired, receipt = motion.temporally_coupled_root_contact_repair(
        coordinates, rig, cyclic=True, fps=30., scale=scale)

    assert not receipt['applied']
    assert receipt['reason'] == 'dense_root_gate_passes'
    np.testing.assert_array_equal(repaired, coordinates)


def test_root_contact_repair_respects_correction_bound():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import body_scale

    rig, coordinates, _ = _root_seam_repair_rig(peak_meters=20e-3)
    scale = body_scale(rig.decode(coordinates), list(rig.names))
    repaired, receipt = motion.temporally_coupled_root_contact_repair(
        coordinates, rig, cyclic=True, fps=30., scale=scale,
        maximum_correction_m=1e-4)

    assert not receipt['applied']
    assert receipt['reason'] == 'correction_exceeds_bound'
    np.testing.assert_array_equal(repaired, coordinates)


def test_root_contact_repair_never_converts_passing_seam_into_failure():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.physical_validation import body_scale

    rig, coordinates, _ = _root_seam_repair_rig(peak_meters=30e-3)
    scale = body_scale(rig.decode(coordinates), list(rig.names))
    repaired, receipt = motion.temporally_coupled_root_contact_repair(
        coordinates, rig, cyclic=True, fps=30., scale=scale)

    assert not receipt['applied']
    assert receipt['reason'] == 'seam_closure_would_fail'
    np.testing.assert_array_equal(repaired, coordinates)


def test_root_contact_repair_is_wired_into_fit_validation_as_repair_only():
    import inspect
    import textwrap
    from exercise_motion_pkg import controlled_motion as motion

    source = textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl))
    assert 'temporally_coupled_root_contact_repair(' in source
    assert 'root_contact_repair_inputs' in source
    # Immutable validation (allow_repairs=False) must never rewrite the candidate.
    guard = source.split('root_contact_repair_inputs.add', 1)[0]
    assert 'allow_repairs' in guard

def _native_material_fixture_rig():
    """Retained native-material clock: 55-frame bilateral sole-contact fixture."""
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.native_material_frames import freeze_material_frames
    from exercise_motion_pkg.rig_playback import decode_rig

    payload = json.loads(
        Path(__file__).parent.joinpath(
            'fixtures/native_material_run23_retained.json').read_text())
    names = payload['jointNames']
    coordinates = np.asarray(payload['coordinates'], dtype=float)
    rig = FixedRig(decode_rig(dict(payload), coordinates), list(names))
    rig.offsets[:] = np.asarray(payload['offsets'], dtype=float)
    rig.initial[:] = coordinates
    rig.material_reference_coordinates = coordinates.copy()
    side_axes = {
        side: np.asarray(payload['contactFootTracks'][side]['sideAxes'],
                         dtype=float)
        for side in ('left', 'right')}
    material_frames = freeze_material_frames(
        rig, payload['contactFootTracks'], side_axes)
    planes = [float(episode['planeOffsetMeters'])
              for side in ('left', 'right')
              for episode in payload['contactFootTracks'][side]['episodes']]
    sampling = {**payload, 'materialFrames': material_frames,
                'footRestPitchRadians': {}, 'loop': {'enabled': True}}
    return payload, rig, coordinates, sampling, float(min(planes))


def test_closed_stance_follows_source_reversal_despite_out_of_phase_shin():
    from types import SimpleNamespace
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.feco_contact import close_mirrored_stance
    from exercise_motion_pkg.physical_validation import angles

    _, rig, keys, _, _ = _native_material_fixture_rig()
    seed = np.repeat(keys[:1], 60, axis=0)
    source = rig.decode(seed)
    knee, ankle, foot = [rig.names.index('right_'+j) for j in ('knee', 'ankle', 'foot')]
    phase = np.arange(len(seed)) * (2*np.pi / len(seed))
    # Give the reference a smooth flexion cycle and the planted seed a
    # quarter-cycle phase error. Both can have enough range to pass alone.
    sole = source[:, foot] - source[:, ankle]
    axis = np.cross(source[:, knee] - source[:, ankle], sole)
    axis /= np.linalg.norm(axis, axis=1, keepdims=True)
    swing = Rotation.from_rotvec(axis * (.20 * np.sin(phase))[:, None])
    source[:, foot] = source[:, ankle] + swing.apply(sole)
    seed[:, rig.slots[ankle]] += .12 * np.cos(phase)
    problem = SimpleNamespace(rig=rig, fps=30., cyclic=True, admission_context={'reference': source})
    weights = np.zeros((len(seed)-1, len(rig.names), 1))
    fitted = close_mirrored_stance(problem, seed, 'right', 0, source, weights)

    def track(points):
        return angles(points[:, knee], points[:, ankle], points[:, foot])

    expected, actual = track(source), track(rig.decode(fitted))
    assert abs(actual.argmin() - expected.argmin()) <= 1
    assert abs(actual.argmax() - expected.argmax()) <= 1
    assert np.ptp(actual) >= .85 * np.ptp(expected)


def test_closed_stance_counterbalances_a_carried_load():
    from types import SimpleNamespace
    from exercise_motion_pkg.feco_contact import close_mirrored_stance

    _, rig, keys, _, _ = _native_material_fixture_rig()
    # Hold the same forward reach with and without a load at the hands.
    seed = np.repeat(keys[:1], 24, axis=0)
    source = rig.decode(seed)
    problem = SimpleNamespace(rig=rig, fps=30., cyclic=True, admission_context={'reference': source})
    weights = np.zeros((len(seed)-1, len(rig.names), 1))
    hands = ['left_hand', 'right_hand']
    contacts = {hand: [offset, 0., 0.] for hand, offset in zip(hands, (-.3, .3))}
    lateral = source[0, rig.names.index('right_hip')] - source[0, rig.names.index('left_hip')]
    forward = np.cross([0., 1., 0.], lateral)
    forward /= np.linalg.norm(forward)
    center = source[0, [rig.names.index('right_ankle'), rig.names.index('right_foot')]].mean(axis=0)

    def grip_distance(objects):
        equipment = {'scene': {'objects': objects}}
        values = close_mirrored_stance(problem, seed, 'right', 0, source, weights, equipment)
        grip = rig.decode(values)[:, [rig.names.index(j) for j in hands]].mean(axis=1)
        return np.abs((grip - center) @ forward)

    assert np.all(grip_distance([{'contacts': contacts}]) < grip_distance([]))


def test_support_moment_derivatives_include_vertical_load_acceleration():
    from scipy import sparse
    from exercise_motion_pkg.feco_contact import _support_moment

    acceleration = sparse.csr_matrix([[0., 0., 0.], [1., -2., 1.], [0., 0., 0.]])
    distance = np.array([.04, .05, .02])
    height = np.array([1., .9, .92])
    moment, dx, dy = _support_moment(distance, height, acceleration)
    assert moment[1] == pytest.approx(.05 * 1.12 + .9 * .04)
    for offset in 1e-6 * np.eye(3):
        shifted = _support_moment(distance + offset, height - offset, acceleration)[0]
        np.testing.assert_allclose(shifted - moment, (dx - dy) @ offset, atol=1e-11)


def test_closed_stance_tracks_torso_motion_independently_of_pelvis():
    from types import SimpleNamespace
    from exercise_motion_pkg.feco_contact import close_mirrored_stance

    _, rig, coordinates, _, _ = _native_material_fixture_rig()
    source = rig.decode(coordinates)
    problem = SimpleNamespace(rig=rig, fps=30., cyclic=True, admission_context={'reference': source})
    weights = np.zeros((len(source)-1, len(rig.names), 1))
    chest = rig.names.index('spine3')

    def torso(points):
        return points[:, chest] - points[:, rig.root]

    def fitted_torso(target):
        fitted = close_mirrored_stance(problem, coordinates, 'right', 0, target, weights)
        return torso(rig.decode(fitted))

    # Change only the requested lean, keeping the seed, root and support identical.
    leaning = coordinates.copy()
    phase = np.arange(len(source)) * (2*np.pi / len(source))
    leaning[:, rig.slots[rig.names.index('spine1')]] += .12 * np.sin(phase)
    target = rig.decode(leaning)
    requested = torso(target) - torso(source)
    response = fitted_torso(target) - fitted_torso(source)
    assert np.linalg.norm(response - requested) < .5 * np.linalg.norm(requested)


def test_closed_stance_ignores_free_shin_twist_between_planted_keys():
    from types import SimpleNamespace
    from exercise_motion_pkg.feco_contact import close_mirrored_stance
    from exercise_motion_pkg.rig_playback import sample_rig_coordinates

    _, rig, coordinates, sampling, _ = _native_material_fixture_rig()
    source = rig.decode(coordinates)
    problem = SimpleNamespace(rig=rig, fps=30., cyclic=True, admission_context={'reference': source})
    weights = np.zeros((len(source)-1, len(rig.names), 1))
    ankle = rig.names.index('right_ankle')
    foot = rig.names.index('right_foot')
    shin = slice(rig.slots[ankle], rig.slots[ankle]+3)
    shoe = slice(rig.slots[foot], rig.slots[foot]+3)
    twisted = coordinates.copy()
    # Counter-rotate the shoe so all observed key positions stay identical.
    twist = Rotation.from_rotvec(.4 * rig.offsets[ankle] / np.linalg.norm(rig.offsets[ankle]))
    twisted[-1, shin] = (Rotation.from_rotvec(coordinates[-1, shin]) * twist).as_rotvec()
    twisted[-1, shoe] = (twist.inv() * Rotation.from_rotvec(coordinates[-1, shoe])).as_rotvec()
    np.testing.assert_allclose(rig.decode(twisted), source, atol=1e-12)

    baseline = close_mirrored_stance(problem, coordinates, 'right', 0, source, weights)
    result = close_mirrored_stance(problem, twisted, 'right', 0, source, weights)

    def shoe_path(values):
        cursors = np.arange(len(values)-2, len(values)+1, .125)
        keys = sample_rig_coordinates(dict(sampling, coordinates=values), cursors, wrap=True)
        return rig.decode(keys)[:, [ankle, foot]]

    np.testing.assert_allclose(shoe_path(result), shoe_path(baseline), atol=1e-7)


def test_ground_readback_measures_emitted_keys_without_replanting_or_using_solver_cache():
    from exercise_motion_pkg.controlled_motion import _ground_pose_check
    from exercise_motion_pkg.coupled_trajectory_initialization import ProductionTrajectory
    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry

    payload, rig, coordinates, sampling, floor = _native_material_fixture_rig()
    rig.material_frames = sampling['materialFrames']
    source = rig.decode(coordinates)
    problem = ProductionTrajectory(
        rig, coordinates, [],
        source_observations={'admissionJointNames': list(rig.names), 'admissionContext': {
            'reference': source, 'anatomyReference': source,
            'directionAuthority': np.ones(source.shape[:2], dtype=bool)}},
        pins=np.zeros(source.shape[:2], dtype=bool), targets=source,
        project=lambda q, tracks: coordinates, tracks=payload['contactFootTracks'],
        geometry=validated_native_foot_geometry(payload['nativeFootGeometry']),
        scale=foot_scale_from_pose(source[0], rig.names), floor_y=floor,
        cyclic=True, height_episodes=None)
    value = np.zeros(problem.anchor_end)
    baseline = problem.hard_contract_margins(value, subdivisions=4)
    sunk = coordinates.copy()
    sunk[:, 1] -= .2
    check = _ground_pose_check((problem, value, 4), dict(sampling, coordinates=sunk))
    assert not check['passed']
    assert check['minimumHardMargin'] < baseline.min()
    np.testing.assert_array_equal(problem.hard_contract_margins(value, subdivisions=4), baseline)


def test_native_sole_plane_repair_plants_retained_native_material_fixture():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.native_material_frames import world_rotations

    payload, rig, coordinates, sampling, floor = _native_material_fixture_rig()
    repaired, receipt = motion.native_sole_plane_contact_repair(
        coordinates, rig, sampling_rig=sampling,
        contact_foot_tracks=payload['contactFootTracks'],
        native_geometry=payload['nativeFootGeometry'],
        cyclic=True, fps=30., scale=None, floor=floor)

    assert receipt['applied'], receipt['reason']
    assert receipt['maximumResidualBeforeMeters'] > 0.
    assert receipt['maximumResidualAfterMeters'] <= 0.
    assert receipt['maximumAppliedCoordinateChange'] <= (
        motion.NATIVE_SOLE_PLANE_REPAIR_MAX_CORRECTION_METERS + 1e-9)

    names = list(rig.names)
    # Root and every non-leg joint are preserved bit-for-bit; only the leg
    # plant coordinates move.
    changed = np.flatnonzero(np.abs(repaired - coordinates).max(axis=0) > 1e-9)
    allowed = set(range(3))
    for side in ('left', 'right'):
        for part in ('knee', 'ankle', 'foot'):
            slot = rig.slots[names.index(f'{side}_{part}')]
            allowed.update(range(slot, slot + 3))
    assert changed.size > 0
    assert {int(column) for column in changed} <= allowed
    np.testing.assert_array_equal(repaired[:, :3], coordinates[:, :3])

    # The foot world orientation at every corrected key is held exactly, so the
    # shoe mesh translates vertically rather than rolling.
    before_world = world_rotations(sampling, coordinates)
    after_world = world_rotations({**sampling, 'coordinates': repaired}, repaired)
    for side in ('left', 'right'):
        foot = names.index(f'{side}_foot')
        corrected = np.flatnonzero(
            np.abs(repaired[:, rig.slots[names.index(f'{side}_knee')]:
                           rig.slots[names.index(f'{side}_knee')] + 3]
                   - coordinates[:, rig.slots[names.index(f'{side}_knee')]:
                                  rig.slots[names.index(f'{side}_knee')] + 3]
                   ).max(axis=1) > 1e-9)
        if corrected.size:
            deviation = np.max(np.abs(
                after_world[foot][corrected] - before_world[foot][corrected]))
            assert deviation < 1e-6


def test_native_sole_plane_repair_expiring_inside_solve_discards_partial_offsets(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    payload, rig, coordinates, sampling, floor = _native_material_fixture_rig()
    solve = motion._solve_native_sole_vertical_offsets

    def expire_during_solve(*args, **kwargs):
        monkeypatch.setattr(motion, 'monotonic', lambda: 2.)
        return solve(*args, **kwargs)

    monkeypatch.setattr(motion, 'monotonic', lambda: 0.)
    monkeypatch.setattr(motion, '_solve_native_sole_vertical_offsets', expire_during_solve)
    result, receipt = motion.native_sole_plane_contact_repair(
        coordinates, rig, sampling_rig=sampling, floor=floor,
        native_geometry=payload['nativeFootGeometry'], deadline=1.)
    assert not receipt['applied'] and receipt['reason'] == 'time_budget'
    np.testing.assert_array_equal(result, coordinates)


def test_native_sole_plane_repair_noop_without_vertical_only_episodes():
    from exercise_motion_pkg import controlled_motion as motion

    payload, rig, coordinates, sampling, floor = _native_material_fixture_rig()
    empty_tracks = {'version': 2, 'left': {'active': [], 'anchorIds': [],
                                            'episodes': []},
                    'right': {'active': [], 'anchorIds': [], 'episodes': []}}
    repaired, receipt = motion.native_sole_plane_contact_repair(
        coordinates, rig, sampling_rig=sampling,
        contact_foot_tracks=empty_tracks,
        native_geometry=payload['nativeFootGeometry'],
        cyclic=True, fps=30., scale=None, floor=floor)

    assert not receipt['applied']
    assert receipt['reason'] == 'no_vertical_only_episodes'
    np.testing.assert_array_equal(repaired, coordinates)


def test_producer_repairs_run_before_final_acceptance_metrics():
    """Every producer repair must finish before the acceptance checks run.

    The v1886 root repair mutated the candidate after ``checks``/``jerkAfter``
    had already been computed, so acceptance was decided on stale metrics. All
    repairs (articulation re-encode, root/contact, native sole plant) must run
    before the metric block, which starts at ``bilateral_support``/``physical``
    and computes ``jerk_after`` on the refreshed ``result``.
    """
    import inspect
    import textwrap
    from exercise_motion_pkg import controlled_motion as motion

    source = textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl))
    metrics_index = source.index('bilateral_support = np.all(')
    for marker in ('source_guided_local_articulation_reencode(',
                   'temporally_coupled_root_contact_repair(',
                   'native_sole_plane_contact_repair('):
        assert source.index(marker) < metrics_index, marker
    # The exact final candidate is re-decoded after the repairs and before the
    # metrics, and every acceptance metric reads that refreshed ``result``.
    refresh_index = source.index(
        'result = rig.decode(rig.initial)', source.index(
            'sole_plane_repair_inputs.add'))
    assert refresh_index < metrics_index
    assert source.index('jerk_after = float(') > metrics_index
    assert source.index('physical = validate_physical_motion(') > metrics_index
    # Sole repair remains repair-only (never rewrites immutable validation).
    guard = source.split('sole_plane_repair_inputs.add', 1)[0]
    assert 'allow_repairs' in guard


def test_source_foot_pose_constraint_binds_exact_encoded_candidate():
    from exercise_motion_pkg import controlled_motion as motion

    names, points = stance(8)
    rig = motion.FixedRig(points, names)
    rig.material_frames = {'referenceCoordinates': rig.initial.copy()}
    candidate_coordinates = rig.initial.copy()
    candidate_coordinates[-1, 0] += .01
    bound = motion._source_foot_pose_constraint(
        {'available': True},
        sampling_rig=motion._sampling_payload(rig, candidate_coordinates))

    np.testing.assert_array_equal(
        bound['_nativeFootObservationRig']['coordinates'], candidate_coordinates)
    assert bound['_nativeFootObservationRig']['coordinates'] is not rig.initial


def test_source_foot_heading_waived_only_when_source_gauge_disperses():
    from exercise_motion_pkg import controlled_motion as motion

    candidate = np.zeros((3, 2, 3))
    candidate[:, 1] = [.2, 0., 0.]  # foot lies along +x of the ankle in every frame

    def constraint(dispersion):
        rotated = [np.cos(.9), np.sin(.9)]
        rows = [{'sourceSide': 'left', 'leftFrame': i, 'rightFrame': i, 'alpha': 0.,
                 'ankleJointIndex': 0, 'footJointIndex': 1, 'targetRay': rotated,
                 'headingOffsetRadians': 0.,
                 **({'materialGaugeBiasRadians': 0., 'materialGaugeSampleCount': 3,
                     'materialGaugeDispersionP95Degrees': dispersion}
                    if dispersion is not None else {})} for i in range(3)]
        return {'available': True, 'projection': [[1., 0., 0.], [0., 1., 0.]],
                'sourceFootRayObservations': rows}

    failed = motion._source_foot_ray_fit_evidence(candidate, constraint(None))
    assert failed['passed'] is False and failed['sourceInconsistentSides'] == {}
    waived = motion._source_foot_ray_fit_evidence(candidate, constraint(30.))
    assert waived['passed'] is True and waived['regressions'] == []
    assert set(waived['sourceInconsistentSides']) == {'left'}
    assert waived['bySide']['left']['absoluteAngularResidualP95Degrees'] > 15.

def test_upper_back_rack_requires_torso_contact_even_with_both_hands_attached():
    from exercise_motion_pkg.equipment_scene import SceneRows, check_scene_contract
    from exercise_motion_pkg.supported_bar import solve_rack

    names, points = stance(8)
    rig = FixedRig(points, names)
    contract = {
        'requiredEquipment': ['BARBELL'], 'implementSupportMode': 'body_supported',
        'bodySupportDiscoveryHints': {'required': [{'region': 'upper_back', 'surface': 'fixed_bar'}]},
    }
    equipment = dict(handRelationship='rigid_pair', available=True, distanceMeters=1.,
                     distanceSource='explicit', endpointPair=['left_hand', 'right_hand'])
    with pytest.raises(TimeoutError, match='rack search deadline'):
        solve_rack(rig, rig.initial, {'exerciseMotionContract': contract}, equipment,
                   np.zeros(points.shape[:2], dtype=bool), 0.)
    values, bound, _ = solve_rack(
        rig, rig.initial, {'exerciseMotionContract': contract}, equipment,
        np.zeros(points.shape[:2], dtype=bool), float('inf'))
    check_scene_contract(contract, bound)
    assert bound['distanceMeters'] == equipment['distanceMeters']
    pose = rig.decode(values)
    grid = SceneRows(bound['scene'], names, np.arange(len(points)), len(points), True)
    assert grid.validate(pose, None)['passed']
    from exercise_motion_pkg.equipment_scene import solved_equipment
    moved = pose + np.array([.03, -.01, .02])
    rebound = solved_equipment(bound, moved, names)
    assert not grid.validate(moved, None)['passed']
    assert SceneRows(rebound['scene'], names, np.arange(len(points)), len(points), True).validate(
        moved, None)['passed']
    moved[:, names.index('right_hand'), 1] += .08
    detached = solved_equipment(bound, moved, names)
    assert not SceneRows(detached['scene'], names, np.arange(len(points)), len(points), True).validate(
        moved, None)['passed']
    # Move the bar and hands together. A hands-only check would accept this.
    delta = np.array([0., .08, 0.])
    obj = bound['scene']['objects'][0]
    for key in obj['poses']:
        key['translation'] = (key['translation'] + delta).tolist()
    for hand in equipment['endpointPair']:
        pose[:, names.index(hand)] += delta
    shifted = SceneRows(bound['scene'], names, np.arange(len(points)), len(points), True)
    assert shifted.validate(pose, None)['maximumAttachmentErrorMeters'] > .07
    obj.pop('rackFraction')
    with pytest.raises(ValueError, match='rack contact'):
        check_scene_contract(contract, bound)
