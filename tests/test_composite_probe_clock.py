"""The production probe must observe the solver's clock and timing recorder."""
import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion


def test_composite_probe_preserves_solver_clock_and_records_failed_evaluation(monkeypatch):
    ticks = iter([7.0, 7.25])
    monkeypatch.setattr(motion, "monotonic", lambda: next(ticks))
    timings = {}
    monkeypatch.setattr(motion, "_JACOBIAN_SECTION_TIMINGS", timings)
    base = np.zeros((1, 1, 3))

    def fail(_points):
        raise TimeoutError("probe deadline")

    with pytest.raises(TimeoutError, match="probe deadline"):
        motion._composite_probe_jacobian(
            fail, np.zeros((1, 1)), [base], [(0, 1, 0)], 1, np.array([0]), 0, 1,
            joints=1, fd_step=1e-6, joint_support=lambda rows: np.ones((len(rows), 1), dtype=bool),
            budget_check=lambda: None, section_timing=motion._record_jacobian_section,
        )
    assert timings == {"composite.evaluate": [0.25, 1]}
