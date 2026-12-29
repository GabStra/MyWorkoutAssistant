"""Conservative, bounded dose changes derived only from matching reviewed work."""
from copy import deepcopy

import pytest

from workout_generator_pkg.adaptive_rules import propose, validate_rules
from workout_generator_pkg.weekly_progression import validate_weeks


def rule(**overrides):
    return dict(session='A', exerciseReference='press', metric='numWorkSets',
                minimum=2, initial=3, maximum=5, step=1) | overrides


def previous(rules=None, *, source='backup', **feedback):
    block = propose(rules or [rule()], None, 'establish', 2)
    evidence = dict(source=source, credited_sessions=6)
    if source == 'backup':
        evidence['movement_evidence'] = [
            dict(session='A', exerciseReference='press', week=i, status='met') for i in (1, 2)]
    review = dict(through='2030-01-14', expected_sessions=6, evidence=evidence, fatigue='normal',
                  external_load='usual', performance='improving', action='develop') | feedback
    return dict(block, mode='develop', end='2030-01-14', review=review)


@pytest.mark.parametrize('bad', [
    dict(session=' '), dict(exerciseReference='LIBRARY_1'), dict(metric='weight'), dict(metric='minReps'),
    dict(step=0), dict(step=True), dict(step=1.5), dict(minimum=4), dict(maximum=21),
    dict(metric='durationSeconds', initial=2.5), dict(metric='targetCalories', minimum=float('nan')),
    dict(metric='targetDistanceMeters', maximum=float('inf')), dict(load=50),
])
def test_bad_rules_fail_before_generation(bad):
    with pytest.raises(ValueError):
        validate_rules([rule(**bad)])


def test_one_metric_per_target_and_independent_session_names():
    with pytest.raises(ValueError, match='only one'):
        validate_rules([rule(), rule(metric='durationSeconds')])
    assert len(validate_rules([rule(), rule(session='B')])) == 2


def test_first_block_has_no_invented_progression():
    block = propose([rule()], None, 'develop', 3)
    assert block['adaptiveBase'] == [dict(session='A', exerciseReference='press', numWorkSets=3)]
    assert block['adaptation'][0]['action'] == 'establish'
    assert all(not week.changes for week in validate_weeks(block['weeklyProgression']))


def test_one_step_is_repeated_not_compounded_and_history_stays_immutable():
    last = previous()
    original = deepcopy(last)
    new = propose([rule()], last, 'develop', 4)
    assert new['adaptiveBase'] == last['adaptiveBase']
    assert [w.changes[0].numWorkSets if w.changes else None
            for w in validate_weeks(new['weeklyProgression'])] == [None, 4, 4, 4]
    assert new['adaptation'][0]['effectiveWeek'] == 2 and last == original
    single = propose([rule()], last, 'develop', 1)
    assert single['adaptiveBase'][0]['numWorkSets'] == 4
    assert single['weeklyProgression'][0]['changes'] == []


@pytest.mark.parametrize('field,value', [
    ('credited_sessions', 4), ('credited_sessions', None), ('movement_evidence', []),
    ('response', dict(trends={'press': 'down'})), ('same_load_by_definition', {'press': 'mixed'}),
])
def test_incomplete_or_contradictory_evidence_holds(field, value):
    last = previous()
    last['review']['evidence'][field] = value
    assert propose([rule()], last, 'develop', 2)['adaptation'][0]['action'] == 'hold'


def test_only_the_movement_that_improved_can_advance_on_backup_evidence():
    rules = [rule(), rule(exerciseReference='row')]
    last = previous(rules, performance='unknown')
    evidence = last['review']['evidence']
    evidence['movement_evidence'].append(dict(session='A', exerciseReference='row', week=2, status='met'))
    evidence['same_load_by_definition'] = {'press': 'flat', 'row': 'up'}
    evidence['same_load_rep_trends'] = dict(up=1)
    new = propose(rules, last, 'develop', 2)
    assert [row['action'] for row in new['adaptation']] == ['hold', 'increase']
    assert new['weeklyProgression'][1]['changes'] == [dict(session='A', exerciseReference='row', numWorkSets=4)]


@pytest.mark.parametrize('status', ['missed', 'unknown'])
def test_unverified_increase_is_not_carried_and_failed_dose_does_not_ratchet(status):
    last = previous()
    last['weeklyProgression'][1]['changes'] = [dict(last['adaptiveBase'][0], numWorkSets=4)]
    last['review']['evidence']['movement_evidence'][1]['status'] = status
    held = propose([rule()], last, 'develop', 3)
    assert held['adaptiveBase'][0]['numWorkSets'] == 3
    assert held['adaptation'][0]['action'] == 'hold'


def test_met_increment_carries_into_next_block_but_only_to_the_bound():
    last = previous()
    last['weeklyProgression'][1]['changes'] = [dict(last['adaptiveBase'][0], numWorkSets=4)]
    result = propose([rule(step=2)], last, 'develop', 2)
    assert result['adaptiveBase'][0]['numWorkSets'] == 4
    assert result['weeklyProgression'][1]['changes'][0]['numWorkSets'] == 5


@pytest.mark.parametrize('mode', ['recover', 'taper'])
def test_recovery_reduces_immediately_without_stacking_cuts(mode):
    rules = [rule(initial=5)]
    last = previous(rules, fatigue='high', action='recover')
    result = propose(rules, last, mode, 2)
    assert result['adaptiveBase'][0]['numWorkSets'] == 4
    assert result['weeklyProgression'][1]['changes'] == []
    held = propose(rules, dict(last, **result, mode=mode), mode, 1)
    assert held['adaptiveBase'][0]['numWorkSets'] == 4
    assert held['adaptation'][0]['action'] == 'hold'


