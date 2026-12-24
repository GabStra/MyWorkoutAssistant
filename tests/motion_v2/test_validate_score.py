import numpy as np

from exercise_motion_v2.contracts import Check
from exercise_motion_v2.validate.score import gate_ratio, score
from exercise_motion_v2.validate.source_agreement import Observation

NAMES = [f"{side}_{part}" for side in ("left", "right")
         for part in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle")]


def _figure():
    at = {"shoulder": (0.2, 1.4), "elbow": (0.25, 1.1), "wrist": (0.3, 0.8), "hip": (0.1, 0.9),
          "knee": (0.1, 0.5), "ankle": (0.1, 0.1)}
    frame = [[(1 if side == "right" else -1) * at[part][0], at[part][1], 0.0]
             for side, part in (name.split("_") for name in NAMES)]
    return np.tile(np.array(frame), (10, 1, 1))


def _observation(points):
    """The camera looks along -z, one image unit per metre, y down."""
    times = np.arange(len(points)) / 10.0
    joints = points[..., :2] * (1.0, -1.0)
    return Observation(times, joints, np.ones(joints.shape[:2]), tuple(NAMES), np.eye(3), (1.0, 0.0), False)


def test_gate_ratio_follows_the_gate_outcome():
    assert gate_ratio(Check("jerk", True, 1.0, 2.0, "o")) == 0.5
    assert gate_ratio(Check("jerk", False, 6.0, 2.0, "o")) == 3.0
    assert gate_ratio(Check("jointRange", True, 1.0, 0.8, "o")) == 0.8      # a lower bound
    assert gate_ratio(Check("terminal:distal_step", True, 0.06, 0.03, "o")) == 1.0
    assert gate_ratio(Check("loopMotion", True, 0.0, 0.0, "o")) == 0.0
    assert gate_ratio(Check("loopMotion", False, 12.0, 0.0, "o")) == float("inf")
    assert gate_ratio(Check("dense0:margins", True, 1e-9, -1e-8, "o")) == 0.0


def test_worst_term_names_the_reason():
    figure = _figure()
    checks = [Check("jerk", True, 1.0, 2.0, "o")]
    times = np.arange(len(figure)) / 10.0
    matched = score(checks, figure, NAMES, times, _observation(figure))
    assert matched.video_judged and matched.worst == "gate:jerk" and matched.badness == 0.5

    seen = figure.copy()
    seen[:, NAMES.index("left_wrist"), 0] -= 0.4        # the video's arm is out to the side, ours is not
    off = score(checks, figure, NAMES, times, _observation(seen))
    assert off.worst == "video:left_wrist" and off.badness > 1.0
    assert off.terms["gate:jerk"] == 0.5
