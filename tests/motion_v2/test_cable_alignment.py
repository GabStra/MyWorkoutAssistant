"""One shared cable attachment keeps its simulated pose, even for narrow or tilted wrists."""

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_v2 import dynamics
from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.simulate import simulated_shaft


@pytest.mark.parametrize("wraps", [True, False])
def test_shared_cable_follows_simulated_shaft_through_the_rep(wraps):
    assert not simulated_shaft("CABLE", False)  # independent handles still follow their own hands
    centers = np.array([[.15, 1., .03], [.45, .6, .03]])
    shaft = np.column_stack((centers, np.tile([0., 0., 1.], (2, 1))))[:, None]
    shift = np.array([-.12, .1, 0.])
    cable = dict(kind="CABLE", contacts={"left_hand": [], "right_hand": []}, poses=[], tetherAnchor=[0., 2., 0.])
    frames = []
    for center in centers + shift:
        joints = dict.fromkeys(SMPL_NAMES, [0., 0., 0.])
        for side, sign in (("left", -1), ("right", 1)):
            wrist = center + [-.05, .01 * sign, .06 * sign]
            joints[f"{side}_wrist"] = wrist
            joints[f"{side}_hand"] = wrist + [.08, 0., 0.]
        frames.append(dict(joints=joints, boneSides={}, shoeOrientation={
            side: {"forward": [0., 0., 1.]} for side in ("left", "right")}))
    payload = dict(jointNames=SMPL_NAMES, frames=frames, equipmentConstraints=dict(scene=dict(objects=[cable])))
    motion = dynamics.Motion(None, shaft, np.tile([1., 0., 0.], (2, 2, 1)), None, None, 0., {}, {},
                             wraps=wraps, cable_bar=True, anchors={"left": [1., 2., 0.]})
    dynamics.draw(payload, motion, shift)
    axes = Rotation.from_quat([p["quaternionXYZW"] for p in cable["poses"]]).apply([1., 0., 0.])
    np.testing.assert_allclose(axes, shaft[:, 0, 3:], atol=1e-12)
    np.testing.assert_allclose([p["translation"] for p in cable["poses"]], centers + shift)
    np.testing.assert_allclose(cable["tetherAnchor"], shift + [1., 2., 0.])
