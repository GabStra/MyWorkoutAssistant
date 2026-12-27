import copy
import json

import pytest

from workout_generator_pkg.menu_frontier import compare_schedules


POLICY = {'objectiveOrder': ['workload_economy', 'session_set_balance', 'session_exercise_balance'],
          'auditTargets': {'weeklyEffectiveSets': {'chest': {'minimum': 6}, 'back': {'minimum': 6}}}}


def option(key, sets=12, **changes):
    schedule = dict(setSpread=1, exerciseSpread=0, mainMovementDays=2, directMuscleDays=4,
                    peakIsolationSets=3, supportingSetsOnIsolationDays=5,
                    repeatedMuscleInvolvements=3, setupChanges=4, sharedPrimarySets=0)
    return dict(menuId=key, workingSets=sets, directSets={'chest': 6, 'back': 6},
                definition_ids=['A', 'B'], familiar=['A', 'B'], schedule={**schedule, **changes})


def test_approved_priority_and_pareto_frontier_are_distinct_and_leave_menu_order_alone():
    menus = [option('extra', 13, setupChanges=2, mainMovementDays=3),
             option('dominated', repeatedMuscleInvolvements=4), option('baseline'), option('tie')]
    before = copy.deepcopy(menus)
    result = compare_schedules(menus, POLICY)
    assert result['approvedBestIds'] == ['dominated', 'baseline', 'tie']
    assert result['nonDominatedIds'] == ['extra', 'baseline', 'tie']
    assert result['baselineId'] == 'baseline'
    assert result['deltas'] == {'extra': {'workingSets': 1, 'mainMovementDays': 1, 'setupChanges': -2},
                                'tie': {}}
    assert menus == before


def test_compares_split_coverage_exactly_even_when_the_direct_totals_match():
    shared = option('shared', 10, sharedPrimarySets=2)
    shared['sharedDirectSets'] = {'A': {'sets': 2, 'targets': ['chest', 'back']}}
    result = compare_schedules([shared, option('separate')], POLICY)
    assert result['nonDominatedIds'] == ['shared', 'separate']
    assert result['deltas']['separate']['splitDirectCoverage'] == 'better'
    json.dumps(result)


def test_unknown_setup_is_never_zero_and_unscheduled_menus_are_not_evaluated():
    menus = [option('unknown', setupChanges=None), option('known'), {'menuId': 'missing'}]
    result = compare_schedules(menus, POLICY)
    assert result['nonDominatedIds'] == ['unknown', 'known']
    assert result['deltas'] == {'known': {}}
    assert 'Unknown setup' in result['scope']
    assert not compare_schedules(menus[1:], POLICY)


@pytest.mark.parametrize('change', [{'objectiveOrder': ['workload_economy', 'setup_economy']},
                                    {'objectiveTiers': [[{'metric': 'session_set_balance'}]]},
                                    {'objectiveOrder': []}])
def test_unmodeled_approved_priorities_do_not_get_approximated(change):
    assert not compare_schedules([option('A'), option('B')], {**POLICY, **change})


def test_order_breaks_a_menu_tie_but_cannot_erase_a_bracing_tradeoff():
    tight = option('tight', sequenceCost=[0, 0, 2, 4, 0, 4, 5], peakLowerBackCompoundSetsOnHeavyBracingDay=2)
    spaced = option('spaced', sequenceCost=[0, 0, 2, 4, 0, 4, 3], peakLowerBackCompoundSetsOnHeavyBracingDay=2)
    assert compare_schedules([tight, spaced], POLICY)['nonDominatedIds'] == ['spaced']
    spaced['schedule']['peakLowerBackCompoundSetsOnHeavyBracingDay'] = 5
    assert compare_schedules([tight, spaced], POLICY)['nonDominatedIds'] == ['tight', 'spaced']
