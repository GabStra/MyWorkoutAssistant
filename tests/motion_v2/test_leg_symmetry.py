"""Legs are mirrored only when the mirrored pair puts knees and ankles where the video has them."""
from types import SimpleNamespace

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_v2.source.build import mirror_legs_seen_alike

NAMES = tuple(f"{side}_{part}" for side in ("left", "right") for part in ("hip", "knee", "ankle"))
FRAMES, SCALE = 30, 0.4
KNEE_BEND = 0.4           # radians; a straight leg has no knee direction
ARMS = tuple(f"{side}_{part}" for side in ("left", "right") for part in ("shoulder", "elbow", "wrist"))
ARMS += ("left_hand", "right_hand", "left_foot", "right_foot")
ALL = NAMES + ARMS        # the mirrored reference also reads these; they play no part in the check
TIMES = np.arange(FRAMES) / 30.0
FRONT = SimpleNamespace(matrix=np.eye(3), transform=(SCALE, 0.0, 0.0, 0.0), swap_bilateral=False)


def _figure(hip_half, splay, depth=(0.0, 0.0)):
    """Legs seen from the front: ``splay`` leans each leg toward +x (radians), ``depth`` swings it toward +z."""
    joints = []
    for side, lean, swing in zip((-1.0, 1.0), splay, depth):
        hip = np.array([side * hip_half, 1.0, 0.0])
        bone = 0.42 * np.array([np.sin(lean), -np.cos(lean) * np.cos(swing), np.cos(lean) * np.sin(swing)])
        knee = hip + bone
        joints += [hip, knee, knee + Rotation.from_euler("x", KNEE_BEND).apply(bone)]
    joints += [np.array([side * 0.2, y, 0.0]) for side in (-1.0, 1.0) for y in (1.5, 1.2, 0.9)]
    joints += [np.array([side * 0.2, y, 0.0]) for y in (0.8, 0.1) for side in (-1.0, 1.0)]
    return np.repeat(np.array(joints)[None], FRAMES, axis=0)


def _pose(figure):
    image = figure[..., :2] * np.array([SCALE, -SCALE])
    return SimpleNamespace(times_s=TIMES, joints=image, confidence=np.ones((FRAMES, len(ALL))), names=ALL)


def _mirror(figure, seen):
    return mirror_legs_seen_alike(figure, ALL, TIMES, _pose(seen), FRONT)


def _stance(figure):
    return np.linalg.norm(figure[0, 2] - figure[0, 5])


def test_depth_difference_the_camera_cannot_see_is_mirrored():
    splay = (np.radians(-4), np.radians(4))
    out, repairs = _mirror(_figure(0.08, splay, depth=(0.0, np.radians(10))), _figure(0.08, splay))
    assert repairs and repairs[0].after <= repairs[0].before + 0.2
    assert abs(out[0, 2, 2] - out[0, 5, 2]) < 0.02
    assert abs(_stance(out) - _stance(_figure(0.08, splay))) < 0.02


def test_detector_hips_wider_than_the_skeleton_do_not_narrow_the_stance():
    """The figure's knees and ankles follow the video; copying the detector's leg directions would not."""
    figure = _figure(0.07, (np.radians(-8), np.radians(8)))
    seen = _figure(0.12, (np.radians(-4.5), np.radians(4.5)))
    out, _ = _mirror(figure, seen)
    assert abs(_stance(out) - _stance(figure)) < 0.02


def test_legs_the_video_places_unlike_each_other_are_kept():
    """Both legs lean the same way: alike in shape, but no mirrored pair explains them."""
    figure = _figure(0.08, (np.radians(5), np.radians(5)))
    out, repairs = _mirror(figure, figure)
    assert not repairs and np.array_equal(out, figure)
