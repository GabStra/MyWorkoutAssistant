"""Both hands use the same anatomical convention without copying either arm."""
import numpy as np
import pytest

from exercise_motion_v2.physics.grip_selection import PARTS, measure_grip, select_grip
from exercise_motion_v2.render.equipment import equipment_constraints

NAMES = tuple(f"{side}_{joint}" for side in ("left", "right")
              for joint in ("shoulder", "elbow", "wrist", "hand"))


def arms(width=.46):
    x = width / 2
    right = np.array([[x, .1, -.2], [x, 0, 0], [x, .28, 0], [x, .35, .05]])
    return np.repeat(np.vstack((right * [-1, 1, 1], right))[None], 3, axis=0)


def test_one_angle_avoids_arm_and_preserves_mirror_geometry():
    points = arms()
    points[1, [3, 7], 2] *= .8
    assert measure_grip(points, NAMES, 0).arm_clearance_m < 0
    choice = select_grip(points, NAMES)
    assert choice.clearance_m > 0
    left, right = choice.handles.values()
    np.testing.assert_allclose(left.start * [-1, 1, 1], right.start)
    np.testing.assert_allclose(left.end * [-1, 1, 1], right.end)
    dense = measure_grip(np.repeat(points, 2, axis=0), NAMES, choice.angle_deg)
    np.testing.assert_allclose(dense.margins_m, choice.margins_m.repeat(2))


def test_each_handle_follows_its_own_forearm():
    points = arms()
    points[1, 6:] += [.04, 0., .02]
    choice = select_grip(points, NAMES)
    for i, handle in enumerate(choice.handles.values()):
        arm = points[:, i * 4 + 2] - points[:, i * 4 + 1]
        np.testing.assert_allclose(np.sum((handle.end - handle.start) * arm, axis=1), 0, atol=1e-12)
    assert not np.allclose(choice.handles["right"].center[1], choice.handles["right"].center[0])
    np.testing.assert_allclose(choice.handles["left"].center[1], choice.handles["left"].center[0])


def test_pair_gap_detects_plate_overlap_and_impossible_fit_stays_negative():
    points = arms(.24)
    points[:, [3, 7], 1:] = [.37, 0.]  # straight wrists isolate plate interference
    assert measure_grip(points, NAMES, 90).plate_clearance_m < 0
    assert select_grip(points, NAMES).clearance_m > 0
    assert select_grip(arms(.04), NAMES).clearance_m < 0


def test_cylinder_bounds_match_exported_object():
    points = arms()
    grip = select_grip(points, NAMES)
    scene = equipment_constraints(points, NAMES, equipment=("DUMBBELLS",), handles=grip.handles,
                                  pads=(), floor_y=0)["scene"]
    for obj in scene["objects"]:
        cylinders = []
        for part in obj["parts"]:
            a, b = part["start"][0], part["end"][0]
            cylinders.append(((a + b) / 2, abs(a - b) / 2, part["radius"]))
        np.testing.assert_allclose(PARTS, cylinders)


def test_unresolved_forearm_is_not_assumed_to_be_vertical():
    points = arms()
    points[1, NAMES.index("left_wrist")] = points[1, NAMES.index("left_elbow")]
    with pytest.raises(ValueError, match="unresolved grip"):
        select_grip(points, NAMES)


def test_single_implement_only_uses_declared_arm_and_follows_exported_slerp():
    from scipy.spatial.transform import Rotation, Slerp
    from exercise_motion_v2.physics.grip_selection import sample_grip
    from exercise_motion_v2.render.payload import center_xz

    points = arms()
    points[1, 2:4, 2] += .04
    choice = select_grip(points, NAMES, ("left",))
    obj, = equipment_constraints(points, NAMES, equipment=("DUMBBELL",), handles=choice.handles,
                                 pads=[], floor_y=-1.)["scene"]["objects"]
    assert obj["contacts"] == {"left_hand": [0, 0, 0]}
    positions = np.array([.5, 1.5, 2.5])
    samples = sample_grip(choice, points, NAMES, positions, True)
    assert list(samples.handles) == ["left"]
    poses = obj["poses"] + [obj["poses"][0]]
    rotations = Rotation.from_quat([p["quaternionXYZW"] for p in poses])
    axis = Slerp(np.arange(4), rotations)(positions).apply([1, 0, 0])
    handle = samples.handles["left"]
    np.testing.assert_allclose(handle.end - handle.start, .15 * axis, atol=1e-12)
    translations = np.array([p["translation"] for p in poses])
    np.testing.assert_allclose(handle.center + center_xz(points)[0, 0] - points[0, 0],
                               .5 * (translations[:-1] + translations[1:]), atol=1e-12)
