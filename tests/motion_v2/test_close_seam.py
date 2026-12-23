import numpy as np

from exercise_motion_v2.fit.stabilize import close_seam

NAMES = ("pelvis", "spine1", "spine2", "spine3", "neck", "head")


def _track(phase):
    angle = 0.3 * np.sin(phase)
    step = np.stack([np.sin(angle), np.cos(angle), np.zeros_like(angle)], axis=1) * 0.3
    return np.stack([k * step for k in range(len(NAMES))], axis=1)


def _restart_step_change(points):
    pace = 0.5 * (points[1] - points[0] + points[-1] - points[-2])
    return np.linalg.norm(points[0] - points[-1] - pace, axis=-1).max()


def test_close_seam_restarts_at_the_speed_it_had_and_leaves_the_middle_alone():
    points = _track(np.linspace(0.0, 2 * np.pi - 0.15, 48))
    healed = close_seam(points, NAMES)
    assert _restart_step_change(healed) < 0.1 * _restart_step_change(points)
    assert np.allclose(healed[12:-12], points[12:-12])
    assert np.allclose(np.linalg.norm(np.diff(healed, axis=1), axis=2), 0.3)


def test_close_seam_leaves_a_break_too_big_to_be_drift():
    points = _track(np.linspace(0.0, np.pi / 2, 48))
    assert close_seam(points, NAMES) is points
