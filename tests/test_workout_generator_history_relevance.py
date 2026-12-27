from datetime import date, timedelta

import pytest

from workout_generator_pkg.history_relevance import (
    expected_reps_by_occurrence, strength_recency, strength_reference)
from workout_generator_pkg.prescription_choices import restore_straight_choices
from workout_generator_pkg.training_history import apply_native_load_calibration_policy
from test_workout_generator_numeric_prescriptions import example


TODAY = date(2026, 12, 27)


def session(age, reps, source='set_snapshot', end='COMPLETED', load=40):
    day = (TODAY - timedelta(days=age)).isoformat()
    return dict(sessionId=day, date=day, endReason=end, performances=[
        dict(exerciseId='lift', startTime=day + 'T09:00:00', equipmentContext=dict(source=source),
             executionContext=dict(type='straightSets'), repCountingMode='TOTAL',
             record=dict(loadKg=load, actualReps=reps, setType='WeightSetData'))])


def headroom():
    return dict(latestSessionHeaviestLoadKg=40, progression=dict(topReps=9, repCountingMode='TOTAL',
        context='straightSets', latestEndReason='COMPLETED'))


def test_cardio_and_early_or_future_sessions_do_not_reset_strength_recency():
    cardio = session(1, 0)
    cardio['performances'][0]['record'] = dict(actualDurationSeconds=120)
    data = dict(lift=[session(-1, 8), session(2, 8, end='FINISHED_EARLY'), session(91, 8)], bike=[cardio])
    result = strength_recency(data, TODAY)
    assert result['daysSinceCompletedStrength'] == 91 and not result['recentCompletedStrength']


def test_expected_sets_are_deduplicated_and_conflicting_targets_are_omitted():
    row = dict(workoutHistoryId='session', exerciseId='lift', expectedSets=[dict(reps=9, weight=40)])
    targets, counts = expected_reps_by_occurrence([row, dict(row, id='second')])
    assert targets == {('session', 'lift'): 9} and counts['distinctOccurrences'] == 1
    targets, counts = expected_reps_by_occurrence([row, dict(row, expectedSets=[dict(reps=7)])])
    assert not targets and counts['conflictingExpectations'] == 1


@pytest.mark.parametrize('age,source,minimum', [(4, 'set_snapshot', 7), (91, 'set_snapshot', 8),
                                               (4, 'workout_occurrence_fallback', 8)])
def test_only_recent_matching_snapshot_median_can_extend_a_nearby_range(age, source, minimum):
    data = [session(age, 9, source), session(age + 1, 7), session(age + 2, 7),
            session(age + 3, 25, load=20), session(age + 4, 25, end='FINISHED_EARLY')]
    h = headroom()
    ref = h['strengthReference'] = strength_reference(data, h, {}, TODAY)
    assert ref['sameLoadFirstSets']['dates'] == 3
    assert ref['sameLoadFirstSets']['medianReps'] == 7
    payload, _, _, _, schema, _, _ = example()
    payload['history']['A'].update(loadHeadroom=h, sessions=data)
    rows = dict(RECIPE_0=dict(minReps=8, maxReps=10, restBetweenSetsSeconds=120, restAfterExerciseSeconds=60))
    result = restore_straight_choices(rows, schema, payload=payload)['RECIPE_0']
    assert (result['minReps'], result['maxReps']) == (minimum, 10)


@pytest.mark.parametrize('age,source', [(160, 'set_snapshot'), (2, 'workout_occurrence_fallback')])
def test_reference_only_requires_calibration_even_when_guesses_are_allowed(monkeypatch, age, source):
    prior = dict(status='comparable_records', sessions=[session(age, 9, source)], loadHeadroom=headroom())
    prior['loadHeadroom']['strengthReference'] = strength_reference(prior['sessions'], headroom(), {}, TODAY)
    monkeypatch.setattr('workout_generator_pkg.recipe_contracts.recorded_evidence', lambda *a, **k: {'x': prior})
    item = dict(exerciseType='WEIGHT', libraryDefinitionId='x')
    apply_native_load_calibration_policy(dict(exercises=[item]), [], {}, allow_educated_load_guesses=True)
    assert item['requiresLoadCalibration']


@pytest.mark.parametrize('change', ['decline', 'gap', 'duplicate', 'missing', 'early', 'mixed', 'fallback', 'fewer', None])
def test_optional_volume_requires_two_matching_recent_weeks_of_completed_work(change):
    rows = [session(age, reps) for age, reps in [(2, 10), (5, 9), (9, 9), (12, 9)]]
    if change == 'decline':
        rows[0] = session(2, 8)
    elif change == 'gap':
        rows = [session(age, 9) for age in [8, 11, 15, 18]]
    elif change == 'duplicate':
        rows[1] = rows[0]
    elif change == 'missing':
        rows = rows[:2]
    elif change == 'early':
        rows[1] = session(5, 9, end='FINISHED_EARLY')
    elif change == 'mixed':
        rows[2] = session(9, 9, load=30)
    elif change == 'fallback':
        rows[2] = session(9, 9, source='definition_fallback')
    elif change == 'fewer':
        rows.pop(1)
    result = strength_reference(rows, headroom(), {}, TODAY)
    if change:
        assert 'repeatedDose' not in result
    else:
        assert result['repeatedDose'] == dict(weeklySets=2, peakSessionSets=1, latestWeekReps=19,
                                               previousWeekReps=18, loadKg=40)
