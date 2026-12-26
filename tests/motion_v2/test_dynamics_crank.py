import numpy as np

from exercise_motion_v2.dynamics.simulate import crank


def test_crank_radius_and_pedals_survive_one_leg_floating_above_the_other():
    names = ["pelvis", "left_hip", "right_hip"]
    ix = {n: i for i, n in enumerate(names)}
    J = np.zeros((24, 3, 3))
    J[:, ix["left_hip"], 2], J[:, ix["right_hip"], 2] = -.07, .07
    t = 2 * np.pi * np.arange(24) / 24
    circle = .17 * np.stack((np.cos(t), np.sin(t), 0 * t), 1)
    soles = dict(left_foot=circle + [0, .30, -.14], right_foot=-circle + [0, .38, .04])
    o = dict(contacts={k: {} for k in soles})
    crank(o, J, ix, soles.__getitem__)

    assert abs(o["radius"] - .17) < 1e-3 and o["turns"] == 1
    assert np.allclose(o["center"], [0, .30, 0], atol=1e-3)  # under the hips, as low as the lower foot
    left, right = (np.array(o["pedals"][k]) for k in ("left_foot", "right_foot"))
    assert np.allclose(left, -right, atol=1e-6)
