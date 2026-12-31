"""Focused tests and speed comparison for propose_periodic_cycles vs propose_cycles."""
import time
import numpy as np

from exercise_motion_v2.source.cycle import propose_cycles, propose_periodic_cycles

NAMES = ("pelvis", "left_hip", "left_knee", "left_ankle", "right_hip", "right_knee", "right_ankle",
         "left_shoulder", "left_elbow", "left_wrist", "right_shoulder", "right_elbow", "right_wrist")


def _synthetic_reps(n_frames: int = 240, fps: float = 30.0, reps: float = 4.0,
                    noisy_ankle: bool = False, outlier_first: bool = False) -> np.ndarray:
    t = np.arange(n_frames) / fps
    dur = n_frames / fps
    wave = 0.5 * (1.0 - np.cos(2.0 * np.pi * reps * t / dur))
    if outlier_first:
        wave[:45] = 0.15 * np.sin(np.linspace(0, 6, 45))  # talking/setup intro
    pts = np.zeros((n_frames, len(NAMES), 3), float)
    pts[:, 1, 1], pts[:, 2, 1], pts[:, 3, 1] = 1.0, 0.5, 0.0   # left leg (length 1.0)
    pts[:, 4, 1], pts[:, 5, 1], pts[:, 6, 1] = 1.0, 0.5, 0.0   # right leg
    pts[:, 7, 1], pts[:, 10, 1] = 1.5, 1.5                     # shoulders
    # Both wrists curl up/down cleanly by 0.35 m
    for w_idx in (9, 12):
        pts[:, w_idx, 0] = 0.25 if w_idx == 12 else -0.25
        pts[:, w_idx, 1] = 1.0 + 0.35 * wave
    if noisy_ankle:
        # Persistent ankle drift/occlusion outlier (>0.08 m worst-joint gap across every rep boundary)
        pts[:, 3, 0] = 0.25 * np.sin(np.linspace(0.0, 2.3 * np.pi, n_frames))
    return pts


def test_periodic_handles_noisy_ankle_outlier():
    pts = _synthetic_reps(noisy_ankle=True)
    old = propose_cycles(pts, NAMES, 30.0)
    new = propose_periodic_cycles(pts, NAMES, 30.0, active_joints=("left_wrist", "right_wrist"))
    assert len(new) > len(old)  # active-joint p90 seam keeps all clean reps despite ankle drift
    assert len(new) >= 2
    assert 40 <= (new[0].stop - new[0].start) <= 80  # ~60 frames/rep


def test_periodic_rejects_flat_and_picks_clean_middle_rep():
    flat = np.zeros((120, len(NAMES), 3), float)
    flat[:, 1, 1], flat[:, 2, 1], flat[:, 3, 1] = 1.0, 0.5, 0.0
    assert propose_periodic_cycles(flat, NAMES, 30.0) == []

    pts = _synthetic_reps(n_frames=240, reps=4.0, outlier_first=True)
    new = propose_periodic_cycles(pts, NAMES, 30.0)
    assert len(new) >= 2
    assert new[0].start >= 40  # skips setup/intro outlier via median consensus


def test_periodic_is_much_faster_than_old():
    pts = _synthetic_reps(n_frames=240, reps=4.0)
    t0 = time.perf_counter()
    old = propose_cycles(pts, NAMES, 30.0)
    old_ms = (time.perf_counter() - t0) * 1000.0
    t1 = time.perf_counter()
    new = propose_periodic_cycles(pts, NAMES, 30.0)
    new_ms = (time.perf_counter() - t1) * 1000.0
    assert len(old) >= 1 and len(new) >= 2
    assert new_ms < old_ms
