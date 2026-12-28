"""A knee pivot with straight hips is measured from the track and overrides a drafted hip bend."""
import numpy as np

from exercise_motion_v2.discovery import movement

HINGE_TEXT = "Lower the torso forward by bending at the hips."


def _frames(trunk_lag_deg=0.0):
    """Side view: the body tips forward about the knee; ``trunk_lag_deg`` folds the trunk at the hip."""
    frames = []
    for i, t in enumerate(np.r_[np.linspace(0, 1, 20), np.linspace(1, 0, 20)]):
        lean, fold = np.radians(80 * t), np.radians(trunk_lag_deg * t)
        knee = np.array([0.6, 0.8])
        hip = knee + 0.22 * np.array([-np.sin(lean), -np.cos(lean)])
        shoulder = hip + 0.28 * np.array([-np.sin(lean + fold), -np.cos(lean + fold)])
        joints = {}
        for side, shift in (("left", 0.0), ("right", 0.01)):
            for name, point in (("knee", knee), ("hip", hip), ("shoulder", shoulder), ("ankle", knee + [0.2, 0.0])):
                joints[f"{side}_{name}"] = [float(point[0] + shift), float(point[1])]
        frames.append({"sourceTimeSec": i / 30, "joints": joints})
    return frames


def _contract(**extra):
    definition = {"definingAction": HINGE_TEXT}
    return {"poseDrafted": True, "definingAction": HINGE_TEXT, "primaryMovingRegions": ["lower_limb", "hips"],
            "motionContext": {"exerciseDefinition": definition}, **extra}


def test_straight_pivot_sets_the_line_and_corrects_the_draft():
    out = movement.check_posture(_contract(), _frames(), 1.0)
    definition = out["motionContext"]["exerciseDefinition"]
    assert out["bodyLine"] == definition["bodyLine"] == "knees_to_shoulders"
    assert out["definingAction"] == definition["definingAction"] == movement.PIVOT_ACTION
    assert out["primaryMovingRegions"] == ["lower_limb"]


def test_a_given_sentence_is_only_reported():
    out = movement.check_posture(_contract(actionGiven=True), _frames(), 1.0)
    assert out["definingAction"] == HINGE_TEXT and "bodyLine" not in out
    assert out["postureCheck"][-1]["corrected"] is False


def test_a_hip_hinge_is_left_alone():
    out = movement.check_posture(_contract(), _frames(trunk_lag_deg=90.0), 1.0)
    assert out == _contract()
