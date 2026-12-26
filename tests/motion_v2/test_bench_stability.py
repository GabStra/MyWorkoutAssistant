"""Bench support must resist the actual dynamic load within the feet shown in playback."""
import mujoco
import numpy as np
import pytest

from exercise_motion_v2 import dynamics
from exercise_motion_v2.dynamics.bench import floor_contacts, stability
from exercise_motion_v2.dynamics.control import bench_reaction


FEET = np.array([[-.4, -.2], [-.4, .2], [.4, -.2], [.4, .2]])


def test_offset_weight_has_the_correct_floor_moment_and_ignores_other_contacts():
    model = mujoco.MjModel.from_xml_string("""
        <mujoco>
          <option gravity="0 -9.81 0"/>
          <worldbody>
            <geom name="bench" type="box" size=".4 .03 .2" pos="0 .5 0"/>
            <geom name="floor" type="plane" size="1 1 .1" zaxis="0 1 0"/>
            <body pos=".12 .625 -.08"><freejoint/><geom type="sphere" size=".1"/></body>
            <body pos="1 .095 0"><freejoint/><geom type="sphere" size=".1"/></body>
          </worldbody>
        </mujoco>""")
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    assert data.ncon == 2
    load = bench_reaction(model, data, {model.geom("bench").id}, 0.)
    assert load[1] > 0.
    np.testing.assert_allclose(load / load[1], [0., 1., 0., .08, 0., .12], atol=1e-10)
    result = stability(FEET, load[None])
    assert result["bench_tip_margin_m"] == pytest.approx(.12)
    assert result["bench_wrench_residual"] < 0.


def test_a_single_floor_bar_or_floating_second_foot_cannot_hold_up_a_bench():
    shift = np.array([1., 0., -2.])
    obj = dict(kind="BENCH", poses=[dict(translation=shift, quaternionXYZW=[0, 0, 0, 1])],
               parts=[dict(shape="cylinder", start=[x, h, -.2], end=[x, h, .2], radius=.02)
                      for x, h in ((-.4, .02), (.4, .03))])
    contacts = floor_contacts([obj], 0., shift)
    np.testing.assert_allclose(contacts, FEET[:2])
    with pytest.raises(ValueError, match="footprint"):
        stability(contacts, np.array([[0., 100., 0., 0., 0., 0.]]))
    with pytest.raises(ValueError, match="no measured load"):
        stability(FEET, np.zeros((3, 6)))


@pytest.mark.parametrize("force, torque, tips", [
    ([0., 100., 45.], [22.5, 0., 0.], True),  # horizontal force at .5 m tips the frame
    ([0., 100., 0.], [0., 60., 0.], False),  # twisting despite a centred load
    ([80., 100., 0.], [0., 0., 0.], False),  # sliding without tipping
])
def test_one_unstable_substep_rejects_the_rep(force, torque, tips):
    loads = np.array([[0., 100., 0., 0., 0., 0.], force + torque])
    metrics = dict(fell=None, qp_infeasible_steps=0, worst_penetration_cm=0., joint_range_violation_deg=0.,
                   cycle_change_cm=[0.], **stability(FEET, loads))
    motion = dynamics.Motion(None, None, None, None, None, 0., metrics, {})
    failed = {check.name for check in dynamics.checks(motion) if not check.passed}
    assert "physics_bench_wrench" in failed
    assert ("physics_bench_tip_margin_m" in failed) == tips


def test_splaying_a_rotated_block_moves_ground_joints_together_but_leaves_the_mounts_alone():
    from scipy.spatial.transform import Rotation
    from exercise_motion_v2.dynamics.bench import spread_feet
    from exercise_motion_v2.physics.support import Pad
    from exercise_motion_v2.render.equipment import _bench

    rotation = Rotation.from_euler("y", 90, degrees=True)
    shift = np.array([-.8, 0., 1.4])
    center = np.array([.3, .52, -.1])
    pad = Pad("block", center, rotation.as_matrix(), .5, .15, ("spine3",))
    objects = _bench((center + [0., .1, 0.])[None, None], ("spine3",), [pad], 0., shift)
    bars = objects[0]["parts"][1:]
    mounts = [bar["start"].copy() for bar in bars if bar["start"][1] == -pad.thickness]
    at = center + rotation.apply([.45, 0., 0.])
    loads = np.array([[0., 100., 0., -100 * at[2], 0., 100 * at[0]]])
    assert stability(floor_contacts(objects, 0., shift), loads)["bench_tip_margin_m"] < 0.
    spread_feet(objects, 0., shift, loads)
    assert stability(floor_contacts(objects, 0., shift), loads)["bench_tip_margin_m"] == pytest.approx(.05)
    assert mounts == [bar["start"] for bar in bars if bar["start"][1] == -pad.thickness]
    for bar in bars:
        for point in (bar["start"], bar["end"]):
            if point[1] < -pad.thickness:
                assert abs(point[0]) == pytest.approx(pad.half_x)
