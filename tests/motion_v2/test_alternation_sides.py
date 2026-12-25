"""Sides that move in step are not turns, however the cleaned source's amplitudes differ."""
import numpy as np

from exercise_motion_v2.alternation import analyse
from exercise_motion_v2.source.inferred_side import find_clean_side

NAMES = [f"{side}_{part}" for side in ("left", "right")
         for part in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle")]
REST = {"shoulder": (0.2, 1.5, 0), "elbow": (0.2, 1.2, 0), "wrist": (0.2, 0.9, 0),
        "hip": (0.1, 0.9, 0), "knee": (0.1, 0.5, 0), "ankle": (0.1, 0.1, 0)}


def _curls(right_delay_s):
    times = np.arange(240) / 30
    points = np.array([[(REST[n.split("_")[1]][0] * (1 if n.startswith("left") else -1),
                         *REST[n.split("_")[1]][1:]) for n in NAMES]] * len(times), float)
    for side, start in (("left", 1.0), ("right", 1.0 + right_delay_s)):
        lift = np.where((times > start) & (times < start + 2), np.sin((times - start) * np.pi / 2), 0.0)
        points[:, NAMES.index(f"{side}_wrist"), 2] += 0.4 * lift
    return points


def test_in_step_sides_are_not_turns():
    mirrored = _curls(0.1)
    assert analyse(mirrored, NAMES).problem == "only one limb group moves, or all move together"
    assert find_clean_side(mirrored, NAMES, 30) is None


def test_sides_one_after_the_other_take_turns():
    assert analyse(_curls(3.0), NAMES).problem == ""


def test_hands_on_one_weight_move_together_whichever_end_each_rests_at():
    """Two hands on one weight while the legs take turns: held long at both ends, one hand's most frequent position
    is overhead and the other's at the chest, which must not read as the hands taking turns."""
    times = np.arange(600) / 30
    points = np.array([[(REST[n.split("_")[1]][0] * (1 if n.startswith("left") else -1),
                         *REST[n.split("_")[1]][1:]) for n in NAMES]] * len(times), float)
    reach = np.clip(3 - np.abs((times % 10) - 5), 0, 1)                # up once per turn, held as long as it is down
    for side, still in (("left", 0.9), ("right", 0.1)):                # one hand steadier overhead, one at the chest
        noise = np.random.default_rng(0).normal(0, 0.1, len(times))
        points[:, NAMES.index(f"{side}_wrist"), 1] += 0.5 * reach + noise * np.abs(still - reach)
    for side, lift in (("left", reach * (times < 10)), ("right", reach * (times >= 10))):
        points[:, NAMES.index(f"{side}_ankle"), 2] += 0.4 * lift
    report = analyse(points, NAMES)
    assert report.shared == ("left_arm", "right_arm") and report.problem == ""
