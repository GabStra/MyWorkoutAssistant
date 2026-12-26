"""Where a bar passes the head, flat benches, body heading, and pads moved after the model was compiled."""
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics import align, body_heading, clear_of_body, implement_in_body
from exercise_motion_v2.dynamics.scene import _levelled
from exercise_motion_v2.dynamics.simulate import _rebound, square_room
from exercise_motion_v2.implements import square_to_axis
from exercise_motion_v2.physics.grip import Handle, palm_center
from exercise_motion_v2.render.equipment import equipment_constraints
from exercise_motion_v2.physics.grip_held import select_held
from exercise_motion_v2.physics.hold import hold_bar

from motion_fixtures import at, standing

NAMES = list(SMPL_NAMES)


def pressed():
    """A press: the bar starts at head height just ahead of the face and ends overhead, a little behind it."""
    points = standing(30)
    head = points[:, at("head")]
    travel = np.linspace(0, 1, 30) ** .5          # most of the loop is spent high, behind the shoulders
    for side in ("left", "right"):
        for part in ("wrist", "hand"):
            j = at(f"{side}_{part}")
            points[:, j, 0] = head[:, 0] + .05 - .12 * np.clip(3 * (travel - .3), 0, 1)
            points[:, j, 1] = head[:, 1] + .55 * travel
            points[:, j, 2] = points[:, at(f"{side}_shoulder"), 2]
    return points


def test_a_bar_at_the_face_is_pushed_forward_not_back_through_the_head():
    points = pressed()
    held = hold_bar(points, SMPL_NAMES, 30., loop=False)
    bar = sum(palm_center(held, SMPL_NAMES, s) for s in ("left", "right")) / 2
    assert bar[0, 0] > held[0, at("head"), 0] + .05


def test_a_bar_the_simulation_puts_in_the_head_is_cleared_by_what_was_lost():
    reference = hold_bar(pressed(), SMPL_NAMES, 30., loop=True)

    def simulate(joints):  # the simulated body carries its hands 5 cm behind the reference
        made = joints.copy()
        made[:, [at(f"{side}_{part}") for side in ("left", "right") for part in ("wrist", "hand")], 0] -= .05
        inside = max(0., -select_held(made, SMPL_NAMES, "BARBELL").clearance_m)
        return {"metrics": {"implement_in_body_cm": round(100 * inside, 1)}}

    assert simulate(reference)["metrics"]["implement_in_body_cm"] > 2.5
    cleared, out = clear_of_body(simulate, reference, SMPL_NAMES, 30.)
    assert out["metrics"]["implement_in_body_cm"] <= 2.5
    assert select_held(cleared, SMPL_NAMES, "BARBELL").clearance_m > select_held(
        reference, SMPL_NAMES, "BARBELL").clearance_m + .02


def test_a_bar_clear_of_the_body_is_simulated_once():
    calls = []

    def simulate(joints):
        calls.append(joints)
        return {"metrics": {"implement_in_body_cm": 2.0}}

    reference = pressed()
    assert clear_of_body(simulate, reference, SMPL_NAMES, 30.)[0] is reference and len(calls) == 1


def test_a_shaft_through_the_head_is_measured():
    points = standing(4)
    head = points[0, at("head")]
    bar = {"kind": "BARBELL", "parts": [{"start": [-.9, 0, 0], "end": [.9, 0, 0], "radius": .014}]}
    lateral = [0., 0., 1.]
    through = np.tile(np.r_[head, lateral], (4, 1, 1))
    ahead = np.tile(np.r_[head + [.4, 0, 0], lateral], (4, 1, 1))
    assert implement_in_body(points, SMPL_NAMES, through, [bar]) > .05
    assert implement_in_body(points, SMPL_NAMES, ahead, [bar]) == 0.


def test_an_askew_body_is_squared_by_its_left_right_line():
    made = standing(4) @ Rotation.from_euler("y", 9, degrees=True).as_matrix().T
    squared = made @ square_to_axis(body_heading(made, NAMES, True)).T
    np.testing.assert_allclose(squared, standing(4), atol=1e-6)


def test_fixed_equipment_stands_square_to_the_room_and_a_real_diagonal_stays():
    fit = standing(4)
    ix = {name: i for i, name in enumerate(NAMES)}
    hands = fit[:, ix["right_wrist"]].mean(0)

    def room(degrees):
        turn = Rotation.from_euler("y", degrees, degrees=True)
        pose = list(turn.apply([.3, .4, 0.])) + list(turn.as_quat())
        spec = {"objects": [
            {"kind": "BENCH", "supportJoints": ["spine3"], "poses": [pose]},
            {"kind": "CABLE", "poses": [list(hands) + [0, 0, 0, 1]],
             "tetherAnchor": list(hands + turn.apply([0., .5, 1.2]))}]}
        square_room(spec, fit, ix, np.eye(3))
        bench, cable = spec["objects"]
        across = Rotation.from_quat(bench["poses"][0][3:]).apply([0., 0., 1.])
        out = np.array(cable["tetherAnchor"]) - hands
        return np.degrees([np.arctan2(across[0], across[2]), np.arctan2(out[0], out[2])])

    np.testing.assert_allclose(room(9.), [0., 0.], atol=1e-6)
    np.testing.assert_allclose(room(35.), [35., 35.], atol=1e-6)


