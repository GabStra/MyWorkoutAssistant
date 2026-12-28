import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.physics.drawn_body import (BoxPad, DrawnBody, box_penetration, floor_heights, head_penetration,
                                                   load_movement,
                                                   lowest_points)
from exercise_motion_v2.physics.native_foot import native_foot_payload
from exercise_motion_v2.physics.torso import torso_shell

# A standing body; left is +x, forward is +z.
HALF = {"hip": (.09, .92, 0.), "knee": (.09, .50, 0.), "ankle": (.09, .09, 0.), "foot": (.09, .03, .13),
        "collar": (.05, 1.40, 0.), "shoulder": (.19, 1.43, 0.), "elbow": (.23, 1.15, 0.), "wrist": (.25, .90, 0.),
        "hand": (.26, .82, 0.)}
MIDLINE = {"pelvis": (0., .95, 0.), "spine1": (0., 1.06, 0.), "spine2": (0., 1.19, 0.), "spine3": (0., 1.30, 0.),
           "neck": (0., 1.50, 0.), "head": (0., 1.64, .04)}


def _standing(frames=2):
    joints = dict(MIDLINE)
    for part, (x, y, z) in HALF.items():
        joints[f"left_{part}"], joints[f"right_{part}"] = (x, y, z), (-x, y, z)
    return np.repeat(np.array([joints[n] for n in SMPL_NAMES], float)[None], frames, axis=0)


def _supine(frames=2, height=.10):
    """The standing body laid on its back with its joint plane ``height`` above y = 0."""
    p = _standing(frames)
    return np.stack([p[..., 0], p[..., 2] + height, -p[..., 1]], axis=-1)


def _body(points):
    return DrawnBody(points, SMPL_NAMES, native_foot_payload()["sides"])


def _pad(center, half, frames=2):
    return BoxPad(np.tile(np.asarray(center, float), (frames, 1)), np.tile(np.eye(3), (frames, 1, 1)),
                  np.array([-half[0], -.055, -half[1]]), np.array([half[0], 0., half[1]]))


def test_head_is_drawn_well_past_the_head_joint():
    body = _body(_standing())
    head = body.frame(0)["head"][0]
    sw = np.linalg.norm(body.points[0, SMPL_NAMES.index("left_shoulder")]
                        - body.points[0, SMPL_NAMES.index("right_shoulder")])
    neck, joint = np.array(MIDLINE["neck"]), np.array(MIDLINE["head"])
    # Crown ring sits 1.02 head heights from the neck; a head height is at least .45 shoulder widths.
    reach = np.linalg.norm(head - neck, axis=1).max()
    assert reach > 1.02 * max(np.linalg.norm(joint - neck) * 1.65, sw * .45)
    assert head[:, 1].max() > joint[1] + .05


def test_floor_heights_name_the_part_under_the_floor():
    body = _body(_supine(height=.07))
    lowest, parts = lowest_points(floor_heights(body, 0.))
    assert lowest[0] < -.02 and parts[0] in {"head", "torso", "hips"}
    heights = floor_heights(body, 0.)
    assert heights["head"][0] < 0 and heights["left_hand"][0] > heights["head"][0]


def test_lifting_the_body_clears_the_floor_by_the_same_amount():
    low = floor_heights(_body(_supine(height=.10)), 0.)
    high = floor_heights(_body(_supine(height=.60)), 0.)
    for part in low:
        assert high[part] - low[part] == pytest.approx(.5, abs=1e-9)


def test_torso_vertices_are_the_shared_shell():
    body = _body(_standing())
    parts = body.frame(0)
    drawn = np.concatenate([parts[n][0] for n in ("hips", "torso")])
    shell = torso_shell(body.points, SMPL_NAMES, axes=np.tile(
        np.array([[-1., 0, 0], [0, 1., 0], [0, 0, -1.]]), (2, 1, 1)))[0]
    assert drawn[:, 1].min() == pytest.approx(shell[:, 1].min(), abs=1e-9)


