from exercise_motion_pkg import bake_and_rank as bake


def test_phase_window_requires_dense_bound_parent_and_exact_crop():
    video, clock = "a" * 64, "b" * 64
    exposures = [dict(ordinal=i, ptsTicks=i, sourceTimeSec=i/25,
                      sourceParentFrameIndex=i+50) for i in range(8)]
    frames = [dict(sourceFrameOrdinal=i, sourcePtsTicks=i, sourceTimeSec=i/25,
                   sourceParentFrameIndex=i+50, sourceVideoSha256=video,
                   sourceFrameClockSha256=clock) for i in range(8)]
    parent = dict(frames=frames, sourceVideoSha256=video, sourceFrameClockEvidence=dict(
        verified=True, sourceVideoSha256=video, clockSha256=clock, exposures=exposures,
        timeBaseSec=.04, ptsOriginSec=0., poseTimeOriginSec=0.))
    crop = dict(parent, frames=frames[2:6])
    assert bake._dense_phase_window(parent, crop) == range(2, 6)
    for bad in [frames[2:4]+frames[5:6], [frames[2]]*4,
                [dict(frames[2], sourcePtsTicks=7), *frames[3:6]],
                [dict(frames[2], sourceVideoSha256="c"*64), *frames[3:6]]]:
        assert bake._dense_phase_window(parent, dict(crop, frames=bad)) is None
    assert bake._dense_phase_window(dict(parent, frames=frames[1:]), crop) is None
    assert len(parent["sourceFrameClockEvidence"]["exposures"]) == 8


def test_equal_endpoint_holds_do_not_extend_one_execution_by_an_extra_hold():
    signal = [1]*7 + [.5, 0, .5] + [1]*7
    first = bake._phase_turn_index(signal, ("high", 0, 6))
    last = bake._phase_turn_index(signal, ("high", 10, 16))
    assert last - first == 10
    assert signal[first] == signal[last] == 1
