"""Faults seen in delivered movements are reported with the candidate."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics import Motion, notes

METRICS = dict(assumed=[], unsupported_equipment=[], torque_peak_fraction_max=0.5, torque_peak_fraction={}, fell=None)


def _body():
    """A still body swinging its arms smoothly, hands in line with the forearms."""
    joints = np.zeros((60, len(SMPL_NAMES), 3))
    swing = 0.3 * np.sin(np.linspace(0, 2 * np.pi, 60, endpoint=False))
    for side in ("left", "right"):
        for name, x in (("elbow", 0.3), ("wrist", 0.55), ("hand", 0.65)):
            at = joints[:, SMPL_NAMES.index(f"{side}_{name}")]
            at[:, 0], at[:, 1] = x, swing
    return joints


def _motion(joints, smooth, **metrics):
    return Motion(joints, np.zeros((60, 0, 6)), np.zeros((60, 2, 3)), np.zeros((0, 10)), smooth, 0.0,
                  {**METRICS, **metrics}, {})


def test_the_movement_it_was_given_raises_nothing():
    assert notes(_motion(_body(), _body())) == []


def test_a_caught_hand_a_bent_wrist_and_a_weight_in_the_bench_are_reported():
    made = _body()
    made[30, SMPL_NAMES.index("left_wrist"), 2] += 0.05                  # held for an instant, then let go
    made[:, SMPL_NAMES.index("right_hand"), 2] += 0.1                    # 45 degrees throughout
    found = notes(_motion(made, _body(), implement_in_pad_cm=4.0))
    assert [n.split(":")[0] for n in found] == ["end_snag", "implement_in_pad", "wrist_bent"]
    assert "left_wrist" in found[0] and "right" in found[2]
