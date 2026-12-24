"""Fast smooth lifts and invisibly jittering holds pass; one-frame spikes and visible shake still fail."""
import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES, SMPL_PARENTS, Artifact
from exercise_motion_v2.validate import kinematics, terminal

FRAMES = 90


def _still(fps=30.0, frames=FRAMES):
    """A 1.7 m tall standing figure held still."""
    joints = np.zeros((frames, len(SMPL_NAMES), 3))
    joints[..., 1] = np.linspace(0.0, 1.7, len(SMPL_NAMES))
    return joints


def _art(joints, fps=30.0):
    return Artifact(SMPL_NAMES, SMPL_PARENTS, 0, fps, False, joints, joints)


def _quick_lift_slow_lowering():
    """The wrist lifts 0.7 m in 15 frames and lowers it in 75, both eased."""
    ease = lambda n: 0.5 - 0.5 * np.cos(np.pi * np.arange(n) / n)
    joints = _still()
    joints[:, SMPL_NAMES.index("left_wrist"), 0] += 0.7 * np.concatenate((ease(15), 1.0 - ease(75)))
    return joints


def test_smooth_fast_lift_passes_distal_step():
    joints = _quick_lift_slow_lowering()
    steps = np.linalg.norm(np.diff(joints[:, SMPL_NAMES.index("left_wrist")], axis=0), axis=-1)
    assert steps.max() > 0.03 * 1.7 and steps.max() > 3 * np.median(steps)    # large on both old measures
    assert terminal.distal_step_check(_art(joints)).passed


@pytest.mark.parametrize("frame", [0, 40, FRAMES - 1])
def test_one_frame_spike_fails_distal_step(frame):
    joints = _quick_lift_slow_lowering()
    joints[frame, SMPL_NAMES.index("left_wrist"), 2] += 0.1
    assert not terminal.distal_step_check(_art(joints)).passed


@pytest.mark.parametrize("fps", [24.0, 30.0, 60.0])
def test_held_pose_jerk_floor(fps):
    held = _still()
    noise = np.random.default_rng(0).normal(0.0, 1.0, held.shape)
    invisible, shaky = held + 1e-7 * noise, held + 1e-3 * noise
    assert kinematics.jerk_check(invisible, held, fps).passed
    assert not kinematics.jerk_check(shaky, held, fps).passed
