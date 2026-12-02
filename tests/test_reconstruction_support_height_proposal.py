from copy import deepcopy

import numpy as np
import pytest

from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.reconstruction_convert import propose_diagnostic_support_heights


def fixture_clip():
    pose = {
        "pelvis": (0., 1., 0.), "head": (0., 1.7, 0.),
        "left_hip": (-.1, 1., 0.), "left_knee": (-.1, .6, .1),
        "left_ankle": (-.1, .2, 0.), "left_foot": (-.1, .15, .12),
        "right_hip": (.1, 1., 0.), "right_knee": (.1, .65, -.2),
        "right_ankle": (.1, .35, -.45), "right_foot": (.1, .25, -.5),
    }
    return MotionClip(fps=30, joint_names=list(pose), source={"coordinateSpace": "world"},
                      frames=[MotionFrame(
                          time_sec=i/30, source_time_sec=2+i/30, source_frame_index=60+i,
                          joints={n: tuple(np.asarray(p)+[i*.01, i*.02, 0]) for n, p in pose.items()})
                              for i in range(4)],
                      metadata={"observedSupport": {"passed": False}})


def test_proposal_preserves_source_articulation_timing_and_authority():
    clip = fixture_clip()
    before = deepcopy(clip)
    result = propose_diagnostic_support_heights(
        clip, reference_side="left", relative_ankle_heights=[.25]*4,
        provenance={"kind": "explicit diagnostic inference"})
    assert clip == before
    assert result.metadata["observedSupport"] == {"passed": False}
    assert result.metadata["diagnostic"]["accepted"] is False
    for original, proposed in zip(clip.frames, result.frames):
        assert proposed.source_frame_index == original.source_frame_index
        assert proposed.source_time_sec == original.source_time_sec
        assert proposed.joints["right_ankle"][1] - proposed.joints["left_ankle"][1] == pytest.approx(.25)
        for side in ("left", "right"):
            for a, b in (("hip", "knee"), ("knee", "ankle"), ("ankle", "foot")):
                distance = lambda frame: np.linalg.norm(np.subtract(
                    frame.joints[f"{side}_{a}"], frame.joints[f"{side}_{b}"]))
                assert distance(proposed) == pytest.approx(distance(original), abs=1e-8)
        for joint in ("head", "left_knee", "left_foot"):
            np.testing.assert_allclose(np.subtract(proposed.joints[joint], proposed.joints["pelvis"]),
                                       np.subtract(original.joints[joint], original.joints["pelvis"]))
        np.testing.assert_allclose(np.subtract(proposed.joints["right_foot"], proposed.joints["right_ankle"]),
                                   np.subtract(original.joints["right_foot"], original.joints["right_ankle"]))


@pytest.mark.parametrize("targets", [[float("nan")]*4, [.2]*3, [3.]*4])
def test_invalid_or_unreachable_targets_do_not_change_source(targets):
    clip = fixture_clip()
    before = deepcopy(clip)
    with pytest.raises(ValueError):
        propose_diagnostic_support_heights(
            clip, reference_side="left", relative_ankle_heights=targets, provenance={"kind": "test"})
    assert clip == before
