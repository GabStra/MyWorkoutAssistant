"""Bench pads come from the pre-fit target, so a fit that sinks into the bench fails instead of lowering it."""
import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES, Execution, PoseTrack
from exercise_motion_v2.orchestrate.stagefactory import body_of, drawn_supports
from exercise_motion_v2.physics.drawn_body import BoxPad, box_penetration
from exercise_motion_v2.physics.support import PENETRATION_LIMIT_M

from test_drawn_body import _supine


def _target():
    points = _supine(frames=4, height=.6)
    knees = [SMPL_NAMES.index(f"{side}_knee") for side in ("left", "right")]
    ankles = [SMPL_NAMES.index(f"{side}_{part}") for side in ("left", "right") for part in ("ankle", "foot")]
    points[:, knees, 1] += .05
    points[:, ankles, 1] -= .4
    times = np.arange(len(points)) / 30.
    return PoseTrack(times, points, SMPL_NAMES, np.ones(points.shape[:2]), execution=Execution(),
                     equipment=("BENCH",))


def _depth(joints, pads):
    body = body_of(joints, SMPL_NAMES, False)
    boxes = [BoxPad(np.tile(p.center, (len(body), 1)), np.tile(p.axes, (len(body), 1, 1)),
                    np.array([-p.half_x, -p.thickness, -p.half_z]), np.array([p.half_x, 0., p.half_z]))
             for p in pads]
    return max(float(v.max()) for v in box_penetration(body, boxes)[1].values())


@pytest.mark.parametrize("sink", (.05, .08, .10))
def test_a_fit_that_sinks_into_the_bench_fails(sink):
    target = _target()
    pads = drawn_supports(target, False)
    assert pads and _depth(target.joints, pads) <= PENETRATION_LIMIT_M
    fitted = target.joints - [0., sink, 0.]
    assert _depth(fitted, pads) > PENETRATION_LIMIT_M
