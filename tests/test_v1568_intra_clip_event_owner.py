"""v1568: shared loop intra-clip event owner and reduced-admission guard.

These tests lock the single-source loop-motion event split used by both
production playback and the reduced-feasibility admission, and prove the
admission guard's two required properties:

* a proposal that introduces a new intra-clip severe event is refused;
* a faithful proposal that only carries the baseline event set is honoured.

The detector thresholds (and therefore the physical gate limits) are not
touched; the tests assert the committed one-frame-impulse defect still fails.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from exercise_motion_pkg.temporal_quality import (
    intra_clip_event_identities,
    intra_clip_event_regressions,
    loop_intra_clip_events,
    split_loop_motion_events,
    track_discontinuity_metrics,
)

FIXTURE = Path(__file__).parent / 'fixtures' / 'wood_knot_source_aware_reference.json'


def _fixture():
    return json.loads(FIXTURE.read_text())


def _doubled_reference(reference):
    return np.concatenate([reference, reference, reference[:1]], axis=0)


def _loop_events(joints, reference, names, fps, body):
    doubled = np.concatenate([joints, joints], axis=0)
    tracks = {name: doubled[:, index].tolist()
              for index, name in enumerate(names)}
    reference_tracks = {name: _doubled_reference(reference)[:, index].tolist()
                        for index, name in enumerate(names)}
    events, metrics = loop_intra_clip_events(
        tracks, fps=fps, body_height=body, knot_count=len(joints),
        reference_tracks=reference_tracks, cyclic=True)
    return events, metrics, tracks, reference_tracks


def test_shared_split_matches_playback_selection_and_keeps_seam_out():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    events, metrics, tracks, reference_tracks = _loop_events(
        joints, reference, names, fixture['fps'], fixture['bodyHeightMeters'])
    seam, intra, source = split_loop_motion_events(
        metrics, knot_count=len(joints), fps=fixture['fps'])
    # The retained artifact is source-faithful: no introduced intra-clip event.
    assert intra == []
    assert intra_clip_event_identities(events) == frozenset()
    # Seam and intra-clip buckets are disjoint and never share a sample.
    seam_times = {round(float(event['timeSec']), 4) for event in seam}
    intra_times = {round(float(event['timeSec']), 4) for event in intra}
    assert not (seam_times & intra_times)
    # Fast source arcs still surface as evidence, just in the source bucket.
    assert source, 'fast source arcs must stay reported as evidence'
    assert all(event['introducedByProcessing'] is False for event in source)


def test_committed_one_frame_impulse_is_still_refused_as_a_new_event():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    counterexample = fixture['orthogonalCounterexample']
    damaged = joints.copy()
    column = names.index(counterexample['joint'])
    damaged[counterexample['frame'], column] += counterexample['impulseMeters']

    baseline, _, _, _ = _loop_events(
        joints, reference, names, fixture['fps'], fixture['bodyHeightMeters'])
    proposal, _, _, _ = _loop_events(
        damaged, reference, names, fixture['fps'], fixture['bodyHeightMeters'])

    introduced = [event for event in proposal
                  if event['introducedByProcessing']]
    assert introduced, 'the committed 1 cm impulse must remain a severe event'
    regressions = intra_clip_event_regressions(baseline, proposal)
    assert regressions, 'a new intra-clip identity must be admitted as a regression'


def test_faithful_proposal_preserves_the_baseline_event_set():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    baseline, _, _, _ = _loop_events(
        joints, reference, names, fixture['fps'], fixture['bodyHeightMeters'])
    faithful, _, _, _ = _loop_events(
        joints.copy(), reference, names, fixture['fps'],
        fixture['bodyHeightMeters'])
    assert baseline == faithful == []
    assert intra_clip_event_regressions(baseline, faithful) == []


def test_existing_event_identities_are_preserved_not_renamed():
    # An already-present event keeps its stable identity so the guard treats
    # it as baseline rather than a regression.
    events = [
        {'joint': 'right_foot', 'timeSec': 0.5333, 'introducedByProcessing': True},
        {'joint': 'left_wrist', 'timeSec': 0.5333, 'introducedByProcessing': True},
    ]
    same = [dict(event) for event in events]
    assert intra_clip_event_identities(events) == intra_clip_event_identities(same)
    assert intra_clip_event_regressions(events, same) == []
    moved = [dict(events[0], timeSec=0.9), events[1]]
    assert intra_clip_event_regressions(events, moved) == [('right_foot', 0.9)]


def test_gate_limits_are_unchanged():
    # The source-relative detector authority is unchanged: a 1.5-body-sample
    # seam tolerance on the exported knot clock and the committed event fields.
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    _, metrics, _, _ = _loop_events(
        joints, reference, names, fixture['fps'], fixture['bodyHeightMeters'])
    assert metrics['policy'] == 'time_normalized_local_velocity_discontinuity_v1'
    assert metrics['referencePolicy'] == 'source_relative_residual_excess_v1'
    seam_time = len(joints) / fixture['fps']
    metric_fps = float(metrics['evaluationFps'])
    assert np.isclose(seam_time, 61 / 30.)
    assert np.isclose(max(1.5 / fixture['fps'], 1.5 / metric_fps), 0.05)
