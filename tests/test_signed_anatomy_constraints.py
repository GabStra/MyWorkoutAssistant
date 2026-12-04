"""Hard anatomy linearizations retain clearance without changing admission."""
import numpy as np
import pytest

from exercise_motion_pkg.anatomical_repair import repair_residuals
from exercise_motion_pkg.physical_validation import anatomical_structure_residuals
from test_joint_plant_initialization import _stance


@pytest.mark.parametrize("distorted", [False, True])
def test_signed_anatomy_preserves_exact_violation_values_and_labels(distorted):
    names, reference = _stance(12)
    points = reference.copy()
    if distorted:
        points[3:7, names.index("left_knee"), 2] += .35
        points[4:8, names.index("right_ankle"), 0] += .4
        points[2:5, names.index("neck"), 0] += .2
    legacy, labels = repair_residuals(points, names, reference=reference)
    signed, signed_labels = repair_residuals(
        points, names, reference=reference, signed=True)
    assert labels == signed_labels
    np.testing.assert_array_equal(np.maximum(signed, 0.), legacy)
    np.testing.assert_array_equal(signed <= 0., legacy == 0.)
    assert np.any(signed < 0.)
    if distorted:
        assert np.any(signed > 0.)


def test_signed_anatomy_exposes_normal_inside_previously_flat_region():
    # A single real structural bone row suffices to isolate the clipping bug:
    # the 1 mm limit is unchanged, but an interior length has a useful normal.
    names = ["pelvis", "left_hip"]

    def constraint(length, signed):
        points = np.array([[[0., 0., 0.], [length, 0., 0.]]])
        values, labels = anatomical_structure_residuals(points, names, signed=signed)
        return values[0, labels.index("anatomy_degenerate_bone:left_hip")]

    h = 1e-6
    legacy_derivative = (constraint(.01+h, False)-constraint(.01-h, False))/(2*h)
    signed_derivative = (constraint(.01+h, True)-constraint(.01-h, True))/(2*h)
    assert legacy_derivative == 0.
    assert signed_derivative == pytest.approx(-1.)
    assert constraint(.0005, True) == constraint(.0005, False)


def test_signed_anatomy_rejects_softened_fit_limits():
    names, points = _stance(2)
    with pytest.raises(ValueError, match="unsoftened"):
        repair_residuals(points, names, signed=True, margin=.001)


def test_signed_anatomy_enables_protected_boundary_compensation(tmp_path):
    from time import monotonic
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.coupled_solver_execution import SolverEvidence, restore_feasibility

    def margins(x, signed):
        points = np.array([[[0., 0., 0.], [.0625-x[0], 0., 0.]]])
        values, _ = anatomical_structure_residuals(
            points, ["pelvis", "left_hip"], signed=signed)
        return np.array([-values[0, 0], x[0]+.1*x[1]-.06175])

    results = {}
    for signed in (False, True):
        directory = tmp_path / str(signed)
        directory.mkdir()
        results[signed] = restore_feasibility(
            lambda x: margins(x, signed), np.zeros(2),
            (np.zeros(2), np.array([.062, .1])), csr_matrix([[1, 0], [1, 1]]),
            monotonic()+10., SolverEvidence(directory), max_nfev=2)
    assert results[False] is None
    assert results[True] is not None
    # Admission is still the legacy physical oracle, not the linear model.
    assert np.all(margins(results[True], False) >= 0.)
    assert results[True][1] > 0.
