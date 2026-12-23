"""Regression for fitted rotation tracks, including fractional and repeated wrap keys."""
import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES, SMPL_PARENTS
from exercise_motion_v2.rig_playback import fixed_rig, sample_rig
from exercise_motion_v2.sampling import sample_playback


def motion():
    frames = np.zeros((5, len(SMPL_NAMES), 3))
    frames[:, 0, 0] = [0., .1, .2, .15, .05]
    angles = np.array([-.2, .2, .5, .3, -.1])
    for j, parent in enumerate(SMPL_PARENTS[1:], 1):
        bone = np.stack([np.sin(angles), np.cos(angles), angles * 0], axis=1)
        if SMPL_NAMES[j].endswith("collar"):
            bone[:] = [0., 0., 1. if SMPL_NAMES[j].startswith("left") else -1.]
        frames[:, j] = frames[:, parent] + bone
    return frames


def test_fixed_rig_knots_midpoints_and_wrap():
    keys = motion()
    rig = fixed_rig(keys, SMPL_NAMES)
    cursors = np.arange(0., 6., 1/16)
    dense = sample_rig(rig, cursors, True)
    np.testing.assert_allclose(dense[::16], keys[np.arange(6) % 5], atol=1e-12)
    lengths = np.linalg.norm(dense[:, 1:] - dense[:, SMPL_PARENTS[1:]], axis=-1)
    np.testing.assert_allclose(lengths, 1., atol=1e-12)
    np.testing.assert_allclose(dense, sample_playback(keys, SMPL_NAMES, cursors, True))
    np.testing.assert_allclose(sample_rig(rig, np.array([-1., 6.]), False), keys[[0, -1]], atol=1e-12)


def test_drift_and_unimplemented_bindings_are_rejected():
    keys = motion()
    rig = fixed_rig(keys, SMPL_NAMES)
    keys[-1, -1, 0] += .01
    with pytest.raises(ValueError, match="non-rigid"):
        fixed_rig(keys, SMPL_NAMES)
    with pytest.raises(ValueError, match="unsupported"):
        sample_rig(dict(rig, contactFootTracks={}), np.array([0.]), True)


def test_heading_follows_torso_without_changing_asymmetry_or_timing():
    from exercise_motion_v2.contracts import PoseTrack
    from exercise_motion_v2.source.heading import align_heading

    keys = motion()
    for part in ("collar", "hip", "shoulder"):
        left, right = (SMPL_NAMES.index(side + "_" + part) for side in ("left", "right"))
        keys[:, right] = keys[:, left] + [1., .2, .05]
    for side in ("left", "right"):  # trunk square to the hips, as in a body; heading is read perpendicular to it
        hip, shoulder = (SMPL_NAMES.index(side + "_" + part) for part in ("hip", "shoulder"))
        keys[:, shoulder] = keys[:, hip] + [-.2, 1., 0.]
    pose = PoseTrack(np.arange(5.), keys, SMPL_NAMES, np.ones(keys.shape[:2]))
    aligned = align_heading(pose)
    assert aligned.times_s is pose.times_s
    delta = aligned.joints[:, right] - aligned.joints[:, left]
    np.testing.assert_allclose(delta[:, 0], 0., atol=1e-12)
    assert (delta[:, 2] > 0).all()
    np.testing.assert_allclose(aligned.joints[..., 1], keys[..., 1])
    assert align_heading(aligned) is aligned
