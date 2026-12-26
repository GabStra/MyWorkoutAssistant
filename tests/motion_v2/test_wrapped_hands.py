"""Both hands round one handle: hands cross it, palms wrap it, the drawn handle is where the hands are."""
import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_v2 import dynamics
from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.physics.grip import palm_center

IX = {n: i for i, n in enumerate(SMPL_NAMES)}


def _converging_arms(frames=4):
    """Wrists 11 cm apart, each hand carrying its forearm on inward by 22 degrees."""
    joints = np.zeros((frames, len(SMPL_NAMES), 3))
    for side, sign in (("left", -1.), ("right", 1.)):
        along = np.array([np.cos(np.radians(22)), 0., -sign * np.sin(np.radians(22))])
        wrist = np.array([.3, 1., sign * .055])
        joints[:, IX[f"{side}_wrist"]] = wrist
        joints[:, IX[f"{side}_elbow"]] = wrist - along * .25
        joints[:, IX[f"{side}_hand"]] = wrist + along * .085
    return joints


def test_hands_cross_the_handle_and_the_handle_follows_them():
    joints = _converging_arms()
    objects = [dict(kind="CABLE", contacts=dict(left_hand=[-.09, 0, 0], right_hand=[.09, 0, 0]))]
    assert dynamics.wraps_handle(joints, SMPL_NAMES, objects)
    squared = dynamics.wrap_hands(joints, SMPL_NAMES)
    for side in ("left", "right"):
        hand = squared[:, IX[f"{side}_hand"]] - squared[:, IX[f"{side}_wrist"]]
        np.testing.assert_allclose(hand[:, 2], 0., atol=1e-9)  # square to the wrist line
        np.testing.assert_allclose(np.linalg.norm(hand, axis=1), .085)
    payload = dict(jointNames=list(SMPL_NAMES), frames=[
        dict(joints={n: row[i].tolist() for n, i in IX.items()}, boneSides={}) for row in squared])
    item = dict(objects[0], poses=[])
    dynamics._draw_grip(payload, [item])
    for side in ("left", "right"):
        pose = item["poses"][0]
        drawn = Rotation.from_quat(pose["quaternionXYZW"]).apply(item["contacts"][f"{side}_hand"]) + pose["translation"]
        np.testing.assert_allclose(drawn, palm_center(squared, SMPL_NAMES, side)[0], atol=1e-9)
        np.testing.assert_allclose(np.abs(payload["frames"][0]["boneSides"][f"{side}_wrist->{side}_hand"]),
                                   [0, 0, 1], atol=1e-9)  # palm width along the handle


def test_clasped_or_single_hands_are_left_alone():
    joints = _converging_arms()
    one = [dict(kind="CABLE", contacts=dict(left_hand=[0, 0, 0]))]
    assert not dynamics.wraps_handle(joints, SMPL_NAMES, one)
    joints[:, IX["right_wrist"]] = joints[:, IX["left_wrist"]] + [0, .03, 0]
    assert not dynamics.wraps_handle(joints, SMPL_NAMES, [dict(kind="BARBELL", contacts=dict(left_hand=[], right_hand=[]))])


def test_hands_off_a_carried_bar_are_left_alone():
    joints = _converging_arms()
    bar = [dict(kind="BARBELL", contacts=dict(left_hand=[], right_hand=[]))]
    track = np.tile([.35, 1., 0., 0., 0., 1.], (len(joints), 1))
    assert dynamics.wraps_handle(joints, SMPL_NAMES, bar, track)
    track[:, 0] -= .4
    assert not dynamics.wraps_handle(joints, SMPL_NAMES, bar, track)
