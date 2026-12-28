"""The face the camera saw is evidence for the head: kept by the detector, compared with the published figure."""
from __future__ import annotations

import numpy as np

from exercise_motion_v2.reconstruct.observe import _head
from exercise_motion_v2.source.evidence import pose_from_record
from exercise_motion_v2.source.head import toward_face
from exercise_motion_v2.validate.source_agreement import Observation, _observed
from exercise_motion_v2.validate.video_match import video_match

NAMES = ["left_shoulder", "right_shoulder", "left_hip", "right_hip", "head"]


def test_head_is_the_middle_of_the_ears_seen():
    keypoints = np.zeros((17, 3))
    keypoints[3], keypoints[4] = (100, 50, 0.9), (120, 50, 0.7)
    assert np.allclose(_head(keypoints, 200, 100), (0.55, 0.5, 0.8))
    keypoints[4, 2] = 0.0
    assert np.allclose(_head(keypoints, 200, 100), (0.5, 0.5, 0.9))
    keypoints[3, 2] = 0.0
    assert _head(keypoints, 200, 100) is None


def test_record_carries_the_head_in_image_heights():
    record = {"jointNames": ["left_hip"], "imageWidth": 200, "imageHeight": 100,
              "frames": [{"sourceTimeSec": 0.0, "joints": {}, "head": [0.5, 0.25, 0.9]},
                         {"sourceTimeSec": 0.1, "joints": {}}]}
    assert np.allclose(pose_from_record(record).head, [[1.0, 0.25, 0.9], [0.0, 0.0, 0.0]])


def _report(tipped_deg):
    points = np.array([[-0.2, 1.4, 0], [0.2, 1.4, 0], [-0.1, 0.9, 0], [0.1, 0.9, 0], [0, 1.65, 0]], float)
    angle = np.radians(tipped_deg)
    points[4] = 0, 1.4 + 0.25 * np.cos(angle), 0
    points[4, 0] = 0.25 * np.sin(angle)
    times = np.linspace(0, 1, 5)
    points = np.repeat(points[None], 5, 0)
    image = np.stack([points[0, :, 0], -points[0, :, 1]], -1)  # image y points down
    face = np.tile([0.0, -1.65, 0.9], (5, 1))  # the person holds the head in line with the trunk
    obs = Observation(times, np.repeat(image[None, :4], 5, 0), np.ones((5, 4)), tuple(NAMES[:4]),
                      np.eye(3), (1.0, 0.0), False, head=face)
    return video_match(points, NAMES, times, obs, _observed)


def test_a_head_tipped_off_the_seen_face_is_reported():
    report, gaps = _report(30.0)
    assert abs(abs(report["headErrorDeg"]) - 30.0) < 0.5
    assert "video_mismatch:head:direction:30deg" in gaps
    report, gaps = _report(5.0)
    assert not any("head" in gap for gap in gaps)


def test_the_neck_turns_the_head_to_where_the_face_was_seen():
    names = ["left_hip", "right_hip", "left_shoulder", "right_shoulder", "spine3", "neck", "head"]
    frame = np.array([[-0.1, 0.9, 0], [0.1, 0.9, 0], [-0.2, 1.4, 0], [0.2, 1.4, 0], [0, 1.3, 0],
                      [0, 1.45, 0], [0, 1.55, 0]], float)
    points, times = np.repeat(frame[None], 5, 0), np.linspace(0, 1, 5)
    to_image = np.array([[1.0, 0, 0], [0, -1.0, 0]])
    shoulders, hips = np.tile([0.0, -1.4], (5, 1)), np.tile([0.0, -0.9], (5, 1))
    face = np.tile([0.15 * np.sin(np.radians(12)), -1.4 - 0.15 * np.cos(np.radians(12))], (5, 1))
    out = toward_face(points, names, times, to_image, shoulders, hips, face, np.ones(5, bool))
    head = out[0, 6] - [0, 1.4, 0]
    assert abs(np.degrees(np.arctan2(head[0], head[1])) - 12) < 1.5
    assert np.isclose(np.linalg.norm(out[0, 6] - out[0, 5]), 0.1) and np.allclose(out[:, :6], points[:, :6])
