import numpy as np
import pytest
from exercise_motion_v2.contracts import PoseTrack, digest
from exercise_motion_v2.stages import Stage, StageRunner


def _double(a):
    return a * 2


def test_stage_cache_hits_and_digest_is_stable(tmp_path):
    r = StageRunner(tmp_path)
    s = Stage("t", _double)
    assert r.run(s, 3) == 6 and r.run(s, 3) == 6
    assert [x.hit for x in r.receipts] == [False, True]
    assert digest(np.arange(3.0)) == digest(np.arange(3.0)) != digest(np.arange(4.0))


def test_pose_track_rejects_bad_shapes():
    with pytest.raises(ValueError):
        PoseTrack(np.array([0.0, 1.0]), np.zeros((3, 2, 3)), ("a", "b"), np.zeros((3, 2)))
    with pytest.raises(ValueError):
        PoseTrack(np.array([1.0, 0.5]), np.zeros((2, 1, 3)), ("a",), np.zeros((2, 1)))
