import numpy as np
from scipy.sparse import csr_matrix

from exercise_motion_pkg.active_coupled_solve import (
    UnreachableCoupledPose, active_window_basis, bilateral_sole_constraints,
    dense_admission_margins, full_row_window_jacobian, solve_active_windows,
    solve_active_constraint_step,
)


def test_dense_coupled_margins_match_production_hinge_and_loop_owners():
    from test_joint_plant_initialization import _stance
    from exercise_motion_pkg.loop_seam import loop_motion_constraint_rows
    from exercise_motion_pkg.motion_placement import root_motion_quality
    from exercise_motion_pkg.physical_validation import body_scale, hinge_direction_events
    from exercise_motion_pkg.rig_playback import playback_reference_samples

    names, source = _stance(12)
    source[:, names.index('left_knee'), 2] += .15
    keys = source.copy()
    keys[3:7, names.index('left_knee'), 0] += .15
    keys[-1, names.index('pelvis'), 0] += .1
    cursors = np.arange(len(keys) * 4) / 4.
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int) % len(keys)
    alpha = (cursors - first)[:, None, None]
    dense = keys[first] * (1. - alpha) + keys[last] * alpha
    authority = np.ones(keys.shape[:2], dtype=bool)
    authority[5, names.index('left_knee')] = False
    reference, _ = playback_reference_samples(source, first, last, cursors - first, names)
    hinges = {}
    hinge_direction_events(dense, names, reference, fps=120.,
                           direction_authority=authority[first] & authority[last],
                           constraint_out=hinges)
    scale = body_scale(dense, names)
    temporal, _ = loop_motion_constraint_rows(keys, names, source, fps=30., scale=scale)
    repeated_root = np.concatenate((dense[:, names.index('pelvis')],) * 2)
    root = .05 * scale - np.linalg.norm(np.diff(repeated_root, n=2, axis=0), axis=-1) * 16.
    expected = np.concatenate([*(hinges[k] for k in sorted(hinges)), temporal.ravel(), root])
    actual = dense_admission_margins(
        keys, dense, cursors, names, source, fps=30.,
        direction_authority=authority, cyclic=True)
    assert hinges and temporal.size
    np.testing.assert_array_equal(actual, expected)
    wrong = {}
    hinge_direction_events(dense, names, reference, fps=120.,
                           direction_authority=authority[first] & authority[(first + 1) % len(keys)],
                           constraint_out=wrong)
    assert any(not np.array_equal(hinges[k], wrong[k]) for k in hinges)
    quality = root_motion_quality(repeated_root, 120., scale)
    assert set(np.flatnonzero(root < 0.) + 1) == set(quality['frames'])
    import pytest
    with pytest.raises(ValueError, match='clock or source reference'):
        dense_admission_margins(
            keys, dense, cursors + .01, names, source, fps=30.,
            direction_authority=authority, cyclic=True)


def test_shared_root_cannot_fix_one_sole_by_penetrating_the_other():
    def sole(q):
        left, right = .010 - q[0], .001 + q[0]
        return {
            'constraints': {'left': np.array([[left, 0.]]),
                            'right': np.array([[right, 0.]])},
            'metrics': {
                side: {'maximumPenetrationMeters': value,
                       'maximumSupportErrorMeters': 0.}
                for side, value in (('left', left), ('right', right))},
        }

    initial = np.zeros(1)
    kwargs = {'floor_limit': .002, 'contact_limit': .003}
    _, limits = bilateral_sole_constraints(sole(initial), 1., **kwargs)
    rows = lambda q: bilateral_sole_constraints(sole(q), 1., **kwargs)[0]
    result, receipt = solve_active_constraint_step(
        lambda q: q - .01, initial, np.ones((1, 1)), rows, limits)
    # A unilateral correction of .008 m would pass the left side while
    # penetrating the previously valid right side by 9 mm.
    assert rows(np.array([.008]))[2] > limits[2]
    assert not receipt['accepted']
    np.testing.assert_array_equal(result, initial)


def test_full_rows_include_small_sole_and_source_next_to_stiff_articulation():
    # Three independent criteria, with a stiffness gap like the retained fit.
    matrix = np.diag([6250., 1., 1.e6])
    target = np.array([.005, .002, .01])
    residual = lambda q: matrix @ (q - target)
    q = np.zeros(3)
    pattern = csr_matrix(matrix != 0.)
    basis = active_window_basis(pattern, residual(q), 1, 3)
    jac = full_row_window_jacobian(residual, q, basis)
    np.testing.assert_allclose(jac, matrix @ basis, rtol=1e-7, atol=1e-5)
    assert np.all(np.linalg.norm(jac, axis=0) > 0.)
    result, receipt = solve_active_windows(
        residual, q, pattern, frame_count=1, coordinate_width=3,
        max_rounds=1, max_nfev=8)
    assert receipt["acceptedSteps"] == 1
    assert np.linalg.norm(residual(result)) < np.linalg.norm(residual(q))
    assert abs(result[0] - target[0]) < abs(q[0] - target[0])


