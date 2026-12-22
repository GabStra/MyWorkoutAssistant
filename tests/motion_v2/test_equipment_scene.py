"""Equipment pose and geometry regressions independent of retained motion files."""
import json
from dataclasses import replace

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_v2.physics.grip import Handle
from exercise_motion_v2.physics.support import Pad
from exercise_motion_v2.render.equipment import equipment_constraints
from exercise_motion_v2.render.payload import center_xz


NAMES = ("left_hip", "right_hip", "spine3", "left_hand", "right_hand")


def geometry():
    points = np.broadcast_to(np.array([[-.1, .6, 0.], [.1, .6, 0.], [-.3, .9, 0.],
                                       [0., 1., -.2], [0., 1., .2]]), (3, 5, 3)).copy() + [3., 0., -2.]
    points[:, 3:, 1] += np.arange(3)[:, None] * .1
    pads = [Pad("backrest", np.array([2.7, .8, -2.]), Rotation.from_euler("z", -.4).as_matrix(),
                .38, .14, ("spine3",)),
            Pad("seat", np.array([3., .52, -2.]), np.eye(3), .13, .14, ("left_hip", "right_hip"))]
    half = .075 * np.array([[.6, .8, 0.], [0., 1., 0.], [-.6, .8, 0.]])
    handles = {}
    for side in ("right", "left"):
        center = points[:, NAMES.index(side + "_hand")]
        handles[side] = Handle(center - half, center + half, center)
    return points, pads, handles


def test_equipment_centres_and_native_axes_follow_the_same_exported_skeleton():
    points, pads, handles = geometry()
    original = points.copy()
    result = equipment_constraints(points, NAMES, equipment=("DUMBBELLS", "BENCH"), handles=handles,
                                   pads=pads, floor_y=.1)
    scene = json.loads(json.dumps(result, allow_nan=False))["scene"]
    assert scene["provenance"] == "inferred" and scene["gripFrame"] == "displayed_palm"
    assert [item["kind"] for item in scene["objects"]] == ["DUMBBELL", "DUMBBELL", "BENCH", "BENCH"]
    centred = center_xz(points)
    for side, obj in zip(("left", "right"), scene["objects"][:2], strict=True):
        assert obj["contacts"] == {side + "_hand": [0, 0, 0]}
        np.testing.assert_allclose([p["translation"] for p in obj["poses"]], centred[:, NAMES.index(side + "_hand")])
        axes = Rotation.from_quat([p["quaternionXYZW"] for p in obj["poses"]]).as_matrix()
        np.testing.assert_allclose(axes[:, :, 0], (handles[side].end - handles[side].start) / .15, atol=1e-12)
        np.testing.assert_allclose(axes[:, :, 2], np.tile([0, 0, 1], (3, 1)), atol=1e-12)
        assert [p["role"] for p in obj["parts"]] == ["grip", "frame", "weight", "frame", "weight"]
        assert obj["parts"][2]["profile"][::4] == [[0., .5641026], [.5, 1.], [1., .5641026]]
    for pad, obj in zip(pads, scene["objects"][2:], strict=True):
        assert obj["surfaceId"] == pad.surface and len(obj["poses"]) == 1
        pose = obj["poses"][0]
        axes = Rotation.from_quat(pose["quaternionXYZW"]).as_matrix()
        np.testing.assert_allclose(axes, pad.axes, atol=1e-12)
        np.testing.assert_allclose(pose["translation"], pad.center + centred[0, 0] - points[0, 0], atol=1e-12)
        box, post, foot = obj["parts"][:3]
        assert box["end"] == [pad.half_x, 0., pad.half_z]
        assert box["start"][1] == post["start"][1] == -pad.thickness
        assert (axes @ post["end"] + pose["translation"])[1] - foot["radius"] == pytest.approx(.1)
    np.testing.assert_array_equal(points, original)


def test_declared_equipment_requires_matching_physics_inputs():
    points, pads, handles = geometry()
    with pytest.raises(ValueError, match="declaration"):
        equipment_constraints(points, NAMES, equipment=("DUMBBELLS",), handles=handles, pads=pads, floor_y=.1)
    with pytest.raises(ValueError, match="incomplete posterior bench"):
        equipment_constraints(points, NAMES, equipment=("BENCH",), handles={}, pads=pads[:1], floor_y=.1)
    bad = replace(handles["left"], end=handles["left"].start)
    with pytest.raises(ValueError, match="template"):
        equipment_constraints(points, NAMES, equipment=("DUMBBELL",), handles={"left": bad}, pads=[], floor_y=.1)
