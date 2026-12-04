import copy

import numpy as np
import pytest

from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.pose_fidelity import (
    exact_preview_frame_placement,
    exact_preview_placement_for_payload,
    materialized_camera_placement_transform,
)
from exercise_motion_pkg.preview import build_wear_skeleton_payload


def test_python_export_retains_rigid_camera_basis_without_aliasing_fitted_joints():
    joints = {
        "pelvis": (0., 1., 0.), "neck": (0., 1.6, .1), "head": (0., 1.8, .1),
        "left_shoulder": (-.2, 1.5, .1), "right_shoulder": (.2, 1.5, .1),
        "left_hip": (-.1, 1., 0.), "right_hip": (.1, 1., 0.),
        "left_knee": (-.1, .6, .2), "right_knee": (.1, .6, .2),
        "left_ankle": (-.1, .1, 0.), "right_ankle": (.1, .1, 0.),
        "left_foot": (-.1, 0., .2), "right_foot": (.1, 0., .2),
    }
    frames = [
        MotionFrame(
            time_sec=i / 30., source_time_sec=20. + i / 25.,
            source_frame_index=500 + i, inference_frame_index=i,
            joints={name: (p[0] + .02 * i, p[1], p[2]) for name, p in joints.items()},
        ) for i in range(6)
    ]
    clip = MotionClip(fps=30., joint_names=list(joints), frames=frames,
                      source={}, metadata={"motionTuning": {"enabled": False}})
    original = copy.deepcopy(clip)
    pose = {
        "coordinateSpace": "normalized_image_xy", "imageWidth": 640, "imageHeight": 480,
        "frames": [{"sourceTimeSec": f.source_time_sec,
                    "joints": {name: list(p[:2]) for name, p in f.joints.items()}}
                   for f in frames],
    }
    payload = build_wear_skeleton_payload(clip, title="placement", selected_loop_index=-1)
    payload["sourcePoseCameraReference"] = {
        "sourcePose": pose,
        "coordinateReference": {"frames": [
            {"timeSec": f.time_sec, "sourceTimeSec": f.source_time_sec,
             "inferenceFrameIndex": f.inference_frame_index,
             "joints": {name: list(p) for name, p in f.joints.items()}}
            for f in frames]},
    }
    placement = materialized_camera_placement_transform(pose, payload)
    assert placement["available"], placement
    for source, exported in zip(frames, payload["frames"]):
        assert exported["sourceFrameIndex"] == source.source_frame_index
        assert exported["inferenceFrameIndex"] == source.inference_frame_index
        assert exported["sourceTimeSec"] == source.source_time_sec
        for name, point in source.joints.items():
            np.testing.assert_allclose(
                placement["scale"] * np.asarray(point) @ placement["orientation"]
                + placement["origin"], exported["cameraPlacementReferenceJoints"][name],
                atol=1e-10,
            )
        assert exported["cameraPlacementReferenceJoints"] == exported["joints"]
    assert clip == original
    reference = copy.deepcopy(payload["frames"][0]["cameraPlacementReferenceJoints"])
    payload["frames"][0]["joints"]["pelvis"][1] += .2
    assert payload["frames"][0]["cameraPlacementReferenceJoints"] == reference
    # The retained basis, not corrected body shape, owns camera transport.
    assert materialized_camera_placement_transform(pose, payload)["available"]
    for frame in payload["frames"]:
        del frame["cameraPlacementReferenceJoints"]
    assert materialized_camera_placement_transform(pose, payload)["reason"] == (
        "source_camera_placement_reference_unavailable"
    )


def test_exact_preview_transport_keeps_per_exposure_origin_and_rejects_stale_pairs():
    names = ("pelvis", "hip", "knee", "foot")
    points = np.vstack((np.zeros(3), np.eye(3)))
    rotation = np.array([[0., 0., -1.], [0., 1., 0.], [1., 0., 0.]])
    origins = np.array([[1., 2., 3.], [1., 2.2, 3.]])
    source, placed = [], []
    for i, origin in enumerate(origins):
        clock = dict(sourceFrameIndex=44 + i, inferenceFrameIndex=37 + i,
                     sourceTimeSec=(44 + i) / 30)
        source.append(dict(**clock, joints=dict(zip(names, points.tolist()))))
        placed.append(dict(**clock, cameraPlacementReferenceJoints=dict(
            zip(names, (points @ rotation + origin).tolist()))))

    actual_rotation, actual_origins = exact_preview_frame_placement(source, placed, names)
    np.testing.assert_allclose(actual_rotation, rotation, atol=1e-12)
    np.testing.assert_allclose(actual_origins, origins, atol=1e-12)
    changed = copy.deepcopy(placed)
    changed[1]["inferenceFrameIndex"] += 1
    with pytest.raises(ValueError, match="clocks differ"):
        exact_preview_frame_placement(source, changed, names)
    payload = {
        "frames": placed[1:], "jointNames": names,
        "sourcePoseCameraReference": {"coordinateReference": {"frames": source}},
    }
    _, selected_offsets = exact_preview_placement_for_payload(payload)
    np.testing.assert_allclose(selected_offsets, origins[1:], atol=1e-12)
    payload["frames"] = changed[1:]
    with pytest.raises(ValueError, match="missing exact preview reference exposure"):
        exact_preview_placement_for_payload(payload)
    changed = copy.deepcopy(placed)
    changed[1]["cameraPlacementReferenceJoints"]["foot"][0] += .02
    with pytest.raises(ValueError, match="not_rigid"):
        exact_preview_frame_placement(source, changed, names)
