"""Gravity read from a fixed camera's upright edges, and the foot claims it rules out."""
import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_v2.contacts import holding_rows
from exercise_motion_v2.reconstruct.convert import relevel
from exercise_motion_v2.reconstruct.verticals import fit_up
from exercise_motion_v2.source.support_tilt import feet_above

INTRINSICS = np.array([[1000.0, 0, 640], [0, 1000, 360], [0, 0, 1]])
DOWN_IMAGE_UP = np.array([0.0, -1.0, 0.0])


def upright_edges(up):
    """Images of 0.8 m edges along ``up``, standing about a room 4 m ahead."""
    def pixel(p):
        image = INTRINSICS @ p
        return image[:2] / image[2]
    return np.array([np.r_[pixel(foot), pixel(foot + 0.8 * up)]
                     for foot in (np.array([x, 0.4, z]) for x in (-2, -1, 0, 1, 2) for z in (4.0, 5.0))])


def test_upright_edges_give_the_camera_roll():
    truth = Rotation.from_euler("z", 9, degrees=True).apply(DOWN_IMAGE_UP)
    up, explained, by_prior = fit_up(upright_edges(truth), INTRINSICS, DOWN_IMAGE_UP, 720)
    assert np.degrees(np.arccos(up @ truth)) < 1.0
    assert explained > 2 and by_prior < 0.5 * explained


def test_relevel_keeps_the_bodies_as_the_camera_saw_them():
    rng = np.random.default_rng(0)
    joints = rng.normal(size=(4, 24, 3))
    payload = {"camera_global_orient": Rotation.random(4, random_state=1).as_rotvec(),
               "pose_world": np.pad(Rotation.random(4, random_state=2).as_rotvec(), ((0, 0), (0, 69)))}
    up = np.array([0.1, -0.99, 0.05])
    up /= np.linalg.norm(up)
    made, matrix = relevel(joints, payload, up)
    np.testing.assert_allclose(matrix @ [0, 1, 0], up, atol=1e-9)
    seen = Rotation.from_rotvec(payload["camera_global_orient"]) * Rotation.from_rotvec(payload["pose_world"][:, :3]).inv()
    np.testing.assert_allclose((made - made[:, :1]) @ matrix.T,
                               (joints - joints[:, :1]) @ seen.as_matrix().transpose(0, 2, 1), atol=1e-9)


def test_feet_held_above_the_knees_lose_their_floor_claim():
    names = ("left_hip", "right_hip", "left_knee", "right_knee", "left_foot", "right_foot")
    body = np.array([[[-0.1, 0.6, 0], [0.1, 0.6, 0], [-0.1, 0.2, 0], [0.1, 0.2, 0],
                      [-0.1, 0.35, -0.5], [0.1, 0.35, -0.5]]])
    supports = {name: True for name in names[2:]}
    assert feet_above(body, names, supports) > 0.1
    body[:, 4:, 1] = 0.2
    assert feet_above(body, names, supports) == 0.0
    rows = (("knee", "both", "floor"), ("foot", "both", "floor"), ("foot", "one", "bench_or_box"))
    assert holding_rows(rows, True) == (rows[0], rows[2])
    assert holding_rows(rows, False) == rows
