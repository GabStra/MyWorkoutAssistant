import math

import numpy as np

from exercise_motion_pkg.contact_pinning import pin_stationary_contact_chains

TOE_FROM_ANKLE = np.array([0.0, 0.0, 0.2])


def _frames(count=12):
    frames = []
    for index in range(count):
        # The toe is planted while the heel rises: the foot pitches about the
        # toe, so the ankle arcs and the foot joint moves with it.
        pitch = math.radians(20.0) * math.sin(math.pi * index / (count - 1))
        ankle = np.array([0.0, 0.08 + 0.2 * math.sin(pitch), -0.2 * (1 - math.cos(pitch)) * 0.0])
        forward = np.array([0.0, -math.sin(pitch), math.cos(pitch)])
        frames.append({"joints": {
            "right_hip": [0.0, 0.9, 0.0], "right_knee": [0.0, 0.5, 0.05],
            "right_ankle": ankle.tolist(), "right_foot": (ankle + 0.13 * forward).tolist(),
        }})
    return frames


def _toe(frames, index):
    joints = frames[index]["joints"]
    ankle, foot = np.array(joints["right_ankle"]), np.array(joints["right_foot"])
    forward = (foot - ankle) / np.linalg.norm(foot - ankle)
    return (ankle + 0.2 * forward).tolist()


def _range(points):
    points = np.asarray(points)
    return float(np.linalg.norm(points.max(0) - points.min(0)))


def test_toe_only_contact_pins_the_marker_the_gate_measures_not_the_foot_joint():
    frames = _frames()
    before = _range([_toe(frames, i) for i in range(len(frames))])
    anchor = _toe(frames, 0)
    interval = {"jointName": "right_foot", "startFrame": 0, "endFrame": len(frames) - 1,
                "anchor": anchor, "contactPointKind": "material_toe",
                "slideThresholdRatio": 0.003}
    report = pin_stationary_contact_chains(
        frames, [interval], body_span=1.5, slide_threshold_ratio=0.003,
        joint_names=list(frames[0]["joints"]),
        material_contact_point=lambda index, side: _toe(frames, index))
    after = _range([_toe(frames, i) for i in range(len(frames))])
    assert before > 0.01
    assert report["applied"] is True
    assert after / 1.5 <= 0.003
    lengths = {frame["joints"]["right_foot"][0] for frame in frames}
    assert lengths  # foot bone length preserved
    for frame in frames:
        j = frame["joints"]
        assert abs(np.linalg.norm(np.array(j["right_foot"]) - np.array(j["right_ankle"])) - 0.13) < 1e-6


def test_without_marker_resolution_the_interval_is_reported_not_silently_pinned_on_the_joint():
    frames = _frames()
    interval = {"jointName": "right_foot", "startFrame": 0, "endFrame": len(frames) - 1,
                "anchor": _toe(frames, 0), "contactPointKind": "material_toe"}
    report = pin_stationary_contact_chains(
        frames, [interval], body_span=1.5, slide_threshold_ratio=0.003,
        joint_names=list(frames[0]["joints"]),
        material_contact_point=lambda index, side: None)
    assert report["applied"] is False
    assert report["joints"]["right_foot"][0]["reason"] == "material_contact_point_unavailable"
