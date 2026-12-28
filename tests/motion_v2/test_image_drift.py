from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.drift import image_drift
from exercise_motion_v2.dynamics.smooth import FitInput, level_evidence
from exercise_motion_v2.source.head import in_sagittal_plane

I = SMPL_NAMES.index
TO_IMAGE = np.array([[1., 0, 0], [0, -1., 0]])


def standing():
    points = np.zeros((4, 24, 3))
    for side, x in (("left", .2), ("right", -.2)):
        for part, y in (("shoulder", 1.4), ("elbow", 1.1), ("wrist", .85), ("hip", .9), ("knee", .5), ("ankle", .1)):
            points[:, I(f"{side}_{part}")] = x, y, 0.
    points[:, I("neck")], points[:, I("head")], points[:, I("pelvis")] = (0, 1.45, 0), (0, 1.65, 0), (0, .9, 0)
    return points


def evidence(points, torso="sagittal"):
    camera = np.eye(3)
    return FitInput(target=points, current=points, floor=0., times=np.arange(len(points)) / 30,
                    u=points @ (TO_IMAGE @ camera).T, w=np.ones((len(points), 24)), camera=camera,
                    image_transform=(1., 0., 0., 0., 0., 0.), spine_uv=None, spine_w=None, contacts=(), handles=(), equipment=(), hold=False,
                    candidate=SimpleNamespace(pose=SimpleNamespace(execution=SimpleNamespace(torso=torso))))


def test_only_distance_added_to_the_reconstruction_is_drift():
    inp = evidence(standing())
    assert max(image_drift(inp, inp.target).values()) == 0
    moved = inp.target.copy()
    moved[:, I("left_wrist"), 0] += .25          # half a trunk
    drift = image_drift(inp, moved)
    assert drift["left_wrist"] == pytest.approx(.5) and drift["right_wrist"] == 0
    into_depth = inp.target.copy()
    into_depth[:, :, 2] += np.arange(24) * .1    # nothing this camera can see
    assert max(image_drift(inp, into_depth).values()) == 0


def test_a_tilted_world_is_levelled_without_changing_what_the_camera_sees():
    roll = np.radians(12)
    turn = np.array([[np.cos(roll), -np.sin(roll), 0], [np.sin(roll), np.cos(roll), 0], [0, 0, 1]])
    inp = evidence(standing() @ turn.T)
    level = level_evidence(inp)
    across = level.target[0, I("left_hip")] - level.target[0, I("right_hip")]
    assert abs(across[1]) < 1e-9
    seen = lambda x: (x.target - x.target[:, [I("pelvis")]]) @ (TO_IMAGE @ x.camera).T
    np.testing.assert_allclose(seen(level), seen(inp), atol=1e-9)
    np.testing.assert_allclose(level_evidence(evidence(standing() @ turn.T, "unconstrained")).target, inp.target)


def test_the_head_keeps_its_nod_and_loses_its_sideways_tip():
    points = standing()
    points[:, I("head")] = points[:, I("neck")] + [.1, .15, .08]
    out = in_sagittal_plane(points, SMPL_NAMES)
    offset = out[0, I("head")] - out[0, I("neck")]
    assert offset[0] == pytest.approx(0) and offset[2] > 0
    assert np.linalg.norm(offset) == pytest.approx(np.linalg.norm([.1, .15, .08]))
