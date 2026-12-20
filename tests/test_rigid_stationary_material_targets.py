"""One rigid shoe owns one flat material frame across split stationary episodes."""
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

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


def test_free_leg_lift_preserves_shoe_orientation_and_other_leg():
    from exercise_motion_pkg.joint_plant_initialization import _lift_free_foot_frames

    rig, _, names, _, _ = _fixture()
    q = rig.initial.copy()
    ankle, foot = names.index("left_ankle"), names.index("left_foot")
    lifted = _lift_free_foot_frames(rig, q, "left", np.array([0., .008, 0., 0.]))
    delta = rig.decode(lifted) - rig.decode(q)
    np.testing.assert_allclose(delta[1, [ankle, foot]], [[0., .008, 0.]] * 2, atol=1e-10)
    np.testing.assert_allclose(delta[:, names.index("right_ankle")], 0., atol=1e-10)
    np.testing.assert_allclose(rig.global_rotations(lifted)[foot],
                               rig.global_rotations(q)[foot], atol=1e-10)
    np.testing.assert_array_equal(lifted[[0, 2, 3]], q[[0, 2, 3]])


def test_stationary_gap_eases_into_a_nonflat_seed_without_rebinding():
    from exercise_motion_pkg.joint_plant_initialization import _stationary_gap_seed_specs

    rig, points, names, _, _ = _fixture()
    hip, knee, ankle, toe = [names.index("right_" + part)
                             for part in ("hip", "knee", "ankle", "foot")]
    count = 16
    reference = np.repeat(points[:1], count, axis=0)
    length = np.linalg.norm(rig.offsets[toe])
    origin = reference[:, ankle]
    reference[:, knee] = origin + [0., .4, 0.]
    pitch = np.deg2rad(22.)
    reference[:, toe] = origin + length * np.array([0., -np.sin(pitch), np.cos(pitch)])
    flat = np.array([0., 0., length])
    rotation = Rotation.align_vectors(flat, rig.offsets[toe])[0].as_matrix()
    roll = np.ones(count, dtype=bool)
    roll[[0, -1]] = False
    pins = np.zeros(reference.shape[:2], dtype=bool)
    pins[roll, toe] = True
    fullsole = {"materialDerivedPins": pins, "orientations": {"right": {
        "frames": np.arange(count), "rollOnly": roll,
        "worldRotations": np.repeat(rotation[None], count, axis=0)}}}
    spec = dict(side="right", indices=(hip, knee, ankle, toe),
                targetAnkle=origin.copy(), targetToe=reference[:, toe].copy(),
                referenceAnkleAngle=np.zeros(count), ankleTolerance=np.deg2rad(15.))
    spec["targetToe"][~roll] = origin[~roll] + flat
    original = spec["targetToe"].copy()
    observations = dict(admissionJointNames=names, admissionContext=dict(reference=reference))
    seed, = _stationary_gap_seed_specs(rig, [spec], fullsole, observations, 30.)
    vectors = seed["targetToe"] - seed["targetAnkle"]
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), length)
    assert 0 < -vectors[1, 1] < -vectors[count // 2, 1] < length * np.sin(pitch)
    np.testing.assert_allclose(vectors[1], vectors[-2])
    np.testing.assert_array_equal(spec["targetToe"], original)
    np.testing.assert_array_equal(spec["referenceAnkleAngle"], 0.)


def test_mirrored_point_seed_keeps_pivot_and_partial_lift_at_loop_end():
    from exercise_motion_pkg.joint_plant_initialization import _stationary_gap_seed_specs
    from exercise_motion_pkg.support_geometry import TOLERANCE_METERS

    ankle, toe = np.array([0., .05, -.18]), np.array([0., 0., -.04])
    targets = np.tile([ankle, toe], (4, 1, 1))
    episode = dict(anchorId='shared', targetWorld=[0., 0., 0.],
                   surfaceNormal=[0., 1., 0.], worldXyzObserved=False)
    fullsole = dict(report={'mirroredPairCoupling': {'frameCount': 2}}, targets=targets,
                    coverage={'right': [dict(episode=episode, frames=np.arange(2))],
                              'left': [dict(frames=np.arange(4))]},
                    materialCoverage={'right': [dict(episode=episode, frames=np.arange(2, 4))]})
    spec = dict(side='right', indices=(None, None, 0, 1), targetAnkle=targets[:, 0].copy(),
                targetToe=targets[:, 1].copy(), ankleHeightEpisodeMask=np.zeros(4, bool))
    spec['targetAnkle'][2:, 1] += [.02, .01]
    seed, = _stationary_gap_seed_specs(None, [spec], fullsole, None, 30.)
    lift = seed['targetAnkle'][2:, 1] - ankle[1]
    assert 0 < lift[1] < lift[0] <= TOLERANCE_METERS
    for name in ('targetAnkle', 'targetToe'):
        np.testing.assert_allclose(np.linalg.norm(seed[name], axis=1), np.linalg.norm(spec[name][0]))
    episode['worldXyzObserved'] = True
    unchanged, = _stationary_gap_seed_specs(None, [spec], fullsole, None, 30.)
    np.testing.assert_array_equal(unchanged['targetAnkle'], spec['targetAnkle'])


def test_mirrored_anchor_uses_only_confirmed_rows_across_stance_fragments():
    from exercise_motion_pkg.joint_plant_initialization import _native_fullsole_track_mirror_pair

    def episode(side, first, last):
        return dict(startFrame=first, endFrame=last, anchorId=side, mode='stationary',
                    regionRole='full_sole', surfaceNormal=[0., 1., 0.],
                    targetWorld=[.2 if side == 'right' else -.2, 0., 0.])

    tracks = dict(version=2, left=dict(active=[True]*4, episodes=[episode('left', 0, 3)]),
                  right=dict(active=[True]*4, episodes=[episode('right', 0, 1),
                                                         episode('right', 3, 3)]))
    pair = _native_fullsole_track_mirror_pair(tracks, 4, True)
    np.testing.assert_array_equal(pair['frames'], [0, 1, 3])
    tracks['right']['episodes'][1]['anchorId'] = 'another-step'
    assert _native_fullsole_track_mirror_pair(tracks, 4, True) is None
