from types import SimpleNamespace

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_v2.dynamics.humanoid import FOOT_PITCH, Model
from exercise_motion_v2.physics.native_foot import native_foot_payload
from exercise_motion_v2.physics.pedals import pedal_checks, platform_parts

ANKLE = np.array([.11, .2, 0.])
FOOT = ANKLE + .14 * np.array([0., -np.sin(FOOT_PITCH), np.cos(FOOT_PITCH)])  # a resting foot: its sole is level


def resting(move=(0., 0., 0.), turn=(0., 0., 0.), pedal_pitch=0.):
    """One foot put on the simulation's own spindle anchor, then moved or turned (degrees, xyz) about its ankle."""
    model = SimpleNamespace(sk=SimpleNamespace(p={"left_ankle": ANKLE, "left_foot": FOOT}))
    spindle = ANKLE + Model.pedal_point(model, "left_foot")
    pitched = Rotation.from_euler("x", pedal_pitch, degrees=True)
    turned = pitched * Rotation.from_euler("xyz", turn, degrees=True)
    ankle = spindle + turned.apply(ANKLE - spindle) + move
    foot = ankle + turned.apply(FOOT - ANKLE)
    forward = (foot - ankle) / np.linalg.norm(foot - ankle)
    frame = dict(joints=dict(left_ankle=ankle.tolist(), left_foot=foot.tolist()),
                 shoeOrientation=dict(left=dict(forward=forward.tolist(), side=turned.apply([-1., 0, 0]).tolist())))
    pedal = dict(kind="RACK", contacts={}, parts=platform_parts(), restingFoot="left", axle=[1., 0, 0],
                 poses=[dict(translation=spindle.tolist(), quaternionXYZW=pitched.as_quat().tolist())])
    return dict(frames=[frame], nativeFootGeometry=native_foot_payload(),
                equipmentConstraints=dict(scene=dict(objects=[pedal])))


@pytest.mark.parametrize("pitch", (0., -18., 15.))
def test_the_simulated_anchor_puts_the_ball_of_a_flat_sole_on_the_platform(pitch):
    checks = pedal_checks(resting(pedal_pitch=pitch))
    assert len(checks) == 5 and all(c.passed and c.value < 1e-6 for c in checks), checks


@pytest.mark.parametrize("fault, gate", [
    (dict(move=(0., .012, 0.)), "pedal_gap_m"),        # floating
    (dict(move=(0., -.012, 0.)), "pedal_gap_m"),       # sunk into the pedal
    (dict(move=(0., 0., .036)), "pedal_fore_aft_m"),   # the pedal under the arch
    (dict(move=(.025, 0., 0.)), "pedal_lateral_m"),    # beside the platform
    (dict(turn=(12., 0., 0.)), "pedal_flush_deg"),     # toes down on a pedal that stays level
    (dict(turn=(0., 0., 9.)), "pedal_roll_yaw_deg"),   # rolled
    (dict(turn=(0., 9., 0.)), "pedal_roll_yaw_deg"),   # toes turned out
])
def test_a_foot_off_its_pedal_is_refused(fault, gate):
    assert gate in [c.name for c in pedal_checks(resting(**fault)) if not c.passed]
