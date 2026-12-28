"""The drafted start/end posture against the cut's 2D track: corrected only where the view decides it."""
import math

import pytest

from exercise_motion_v2.discovery import movement


def _frames(lean=0.0, knee=178.0, width=0.02, feet=1.0, count=40):
    """A person drawn with a 0.2-tall torso; ``width`` is shoulder width in torso lengths."""
    torso, half = 0.2, width * 0.2 / 2
    hip = (0.5, 0.5)
    shoulder = (hip[0] + torso * math.sin(math.radians(lean)), hip[1] - torso * math.cos(math.radians(lean)))
    knee_at = (hip[0], hip[1] + 0.16)
    bend = math.radians(180.0 - knee)
    ankle = (knee_at[0] + 0.15 * math.sin(bend), knee_at[1] + 0.15 * math.cos(bend))
    joints = {}
    for side, sign in (("left", -1), ("right", 1)):
        joints[f"{side}_shoulder"] = (shoulder[0] + sign * half, shoulder[1])
        joints[f"{side}_hip"] = (hip[0] + sign * half, hip[1])
        joints[f"{side}_knee"] = (knee_at[0] + sign * half, knee_at[1])
        joints[f"{side}_ankle"] = (ankle[0] + sign * half * feet, ankle[1])
    return [{"sourceTimeSec": i / 10, "joints": joints} for i in range(count)]


def _contract(torso="upright", knees="extended", stance="any", drafted=True):
    pose = {"torsoOrientation": torso, "kneeState": knees, "stance": stance}
    return {"completionMode": "return_to_start", "startPoseConstraints": dict(pose),
            "endPoseConstraints": dict(pose), **({"poseDrafted": True} if drafted else {})}


def _checked(contract, **track):
    out = movement.check_posture(contract, _frames(**track), 1.0)
    return out["startPoseConstraints"], out


@pytest.mark.parametrize("claim, wanted, track, shown", [
    ("torso", "hinged", {"lean": 8, "width": 0.5}, "upright"),
    ("torso", "upright", {"lean": 50}, "hinged"),
    ("knees", "extended", {"knee": 110, "width": 0.5}, "flexed"),
    ("knees", "flexed", {"knee": 160, "width": 0.48}, "extended"),
    ("stance", "wide", {"width": 0.7, "feet": 0.8}, "shoulder_width"),
])
def test_contradicted_draft_is_corrected_and_recorded(claim, wanted, track, shown):
    key = {"torso": "torsoOrientation", "knees": "kneeState", "stance": "stance"}[claim]
    contract = _contract(**{claim: wanted})
    pose, out = _checked(contract, **track)
    assert pose[key] == shown and out["endPoseConstraints"][key] == shown
    assert [(r["when"], r["declared"], r["shown"], r["corrected"]) for r in out["postureCheck"]] == \
        [("start", wanted, shown, True), ("end", wanted, shown, True)]
    assert contract["startPoseConstraints"][key] == wanted  # the input is not edited


@pytest.mark.parametrize("contract, track", [
    (_contract(torso="hinged"), {"lean": 8, "width": 0.75}),    # front view hides a forward lean
    (_contract(knees="flexed"), {"knee": 172, "width": 0.75}),  # and a knee bend
    (_contract(knees="flexed"), {"knee": 150}),                 # a soft knee
    (_contract(torso="horizontal"), {"lean": 0, "width": 0.7}),  # lying towards the camera
    (_contract(stance="narrow"), {"width": 0.05, "feet": 3}),   # feet spread is unreadable from the side
])
def test_what_the_view_does_not_decide_stays(contract, track):
    assert movement.check_posture(contract, _frames(**track), 1.0) is contract


def test_given_definition_is_reported_not_changed():
    pose, out = _checked(_contract(knees="extended", drafted=False), knee=100)
    assert pose["kneeState"] == "extended" and not out["postureCheck"][0]["corrected"]
    assert "mismatch" in movement.posture_notes(out)[0]


def _cycling(phase, frames=40):
    """Both legs bending, the right one ``phase`` radians behind the left, under an upright torso."""
    out = _frames(count=1)[0]["joints"]
    rows = []
    for i in range(frames):
        joints = dict(out)
        for side, shift in (("left", 0.0), ("right", phase)):
            bend = math.radians(50 + 40 * math.sin(2 * math.pi * i / 20 + shift))
            knee = joints[f"{side}_knee"]
            joints[f"{side}_ankle"] = (knee[0] + 0.15 * math.sin(bend), knee[1] + 0.15 * math.cos(bend))
        rows.append({"sourceTimeSec": i / 20, "joints": joints})
    return rows


def _mirrored(**extra):
    execution = {"arms": "mirrored", "legs": "mirrored", "stance": "unconstrained", "torso": "sagittal"}
    return {"completionMode": "return_to_start", "bilateralExecution": dict(execution), "poseDrafted": True,
            "motionContext": {"exerciseDefinition": {"bilateralExecution": dict(execution)}}, **extra}


def test_drafted_mirrored_legs_that_take_turns_become_unconstrained():
    contract = _mirrored()
    out = movement.check_posture(contract, _cycling(math.pi), 1.0)
    for row in (out, out["motionContext"]["exerciseDefinition"]):
        assert (row["bilateralExecution"]["legs"], row["bilateralExecution"]["arms"]) == ("unconstrained", "mirrored")
    assert [(r["claim"], r["corrected"]) for r in out["postureCheck"]] == [("legs", True)]
    assert contract["motionContext"]["exerciseDefinition"]["bilateralExecution"]["legs"] == "mirrored"


@pytest.mark.parametrize("phase", [0.0, math.pi / 2])  # together, and not plainly out of step
def test_mirrored_legs_the_track_does_not_contradict_stay(phase):
    contract = _mirrored()
    assert movement.check_posture(contract, _cycling(phase), 1.0) is contract


@pytest.mark.parametrize("given", [{"poseDrafted": False}, {"executionGiven": True}])
def test_given_mirrored_legs_are_reported_not_changed(given):
    out = movement.check_posture(_mirrored(**given), _cycling(math.pi), 1.0)
    assert out["bilateralExecution"]["legs"] == "mirrored" and not out["postureCheck"][0]["corrected"]
    assert "mismatch" in movement.posture_notes(out)[0]
