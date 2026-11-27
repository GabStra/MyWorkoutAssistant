"""v1572: ownership regressions for sparse physical restoration.

These lock the three shared defects identified in the v1571 design review:

* a cleared intra-clip event must keep a measured signed vector at its fixed
  integer metric position instead of becoming an implicit zero;
* the reduced-feasibility admission must bind its event baseline to the actual
  checkpoint pose (q0), never to the fixed source payload; and
* the inactive ``world_jerk_feasibility_residual`` hinge must not hide the
  finite slack of the underlying world D3 vector from a constrained model.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from exercise_motion_pkg.controlled_motion import (
    intra_clip_admission_regressions,
    world_jerk_feasibility_constraint,
    world_jerk_feasibility_residual,
    world_jerk_feasibility_target,
)
from exercise_motion_pkg.temporal_quality import (
    fixed_position_event_vectors,
    intra_clip_event_signed_vectors,
    metric_grid_signed_vectors,
)

FIXTURE = Path(__file__).parent / 'fixtures' / 'wood_knot_source_aware_reference.json'


def _fixture():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))


def _tracks(points, reference, names):
    doubled = np.concatenate([points, points], axis=0)
    doubled_reference = np.concatenate([reference, reference, reference[:1]], axis=0)
    return ({name: doubled[:, index].tolist() for index, name in enumerate(names)},
            {name: doubled_reference[:, index].tolist() for index, name in enumerate(names)})


def _exposure(points, reference, names, fps, body, fixed_positions=None):
    tracks, ref_tracks = _tracks(points, reference, names)
    return intra_clip_event_signed_vectors(
        tracks, root_joint='pelvis', fps=fps, body_height=body,
        reference_tracks=ref_tracks, reference_fps=fps,
        fixed_positions=fixed_positions)


def test_cleared_event_keeps_a_measured_signed_vector():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    counter = fixture['orthogonalCounterexample']
    column = names.index(counter['joint'])

    damaged = joints.copy()
    damaged[counter['frame'], column] += np.asarray(counter['impulseMeters'])
    baseline = _exposure(damaged, reference, names, fixture['fps'],
                         fixture['bodyHeightMeters'])
    positions = [{'joint': event['joint'],
                  'metricSampleIndex': int(event['metricSampleIndex'])}
                 for event in baseline['events']
                 if event['metricSampleIndex'] < len(joints)]
    assert any(position['joint'] == 'left_hand'
               and position['metricSampleIndex'] == 53 for position in positions)

    cleared = _exposure(joints, reference, names, fixture['fps'],
                        fixture['bodyHeightMeters'], fixed_positions=positions)
    by_key = {(sample['joint'], sample['metricSampleIndex']): sample
              for sample in cleared['fixedSamples']}
    before = {(event['joint'], event['metricSampleIndex']): event
              for event in baseline['events']}
    sample = by_key[('left_hand', 53)]
    assert sample['available'] is True
    assert sample['missing'] is False
    assert sample['detected'] is False, 'the event really cleared'
    # The cleared position is still measured on the same integer grid sample;
    # a missing sample must never be substituted with a zero vector.
    assert sample['addedResidualMeters'] > 0.
    assert sample['addedResidualMeters'] < before[('left_hand', 53)]['addedResidualMeters']

    # The direct fixed-position owner returns the identical vector.
    tracks, ref_tracks = _tracks(joints, reference, names)
    direct = fixed_position_event_vectors(
        tracks, root_joint='pelvis', fps=fixture['fps'],
        positions=[{'joint': 'left_hand', 'metricSampleIndex': 53}],
        body_height=fixture['bodyHeightMeters'],
        reference_tracks=ref_tracks, reference_fps=fixture['fps'])
    fixed = direct['positions'][0]
    assert fixed['available'] is True
    assert fixed['metricSampleIndex'] == 53
    np.testing.assert_allclose(fixed['signedAddedResidualMeters'],
                               sample['signedAddedResidualMeters'])


def test_metric_grid_positions_use_integer_sample_identity():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    tracks, ref_tracks = _tracks(joints, reference, names)
    vectors = metric_grid_signed_vectors(
        tracks, root_joint='pelvis', fps=fixture['fps'],
        body_height=fixture['bodyHeightMeters'],
        reference_tracks=ref_tracks, reference_fps=fixture['fps'],
        positions=[{'joint': 'left_hand', 'metricSampleIndex': 17}])
    sample = vectors['samples'][0]
    assert sample['metricSampleIndex'] == 17
    assert sample['metricTimeSec'] == pytest.approx(19. / float(fixture['fps']))
    assert vectors['metricGridSampleCount'] == 2 * len(joints) - 3


def test_admission_baseline_uses_the_explicit_checkpoint_pose():
    fixture = _fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    names = fixture['jointNames']
    counter = fixture['orthogonalCounterexample']
    damaged = joints.copy()
    damaged[counter['frame'], names.index(counter['joint'])] += np.asarray(
        counter['impulseMeters'])
    ref_tracks = {name: np.concatenate([reference, reference, reference[:1]])[:, index].tolist()
                  for index, name in enumerate(names)}
    kwargs = dict(fps=fixture['fps'], body_height=fixture['bodyHeightMeters'],
                  reference_tracks=ref_tracks, cyclic=True)

    checkpoint = intra_clip_admission_regressions(damaged, joints, names, **kwargs)
    assert checkpoint['baselineSource'] == 'explicit_baseline_coordinates'
    assert checkpoint['baselineEventCount'] > 0
    assert checkpoint['regressions'] == []
    assert checkpoint['passed'] is True

    source_baseline = intra_clip_admission_regressions(joints, damaged, names, **kwargs)
    assert source_baseline['baselineEventCount'] == 0
    assert source_baseline['regressions'], 'a new introduced event must be reported'


def test_admission_baseline_binds_nine_checkpoint_events(monkeypatch):
    import exercise_motion_pkg.temporal_quality as temporal_quality

    nine_events = [{'joint': 'right_foot', 'timeSec': 0.5 + 0.01 * index,
                    'metricSampleIndex': 15 + index, 'introducedByProcessing': True}
                   for index in range(9)]

    def fake_loop_events(tracks, *, fps, body_height, knot_count,
                         reference_tracks=None, cyclic=True):
        # The checkpoint pose carries the nine events; the fixed source does not.
        marker = float(tracks['pelvis'][0][0])
        return (nine_events if marker == 1.0 else []), {
            'available': True, 'severe': True, 'events': []}

    monkeypatch.setattr(temporal_quality, 'loop_intra_clip_events', fake_loop_events)
    names = ['pelvis']
    checkpoint = np.zeros((5, 1, 3), dtype=float)
    checkpoint[:, 0, 0] = 1.0
    source = np.zeros((5, 1, 3), dtype=float)
    proposal = np.zeros((5, 1, 3), dtype=float)
    proposal[:, 0, 0] = 2.0

    result = intra_clip_admission_regressions(
        checkpoint, proposal, names, fps=30., body_height=1.,
        reference_tracks=None, cyclic=True)
    assert result['baselineEventCount'] == 9
    assert result['proposalEventCount'] == 0
    assert result['passed'] is True

    source_result = intra_clip_admission_regressions(
        source, proposal, names, fps=30., body_height=1.,
        reference_tracks=None, cyclic=True)
    assert source_result['baselineEventCount'] == 0, (
        'the source must not be the implicit baseline')


def test_inactive_jerk_hinge_carries_finite_d3_slack():
    count = 12
    world_d3 = csr_matrix(np.diff(np.eye(count), n=3, axis=0))
    source = np.zeros((count, 2, 3))
    phase = np.arange(count, dtype=float)
    source[:, 0, 2] = .04 * np.sin(phase * 1.37) + .01 * np.cos(phase * .71)
    source[:, 1, 1] = .03 * np.sin(phase * .93)
    source_rms = float(np.sqrt(np.mean(
        (world_d3 @ source.reshape(count, -1)) ** 2)))
    limit = source_rms * 1.2
    target = world_jerk_feasibility_target(limit)

    seed = world_jerk_feasibility_constraint(source, world_d3, target)
    assert world_jerk_feasibility_residual(source, world_d3, target) == 0.
    assert seed['sampleCount'] == world_d3.shape[0] * 2 * 3
    assert seed['feasible'] is True
    assert seed['slack'] > 0.
    assert seed['rms'] < target

    outside = world_jerk_feasibility_constraint(source * 1.5, world_d3, target)
    assert world_jerk_feasibility_residual(source * 1.5, world_d3, target) > 0.
    assert outside['feasible'] is False
    assert outside['slack'] < 0.

    # A zero hinge derivative at the seed cannot warn about this crossing; the
    # finite-slack vector constraint predicts the half-step violation directly.
    predicted = seed['vector'] + .5 * (outside['vector'] - seed['vector'])
    predicted_rms = float(np.sqrt(np.mean(predicted ** 2)))
    assert predicted_rms > target
