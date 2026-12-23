import numpy as np

from exercise_motion_v2.render.camera import APP_YAW_DEG, side_on_yaw

NAMES = ("pelvis", "neck", "left_hip", "right_hip")


def body(trunk, hips):
    pelvis = np.zeros(3)
    left = -np.asarray(hips, float) / 2
    return np.asarray([[pelvis, trunk, left, -left]], float)


def view(yaw):
    return np.array([np.sin(np.radians(yaw)), np.cos(np.radians(yaw))])


def test_upright_body_keeps_the_app_default():
    assert side_on_yaw(body((0, .5, 0), (0, 0, .2)), NAMES) is None


def test_lying_body_already_side_on_keeps_the_app_default():
    assert side_on_yaw(body((.5, 0, 0), (0, 0, .2)), NAMES) is None


def test_end_on_side_lying_body_is_viewed_across_the_trunk():
    trunk = view(APP_YAW_DEG)
    yaw = side_on_yaw(body((.5 * trunk[0], .1, .5 * trunk[1]), (0, .2, 0)), NAMES)
    assert abs(view(yaw) @ trunk) < .5
