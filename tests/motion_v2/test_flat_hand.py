import numpy as np

from exercise_motion_v2.dynamics import hands


class Floor:
    """a floor at height 0 and a right hand with its palm points 3 cm inward of the wrist-hand line."""
    sk = type("Sk", (), {"p": {"right_wrist": np.zeros(3)}})
    points = [("right_palm_heel", "right_hand", "right_hand", np.array([.012, 0, 0]), .02)]
    pt_r = np.array([.02])

    def surface(self, pos, r):
        nrm = np.zeros(pos.shape)
        nrm[..., 1] = 1
        return pos[..., 1] - r, nrm


def row_pose():
    """level trunk hinged over vertical thighs, the straight support arm standing on its fingers."""
    at = dict(pelvis=(0, .6, 0), spine1=(0, .6, .1), spine2=(0, .6, .25), spine3=(0, .6, .35), neck=(0, .6, .5),
              head=(0, .6, .6), left_hip=(.1, .6, 0), right_hip=(-.1, .6, 0), left_knee=(.1, .2, 0),
              right_knee=(-.1, .2, 0), left_ankle=(.1, 0, -.3), right_ankle=(-.1, 0, -.3),
              left_shoulder=(.2, .6, .5), right_shoulder=(-.2, .6, .5), left_elbow=(.2, .35, .5),
              right_elbow=(-.2, .34, .5), left_wrist=(.2, .1, .5), right_wrist=(-.2, .08, .5),
              left_hand=(.2, .02, .5), right_hand=(-.2, 0, .5))
    return {j: np.tile(np.array(p, float), (4, 1)) for j, p in at.items()}


def test_resting_hand_lies_flat_and_the_trunk_hinges_to_keep_the_arm_length():
    given = row_pose()
    spec = dict(objects=[dict(kind="DUMBBELL", contacts={"left_hand": [0, 0, 0]})])
    sides = hands.resting_hands(Floor(), spec, {"left_hand", "right_hand"}, given)
    assert sides == ("right",)  # the other one holds a weight

    made, degrees = hands.lay_flat(Floor(), given, sides)

    assert np.allclose(made["right_wrist"][:, 1], .032) and np.allclose(made["right_hand"][:, 1], .032)
    arm = lambda J: np.linalg.norm(J["right_shoulder"] - J["right_wrist"], axis=1)
    assert np.allclose(arm(made), arm(given), atol=.003) and 0 < abs(degrees) < 15
    assert np.allclose(made["pelvis"], given["pelvis"]) and np.allclose(made["left_ankle"], given["left_ankle"])
    hang = lambda J: J["left_wrist"] - J["left_shoulder"]
    assert np.allclose(hang(made), hang(given))  # the working arm hangs as observed


def test_fingers_turn_after_an_arm_that_leans_across_them():
    ahead = np.tile([0., 0, 1], (3, 1))
    yaw = lambda arm: np.degrees(np.arctan2(*hands.heading(np.tile(arm, (3, 1)), ahead)[0][[0, 2]]))

    assert np.allclose(yaw((0, .5, 0.)), 0) and np.allclose(yaw((0, .5, -.2)), 0)  # upright, or leaning ahead
    assert np.allclose(yaw((.01, .5, 0)), 0)                                        # too slight to matter
    across = yaw((.2, .5, 0))  # the shoulder off to +x leaves the wrist leaning to -x
    assert -90 < across < 0 and np.isclose(across, -(90 - 25))
