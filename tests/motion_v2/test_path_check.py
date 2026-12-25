import numpy as np

from exercise_motion_v2.path_check import report, turns

STILL = {"left_shoulder": (.2, 1.4, 0), "right_shoulder": (-.2, 1.4, 0), "left_hip": (.15, .9, 0),
         "right_hip": (-.15, .9, 0), "left_knee": (.15, .5, .2), "right_knee": (-.15, .5, .2),
         "left_ankle": (.15, .1, 0), "right_ankle": (-.15, .1, 0), "left_elbow": (.3, 1.1, .1),
         "right_elbow": (-.3, 1.1, .1)}
T = 90


def _motion(hook: float) -> dict:
    lift = (1 - np.cos(np.linspace(0, 2 * np.pi, T, endpoint=False))) / 2
    joints = {n: np.tile(np.array(p, float), (T, 1)) for n, p in STILL.items()}
    for name, x in (("left_wrist", .25), ("right_wrist", -.25)):
        # front-back (z) goes forward and comes back within the way up when ``hook`` is set
        joints[name] = np.column_stack((np.full(T, x), 1. + .5 * lift, .3 + hook * np.sin(np.pi * lift)))
    return joints


def _detected(motion: dict, yaw: float, confidence: float = .9) -> list[dict]:
    c, s = np.cos(yaw), np.sin(yaw)
    seen = lambda p: [float(.5 + .3 * (c * p[0] - s * p[2])), float(.9 - .3 * p[1])]  # noqa: E731
    return [{"sourceTimeSec": i / 30, "sourceParentFrameIndex": i,
             "joints": {n: seen(v[i]) for n, v in motion.items()},
             "jointConfidence": {n: confidence if "wrist" in n else .9 for n in motion}} for i in range(T)]


def _check(made: dict, detected: list[dict]) -> dict:
    index = np.arange(T, dtype=float)
    return report(made, index, index / 30, detected, 1., recon=_motion(0.), recon_times_s=index / 30)


def test_turns_ignore_small_travel_back():
    phase = np.linspace(0, 2 * np.pi, T, endpoint=False)
    assert turns(np.cos(phase)) == 2
    assert turns(np.cos(phase) + .01 * np.sin(20 * phase)) == 2
    assert turns(np.cos(2 * phase)) == 4


def test_hook_the_source_does_not_have_is_flagged_only_where_it_was_seen():
    source = _motion(0.)
    detected = _detected(source, yaw=1.3)  # nearly side-on: front-back shows in the picture
    assert _check(source, detected)["flagged"] == []
    hooked = _check(_motion(.12), detected)
    assert hooked["flagged"] == ["hands"]
    assert any("sagittal" in flag for flag in hooked["points"]["hands"]["flags"])
    # head-on the same hook is all depth, and an unseen wrist is no evidence
    assert _check(_motion(.12), _detected(source, yaw=0.))["flagged"] == []
    unseen = _check(_motion(.12), _detected(source, yaw=1.3, confidence=.1))
    assert unseen["flagged"] == [] and "not_seen_in_source" in unseen["points"]["left_hand"]["notes"]
