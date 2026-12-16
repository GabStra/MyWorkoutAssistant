"""Opt-in contact manifold sampling must agree with the unweighted owner."""
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.contact_interpolation import sample_contact_foot_tracks
from exercise_motion_pkg.rig_playback import decode_rig, sample_rig_pose_coordinates, sample_rig


def _fixture_rig():
    fixture = json.loads((Path(__file__).resolve().parents[1] /
        "motion-renderer/src/test/resources/fixed-rig-reach-repair-parity.json").read_text())
    rig = fixture["rig"]
    rig["_nativeFootGeometryForSampling"] = fixture["nativeFootGeometry"]
    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
    scale = foot_scale_from_pose(decode_rig(rig, rig["coordinates"])[0], rig["jointNames"])
    rig["_nativeFootScaleForSampling"] = scale
    return rig


def test_stationary_to_rolling_handoff_blends_endpoint_projection_operators():
    from exercise_motion_pkg.contact_interpolation import (
        _native_episode_by_frame, _native_material_points_at_poses,
        native_lowest_admissible_sole_point,
    )
    rig = _fixture_rig()
    rig["contactFootTracks"]["projectionMode"] = "continuous"
    cursors = np.array([39.25, 39.5, 39.75])
    points, axes = sample_rig(rig, cursors, wrap=True, return_side_axes=True)
    q = sample_rig_pose_coordinates(rig, cursors, wrap=True)
    incoming = decode_rig(rig, q)
    episodes = _native_episode_by_frame(rig["contactFootTracks"]["right"])
    geometry = rig["_nativeFootGeometryForSampling"]["sides"]["right"]
    scale = rig["_nativeFootScaleForSampling"]
    ankle, foot = (rig["jointNames"].index("right_"+part) for part in ("ankle", "foot"))
    projected_direction = points[:, foot]-points[:, ankle]
    projected_foot = incoming[:, ankle]+projected_direction
    material = _native_material_points_at_poses(
        incoming[:, ankle], projected_foot, axes["right"],
        [episodes[39]]*len(cursors), geometry, scale)
    for row, cursor in enumerate(cursors):
        lowest, normal = native_lowest_admissible_sole_point(
            incoming[row, ankle], projected_foot[row], axes["right"][row],
            episodes[40], geometry, scale)
        fraction = cursor-39
        blend = fraction*fraction*(3-2*fraction)
        stationary = np.asarray(episodes[39]["targetWorld"])-material[row]
        rolling = normal*(episodes[40]["planeOffsetMeters"]-normal@lowest)
        # This is a blend of endpoint projection operators on the incoming
        # pose, not an implicit solve of their residuals on the output pose.
        np.testing.assert_allclose(
            points[row, ankle]-incoming[row, ankle],
            (1-blend)*stationary+blend*rolling, atol=1e-12)
    for part in ("knee", "ankle", "foot"):
        joint = rig["jointNames"].index("right_"+part)
        parent = rig["parents"][joint]
        np.testing.assert_allclose(
            np.linalg.norm(points[:, joint]-points[:, parent], axis=1),
            np.linalg.norm(rig["offsets"][joint]), atol=1e-12)