def test_rack_posts_are_square_even_when_the_held_bar_is_askew():
    points = standing(4)
    center = points[:, at("spine3")]
    half = Rotation.from_euler("y", 9., degrees=True).apply([0., 0., .3])
    bar = Handle(center - half, center + half, center)
    result = equipment_constraints(points, NAMES, equipment=("BARBELL", "RACK"), handles={"bar": bar},
                                   pads=[], floor_y=0.)
    held, rack = result["scene"]["objects"]
    pose, = rack["poses"]
    rotation = Rotation.from_quat(pose["quaternionXYZW"])
    posts = [rotation.apply(p["start"]) + pose["translation"] for p in rack["parts"]
             if p["end"][1] - p["start"][1] > 1.]
    np.testing.assert_allclose(np.subtract(*posts), [0., 0., 1.1], atol=1e-9)
    axis = Rotation.from_quat(held["poses"][0]["quaternionXYZW"]).apply([1., 0., 0.])
    np.testing.assert_allclose(axis, half / .3, atol=1e-9)


def test_rack_is_grounded_and_cups_clear_both_moving_plates():
    points = standing(4)
    center = points[:, at("spine3")].copy()
    center[2, 0] += .16
    half = np.tile([0., 0., .3], (4, 1))
    half[2] = Rotation.from_euler("y", 25., degrees=True).apply(half[2])
    bar = Handle(center - half, center + half, center)
    scene = equipment_constraints(points, NAMES, equipment=("BARBELL", "RACK"), handles={"bar": bar},
                                  pads=[], floor_y=-.04)["scene"]
    held, rack = scene["objects"]
    pose, = rack["poses"]
    rear = Rotation.from_quat(pose["quaternionXYZW"]).apply([0., 0., 1.])
    boxes = [p for p in rack["parts"] if p["shape"] == "box"]
    feet = [p for p in boxes if np.isclose(p["start"][1] + pose["translation"][1], -.04)]
    assert len(feet) == 4
    cups = [p for p in boxes if p["role"] == "pad" and p["start"][1] > .5]
    front = min(p["start"][2] for p in cups)
    for row in held["poses"]:
        axis = Rotation.from_quat(row["quaternionXYZW"]).apply([1., 0., 0.])
        for plate in (p for p in held["parts"] if p["role"] == "weight"):
            rim = plate["radius"] * np.linalg.norm(np.cross(axis, rear))
            for end in ("start", "end"):
                delta = np.subtract(row["translation"], pose["translation"]) + plate[end][0] * axis
                assert delta @ rear + rim < front


def test_rack_follows_body_heading_even_if_bar_ends_swap_and_bench_faces_headward():
    from exercise_motion_v2.render.equipment import _rack

    for yaw in (0., 37., 180.):
        rotation = Rotation.from_euler("y", yaw, degrees=True)
        for bench in (False, True):
            points = standing(4)
            if bench:
                points = points @ Rotation.from_euler("z", 90, degrees=True).as_matrix().T
            points = points @ rotation.as_matrix().T
            center = points[:, at("spine3")]
            half = rotation.apply([0., 0., .3])
            for offset in (half, -half):
                bar = Handle(center - offset, center + offset, center)
                held = equipment_constraints(points, NAMES, equipment=("BARBELL",), handles={"bar": bar},
                                             pads=[], floor_y=0.)["scene"]["objects"][0]
                rack = _rack(held, points, NAMES, 0., np.zeros(3), bench)
                pose, = rack["poses"]
                facing = rotation.apply([-1. if bench else 1., 0., 0.])
                assert np.dot(pose["translation"], facing) > 0
                np.testing.assert_allclose(Rotation.from_quat(pose["quaternionXYZW"]).apply([0., 0., 1.]),
                                           facing, atol=1e-9)


