"""Calendar feasibility, cross-week recovery and deterministic ranking."""
from copy import deepcopy

import pytest

from workout_generator_pkg.api_client import _strict_schema_compatible, _strict_wire_schema
from workout_generator_pkg.concurrent_schedule import CONCURRENT_SCHEDULE_SCHEMA, ConcurrentSchedule, arrange


def session(name, *demands, intensity='hard', **options):
    return dict(session=name, intensity=intensity, demands=list(demands), **options)


def outside(day=7, *demands, intensity='hard'):
    return dict(activity='Outside', weekday=day, intensity=intensity, demands=list(demands))


def test_calendar_is_bounded_deterministic_and_does_not_mutate_inputs():
    assert _strict_schema_compatible(_strict_wire_schema(CONCURRENT_SCHEDULE_SCHEMA))
    schedule = dict(sessions=[session(i) for i in 'ABC'])
    before = deepcopy(schedule)
    assert arrange(schedule) == arrange(ConcurrentSchedule(**schedule)) == {
        'days': {'A': 0, 'B': 2, 'C': 4}, 'warnings': []}
    assert schedule == before


def test_reorders_available_days_by_demand_without_reassigning_fixed_work():
    schedule = dict(sessions=[session('Row', 'Upper Back'), session('Run', 'quads'), session('Easy', intensity='easy')],
                    externalSessions=[outside(7, 'back')])
    original = arrange(schedule, approved_days=[4, 2, 0], fixed={'Easy': 4})
    assert original == dict(days={'Row': 2, 'Run': 0, 'Easy': 4}, warnings=[])
    locked = arrange(schedule, approved_days=[0, 2, 4], fixed={'Row': 0})
    assert locked['days']['Row'] == 0 and locked['warnings']
    with pytest.raises(ValueError, match='Row'):
        arrange(dict(schedule, minimumRecoveryDays=1), fixed={'Row': 0})


@pytest.mark.parametrize('day', [0, 5, 6])
def test_one_full_day_around_general_sunday_event_including_week_wrap(day):
    schedule = dict(sessions=[session('Run', 'quads')], externalSessions=[outside()], minimumRecoveryDays=1)
    with pytest.raises(ValueError, match='external recovery'):
        arrange(schedule, fixed={'Run': day})
    assert arrange(schedule, fixed={'Run': 1})['days'] == {'Run': 1}


def test_only_overlapping_hard_pairs_are_subject_to_minimum_recovery():
    schedule = dict(sessions=[session('Run', 'quads', weekdays=[7])], minimumRecoveryDays=2,
                    externalSessions=[outside(7, 'chest'), outside(7, 'quads', intensity='moderate')])
    assert arrange(schedule)['days'] == {'Run': 6}
    with pytest.raises(ValueError, match='no allowed weekday'):
        arrange(dict(schedule, avoidExternalDays=True))
    assert arrange(dict(schedule, externalSessions=[outside(), outside()], minimumRecoveryDays=None))['warnings']


def test_zero_full_rest_days_still_disallows_same_day_hard_overlap():
    schedule = dict(sessions=[session('A')], externalSessions=[outside(1)], minimumRecoveryDays=0)
    with pytest.raises(ValueError, match='no allowed weekday'):
        arrange(schedule, fixed={'A': 0})
    assert arrange(schedule, fixed={'A': 1})['days'] == {'A': 1}


def test_explicit_recovery_and_calendar_spacing_use_different_pair_scopes():
    schedule = dict(sessions=[session('A', 'quads'), session('B', 'chest')], minimumRecoveryDays=2)
    assert arrange(schedule, approved_days=[0, 6])['days'] == {'A': 0, 'B': 6}
    with pytest.raises(ValueError, match='Sunday'):
        arrange(schedule, approved_days=[0, 6], spacing=1)
    with pytest.raises(ValueError, match='Sunday'):
        arrange(dict(schedule, sessions=[session('A', 'quads'), session('B')]), approved_days=[0, 6])
    assert arrange(dict(sessions=[session('A')]), spacing=6)['days'] == {'A': 0}


def test_uncertain_external_day_is_never_assigned_and_cannot_certify_hard_exclusions():
    schedule = dict(sessions=[session('A', 'quads')], externalSessions=[outside(None, 'quads')])
    value = arrange(schedule)
    assert value['days'] == {'A': 0} and 'variable weekday' in value['warnings'][0]
    for constraint in [dict(avoidExternalDays=True), dict(minimumRecoveryDays=1)]:
        with pytest.raises(ValueError, match='Outside: specify a weekday'):
            arrange(dict(schedule, **constraint))
    unrelated = dict(schedule, externalSessions=[outside(None, 'chest')], minimumRecoveryDays=1)
    assert arrange(unrelated)['warnings']


@pytest.mark.parametrize('options', [
    dict(sessions=[]), dict(sessions=[session('A'), session(' A ')]),
    dict(sessions=[session(i) for i in 'ABCDEFGH']),
    dict(sessions=[session('A', weekdays=[3, 3])]),
    dict(sessions=[session('A', weekdays=[True])]), dict(sessions=[session('A', weekdays=[0])]),
    dict(externalSessions=[outside(8)]), dict(externalSessions=[outside(1, ' ')]),
    dict(minimumRecoveryDays=True), dict(minimumRecoveryDays=3), dict(avoidExternalDays=1),
])
def test_ambiguous_or_invalid_policy_is_rejected(options):
    with pytest.raises(ValueError):
        arrange(dict({'sessions': [session('A')]}, **options))


@pytest.mark.parametrize('options', [
    dict(fixed={'Wrong': 3}), dict(fixed={'A': True}), dict(fixed={'A': 0, 'B': 0}),
    dict(approved_days=[0]), dict(approved_days=[0, '1']), dict(approved_days=[0, 0]), dict(approved_days=[1, 7]),
    dict(fixed={'A': 1}, approved_days=[0, 2]), dict(spacing=-1), dict(spacing=3),
])
def test_incompatible_user_constraints_are_never_dropped(options):
    with pytest.raises(ValueError):
        arrange(dict(sessions=[session('A'), session('B')]), **options)


def test_shared_days_require_explicit_pins_and_preserve_recovery_rules():
    schedule = dict(sessions=[session('AM', weekdays=[3]), session('PM', weekdays=[3]), session('Other')])
    with pytest.raises(ValueError):
        arrange(schedule)
    schedule['allowSameDay'] = True
    result = arrange(schedule, approved_days=[2, 5], spacing=0)
    assert result['days'] == {'AM': 2, 'PM': 2, 'Other': 5}
    assert 'same or adjacent' in result['warnings'][0]
    with pytest.raises(ValueError):
        arrange(dict(schedule, minimumRecoveryDays=0))
    with pytest.raises(ValueError):
        arrange(schedule, spacing=1)
    with pytest.raises(ValueError):
        arrange(schedule, fixed={'PM': 4})
    with pytest.raises(ValueError):
        arrange(schedule, fixed={'Other': 2})
