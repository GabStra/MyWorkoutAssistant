import numpy as np

from exercise_motion_v2.validate.source_agreement import Observation, source_agreement

NAMES = tuple(f"{side}_{part}" for side in ("left", "right")
              for part in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle"))
HEIGHT = {"shoulder": 1.5, "elbow": 1.2, "wrist": 0.9, "hip": 1.0, "knee": 0.55, "ankle": 0.1}


def _figure():
    pose = [[0.15 if j.startswith("right") else -0.15, HEIGHT[j.split("_")[1]], 0.0] for j in NAMES]
    return np.tile(np.array(pose), (20, 1, 1))


def _gaps(points):
    truth, times = _figure(), np.arange(20) / 10
    image = truth[..., :2] * np.array([1.0, -1.0]) + 3.0   # y down, placed anywhere in the image
    obs = Observation(times, image, np.ones((20, len(NAMES))), NAMES, np.eye(3), (1.0, 0.0), False)
    return [g for g in source_agreement(points, NAMES, times, obs)[1] if g.startswith("video_mismatch")]


def test_a_matching_figure_has_no_video_gaps():
    assert _gaps(_figure()) == []


def test_a_knee_pushed_sideways_is_reported_and_depth_is_not():
    leaning, deeper = _figure(), _figure()
    knee = NAMES.index("right_knee")
    leaning[:, knee, 0] += 0.3
    deeper[:, knee, 2] += 0.3
    found = _gaps(leaning)
    assert any(g.startswith("video_mismatch:right_knee:position") for g in found)
    assert any(g.startswith("video_mismatch:knees:left_right_spread") for g in found)
    assert _gaps(deeper) == []
