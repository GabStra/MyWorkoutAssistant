"""Equipment capacity and comparable rep history are independent evidence."""
from copy import deepcopy

import pytest

from test_workout_generator_menu_progression import movement
from workout_generator_pkg.menu_scheduling import _progression_counts, _progression_rank
from workout_generator_pkg.plan_review import _compact_review_draft
from workout_generator_pkg.progression_runway import prescription_progression, progression_evidence


def recorded():
    row = movement('a', 12, 24, 24)
    history = row['trainingEvidence']
    history['loadHeadroom']['progression'] = dict(status='beyond_observed_span', sameLoadRepChange=3,
        topReps=12, repCountingMode='TOTAL', context='straightSets', latestEndReason='COMPLETED')
    history['daysSinceLatestSession'] = 7
    history['candidateConfigurationHistory'] = dict(sources=[dict(sourceMovementRelation='same_definition',
        matchingConfigurationPerformances=[dict(date='2025-03-0' + str(day), endReason='COMPLETED',
            record=dict(loadKg=12, actualReps=8 + day)) for day in (1, 2, 4)])])
    return row


@pytest.mark.parametrize('limitation', [dict(status='within_observed_span'), dict(medianIncreaseKg=.25)])
def test_actual_limit_loses_to_unknown_but_clean_evidence_wins(limitation):
    def rank(row):
        return _progression_rank(_progression_counts([[('x', 2)]], dict(x=row)))
    limited = recorded()
    limited['trainingEvidence']['loadHeadroom']['progression'].update(limitation)
    unknown = recorded()
    unknown['trainingEvidence'] = dict(status='no_comparable_records')
    assert rank(recorded()) < rank(unknown) < rank(limited)


@pytest.mark.parametrize('changes,reason', [
    (dict(maxReps=11), 'top_reps_outside_range'),
    (dict(repCountingMode='PER_SIDE'), 'different_rep_unit'),
    (dict(intraSetRestInSeconds=0, repCountingMode='PER_SIDE'), 'different_paired_execution'),
    (dict(superset='PAIR_0'), 'unmatched_execution_context')])
def test_different_dose_keeps_equipment_facts_without_rep_trend(changes, reason):
    history = recorded()['trainingEvidence']
    item = dict(minReps=10, maxReps=12)
    baseline = progression_evidence(history, item)
    assert baseline['confidence'] == 'high' and baseline['sameLoadRepChange'] == 3
    item.update(changes)
    revised = progression_evidence(history, item)
    assert reason in revised['prescriptionMatch']['reasons']
    assert revised['confidence'] == 'low' and revised['sameLoadRepChange'] is None
    assert revised['cost'] > baseline['cost']
    assert revised['nextIncrementKg'] == baseline['nextIncrementKg']


def test_review_checks_repeated_definition_per_occurrence_and_preserves_input():
    history = recorded()['trainingEvidence']
    ex = dict(libraryDefinitionId='curl', exerciseType='WEIGHT', minReps=10, maxReps=12)
    plan = dict(exercises=[dict(ex, id='A'), dict(ex, id='B', maxReps=11), dict(ex, id='C')],
                workouts=[dict(supersetGroups=[dict(exerciseIds=['C'])])])
    original = deepcopy(plan)
    equipment = dict(exerciseDefinitions=[dict(id='curl', name='Curl', exerciseType='WEIGHT')])
    draft = _compact_review_draft(plan, equipment, evidence=dict(curl=history))
    checks = [e['progressionHistoryMatch'] for e in draft['exercises']]
    assert checks[0]['status'] == 'matched'
    assert checks[1]['reasons'] == ['top_reps_outside_range']
    assert checks[2]['reasons'] == ['unmatched_execution_context']
    assert 'historicalTopSet' not in draft['exercises'][0]
    assert draft['exercises'][2]['historicalTopSet'] == dict(repCountingMode='TOTAL', reps=12,
        context='straightSets', intraSetRestInSeconds=None, applicableForProgression=False)
    assert prescription_progression({}, ex)['status'] == 'unknown'
    assert plan == original


def test_required_paired_execution_cannot_use_total_rep_trend():
    row = recorded()
    row['name'] = 'Single-arm press'
    counts = _progression_counts([[('x', 2)]], dict(x=row))
    assert counts['repProgressSets'] == 0
    assert counts['unverifiedProgressionSets'] == 2


@pytest.mark.parametrize('unit, same', [('PER_SIDE', True), ('TOTAL', False), (None, None)])
def test_review_distinguishes_recorded_units_from_grouping_and_calibration(unit, same):
    from workout_generator_pkg.plan_review import _review_load_comparison

    history = recorded()['trainingEvidence']
    history['loadHeadroom']['progression'].update(repCountingMode=unit, context='superset')
    weight = dict(type='WeightSet', subCategory='WorkSet', weight=0)
    exercise = dict(type='Exercise', exerciseType='WEIGHT', intraSetRestInSeconds=30,
        requiresLoadCalibration=True, sets=[dict(weight, subCategory='WarmupSet', weight=5),
            weight, dict(type='RestSet', subCategory='WorkSet'), dict(weight)])
    facts = _review_load_comparison(exercise, history, grouped=False)
    assert facts['workingSets'] == 2
    assert facts['prescribedUnit'] == 'PER_SIDE'
    assert facts['sameRepUnit'] is same
    assert facts['sameExecutionContext'] is False
    assert facts['calibrationWithoutAssignedLoad'] is True
    exercise['sets'][-1]['weight'] = 8
    changed = _review_load_comparison(exercise, history, grouped=True)
    assert changed['sameExecutionContext'] is True
    assert changed['calibrationWithoutAssignedLoad'] is False


def test_review_distinguishes_one_press_day_from_all_direct_chest_work():
    from workout_generator_pkg.plan_review import _review_direct_distribution

    sessions = [dict(muscles={'chest': dict(direct=n), 'triceps': dict(direct=0, indirect=2)})
                for n in (3, 2, 4)]
    sessions[0]['muscles']['back'] = dict(direct=5)
    assert _review_direct_distribution(dict(sessions=sessions)) == {'chest': [3, 2, 4]}
