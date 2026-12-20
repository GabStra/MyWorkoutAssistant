"""One rigid shoe owns one flat material frame across split stationary episodes."""
import json
from pathlib import Path

import numpy as np

from exercise_motion_pkg.contact_interpolation import (
    reconcile_rigid_stationary_material_targets,
    stationary_material_support_groups,
)
from exercise_motion_pkg.controlled_motion import FixedRig
from exercise_motion_pkg.native_material_frames import freeze_material_frames


def _fixture():
    stance = json.loads(
        (Path(__file__).parent / "fixtures" / "sequence_stabilization_stance.json")
        .read_text())
    names = list(stance["joints"])
    point = np.asarray([stance["joints"][name] for name in names], dtype=float)
    points = np.repeat(point[None], 4, axis=0)
    rig = FixedRig(points, names)
    ankle, foot = names.index("right_ankle"), names.index("right_foot")
    bone = points[:, foot] - points[:, ankle]
    length = float(np.linalg.norm(bone[0]))
    forward = bone / np.linalg.norm(bone, axis=1, keepdims=True)
    lateral = np.cross(forward, np.array([0., 1., 0.]))
    lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
    angles = np.array([0.10, -0.15, 0.20, -0.08])
    from scipy.spatial.transform import Rotation
    side_axes = np.asarray([
        Rotation.from_rotvec(forward[index] * angle).apply(lateral[index])
        for index, angle in enumerate(angles)])
    common = {
        "mode": "stationary", "primitiveId": "wearShoe:right_ankle->right_foot",
        "referenceLengthMeters": length, "surfaceNormal": [0., 1., 0.],
        "planeOffsetMeters": 0., "worldXyzObserved": False,
        "triangleIndex": 10, "barycentric": [0.2, 0.4, 0.4],
    }
    fullsole = {
        **common, "startFrame": 0, "endFrame": 1, "anchorId": "full",
        "regionRole": "full_sole", "materialOffsetLocalMeters": [0.15, 0.04, 0.02],
        "targetWorld": [0.10, 0.01, 0.20],
        "soleNormalLocalMeters": [0., 0., 1.],
    }
    forefoot = {
        **common, "startFrame": 2, "endFrame": 3, "anchorId": "fore",
        "regionRole": "forefoot", "materialOffsetLocalMeters": [0.15, -0.04, 0.02],
        "targetWorld": [0.16, -0.01, 0.14],
    }
    track = {
        "active": [True] * 4,
        "directions": forward.tolist(),
        "sideAxes": side_axes.tolist(),
        "anchorIds": ["full", "full", "fore", "fore"],
        "episodes": [fullsole, forefoot],
    }
    tracks = {"version": 2, "right": track}
    side_axes_by_side = {
        "left": np.tile([1., 0., 0.], (4, 1)),
        "right": side_axes,
    }
    return rig, points, names, tracks, side_axes_by_side


def test_split_stationary_episodes_reconcile_to_one_rigid_shoe_target():
    rig, points, names, tracks, side_axes = _fixture()
    groups = stationary_material_support_groups(tracks["right"], "right", 4)
    assert len(groups) == 1 and groups[0]["reconciled"] is True
    reconcile_rigid_stationary_material_targets(
        tracks, points, names, side_axes=side_axes)
    episodes = tracks["right"]["episodes"]
    first = np.asarray(episodes[0]["targetWorld"], dtype=float)
    second = np.asarray(episodes[1]["targetWorld"], dtype=float)
    difference = second - first
    # Same rigid shoe geometry: target spacing equals the fixed material offset
    # spacing and lies in the support plane rather than in source ankle roll.
    expected = (
        np.asarray(episodes[1]["materialOffsetLocalMeters"])
        - np.asarray(episodes[0]["materialOffsetLocalMeters"]))
    assert abs(np.linalg.norm(difference) - np.linalg.norm(expected)) < 1e-10
    assert abs(first[1]) < 1e-10 and abs(second[1]) < 1e-10
    assert abs(float(np.dot(difference, [0., 1., 0.]))) < 1e-10


def test_freeze_material_frames_binds_one_axis_for_whole_stationary_group():
    rig, points, names, tracks, side_axes = _fixture()
    reconcile_rigid_stationary_material_targets(
        tracks, points, names, side_axes=side_axes)
    binding = freeze_material_frames(rig, tracks, side_axes)
    entries = binding["stationaryLocalBindings"]["right_ankle->right_foot"]
    assert len(entries) == 1
    assert entries[0]["startFrame"] == 0 and entries[0]["endFrame"] == 3
    assert entries[0]["activeFrames"] == [0, 1, 2, 3]
    axis = np.asarray(entries[0]["localSideAxis"], dtype=float)
    assert abs(float(np.linalg.norm(axis)) - 1.) < 1e-9