@pytest.mark.parametrize('feedback', [dict(external_load='elevated'), dict(fatigue='unknown'),
                                      dict(performance='stable'), dict(performance='unknown')])
def test_manual_feedback_cannot_manufacture_improvement(feedback):
    last = previous(source='manual', **feedback)
    assert propose([rule()], last, 'develop', 2)['adaptation'][0]['action'] == 'hold'


@pytest.mark.parametrize('metric,initial,step,expected', [
    ('durationSeconds', 60, 10, 70), ('targetCalories', 9.9, 0.2, 10.1),
    ('targetDistanceMeters', 400.25, 50.5, 450.75),
])
def test_manual_review_preserves_units_and_fractional_goals(metric, initial, step, expected):
    rules = [rule(metric=metric, initial=initial, step=step, maximum=500)]
    result = propose(rules, previous(rules, source='manual'), 'develop', 2)
    assert result['weeklyProgression'][1]['changes'] == [
        dict(session='A', exerciseReference='press', **{metric: expected})]


def test_early_manual_review_cannot_claim_a_future_dose():
    last = previous(source='manual', through='2030-01-07', performance='stable', expected_sessions=3)
    last['review']['evidence']['credited_sessions'] = 3
    last['weeklyProgression'][1]['changes'] = [dict(last['adaptiveBase'][0], numWorkSets=4)]
    assert propose([rule()], last, 'maintain', 2)['adaptiveBase'][0]['numWorkSets'] == 3


@pytest.mark.parametrize('mode', ['recover', 'taper', 'maintain'])
def test_return_restores_only_verified_work_without_an_extra_increase(mode):
    normal = previous()
    normal['weeklyProgression'][1]['changes'] = [dict(normal['adaptiveBase'][0], numWorkSets=4)]
    last = dict(previous(performance='stable', action='maintain'), mode=mode, reduced_volume=mode == 'maintain')
    result = propose([rule(step=2)], last, 'develop', 3, normal=normal)
    decision, = result['adaptation']
    assert (decision['action'], decision['effectiveWeek'], decision['after']) == ('restore', 1, 4)
    assert result['adaptiveBase'][0]['numWorkSets'] == 4
    assert not any(w['changes'] for w in result['weeklyProgression'])
    normal['review']['evidence']['movement_evidence'][1]['status'] = 'missed'
    assert propose([rule()], last, 'develop', 2, normal=normal)['adaptation'][0]['action'] == 'hold'


def test_repeated_recovery_return_respects_hold_and_new_step():
    normal = previous([rule(initial=5)])
    last = dict(previous(), mode='recover')
    for mode, hold in [('recover', False), ('maintain', True)]:
        result = propose([rule()], last, mode, 2, normal=normal, hold=hold)
        assert result['adaptation'][0]['action'] == 'hold'
        assert result['adaptiveBase'][0]['numWorkSets'] == 3
    result = propose([rule()], last, 'develop', 3, normal=normal)
    assert result['adaptiveBase'][0]['numWorkSets'] == 4
    assert propose([rule(maximum=3)], last, 'develop', 2, normal=normal)['adaptation'][0]['action'] == 'hold'


@pytest.mark.parametrize('problem', ['missing', 'changed_metric', 'changed_session', 'unverified', 'incomplete',
                                     'unknown_recovery', 'partial_manual', 'mixed'])
def test_return_needs_matching_verified_normal_and_recovery_doses(problem):
    normal = previous([rule(initial=5)])
    last = dict(previous(), mode='recover')
    if problem == 'missing':
        normal = None
    elif problem == 'changed_metric':
        normal = previous([rule(initial=5, metric='durationSeconds')])
    elif problem == 'changed_session':
        normal = previous([rule(initial=5, session='B')])
    elif problem == 'unverified':
        normal['review']['evidence']['movement_evidence'] = []
    elif problem == 'incomplete':
        last['review']['evidence']['movement_evidence'] = []
    elif problem == 'unknown_recovery':
        last['review']['evidence']['movement_evidence'][0]['status'] = 'unknown'
    elif problem == 'partial_manual':
        normal = previous([rule(initial=5)], source='manual', through='2030-01-07')
    elif problem == 'mixed':
        last['review']['evidence']['same_load_by_definition'] = {'press': 'mixed'}
    result = propose([rule()], last, 'develop', 2, normal=normal)
    assert result['adaptation'][0]['action'] == 'hold'
    assert result['adaptiveBase'][0]['numWorkSets'] == 3


@pytest.mark.parametrize('mode,expected', [('develop', 'hold'), ('recover', 'reduce')])
def test_recorded_overrun_blocks_only_increases_and_restorations_for_that_session(mode, expected):
    last = previous()
    last['review']['evidence']['session_durations_seconds'] = {'A': [3601, 3599], 'B': [4800]}
    normal = previous([rule(initial=5)])
    for prior_mode, allowed in [('develop', 'increase'), ('recover', 'restore')]:
        last['mode'] = prior_mode
        result = propose([rule()], last, mode, 2, normal=normal, maximum_session_seconds=3600)
        decision, = result['adaptation']
        if mode == 'develop':
            assert decision['action'] == expected and 'time limit' in decision['reason']
            assert not any(w['changes'] for w in result['weeklyProgression'])
            at_limit = propose([rule()], last, mode, 2, normal=normal, maximum_session_seconds=3601)
            assert at_limit['adaptation'][0]['action'] == allowed
        else:
            assert decision['action'] == ('hold' if prior_mode == 'recover' else expected)
