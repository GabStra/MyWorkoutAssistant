"""v1570: shared exact event-vector exposure and extended-basis owner.

These tests lock the smallest shared exposure of the playback intra-clip
detector: the signed candidate/reference/added residual vectors, the unchanged
branch slacks, and the negative regression for growth of an *existing* event
identity. They also pin the extended reduced basis that represents shared
articulated ancestors once instead of once per event window.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.controlled_motion import reduced_coupled_extended_basis
from exercise_motion_pkg.temporal_quality import (
    intra_clip_event_identities,
    intra_clip_event_magnitude_growth,
    intra_clip_event_signed_vectors,
    loop_intra_clip_events,
    split_loop_motion_events,
    track_discontinuity_metrics,
)

FIXTURE = Path(__file__).parent / 'fixtures' / 'wood_knot_source_aware_reference.json'
EVENT_MAP = (Path(__file__).resolve().parents[1]
             / '.scratch/v1568-playback-event-owner/event-map.json')


def _fixture():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))


def _doubled_reference(reference):
    return np.concatenate([reference, reference, reference[:1]], axis=0)


def _tracks(joints, reference, names):
    doubled = np.concatenate([joints, joints], axis=0)
    tracks = {name: doubled[:, index].tolist()
              for index, name in enumerate(names)}
    ref_tracks = {name: _doubled_reference(reference)[:, index].tolist()
                  for index, name in enumerate(names)}
    return tracks, ref_tracks


def _exposure(joints, reference, names, fps, body):
    tracks, ref_tracks = _tracks(joints, reference, names)
    return intra_clip_event_signed_vectors(
        tracks, root_joint='pelvis', fps=fps, body_height=body,
        reference_tracks=ref_tracks, reference_fps=fps)


def _split_intra(result, knot_count, fps):
    events = result['events']
    seam_time = knot_count / float(fps)
    tolerance = max(1.5 / float(fps), 1.5 / result['evaluationFps'])
    return [event for event in events
            if event['metricTimeSec'] < seam_time - tolerance
            and event['introducedByProcessing'] is not False]


def test_exposure_matches_detector_intra_clip_identities_and_flags():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    counter = fixture['orthogonalCounterexample']
    damaged = joints.copy()
    damaged[counter['frame'], names.index(counter['joint'])] += counter['impulseMeters']

    result = _exposure(damaged, reference, names, fixture['fps'],
                       fixture['bodyHeightMeters'])
    intra = _split_intra(result, len(joints), fixture['fps'])
    assert intra, 'the committed 1 cm impulse must stay a severe event'

    tracks, ref_tracks = _tracks(damaged, reference, names)
    metrics = track_discontinuity_metrics(
        tracks, root_joint='pelvis', fps=fixture['fps'],
        body_height=fixture['bodyHeightMeters'],
        reference_tracks=ref_tracks, reference_fps=fixture['fps'])
    _, detector_intra, _ = split_loop_motion_events(
        metrics, knot_count=len(joints), fps=fixture['fps'])

    assert intra_clip_event_identities(intra) == intra_clip_event_identities(detector_intra)
    detector_flags = {(event['joint'], round(float(event['timeSec']), 2)):
                      bool(event['introducedByProcessing'])
                      for event in detector_intra}
    for event in intra:
        key = (event['joint'], round(event['metricTimeSec'], 2))
        assert event['introducedByProcessing'] == detector_flags[key]


def test_branch_slacks_use_the_unchanged_detector_thresholds():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    counter = fixture['orthogonalCounterexample']
    damaged = joints.copy()
    damaged[counter['frame'], names.index(counter['joint'])] += counter['impulseMeters']
    result = _exposure(damaged, reference, names, fixture['fps'],
                       fixture['bodyHeightMeters'])
    scale = result['bodyScaleMeters']
    for event in _split_intra(result, len(joints), fixture['fps']):
        magnitude_floor = max(event['referenceResidualMeters'] / 3., .003 * scale)
        vector_floor = max(1.4 * event['referenceResidualMeters'], .015 * scale)
        assert event['magnitudeBranchFloorMeters'] == pytest.approx(magnitude_floor)
        assert event['vectorBranchFloorMeters'] == pytest.approx(vector_floor)
        magnitude_slack = (event['candidateResidualMeters']
                           - event['referenceResidualMeters'] - magnitude_floor)
        vector_slack = event['addedResidualMeters'] - vector_floor
        assert event['magnitudeBranchSlackMeters'] == pytest.approx(magnitude_slack)
        assert event['vectorBranchSlackMeters'] == pytest.approx(vector_slack)
        assert event['magnitudeBranchActive'] == (magnitude_slack > 0.)
        assert event['vectorBranchActive'] == (vector_slack > 0.)
        # A severe event needs at least one active branch and a grown residual.
        assert event['magnitudeBranchActive'] or event['vectorBranchActive']
        assert event['velocityResidualBodyRatioAt30Hz'] > .01


def test_growth_of_an_existing_event_is_a_magnitude_regression():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    counter = fixture['orthogonalCounterexample']
    column = names.index(counter['joint'])
    impulse = np.asarray(counter['impulseMeters'], dtype=float)

    baseline_joints = joints.copy()
    baseline_joints[counter['frame'], column] += impulse
    proposal_joints = joints.copy()
    proposal_joints[counter['frame'], column] += 1.8 * impulse

    baseline = _split_intra(
        _exposure(baseline_joints, reference, names, fixture['fps'],
                  fixture['bodyHeightMeters']), len(joints), fixture['fps'])
    proposal = _split_intra(
        _exposure(proposal_joints, reference, names, fixture['fps'],
                  fixture['bodyHeightMeters']), len(joints), fixture['fps'])
    assert baseline and proposal
    shared = (intra_clip_event_identities(baseline)
              & intra_clip_event_identities(proposal))
    assert ('left_hand', 1.83) in shared, 'the original event identity survives'
    # The grown retained identity must be reported even though it is not new.
    growth = intra_clip_event_magnitude_growth(baseline, proposal)
    assert growth, 'a larger existing event must not be admitted as non-regression'
    grown = {(item['identity'][0], item['identity'][1]) for item in growth}
    assert ('left_hand', 1.83) in grown
    assert all(item['proposalAddedMeters'] > item['baselineAddedMeters'] for item in growth)
    # A new adjacent identity is separately covered by the identity guard; the
    # two guards together close both the added-identity and the growth gaps.
    new_identities = intra_clip_event_identities(proposal) - shared
    assert new_identities, 'this impulse also exposes the adjacent new identity'


def test_faithful_proposal_has_no_event_or_growth():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    baseline = _split_intra(
        _exposure(joints, reference, names, fixture['fps'],
                  fixture['bodyHeightMeters']), len(joints), fixture['fps'])
    faithful = _split_intra(
        _exposure(joints.copy(), reference, names, fixture['fps'],
                  fixture['bodyHeightMeters']), len(joints), fixture['fps'])
    assert baseline == faithful == []
    assert intra_clip_event_magnitude_growth(baseline, faithful) == []


@pytest.mark.skipif(not EVENT_MAP.exists(), reason='v1568 event map not present')
def test_fixed_nine_event_manifest_includes_right_foot_frame_seventeen():
    manifest = json.loads(EVENT_MAP.read_text(encoding='utf-8'))
    events = manifest['v1567SignedEvents']['events']
    identities = sorted((event['joint'], round(float(event['metricTimeSec']), 2))
                        for event in events)
    assert len(identities) == 9
    assert ('right_foot', 0.57) in identities
    assert identities.count(('right_foot', 0.57)) == 1
    assert [joint for joint, _ in identities].count('right_foot') == 3
    assert manifest['v1567SignedEvents']['sourceExplainedCount'] == 35
    assert manifest['v1567SignedEvents']['seamCount'] == 0


def test_extended_basis_shares_ancestor_columns_and_tapers_distal_windows():
    frame_count, coordinate_width = 12, 12
    rotation_slots = {'pelvis': 3, 'left_knee': 6, 'left_ankle': 9}
    windows = [
        {'side': 'left', 'lo': 1, 'hi': 4, 'reasons': ['event:stencil'],
         'joints': ['ankle']},
        {'side': 'left', 'lo': 5, 'hi': 9, 'reasons': ['heading'],
         'joints': ['ankle']},
    ]
    columns = reduced_coupled_extended_basis(
        frame_count, coordinate_width, windows, rotation_slots,
        distal_joints=('ankle',), shared_joint_names=('left_knee',),
        root_translation=True, root_rotation=True)

    shared = [column for column in columns if column['shared']]
    distal = [column for column in columns if not column['shared']]
    # root translation (3) + root rotation (3) + one shared ancestor (3)
    assert len(shared) == 9
    assert all(column['windowLo'] == 1 and column['windowHi'] == 9
               for column in shared)
    # Two windows, three rotation components each, one distal joint.
    assert len(distal) == 6
    by_identity = {column['identity']: column for column in columns}
    assert len(by_identity) == len(columns), 'column identities must be unique'
    for column in distal:
        lo, hi = column['windowLo'], column['windowHi']
        values = column['values'].reshape(frame_count, coordinate_width)
        boundary = np.abs(values[lo]).sum() + np.abs(values[hi]).sum()
        assert boundary == pytest.approx(0.)
        assert values.sum() > 0.
