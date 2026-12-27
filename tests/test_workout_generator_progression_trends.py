from datetime import date, timedelta

import pytest

from test_workout_generator_menu_progression import movement
from workout_generator_pkg.menu_scheduling import _headroom, _progression_counts, _progression_rank
from workout_generator_pkg.training_history import _progression_evidence


def session(weeks, load, reps=8, mode='TOTAL', kind='straightSets', end='COMPLETED'):
    return dict(date=(date(2025, 6, 1) - timedelta(weeks=weeks)).isoformat(), endReason=end,
                performances=[dict(record=dict(loadKg=load, actualReps=reps),
                                   repCountingMode=mode, executionContext=dict(type=kind))])


def evidence(history, maximum=14):
    return _progression_evidence(history, dict(latestSessionHeaviestLoadKg=12,
        maximumSelectableLoadKg=maximum), [i / 4 for i in range(49, 4 * maximum + 1)])


def test_same_reps_use_matching_completed_dates_and_real_equipment_steps():
    history = [session(0, 12), session(0, 19), session(1, 25, end='FINISHED_EARLY'),
               session(2, 11), session(3, 5, mode='PER_SIDE'), session(4, 10),
               session(5, 30, kind='superset'), session(6, 20, reps=5)]
    trend = evidence(history)
    assert trend['sameRepDates'] == 3 and trend['spanDays'] == 28
    assert trend['kgPerWeekAtSameReps'] == .5 and trend['medianIncreaseKg'] == 1
    assert trend['weeksToLimitAtHistoricalPace'] == 4
    assert trend['historicalSizeSteps'] == 2
    far = evidence(history, 25)
    assert far['status'] == 'beyond_observed_span' and 'weeksToLimitAtHistoricalPace' not in far


@pytest.mark.parametrize('latest', [session(0, 12, end='FINISHED_EARLY'), session(0, 12, kind='superset'),
                                    session(0, 12, reps=0), session(0, 12, mode='PER_SIDE')])
def test_unmatched_latest_or_failed_reps_do_not_generate_a_forecast(latest):
    trend = evidence([latest, session(2, 11), session(4, 10)])
    assert 'weeksToLimitAtHistoricalPace' not in trend
    if trend['status'] == 'unverified_top_set':
        row = movement('a', 12, 14, 4)
        row['trainingEvidence']['loadHeadroom']['progression'] = trend
        assert _headroom(row) is None


def test_rep_improvement_is_separate_from_load_pace_and_large_increments():
    trend = evidence([session(0, 12, 12), session(1, 12, 10), session(3, 12, 9)])
    assert trend['sameLoadRepChange'] == 3 and 'weeksToLimitAtHistoricalPace' not in trend
    row = movement('a', 12, 14, 4)
    h = row['trainingEvidence']['loadHeadroom']
    h['progression'] = trend
    def counts():
        return _progression_counts([[('x', 2)]], {'x': row})
    baseline = counts()
    assert baseline['repProgressSets'] == 2
    h['nextHigherSelectableLoadKg'] = 13
    assert _progression_rank(counts()) > _progression_rank(baseline)
    h['progression'] = evidence([session(0, 12), session(2, 11), session(4, 10)])
    h['nextHigherSelectableLoadKg'] = 13.25
    assert counts()['oversizedStepSets'] == counts()['nearLimitSets'] == 2
    assert counts()['minimumProgressionSteps'] == 2


def test_completed_reference_matches_reps_without_upgrading_latest_progression():
    from workout_generator_pkg.training_history import _completed_reference
    from workout_generator_pkg.progression_runway import prescription_history_match, prescription_progression

    sessions = [session(0, 12, 6, end='FINISHED_EARLY'), session(2, 13, 8), session(3, 12, 7)]
    headroom = dict(progression=evidence(sessions), latestSessionHeaviestLoadKg=12)
    headroom['completedReference'] = _completed_reference(sessions, headroom, [12, 13])
    row = dict(loadHeadroom=headroom)
    item = dict(minReps=6, maxReps=10)
    match = prescription_history_match(row, item)
    assert match == dict(status='matched', reasons=[], source='completedReference',
                         date=sessions[1]['date'], latestSessionStatus='incomplete', trendApplicable=False)
    assert headroom['latestSessionHeaviestLoadKg'] == 12
    assert headroom['completedReference']['loadKg'] == 13
    assert prescription_progression(row, item) == dict(status='unknown', reasons=['incomplete_session'])
    # Do not skip the most recent completed session for a more convenient rep count.
    assert prescription_history_match(row, dict(item, maxReps=7))['status'] == 'unknown'
    for change in (dict(repCountingMode='PER_SIDE'), dict(superset='group'), dict(minReps=7)):
        assert prescription_history_match(row, dict(item, **change))['status'] == 'incompatible'
    headroom['latestObservedLoadsNotSelectableNow'] = [12]
    assert prescription_history_match(row, item)['status'] == 'unknown'


@pytest.mark.parametrize('previous', [
    session(1, 13, kind='superset'), session(1, 13, mode='PER_SIDE'),
    session(1, 13, reps=0), session(1, 15), session(0, 13),
    dict(session(1, 13), date=None), session(1, 13, end='FINISHED_EARLY'),
])
def test_reference_needs_completed_earlier_selectable_same_execution(previous):
    from workout_generator_pkg.training_history import _completed_reference
    sessions = [session(0, 12, end='FINISHED_EARLY'), previous]
    assert _completed_reference(sessions, dict(progression=evidence(sessions)), [12, 13]) is None


def test_reference_rejects_mixed_top_set_units_and_different_paired_rest():
    from workout_generator_pkg.training_history import _completed_reference
    sessions = [session(0, 12, mode='PER_SIDE', end='FINISHED_EARLY'), session(1, 13, mode='PER_SIDE')]
    sessions[0]['performances'][0]['intraSetRestInSeconds'] = 30
    headroom = dict(progression=evidence(sessions))
    assert _completed_reference(sessions, headroom, [12, 13]) is None
    sessions[1]['performances'][0]['intraSetRestInSeconds'] = 30
    assert _completed_reference(sessions, headroom, [12, 13])['intraSetRestInSeconds'] == 30
    sessions[1]['performances'].extend(session(1, 13)['performances'])
    assert _completed_reference(sessions, headroom, [12, 13]) is None