def test_pad_depth_counts_a_face_crossing_between_vertices():
    body = _body(_supine(height=.50))
    vertices = body.frame(0)["left_thigh"][0]
    # A sliver of pad mid-thigh, narrower than the gaps between the mesh rings.
    z = -(HALF["hip"][1] - .07)
    top = vertices[:, 1].min() + .02
    pad = _pad((HALF["hip"][0], top, z), (.03, .006))
    local = vertices - pad.center[0]
    assert not np.all((local > pad.low) & (local < pad.high), axis=1).any()
    depth, overlap = box_penetration(body, [pad])
    assert depth["left_thigh"][0] > .005
    assert 0 < overlap["left_thigh"][0] <= depth["left_thigh"][0] + 1e-12


def test_pad_under_the_body_is_clear():
    depth, _ = box_penetration(_body(_supine(height=.50)), [_pad((0., .20, -1.1), (.2, .6))])
    assert max(d.max() for d in depth.values()) == 0.


def test_load_movement_reads_pads_fists_and_floor():
    points = _standing()
    payload = {
        "renderFloorY": .01, "loop": {"enabled": True},
        "nativeFootGeometry": native_foot_payload(),
        "frames": [{"joints": dict(zip(SMPL_NAMES, row.tolist()))} for row in points],
        "equipmentConstraints": {"scene": {"objects": [{
            "contacts": {"left_hand": [0, 0, 0]},
            "parts": [{"shape": "cylinder", "role": "grip", "start": [-.075, 0, 0], "end": [.075, 0, 0],
                       "radius": .015},
                      {"shape": "box", "role": "pad", "start": [-.2, -.055, -.1], "end": [.2, 0, .1],
                       "radius": .0275}],
            "poses": [{"translation": [.26, .02, 0], "quaternionXYZW": [0, 0, 0, 1]}]}]}},
    }
    body, floor, pads = load_movement(payload)
    assert floor == .01 and len(pads) == 1 and pads[0].center.shape == (2, 3)
    # The fist reaches .03 m below the held handle, lower than the hand's own mesh.
    assert floor_heights(body, floor)["left_hand"][0] == pytest.approx(.02 - .03 - .01, abs=1e-6)


def test_missing_foot_profile_is_rejected():
    feet = {side: {k: v for k, v in row.items() if k != "footProfile"}
            for side, row in native_foot_payload()["sides"].items()}
    with pytest.raises(ValueError):
        DrawnBody(_standing(), SMPL_NAMES, feet).frame(0)


def test_head_penetration_sees_the_crown_and_a_plate_but_not_a_bar_in_front_of_the_face():
    frames = [{"joints": dict(zip(SMPL_NAMES, row.tolist()))} for row in _standing()]
    payload = {"frames": frames, "nativeFootGeometry": native_foot_payload()}
    head = load_movement(payload)[0].frame(0)["head"][0]
    high, middle = head.max(0), head.mean(0)

    def depth(half, radius, at):
        part = {"shape": "cylinder", "role": "grip", "start": [0., 0., -half], "end": [0., 0., half],
                "radius": radius}
        obj = {"kind": "BARBELL", "contacts": {}, "parts": [part],
               "poses": [{"translation": list(at), "quaternionXYZW": [0., .5 ** .5, 0., .5 ** .5]}]}  # across the body
        held = dict(payload, equipmentConstraints={"scene": {"objects": [obj]}})
        return head_penetration(held, load_movement(held)[0])

    crown = np.array([middle[0], high[1], middle[2]])
    assert depth(.6, .02, crown) > .012
    assert depth(.6, .02, [middle[0], middle[1], high[2] + .03]) == 0.  # in front of the face
    # a plate over the head reaches it only when its rim comes down to the crown
    assert depth(.035, .2, crown + [0., .18, 0.]) > .012
    assert depth(.035, .2, crown + [0., .22, 0.]) == 0.
