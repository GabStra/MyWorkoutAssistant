import numpy as np
import pytest
import json
import os
from pathlib import Path

from exercise_motion_pkg.main_path_cleanup import temporal_outliers
from exercise_motion_pkg.rig_playback import decode_rig


def test_angular_objective_preserves_turns_and_detects_axial_pulse():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.main_path_cleanup import angular_acceleration

    time = np.arange(120)/120
    # Cross the quaternion/rotvec branch while retaining a legitimate turn.
    frames = Rotation.from_rotvec(
        np.c_[np.zeros((120, 2)), 2.8+time*2]).as_matrix()[:, None]
    np.testing.assert_allclose(
        angular_acceleration(frames, 120, wrap=False), 0., atol=1e-10)
    damaged = frames.copy()
    damaged[60, 0] = Rotation.from_rotvec([0., 0., .3]).as_matrix() @ damaged[60, 0]
    assert np.linalg.norm(angular_acceleration(damaged, 120, wrap=False), axis=-1).max() > 1000


@pytest.mark.skipif(not os.environ.get("MAIN_PATH_RETAINED_CHECKS"),
                    reason="explicit local retained replay only")
@pytest.mark.parametrize("name", ["wood", "lunge"])
@pytest.mark.parametrize("material_objective", [False, True])
def test_sampled_objective_key_change_has_declared_sparse_dependencies(name, material_objective):
    from copy import deepcopy
    from exercise_motion_pkg.main_path_cleanup import sampled_path_rows
    from exercise_motion_pkg.native_material_frames import material_axes
    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
    from exercise_motion_pkg.rig_playback import sample_rig
    from exercise_motion_pkg.controlled_motion import hinge_coordinates, source_hinge_reliability

    payload = json.loads(
        (Path(".scratch/main-path-cleanup")/name/"candidate.json").read_text())
    rig = deepcopy(payload["fixedRig"])
    original = deepcopy(rig)
    q = np.asarray(rig["coordinates"])
    count = len(q)
    wrap = payload["loop"]["enabled"]
    scale = foot_scale_from_pose(decode_rig(rig, q)[0], rig["jointNames"])
    geometry = payload.get("nativeFootGeometry", rig.get("_nativeFootGeometryForSampling"))
    clock = (np.arange(count)[:, None]+np.arange(4)/4).ravel()
    if not wrap:
        clock = np.minimum(clock, count-1)
    reference = sample_rig(rig, clock, wrap=wrap, native_foot_geometry=geometry, foot_scale=scale)
    parent, bend, strength = hinge_coordinates(reference, rig["jointNames"])
    hinges = (parent, bend, source_hinge_reliability(parent, bend, strength, 4*payload["fps"]))

    def evaluate(coordinates):
        current = {**rig, "coordinates": coordinates.tolist()}
        points = decode_rig(current, coordinates)
        axes = material_axes(current, np.arange(count), coordinates=coordinates)
        return sampled_path_rows(
            current, points, axes, rig["contactFootTracks"],
            geometry=geometry, scale=scale,
            floor=payload["renderFloorY"], fps=payload["fps"], wrap=wrap,
            material_objective=material_objective, reference_samples=reference,
            reference_hinges=hinges if material_objective else None)

    baseline = evaluate(q)
    assert np.isfinite(baseline).all()
    for key in (0, count//2, count-1):
        changed = q.copy()
        changed[key, :3] += [1e-5, 2e-5, -1e-5]
        changed[key, 3:] += np.linspace(-1e-5, 1e-5, q.shape[1]-3)
        rows = evaluate(changed)
        allowed = {
            frame for frame in range(count)
            if key in {
                (frame+offset) % count if wrap
                else min(count-1, max(0, frame+offset))
                for offset in range(-2, 3)
            }
        }
        outside = list(set(range(count))-allowed)
        np.testing.assert_allclose(rows[outside], baseline[outside], atol=1e-10, rtol=0)
        assert np.max(abs(rows-baseline)) > 1e-6
    assert rig == original  # Residual evaluations must not mutate evidence/tracks.


@pytest.mark.skipif(not os.environ.get("MAIN_PATH_RETAINED_CHECKS"),
                    reason="explicit local retained replay only")
def test_axial_shoe_rotation_is_invisible_to_joint_center_fidelity():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.native_material_frames import material_axes
    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices

    p = json.loads(Path(".scratch/main-path-cleanup/lunge/candidate.json").read_text())
    rig = p["fixedRig"]
    q = np.asarray(rig["coordinates"])
    names = rig["jointNames"]
    foot, ankle = names.index("left_foot"), names.index("left_ankle")
    slot = rig["rotationJointNames"].index("left_foot")
    columns = slice(3+3*slot, 6+3*slot)
    offset = np.asarray(rig["offsets"][foot])
    changed = q.copy()
    changed[55, columns] = (
        Rotation.from_rotvec(q[55, columns])
        * Rotation.from_rotvec(offset/np.linalg.norm(offset)*np.pi/4)).as_rotvec()
    before, after = decode_rig(rig, q), decode_rig(rig, changed)
    np.testing.assert_allclose(before, after, atol=1e-12, rtol=0)
    meshes = []
    for coordinates, points in ((q, before), (changed, after)):
        axes = material_axes(rig, np.arange(len(q)), coordinates=coordinates)
        meshes.append(shoe_vertices(
            points[:, ankle], points[:, foot], axes["left"], None,
            foot_scale_from_pose(points[0], names),
            native_geometry=rig["_nativeFootGeometryForSampling"]["sides"]["left"]))
    assert np.linalg.norm(meshes[1][55]-meshes[0][55], axis=1).max() > .02


def test_isolated_glitch_not_fast_smooth_asymmetry():
    time = np.arange(55)/30.
    clean = np.stack([time**3, 2*time**2, -.3*time], axis=1)[:, None, :]
    clean = np.concatenate([clean, clean*[-.5, 1., 2.]], axis=1)
    mask, _, _ = temporal_outliers(clean, time)
    assert not mask.any()
    damaged = clean.copy()
    damaged[25, 1, 0] += .12
    mask, predicted, _ = temporal_outliers(damaged, time)
    assert mask[25, 1]
    assert not mask[:, 0].any()
    np.testing.assert_allclose(predicted[25], clean[25], atol=1e-10)


def test_invalid_clock_is_not_silently_retimed():
    with pytest.raises(ValueError, match="clock"):
        temporal_outliers(np.zeros((8, 2, 3)), np.zeros(8))


@pytest.mark.skipif(not os.environ.get("MAIN_PATH_RETAINED_CHECKS"),
                    reason="explicit local retained replay only")
@pytest.mark.parametrize("name", ["wood", "lunge"])
def test_retained_candidate_preserves_clock_evidence_material_and_fixed_lengths(name):
    directory = Path(".scratch/main-path-cleanup")/name
    report = json.loads((directory/"comparison.json").read_text())
    candidate = json.loads((directory/"candidate.json").read_text())
    original = json.loads(Path(report["input"]).read_text())
    original = original.get("export_payload", original)
    assert candidate["sourceFootSupportEvidence"] == original["sourceFootSupportEvidence"]
    assert candidate["sourcePoseReference"] == original["sourcePoseReference"]
    assert candidate["fixedRig"]["materialFrames"] == original["fixedRig"]["materialFrames"]
    for before, after in zip(original["frames"], candidate["frames"], strict=True):
        assert {k: v for k, v in before.items() if k != "joints"} == {
            k: v for k, v in after.items() if k != "joints"}
    rig = candidate["fixedRig"]
    points = decode_rig(rig, rig["coordinates"])
    for joint, parent in enumerate(rig["parents"]):
        if parent >= 0:
            np.testing.assert_allclose(
                np.linalg.norm(points[:, joint]-points[:, parent], axis=1),
                np.linalg.norm(rig["offsets"][joint]), atol=1e-12)
    for side in ("left", "right"):
        before = original["fixedRig"]["contactFootTracks"][side]
        after = rig["contactFootTracks"][side]
        assert after["active"] == before["active"]
        assert after["anchorIds"] == before["anchorIds"]
        for old, new in zip(before["episodes"], after["episodes"], strict=True):
            for key in ("triangleIndex", "barycentric", "regionRole", "mode",
                        "startFrame", "endFrame", "surfaceNormal", "planeOffsetMeters"):
                assert old.get(key) == new.get(key)
