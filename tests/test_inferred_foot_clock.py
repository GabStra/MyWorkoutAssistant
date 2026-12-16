from copy import deepcopy
from types import SimpleNamespace

import pytest

from exercise_motion_pkg.inferred_foot_support import (
    _exposure_lineage_sha256, _selected_local_exposure_lineage,
    raw_clock_matches_selected_exposures, selected_exposure_representatives,
)


def _clocks():
    raw = {'sourceVideoSha256': 'parent', 'outputFrameCount': 6, 'frames': [
        {'outputFrameIndex': i, 'sourceFrameIndex': 100 + i, 'sourceTimeSec': (100 + i) / 30}
        for i in range(6)]}
    selected = {'sourceVideoSha256': 'parent', 'outputFrameCount': 3, 'frames': [
        {**raw['frames'][i + 2], 'outputFrameIndex': i} for i in range(3)]}
    frames = [SimpleNamespace(inference_frame_index=i + 2, source_frame_index=102 + i,
                              source_time_sec=(102 + i) / 30) for i in range(3)]
    return frames, raw, selected


def test_selected_exposures_can_be_a_contiguous_offset_in_the_reconstruction():
    frames, raw, selected = _clocks()
    assert raw_clock_matches_selected_exposures(frames, raw, selected)


def test_selected_lineage_uses_clip_relative_clock_despite_nonzero_output_pts():
    rows = [
        {'outputFrameOrdinal': i, 'outputPtsSec': .033 + i / 30,
         'parentFrameIndex': 162 + i, 'parentTimeSec': (162 + i) / 30}
        for i in range(3)
    ]
    lineage = _selected_local_exposure_lineage(rows, 30.)
    expected = [(i, i / 30., 162 + i, (162 + i) / 30.) for i in range(3)]
    assert lineage == expected
    assert _exposure_lineage_sha256(lineage) == _exposure_lineage_sha256(expected)


@pytest.mark.parametrize('damage', ['duplicate', 'gap', 'source', 'time', 'parent'])
def test_selected_exposures_reject_ambiguous_or_mismatched_lineage(damage):
    frames, raw, selected = _clocks()
    if damage == 'duplicate':
        frames[1].inference_frame_index = frames[0].inference_frame_index
    elif damage == 'gap':
        frames[1].inference_frame_index += 1
    elif damage == 'source':
        selected['frames'][1]['sourceFrameIndex'] += 1
    elif damage == 'time':
        frames[1].source_time_sec += .01
    else:
        selected = deepcopy(selected)
        selected['sourceVideoSha256'] = 'other'
    assert not raw_clock_matches_selected_exposures(frames, raw, selected)


def _resampled_clocks():
    """A 29.97 fps cut resampled to a constant rate: native exposure 101 appears twice."""
    parents = [100, 101, 101, 102, 103]
    raw = {'sourceVideoSha256': 'parent', 'outputFrameCount': 5, 'frames': [
        {'outputFrameIndex': i, 'sourceFrameIndex': p, 'sourceTimeSec': p / 29.97}
        for i, p in enumerate(parents)]}
    selected = {'sourceVideoSha256': 'parent', 'outputFrameCount': 4, 'frames': [
        {'outputFrameIndex': i, 'sourceFrameIndex': p, 'sourceTimeSec': p / 29.97}
        for i, p in enumerate((100, 101, 102, 103))]}
    frames = [SimpleNamespace(inference_frame_index=i, source_frame_index=p, source_time_sec=p / 29.97)
              for i, p in enumerate(parents)]
    return frames, raw, selected


def test_repeated_prepared_frame_of_one_exposure_maps_to_its_first_frame():
    frames, raw, selected = _resampled_clocks()
    assert selected_exposure_representatives(frames, raw, selected) == [0, 1, 3, 4]


@pytest.mark.parametrize('damage', ['missing', 'extra_unrelated', 'reordered', 'time'])
def test_repeated_exposure_tolerance_does_not_hide_other_mismatches(damage):
    frames, raw, selected = _resampled_clocks()
    if damage == 'missing':
        selected['frames'].append({'outputFrameIndex': 4, 'sourceFrameIndex': 104, 'sourceTimeSec': 104 / 29.97})
        selected['outputFrameCount'] = 5
    elif damage == 'extra_unrelated':
        frames[2].source_frame_index = 150
        raw['frames'][2]['sourceFrameIndex'] = 150
    elif damage == 'reordered':
        frames[3], frames[4] = frames[4], frames[3]
    else:
        frames[2].source_time_sec += .01
    assert selected_exposure_representatives(frames, raw, selected) is None
