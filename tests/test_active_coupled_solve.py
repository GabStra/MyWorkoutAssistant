import numpy as np
from scipy.sparse import csr_matrix

from exercise_motion_pkg.active_coupled_solve import (
    active_window_basis, full_row_window_jacobian, solve_active_windows,
    solve_active_constraint_step,
)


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
