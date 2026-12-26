import numpy as np

from exercise_motion_v2.dynamics.simulate import centre_rider, crank


def test_crank_radius_and_pedals_survive_one_leg_floating_above_the_other():
    names = ["pelvis", "left_hip", "right_hip"]
    ix = {n: i for i, n in enumerate(names)}
    J = np.zeros((24, 3, 3))
    J[:, ix["left_hip"], 2], J[:, ix["right_hip"], 2] = -.07, .07
    t = 2 * np.pi * np.arange(24) / 24
    circle = .17 * np.stack((np.cos(t), np.sin(t), 0 * t), 1)
    soles = dict(left_foot=circle + [0, .30, -.14], right_foot=-circle + [0, .38, .04])
    o = dict(contacts={k: {} for k in soles})
    crank(o, J, ix, soles.__getitem__, .11)

    assert abs(o["radius"] - .17) < 1e-3 and o["turns"] == 1
    assert np.allclose(o["center"], [0, .30, 0], atol=1e-3)  # under the hips, as low as the lower foot
    left, right = (np.array(o["pedals"][k]) for k in ("left_foot", "right_foot"))
    assert np.allclose(left, -right, atol=1e-6) and np.isclose(abs(left[2]), .11)


def test_a_cyclist_is_squared_up_on_one_plane():
    names = ["pelvis", "left_hip", "right_hip", "left_ankle", "right_ankle"]
    J = np.zeros((4, 5, 3))
    J[..., 2] = [-.03, -.09, .05, -.07, .02]
    centre_rider(dict(objects=[dict(kind="CRANK")]), J, {n: i for i, n in enumerate(names)}, np.eye(3))
    assert np.allclose(J[0, :, 2], [-.03, -.1, .04, -.075, .015], atol=1e-9)  # mirrored about the pelvis
