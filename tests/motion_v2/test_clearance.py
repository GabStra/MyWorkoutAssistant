import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.physics.clearance import CLEARANCE_M, clear_pads, drawn_body, level_prop, lift_off_floor
from exercise_motion_v2.physics.drawn_body import BoxPad, box_penetration, floor_heights
from exercise_motion_v2.physics.support import Pad
from exercise_motion_v2.physics.torso import torso_shell

from test_drawn_body import _standing, _supine


def _level_pad(top, center_z, half_z, joints):
    """A pad across the body: x sideways, z along it."""
    return Pad("seat", np.array([0., top, center_z]), np.eye(3), .2, half_z, joints)


def _overlap(body, pad):
    box = BoxPad(np.tile(pad.center, (len(body), 1)), np.tile(pad.axes, (len(body), 1, 1)),
                 np.array([-pad.half_x, -pad.thickness, -pad.half_z]), np.array([pad.half_x, 0., pad.half_z]))
    return box_penetration(body, [box])[1]


def test_pad_is_cut_back_from_a_limb_and_stays_under_what_it_carries():
    points = _supine(height=.6)
    knee = [SMPL_NAMES.index(f"{side}_knee") for side in ("left", "right")]
    points[:, knee, 1] -= .12   # thighs dip from the hips through the plane of the pad
    body = drawn_body(points, SMPL_NAMES)
    hips_low = body.frame(0)["hips"][0][:, 1].min()
    pad = _level_pad(hips_low + .002, -.8, .3, ("left_hip", "right_hip"))
    assert max(v.max() for v in _overlap(body, pad).values()) > CLEARANCE_M
    cleared = clear_pads([pad], body)[0]
    assert max(v.max() for v in _overlap(body, cleared).values()) <= CLEARANCE_M + 1e-9
    assert pad.center[1] - cleared.center[1] < .03   # trimmed, hardly lowered
    assert cleared.half_z < pad.half_z


def test_pad_is_lowered_under_a_head_it_carries():
    body = drawn_body(_supine(height=.6), SMPL_NAMES)
    head_low = body.frame(0)["head"][0][:, 1].min()
    pad = _level_pad(head_low + .03, -1.6, .25, ("spine3",))
    cleared = clear_pads([pad], body)[0]
    assert cleared.center[1] < pad.center[1]
    assert max(v.max() for v in _overlap(body, cleared).values()) <= CLEARANCE_M + 1e-9


def test_lying_trunk_is_lifted_only_on_the_frames_that_sink():
    points = _supine(frames=60, height=.3)
    floor = float(torso_shell(points, SMPL_NAMES)[0, :, 1].min())
    points[20:30, :, 1] -= .05
    lifted = lift_off_floor(points, SMPL_NAMES, floor, 30., loop=False)
    assert torso_shell(lifted, SMPL_NAMES)[:, :, 1].min() >= floor - .012
    assert np.allclose(lifted[0], points[0]) and np.allclose(lifted[-1], points[-1])
    standing = _standing()
    assert lift_off_floor(standing, SMPL_NAMES, 1., 30.) is standing


def test_prop_tilts_about_the_foot_until_the_arm_is_out_of_the_floor():
    points = _supine(height=.3)
    arm = [SMPL_NAMES.index(f"left_{part}") for part in ("elbow", "wrist", "hand")]
    lows = floor_heights(drawn_body(points, SMPL_NAMES), 0.)
    foot = min(v.min() for part, v in lows.items() if part.endswith("_foot"))
    low = min(v.min() for part, v in lows.items() if part.endswith(("_forearm", "_hand", "_wrist")))
    points[:, arm, 1] -= low - foot + .04
    tilted = level_prop(points, drawn_body(points, SMPL_NAMES), foot)
    after = floor_heights(drawn_body(tilted, SMPL_NAMES), foot)
    assert min(v.min() for part, v in after.items() if part.endswith(("_forearm", "_hand", "_wrist"))) >= -.012
    assert min(v.min() for part, v in after.items() if part.endswith("_foot")) == pytest.approx(0., abs=.004)
    bone = lambda p: np.linalg.norm(p[:, SMPL_NAMES.index("neck")] - p[:, SMPL_NAMES.index("pelvis")], axis=1)
    np.testing.assert_allclose(bone(tilted), bone(points))