def test_nonlinear_guard_rejects_cost_improvement_without_mutating_anchor():
    initial = np.zeros(3)
    result, receipt = solve_active_windows(
        lambda q: q - .005, initial, csr_matrix(np.eye(3)),
        frame_count=1, coordinate_width=3, max_rounds=2,
        trial_guard=lambda before, after: {"passed": False})
    np.testing.assert_array_equal(result, initial)
    assert receipt["acceptedSteps"] == 0
    assert len(receipt["rounds"]) == 1
    assert receipt["rounds"][0]["trialCost"] < receipt["rounds"][0]["baselineCost"]


def test_physical_constraint_cannot_be_bought_by_stiff_objective_improvement():
    residual = lambda q: np.array([1000. * (q[0] - 1.), q[1] - 1.])
    initial = np.zeros(2)
    result, receipt = solve_active_constraint_step(
        residual, initial, np.eye(2), lambda q: np.array([q[0]]), [.1])
    assert receipt["accepted"]
    assert result[0] <= .1 + 1e-8
    assert np.linalg.norm(residual(result)) < np.linalg.norm(residual(initial))
    # An impossible physical target must not return an optimizer's last trial.
    result, receipt = solve_active_constraint_step(
        residual, initial, np.eye(2), lambda q: np.array([q[0]]), [-2.])
    assert not receipt["accepted"]
    np.testing.assert_array_equal(result, initial)


def test_infeasible_local_chart_is_detected_before_quadratic_solve(monkeypatch):
    from exercise_motion_pkg import active_coupled_solve as coupled

    def unexpected(*args, **kwargs):
        raise AssertionError('infeasible linear chart reached the quadratic solver')

    monkeypatch.setattr(coupled, 'minimize', unexpected)
    initial = np.zeros(1)
    result, report = coupled.solve_active_constraint_step(
        lambda q: q - 1., initial, np.ones((1, 1)),
        lambda q: np.array([-q[0]]), [-2.])
    np.testing.assert_array_equal(result, initial)
    assert not report['accepted']
    assert report['reason'] == 'bounded_linearization_infeasible'


def test_nonlinear_constraint_replay_rejects_false_linear_feasibility():
    # At zero this has zero derivative but every nonzero trial violates it.
    result, receipt = solve_active_constraint_step(
        lambda q: q - 1., np.zeros(1), np.ones((1, 1)),
        lambda q: np.array([q[0] ** 2]), [0.], step=1e-8)
    assert not receipt["accepted"]
    np.testing.assert_array_equal(result, [0.])


from exercise_motion_pkg.active_coupled_solve import (
    directional_derivative_check, solve_temporally_coupled,
    temporal_bump_basis, temporal_second_difference,
)


def _synthetic_phase_problem():
    frame_count, width = 6, 1
    q0 = np.array([.03, .05, .03, -.01, .03, 0.])
    target = np.zeros(frame_count)
    residual = lambda q: q.reshape(frame_count, width)[:, 0] - target
    pattern = csr_matrix(np.ones((frame_count, frame_count)))
    def physical(q):
        heights = q.reshape(frame_count, width)[:, 0]
        midpoint = (heights[:-1] + heights[1:]) / 2.
        return np.concatenate([-heights, -midpoint])
    def preserve(q):
        return np.array([.04 - q.reshape(frame_count, width)[1, 0]])
    return frame_count, width, q0, residual, pattern, physical, preserve


def test_temporal_bump_basis_overlapping_knots_and_taper():
    frame_count, width = 7, 2
    activity = np.zeros((frame_count, width))
    activity[2:6, 1] = 1.
    basis = temporal_bump_basis(
        activity, frame_count, width, frames=np.arange(7), sigma=1.5,
        translation_radius=.01, rotation_radius=.05)
    assert basis.shape[1] > 1  # several overlapping knots, not a single bump
    # One column per knot center at the rotation component.
    assert np.count_nonzero(basis[:, 0]) > 1
    tapered = temporal_bump_basis(
        activity, frame_count, width, frames=np.arange(7), sigma=1.5,
        taper=lambda frame: 0. if frame == 3 else 1.)
    pivot_rows = tapered.reshape(frame_count, width, -1)[3]
    np.testing.assert_allclose(pivot_rows, 0.)


