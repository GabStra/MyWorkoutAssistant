import copy
import json
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
from exercise_motion_pkg.source_rig_serialization import build_source_rig_diagnostic, validate_source_rig_diagnostic
from exercise_motion_pkg.rig_playback import decode_rig, sample_rig
from exercise_motion_pkg.source_rig_serialization import calibrate_source_display_rig


def test_display_calibration_preserves_rotations_clock_and_pair_scale():
    payload, clip, retarget = source_fixture()
    source = build_source_rig_diagnostic(payload, clip, retarget)
    before = copy.deepcopy(source)
    calibrated = calibrate_source_display_rig(source)
    assert source == before
    assert calibrated["fixedRig"]["coordinates"] == source["fixedRig"]["coordinates"]
    assert calibrated["displayRigCalibration"]["sourceFrames"] == source["frames"]
    assert [f["sourceJoints"] for f in calibrated["frames"]] == [
        f["joints"] for f in source["frames"]]
    assert calibrated["accepted"] is False
    assert "sourceRigDiagnostic" not in calibrated
    rig = calibrated["fixedRig"]
    dense = sample_rig(rig, np.arange(4*64+1)/64)
    for pair in calibrated["displayRigCalibration"]["pairs"]:
        assert pair["displayLengthMeters"] == pytest.approx(
            sum(pair["sourceLengthsMeters"])/2)
        for name in pair["joints"]:
            j = rig["jointNames"].index(name)
            np.testing.assert_allclose(
                np.linalg.norm(dense[:, j]-dense[:, rig["parents"][j]], axis=-1),
                pair["displayLengthMeters"], atol=1e-12)
    with pytest.raises(ValueError, match="uncalibrated"):
        calibrate_source_display_rig(calibrated)


def source_fixture():
    names = list(SMPL_JOINT_NAMES)
    parents = list(SMPL_JOINT_PARENTS)
    stance = json.loads((Path(__file__).parent / "fixtures/sequence_stabilization_stance.json").read_text())["joints"]
    rest = np.asarray([stance[n] for n in names])
    count = 5
    pose = np.zeros((count, len(names), 3))
    # Independent outgoing-offset FK, with torso rotation and real ankle roll.
    pose[:, 0, 1] = np.linspace(.1, .3, count)
    pose[:, names.index("left_ankle"), 2] = np.linspace(-.2, .2, count)
    pose[:, names.index("right_elbow"), 0] = np.linspace(.05, .2, count)
    rotations = Rotation.from_rotvec(pose.reshape(-1, 3)).as_matrix().reshape(count, len(names), 3, 3)
    world, points = {}, np.zeros((count, len(names), 3))
    for j, parent in enumerate(parents):
        world[j] = rotations[:, j] if parent < 0 else world[parent] @ rotations[:, j]
        points[:, j] = rest[j] if parent < 0 else points[:, parent] + np.einsum(
            "fij,j->fi", world[parent], rest[j]-rest[parent])
    presentation = Rotation.from_euler("y", 35, degrees=True).as_matrix()
    rendered = points @ presentation.T + [.3, -.2, .1]
    frames, source = [], []
    local_sides = {}
    for side in ("left", "right"):
        delta = rest[names.index(f"{side}_foot")]-rest[names.index(f"{side}_ankle")]
        direction = delta / np.linalg.norm(delta)
        axis = np.array([0., 0., 1.])
        axis -= direction * np.dot(axis, direction)
        local_sides[side] = axis / np.linalg.norm(axis)
    for i in range(count):
        axes = {f"{s}_ankle->{s}_foot": (presentation @ world[names.index(f"{s}_ankle")][i] @ local_sides[s]).tolist()
                for s in ("left", "right")}
        frames.append(dict(timeSec=i/30, sourceTimeSec=10+i/30, sourceFrameIndex=300+i,
                           inferenceFrameIndex=i, joints=dict(zip(names, rendered[i].tolist())), boneSides=axes))
        source.append(MotionFrame(time_sec=i/30, joints=dict(zip(names, points[i].tolist())),
                                  source_time_sec=10+i/30, source_frame_index=300+i, inference_frame_index=i))
    clip = MotionClip(fps=30., joint_names=names, frames=source,
                      source=dict(reconstructionSha256="a"*64, subjectId="0", coordinateSpace="world"))
    retarget = dict(reconstructionSha256="a"*64, subjectId="0", coordinateSpace="world",
                    poseJointNames=names, poseJointParents=parents, frameIds=list(range(count)),
                    poseAxisAngle=pose.reshape(count, -1).tolist(), fps=30.)
    return dict(jointNames=names, fps=30., frames=frames), clip, retarget


def test_source_rig_roundtrip_world_axes_and_dense_playback():
    payload, clip, retarget = source_fixture()
    before = copy.deepcopy(payload)
    result = json.loads(json.dumps(build_source_rig_diagnostic(payload, clip, retarget)))
    assert payload == before
    assert result["frames"] == before["frames"]
    assert result["accepted"] is False
    rig = result["fixedRig"]
    expected = np.asarray([list(f["joints"].values()) for f in payload["frames"]])
    np.testing.assert_allclose(decode_rig(rig, rig["coordinates"]), expected, atol=1e-12)
    cursors = np.arange(4*64+1)/64
    points, axes = sample_rig(rig, cursors, return_side_axes=True)
    np.testing.assert_allclose(points[::64], expected, atol=1e-12)
    for side in ("left", "right"):
        ankle, foot = [result["jointNames"].index(f"{side}_{part}") for part in ("ankle", "foot")]
        direction = points[:, foot]-points[:, ankle]
        np.testing.assert_allclose(np.sum(direction*axes[side], axis=1), 0, atol=1e-12)
        np.testing.assert_allclose(np.linalg.norm(axes[side], axis=1), 1, atol=1e-12)
        np.testing.assert_allclose(axes[side][::64], [
            f["boneSides"][f"{side}_ankle->{side}_foot"] for f in payload["frames"]], atol=1e-12)
    for joint, parent in enumerate(SMPL_JOINT_PARENTS):
        if parent >= 0:
            np.testing.assert_allclose(np.linalg.norm(points[:, joint]-points[:, parent], axis=1),
                                       np.linalg.norm(rig["offsets"][joint]), atol=1e-12)


@pytest.mark.parametrize("failure", ["digest", "identity", "cadence", "nonrigid", "object"])
def test_source_rig_rejects_mismatched_source_or_modified_export(failure):
    payload, clip, retarget = source_fixture()
    if failure == "digest":
        retarget["reconstructionSha256"] = "b"*64
    elif failure == "identity":
        payload["frames"][1]["sourceFrameIndex"] += 1
    elif failure == "cadence":
        payload["frames"][1]["timeSec"] += .001
    elif failure == "nonrigid":
        payload["frames"][1]["joints"]["left_wrist"][0] += .01
    else:
        payload["equipmentConstraints"] = {"sharedObject": {}}
    with pytest.raises(ValueError):
        build_source_rig_diagnostic(payload, clip, retarget)


def test_serialized_source_rig_rejects_replaced_clock_before_playback():
    payload, clip, retarget = source_fixture()
    result = build_source_rig_diagnostic(payload, clip, retarget)
    result["frames"][0]["sourceFrameIndex"] += 1
    with pytest.raises(ValueError, match="identity mismatch"):
        validate_source_rig_diagnostic(result)
