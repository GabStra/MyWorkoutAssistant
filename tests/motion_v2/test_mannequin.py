"""What the simulation touches with is what is drawn."""
import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics import humanoid
from exercise_motion_v2.mannequin import CONTACT_ENDS, contact_height


def _standing():
    at = dict(pelvis=(0, .95, 0), spine1=(0, 1.06, 0), spine2=(0, 1.19, 0), spine3=(0, 1.25, 0), neck=(0, 1.46, 0),
              head=(0, 1.56, .02))
    for side, k in (("left", 1), ("right", -1)):
        for name, p in dict(collar=(.06, 1.40, 0), shoulder=(.18, 1.40, 0), elbow=(.18, 1.10, 0), wrist=(.18, .84, 0),
                            hand=(.18, .76, 0), hip=(.09, .88, 0), knee=(.09, .47, 0), ankle=(.09, .07, 0),
                            foot=(.09, .02, .13)).items():
            at[f"{side}_{name}"] = (k * p[0], p[1], p[2])
    return np.array([[at[n] for n in SMPL_NAMES]], float)


@pytest.fixture(scope="module")
def body():
    sk = humanoid.Skeleton(_standing(), list(SMPL_NAMES))
    return sk, humanoid.RestMesh(sk)


def test_trunk_spheres_end_where_the_drawn_trunk_does(body):
    sk, mesh = body
    points = {n: (pos, r) for n, _, _, pos, r in humanoid.contact_points(sk, mesh)}
    for name, joint, rise, parts in (("back_l", "spine3", .03, ["torso"]), ("pelvis_br", "pelvis", -.07, ["hips"]),
                                     ("head_b", "head", .03, ["head"])):
        pos, r = points[name]
        anchor = sk.p[joint] + [0, rise, 0]
        assert r - pos[2] == pytest.approx(mesh.reach(parts, anchor, (0, 0, -1)) - anchor[2], abs=1e-9)


@pytest.mark.parametrize("name,part", (("pelvis_ml", "hips"), ("ridge_l", "torso")))
def test_the_furthest_drawn_point_of_the_back_has_a_sphere(body, name, part):
    sk, mesh = body
    pos, r = {n: (pos, r) for n, _, _, pos, r in humanoid.contact_points(sk, mesh)}[name]
    v = mesh.parts[part][0]
    assert pos[1] == pytest.approx(v[v[:, 2].argmin(), 1])
    assert pos[2] - r == pytest.approx(v[:, 2].min(), abs=.002)


def test_an_anchor_pad_bears_on_the_drawn_back_of_the_leg(body):
    sk, mesh = body
    points = {n: (pos, r) for n, _, _, pos, r in humanoid.contact_points(sk, mesh, anchored=["left_ankle"])}
    pos, r = points["left_ankle" + humanoid.ANCHORED]
    anchor = sk.p["left_ankle"] + [0, humanoid.ANCHOR_UP, 0]
    assert pos[2] - r == pytest.approx(anchor[2] - (mesh.reach(["left_ankle", "left_shin"], anchor, (0, 0, -1))
                                                    - anchor[2]), abs=1e-9)


def test_a_rider_sits_on_the_drawn_underside_of_the_pelvis(body):
    sk, mesh = body
    pos, r = {n: (pos, r) for n, _, _, pos, r in humanoid.contact_points(sk, mesh, seated=True)}["pelvis_s"]
    anchor = sk.p["pelvis"]
    assert pos[1] - r == pytest.approx(anchor[1] - (mesh.reach(["hips"], anchor, (0, -1, 0)) - 0), abs=1e-9)


def test_a_resting_joint_stands_as_high_as_its_drawn_limb_is_deep(body):
    sk, mesh = body
    joints = np.array([list(sk.p.values())])
    depth = humanoid.drawn_depths(sk, mesh)
    for joint in CONTACT_ENDS:
        height = contact_height(joints, tuple(sk.p), f"left_{joint}")
        assert height == pytest.approx(depth[joint], abs=.006)
