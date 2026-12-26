import numpy as np

from exercise_motion_v2.validate.intent import bearing_joints, intent_checks, stalls, support_drift

FPS = 30.
NAMES = ("left_wrist", "pelvis")


def _track(x):
    joints = np.zeros((len(x), 2, 3))
    joints[:, 0, 0] = x
    return joints


def test_a_limb_that_stops_partway_and_carries_on_is_a_stall():
    smooth = .25 * (1 - np.cos(np.linspace(0, np.pi, 40)))
    halting = np.concatenate([smooth, smooth[1:] + smooth[-1]])
    assert not stalls(_track(smooth), NAMES, FPS)
    assert stalls(_track(halting), NAMES, FPS)["left_wrist"]


def test_turning_back_at_the_end_of_a_stroke_is_not_a_stall():
    out_and_back = .25 * (1 - np.cos(np.linspace(0, 2 * np.pi, 80)))
    assert not stalls(_track(out_and_back), NAMES, FPS)


def test_support_drift_measures_how_far_a_bearing_joint_wanders():
    joints = _track(np.zeros(30))
    joints[:, 1, 1] = np.linspace(0, .1, 30)
    assert abs(support_drift(joints, NAMES, ("pelvis",))["pelvis"] - .096) < .002


def test_a_declared_support_that_slides_fails_and_a_still_one_passes():
    names = ("neck", "pelvis", "left_wrist")
    joints = np.zeros((30, 3, 3))
    joints[:, 0, 0] = .5
    rows = (("upper_back", "one", "floor", "none", "bears", "throughout"),
            ("hip", "both", "bench_or_box", "none", "bears", "throughout"))
    still = intent_checks(joints, names, FPS, bearing_joints(names, rows, {"neck": np.ones(30)}, joints))
    assert all(check.passed for check in still)
    slid = joints.copy()
    slid[:, 0, 2] = np.linspace(0, .1, 30)
    drift = intent_checks(slid, names, FPS, bearing_joints(names, rows, {"neck": np.ones(30)}, joints))[1]
    assert drift.name == "support_drift_m" and not drift.passed


def test_step_allows_relocation_only_between_stances_and_checks_across_the_seam():
    names = ("neck", "pelvis", "left_foot")
    joints = np.zeros((50, 3, 3))
    joints[:, 0, 1] = .5
    joints[20:30, 2, 0] = .4
    planted = {"left_foot": np.repeat([True, False, True, False, True], 10)}

    def drift(cyclic=True):
        return intent_checks(joints, names, FPS, (), planted=planted, cyclic=cyclic)[1]

    assert drift().passed
    joints[25:30, 2, 0] += .1
    assert not drift().passed
    joints[25:30, 2, 0] -= .1
    joints[40:, 2, 0] = .08
    assert drift(cyclic=False).passed
    assert not drift().passed


def test_lateral_step_rejects_stagger_through_swing_but_allows_hip_hinge_and_forward_steps():
    from scipy.spatial.transform import Rotation
    from exercise_motion_v2.contracts import SMPL_NAMES
    from motion_fixtures import standing

    joints = standing()
    joints[:, SMPL_NAMES.index("right_ankle"), 2] += np.linspace(0, .5, len(joints))
    joints[:, SMPL_NAMES.index("pelvis"), 0] -= np.linspace(0, .15, len(joints))
    turn = Rotation.from_euler("y", 37, degrees=True).as_matrix()
    def measure(lateral):
        return [c for c in intent_checks(joints @ turn.T, SMPL_NAMES, FPS, (), lateral_step=lateral)
                if c.name == "lateral_step_depth_m"]

    assert measure(True)[0].passed
    joints[10, SMPL_NAMES.index("right_ankle"), 0] += .12
    assert not measure(True)[0].passed
    assert not measure(False)
