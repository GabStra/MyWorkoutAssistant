import numpy as np

from exercise_motion_v2.validate.source_agreement import _short_of_straight


def _arm(degrees, frames=5, depth=False):
    angle = np.radians(degrees)
    upper = np.tile([0., -1., 0.], (frames, 1))
    lower = np.tile([0. if depth else np.sin(angle), -np.cos(angle), np.sin(angle) if depth else 0.], (frames, 1))
    return [upper, lower]


def test_a_bend_toward_the_camera_counts_where_the_video_shows_a_straight_arm():
    straight = [v[:, :2] for v in _arm(0)]
    assert np.isclose(_short_of_straight(straight, _arm(45, depth=True), np.ones(5)), 45)


def test_a_bent_or_hidden_arm_in_the_video_is_not_judged():
    bent = [v[:, :2] for v in _arm(60)]
    assert _short_of_straight(bent, _arm(90), np.ones(5)) is None
    assert _short_of_straight([v[:, :2] for v in _arm(0)], _arm(45), np.zeros(5)) is None


def test_a_head_under_the_floor_is_turned_up_about_the_neck_without_stretching():
    from exercise_motion_v2.physics import keep_head_above_floor

    names = ["spine3", "neck", "head"]
    lying = np.array([[[0., .08, 0.], [.2, .05, 0.], [.3, -.02, 0.]]])
    lifted = keep_head_above_floor(lying, names, 0.0)
    assert lifted[0, 2, 1] >= -.0011 and np.allclose(lifted[0, :2], lying[0, :2])
    assert np.isclose(np.linalg.norm(lifted[0, 2] - lifted[0, 1]), np.linalg.norm(lying[0, 2] - lying[0, 1]))
