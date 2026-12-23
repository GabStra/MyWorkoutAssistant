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


def test_propped_forearm_reaches_ahead_of_a_chest_facing_the_camera():
    from exercise_motion_v2.contracts import PoseTrack
    from exercise_motion_v2.frontal import propped_forearms

    names = ("pelvis", "neck", "left_hip", "right_hip", "left_shoulder", "right_shoulder",
             "left_elbow", "right_elbow", "left_wrist", "right_wrist")
    # On the right side, chest towards +z (the camera); the right forearm runs behind the back.
    pose = np.array([(0, .4, 0), (-.5, .5, 0), (0, .5, 0), (0, .3, 0), (-.5, .7, 0), (-.5, .35, 0),
                     (-.4, .9, 0), (-.5, .05, 0), (-.2, .7, 0), (-.45, .05, -.25)], float)
    track = PoseTrack(times_s=np.array([0., 1.]), joints=np.stack([pose, pose]), joint_names=names,
                      confidence=np.ones((2, len(names))))
    wrist = names.index("right_wrist")

    out = propped_forearms(track, np.array([0., 0., 1.]))

    np.testing.assert_allclose(out.joints[0, wrist], (-.45, .05, .25))
    np.testing.assert_allclose(np.delete(out.joints, wrist, axis=1), np.delete(track.joints, wrist, axis=1))
    np.testing.assert_allclose(propped_forearms(out, np.array([0., 0., 1.])).joints, out.joints)
    np.testing.assert_allclose(propped_forearms(track, np.array([1., 0., 0.])).joints, track.joints)


def test_a_body_lying_on_its_side_turns_its_chest_to_the_camera():
    from exercise_motion_v2.contracts import PoseTrack
    from exercise_motion_v2.source.heading import heading_rotation

    names = ("left_hip", "right_hip", "left_shoulder", "right_shoulder")
    # On the right side, head towards +z, so the chest faces +x.
    pose = np.array([(0, .6, 0), (0, .4, 0), (0, .9, .5), (0, .5, .5)], float)
    track = PoseTrack(times_s=np.array([0., 1.]), joints=np.stack([pose, pose]), joint_names=names,
                      confidence=np.ones((2, len(names))))

    turned = pose @ heading_rotation(track).T

    chest = np.cross(turned[2:].mean(0) - turned[:2].mean(0), turned[1] - turned[0])
    np.testing.assert_allclose(chest / np.linalg.norm(chest), (0, 0, 1), atol=1e-6)