def test_reduced_chart_couples_root_rotation_without_rotating_planted_shoes():
    from types import SimpleNamespace
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.coupled_trajectory_initialization import (
        ContactTransitionCoordinates, ProductionTrajectory,
    )
    from test_joint_plant_initialization import _stance

    names, points = _stance(12)
    rig = FixedRig(points, names)
    joints = list(rig.active)
    slots = [rig.slots[j] for j in joints]
    width = 3+3*len(joints)
    problem = SimpleNamespace(
        rig=rig, count=12, cyclic=True, baseline=rig.initial, joints=joints,
        slots=slots, width=width, pose_size=12*width,
        rotations=[Rotation.from_rotvec(rig.initial[:, slot:slot+3]) for slot in slots])
    problem.pose_coordinates = lambda v: ProductionTrajectory.pose_coordinates(problem, v)
    problem.coordinates = problem.pose_coordinates
    chart = ContactTransitionCoordinates(problem, np.zeros(problem.pose_size),
                                         side="right", knots=[0, 3, 6, 9])
    controls = chart.initial.copy()
    controls[:, 4] += .1  # root rotation about world Y, not shoe yaw
    value = chart.expand(controls.ravel())
    recovered = chart.recover(value)
    np.testing.assert_allclose(chart.expand(recovered), value, atol=1e-12)
    q = problem.pose_coordinates(value)
    original, changed = rig.global_rotations(rig.initial), rig.global_rotations(q)
    assert np.max(abs(changed[rig.root]-original[rig.root])) > .05
    for side in ("left", "right"):
        foot = names.index(side+"_foot")
        np.testing.assert_allclose(changed[foot], original[foot], atol=1e-12)
    np.testing.assert_allclose(q[:, :3], rig.initial[:, :3], atol=1e-12)
    # A knee pole change preserves the incoming ankle, rather than inventing a
    # competing ankle target; the actual support target remains owned by IK.
    controls = chart.initial.copy()
    controls[:, 6] += .2
    posed = rig.decode(problem.pose_coordinates(chart.expand(controls.ravel())))
    baseline = rig.decode(rig.initial)
    np.testing.assert_allclose(posed[:, names.index("right_ankle")],
                               baseline[:, names.index("right_ankle")], atol=1e-12)
    torso_chart = ContactTransitionCoordinates(
        problem, np.zeros(problem.pose_size), side="right",
        knots=[0, 3, 6, 9], torso_joint="spine2")
    torso_controls = np.r_[torso_chart.initial.ravel(), [.003, 0., 0.]]
    torso_pose = rig.decode(problem.pose_coordinates(torso_chart.expand(torso_controls)))
    for side in ("left", "right"):
        for part in ("hip", "knee", "ankle", "foot"):
            index = names.index(side+"_"+part)
            np.testing.assert_allclose(torso_pose[:, index], baseline[:, index], atol=1e-12)


def test_continuous_projection_matches_full_contact_without_changing_keys():
    from exercise_motion_pkg.controlled_motion import _validated_native_tracks

    rig = _fixture_rig()
    scale = rig["_nativeFootScaleForSampling"]
    # This fixture intentionally contains a fractional overreach at 21.0625.
    # Use the measured reachable side of the same transition, not that invalid row.
    cursors = np.array([0.25, 0.5, 0.75])
    q = sample_rig_pose_coordinates(rig, cursors, wrap=True)
    expected, expected_axes = sample_contact_foot_tracks(
        rig, cursors, decode_rig(rig, q), wrap=True, preserve_keys=False,
        native_foot_geometry=rig["_nativeFootGeometryForSampling"], foot_scale=scale,
        return_side_axes=True)
    keys = np.arange(len(rig["coordinates"]), dtype=float)
    before = sample_rig(rig, keys, wrap=True)
    rig["contactFootTracks"]["projectionMode"] = "continuous"
    _validated_native_tracks(rig["contactFootTracks"], len(rig["coordinates"]))
    actual, axes = sample_rig(rig, cursors, wrap=True, return_side_axes=True)
    np.testing.assert_allclose(actual, expected, atol=1e-12)
    for side in axes:
        np.testing.assert_allclose(axes[side], expected_axes[side], atol=1e-12)
    np.testing.assert_allclose(sample_rig(rig, keys, wrap=True), before, atol=1e-12)
    rig["contactFootTracks"]["projectionMode"] = "unknown"
    with pytest.raises(ValueError, match="projectionMode"):
        sample_rig(rig, cursors, wrap=True)
    with pytest.raises(ValueError, match="projectionMode"):
        _validated_native_tracks(rig["contactFootTracks"], len(rig["coordinates"]))