def test_temporal_bump_basis_covers_last_failure_and_wraps_loop():
    basis = temporal_bump_basis(
        np.ones((20, 1)), 20, 1, frames=[0, 5, 10, 15, 19],
        components=[0], knot_step=2, sigma=2., cyclic=True,
        translation_radius=.02)
    assert basis.shape == (20, 3)  # centers 0, 10 and the final failure 19
    assert basis[19, -1] == .02
    assert basis[19, 0] > .01  # the center at zero also affects the loop seam


def test_smoothness_limit_separates_per_frame_from_temporally_coupled_change():
    frame_count, width = 9, 1
    per_frame = np.zeros((frame_count, width))
    per_frame[4, 0] = .05  # a single keyframe nudge: what subspace B does
    coupled = temporal_bump_basis(
        np.ones((frame_count, width)), frame_count, width,
        frames=np.arange(frame_count), sigma=1.5,
        translation_radius=.05, rotation_radius=.05)[:, 0].reshape(
            frame_count, width)
    limit = .02
    assert np.max(np.abs(temporal_second_difference(per_frame))) > limit
    assert np.max(np.abs(temporal_second_difference(coupled))) <= limit


def test_directional_derivative_check_reports_nonzero_and_tolerance():
    frame_count, width = 6, 1
    _, _, q0, residual, _, _, _ = _synthetic_phase_problem()
    basis = temporal_bump_basis(
        np.ones((frame_count, width)), frame_count, width,
        frames=np.arange(frame_count), sigma=1.5,
        translation_radius=.02, rotation_radius=.02)
    report = directional_derivative_check(residual, q0, basis)
    assert report["columns"] == basis.shape[1]
    assert report["nonzeroColumns"] == basis.shape[1]
    assert report["withinTolerance"]
    zero = directional_derivative_check(residual, q0, np.zeros((frame_count, 0)))
    assert zero["nonzeroColumns"] == 0 and not zero["withinTolerance"]


def test_solve_temporally_coupled_enforces_preserve_smoothness_and_cost():
    frame_count, width, q0, residual, pattern, physical, preserve = (
        _synthetic_phase_problem())
    limit = .02
    result, receipt = solve_temporally_coupled(
        residual, q0, pattern, frame_count=frame_count, coordinate_width=width,
        physical=physical, limits=np.zeros(2 * frame_count - 1),
        preserve=preserve, preserve_limits=np.array([0.]),
        sigma=1.5, translation_radius=.02, rotation_radius=.02,
        smoothness_limit_translation=limit, smoothness_limit_rotation=limit,
        max_rounds=3)
    heights = result.reshape(frame_count, width)[:, 0]
    assert receipt["acceptedSteps"] >= 1
    assert heights.min() >= -1e-9                       # no floor penetration
    assert ((heights[:-1] + heights[1:]) / 2.).min() >= -1e-9
    assert heights[1] >= .04 - 1e-6                      # pivot preserved
    change = (result - q0).reshape(frame_count, width)
    assert np.max(np.abs(temporal_second_difference(change))) <= limit + 1e-6
    assert .5 * float(result @ result) < .5 * float(q0 @ q0)


def test_solve_temporally_coupled_rejects_infeasible_preserve():
    frame_count, width, q0, residual, pattern, physical, _ = (
        _synthetic_phase_problem())
    impossible = lambda q: np.array([1. - q.reshape(frame_count, width)[1, 0]])
    result, receipt = solve_temporally_coupled(
        residual, q0, pattern, frame_count=frame_count, coordinate_width=width,
        physical=physical, limits=np.zeros(2 * frame_count - 1),
        preserve=impossible, preserve_limits=np.array([0.]),
        sigma=1.5, translation_radius=.02, rotation_radius=.02,
        smoothness_limit_translation=.02, smoothness_limit_rotation=.02,
        max_rounds=2)
    assert receipt["acceptedSteps"] == 0
    np.testing.assert_array_equal(result, q0)


def test_unreachable_trial_is_backtracked_not_accepted_or_raised():
    def physical(q):
        if np.max(q) > .3:
            raise UnreachableCoupledPose('unreachable contact')
        return np.array([-1.])

    initial = np.zeros(3)
    result, receipt = solve_temporally_coupled(
        lambda q: q - 1., initial, csr_matrix(np.eye(3)),
        frame_count=3, coordinate_width=1, physical=physical, limits=[0.],
        frames=[0, 1, 2], components=[0], knot_step=2, sigma=2.,
        translation_radius=1., rotation_radius=1.,
        smoothness_limit_translation=10., smoothness_limit_rotation=10.,
        max_rounds=1)
    trial = receipt['rounds'][0]
    assert trial['trials'][0]['reason'] == 'unreachable_contact_pose'
    assert receipt['acceptedSteps'] == 1
    assert 0. < np.max(result) <= .3
