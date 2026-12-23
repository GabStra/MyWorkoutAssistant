import numpy as np
import pytest

from exercise_motion_v2.discovery.definition import generation_gaps
from exercise_motion_v2.hold import forearm_contacts, stable_span, still_loop


def test_hold_window_skips_the_moving_setup():
    frames = [{"sourceTimeSec": i / 10, "joints": {"left_hip": (0.5, 0.2 + 0.02 * max(0, 30 - i))}}
              for i in range(90)]
    start, end = stable_span(frames, 1.0)
    assert start >= 2.5 and end - start == pytest.approx(4.0)
    assert stable_span(frames[:25], 1.0) is None


def test_still_loop_closes_and_keeps_slow_motion_and_rejects_movement():
    times = np.arange(90) / 30
    joints = np.zeros((90, 2, 3))
    joints[:, :, 1] = 0.01 * np.sin(2 * np.pi * times / 3)[:, None]
    joints += np.random.default_rng(0).normal(0, 0.002, joints.shape)
    loop = still_loop(joints, times)
    assert np.abs(loop[0] - loop[-1]).max() < 0.004 and 0.015 < np.ptp(loop[:, 0, 1]) < 0.03
    joints[:, 0, 0] += np.linspace(0, 0.5, 90)
    with pytest.raises(ValueError):
        still_loop(joints, times)


def test_forearm_support_and_hold_contract_supported():
    names = ("left_foot", "left_elbow", "right_elbow")
    joints = np.zeros((10, 3, 3))
    joints[:, 1, 1], joints[:, 2, 1] = 0.05, 0.6
    assert list(forearm_contacts(joints, names)) == ["left_elbow"]
    contract = {"completionMode": "stable_hold", "motionContext": {}}
    assert generation_gaps(contract, {}) == []