def test_rack_rechecks_final_bar_and_body_and_leaves_other_fixtures_alone():
    from exercise_motion_v2.physics.clearance import fit_drawn_rack, drawn_checks, rack_pair
    from exercise_motion_v2.physics.native_foot import native_foot_payload
    from exercise_motion_v2.render.payload import center_xz

    points = standing(4)
    center = points[:, at("spine3")]
    half = np.array([0., 0., .3])
    equipment = equipment_constraints(points, NAMES, equipment=("BARBELL", "RACK"),
                                      handles={"bar": Handle(center - half, center + half, center)},
                                      pads=[], floor_y=0.)
    payload = dict(equipmentConstraints=equipment, nativeFootGeometry=native_foot_payload(),
                   frames=[dict(joints=dict(zip(NAMES, frame))) for frame in center_xz(points)])
    rack, bar = rack_pair(payload)
    # The simulation replaces the original handle path, including the last frame before wrap.
    bar["poses"][-1]["translation"][0] += .7
    payload["frames"][1]["joints"]["right_knee"][0] += .65
    def gaps():
        return [c for c in drawn_checks(payload) if c.name.startswith("rack_")]
    assert len(gaps()) == 2 and all(not c.passed for c in gaps())
    fit_drawn_rack(payload)
    assert all(c.passed and c.value >= .05 - 1e-9 for c in gaps())
    assert len(rack["poses"]) == 1
    assert rack_pair({"equipmentConstraints": {"scene": {"objects": [{"kind": "RACK"}]}}}) is None


def test_paired_anchors_are_squared_after_following_the_hands_into_the_simulation():
    anchors = np.array([[0., 3., -.2], [0., 3., .2]])
    shifts = np.array([[.01, 0., 0.], [.04, 0., 0.]])
    scene = {"objects": [{"kind": "RINGS", "tetherAnchor": a.tolist()} for a in anchors],
             "anchor_shift": shifts.tolist()}
    turn = Rotation.from_euler("y", 8., degrees=True).as_matrix()
    moved = anchors @ turn.T + shifts
    square_room(scene, standing(4), {}, turn)
    made = anchors @ turn.T + scene["anchor_shift"]
    np.testing.assert_allclose(made.mean(0), moved.mean(0))
    np.testing.assert_allclose(made[1] - made[0], [0., 0., np.linalg.norm(moved[1] - moved[0])], atol=1e-9)


def test_only_a_nearly_level_back_pad_is_made_flat():
    def up(degrees):
        return Rotation.from_quat(_levelled(Rotation.from_euler("z", degrees, degrees=True).as_quat())).apply([0, 1, 0])

    np.testing.assert_allclose(up(5), [0, 1, 0], atol=1e-6)
    assert up(30)[1] < .9


def test_a_pad_grown_after_compiling_is_still_touched():
    m = mujoco.MjModel.from_xml_string(
        '<mujoco><worldbody><geom name="pad" type="box" size=".05 .03 .05" contype="0" conaffinity="1"/>'
        '<body pos=".3 .035 0"><freejoint/><geom type="sphere" size=".016" contype="1" conaffinity="0"/></body>'
        '</worldbody></mujoco>')
    m.geom_size[0] = [.4, .03, .2]
    _rebound(m, 0)
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    assert d.ncon > 0


def test_a_straight_path_through_a_plumb_point_keeps_its_lean():
    joints = np.zeros((40, len(SMPL_NAMES), 3))
    height = .2 + .15 * np.sin(np.linspace(0, 2 * np.pi, 40, endpoint=False))
    for side, x in (("left", -.3), ("right", .3)):
        joints[:, SMPL_NAMES.index(f"{side}_wrist")] = np.stack([np.full(40, x), height, .2 * height], 1)
    grips = [("left_wrist", "right_wrist", .6)]
    camera = np.array([[0., 0., 1.], [0., -1., 0.]]), 1., np.array([1., 0., 0.]), 0
    pulled, _ = align.plan(joints, grips, *camera)
    kept, why = align.plan(joints, grips, *camera, plumbed={"left_wrist", "right_wrist"})
    assert pulled and not kept and "plumb" in why["implement"]


def test_flat_bench_shares_one_top_height_in_simulation_and_playback():
    from types import SimpleNamespace
    import xml.etree.ElementTree as ET
    from exercise_motion_v2.dynamics.simulate import align_flat_bench, pads_of

    pads = [dict(surfaceId="backrest"), dict(surfaceId="seat")]
    for angle in (0., 30.):
        q = Rotation.from_euler("z", angle, degrees=True).as_quat()[[3, 0, 1, 2]]
        xml = f"""<mujoco><worldbody>
            <geom name="back" type="box" pos="0 .5 0" size=".4 .03 .15" quat="{' '.join(map(str, q))}"/>
            <geom name="base" type="box" pos=".5 .46 0" size=".1 .02 .15" quat="1 0 0 0"/>
        </worldbody></mujoco>"""
        model = SimpleNamespace(m=mujoco.MjModel.from_xml_string(xml), supports=ET.fromstring(xml).findall('.//geom'))
        before = pads_of(model)
        align_flat_bench(model, pads)
        if angle:
            np.testing.assert_allclose(pads_of(model), before)
        else:
            np.testing.assert_allclose(pads_of(model)[:, 1], .48)
            np.testing.assert_allclose(model.m.geom_pos[:, 1] + model.m.geom_size[:, 1], .48)
