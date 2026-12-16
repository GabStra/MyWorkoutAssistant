"""Contract-aware support observability: measured facts, missing-vs-contradictory, ranking only."""
import json
from pathlib import Path

import pytest

from exercise_motion_pkg import source_observability as so


def landmarks(left, right, frames=20):
    row = lambda v: {'confidence': v}
    return {'policyVersion': 24, 'modelSha256': 'm' * 64, 'frames': [{'joints': {
        'left_heel': row(left), 'left_toe': row(left),
        'right_heel': row(right), 'right_toe': row(right)}} for _ in range(frames)]}


BILATERAL = {'groundContactMode': 'continuous'}
EITHER = {'groundContactMode': 'intermittent'}


def test_measurement_records_facts_per_side_without_a_contract():
    m = so.foot_landmark_visibility_measurement(landmarks(.92, .43))
    assert m['sides']['left']['visibleFraction'] == 1. and m['sides']['right']['visibleFraction'] == 0.
    assert so.foot_landmark_visibility_measurement({'frames': []}) is None


def test_far_foot_hidden_is_unobserved_and_lowers_priority_only_for_bilateral_support():
    m = so.foot_landmark_visibility_measurement(landmarks(.92, .43))
    hidden = so.support_observability_assessment(m, BILATERAL)
    assert hidden['status'] == 'unobserved' and hidden['unobservedSides'] == ['right']
    assert hidden['evidenceKind'] == 'missing_observation'
    assert so.support_observability_ranking_adjustment(hidden) < 0
    # one visible foot satisfies an either-foot contract; unsupported contracts are neutral
    assert so.support_observability_assessment(m, EITHER)['status'] == 'observed'
    upper = so.support_observability_assessment(m, {'groundContactMode': 'none'})
    assert upper['status'] == 'not_required' and so.support_observability_ranking_adjustment(upper) == 0.


def test_unmeasured_or_stale_evidence_is_neutral_never_a_rejection():
    for measurement in (None, {'policyVersion': 0, 'sides': {}}, {'policyVersion': 1, 'sides': {}}):
        assessment = so.support_observability_assessment(measurement, BILATERAL)
        assert assessment['status'] == 'unknown' and so.support_observability_ranking_adjustment(assessment) == 0.


def test_ledger_round_trip_keeps_best_evidenced_current_measurement(tmp_path):
    thin = so.foot_landmark_visibility_measurement(landmarks(.9, .9, frames=5))
    rich = so.foot_landmark_visibility_measurement(landmarks(.9, .2, frames=40))
    assert so.record_support_observability(tmp_path, 'vid:1/../x', 'cutA', thin)
    assert so.record_support_observability(tmp_path, 'vid:1/../x', 'cutB', rich)
    assert so.load_support_observability(tmp_path, 'vid:1/../x')['frameCount'] == 40
    assert so.load_support_observability(tmp_path, 'other') is None
    assert not so.record_support_observability(None, 'v', 'c', rich)
    assert list(tmp_path.iterdir())[0].parent == tmp_path  # filename sanitized inside the root


def test_ranking_prefers_unmeasured_footage_and_preserves_the_occluded_alternative(tmp_path):
    from test_exercise_motion_pkg import _first_attempt_readiness_candidate
    from exercise_motion_pkg.bake_and_rank import (
        attach_measured_support_observability, prioritize_ranked_candidates_for_reconstruction)

    def candidate(video_id):
        c = _first_attempt_readiness_candidate(completion_mode='return_to_start')
        c.candidate['videoId'] = video_id
        c.candidate['exerciseMotionContract'] = {**(c.candidate.get('exerciseMotionContract') or {}),
                                                 **BILATERAL}
        return c

    occluded, fresh, visible = candidate('occluded'), candidate('fresh'), candidate('visible')
    index = tmp_path / 'source_outcome_index.json'
    root = so.support_observability_root(index)
    so.record_support_observability(root, 'occluded', 'c1', so.foot_landmark_visibility_measurement(landmarks(.9, .4)))
    so.record_support_observability(root, 'visible', 'c2', so.foot_landmark_visibility_measurement(landmarks(.9, .9)))
    pool = [occluded, fresh, visible]
    attach_measured_support_observability(pool, source_outcome_index=index)
    ranked = [item.candidate['videoId'] for item in prioritize_ranked_candidates_for_reconstruction(pool)]
    assert ranked[-1] == 'occluded' and set(ranked) == {'occluded', 'fresh', 'visible'}
    # an upper-body contract ignores the same measurement
    from exercise_motion_pkg.bake_and_rank import reconstruction_priority_score
    for item in pool:
        item.candidate['exerciseMotionContract']['groundContactMode'] = 'none'
    assert reconstruction_priority_score(occluded) == reconstruction_priority_score(fresh)
