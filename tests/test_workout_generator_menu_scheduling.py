import copy
import json

import pytest

from test_workout_generator_menu_screening import selection
from workout_generator_pkg.menu_frontier import compare_schedules
from workout_generator_pkg.muscle_roles import muscle_credits_per_set
from workout_generator_pkg.planner_context import compact_planner_request, request_planning_state
from workout_generator_pkg.planning_tools import library_fingerprint


def comparison(stale=False, mismatch=False):
    state = selection()
    equipment = {'exerciseDefinitions': []}
    for i, groups in enumerate([['FRONT_CHEST'], ['BACK_UPPER_BACK'], ['FRONT_CHEST'],
                                ['FRONT_CHEST', 'BACK_UPPER_BACK']]):
        row = state['exerciseCandidates'][f'LIBRARY_{i}']
        definition = dict(id=str(i), name=row['name'], exerciseType='WEIGHT', equipmentId=str(i),
                          muscleGroups=groups, exerciseCategory='COMPOUND')
        equipment['exerciseDefinitions'].append(definition)
        row['creditsPerWorkingSet'] = muscle_credits_per_set(definition)
        if mismatch:
            row['creditsPerWorkingSet']['biceps'] = {'direct': 0, 'indirect': .5}
    state['libraryFingerprint'] = 'old' if stale else library_fingerprint(equipment)
    policy = state['requirements']
    policy['objectiveOrder'].extend(['session_set_balance', 'session_exercise_balance'])
    policy['executionRules'].append({'kind': 'sessionStructure', 'maximumExercises': 2})
    messages = [{'role': 'system', 'content': 'Current planning state\n' + json.dumps(state)}]
    before = copy.deepcopy(messages)
    wire = request_planning_state(compact_planner_request(messages, equipment))
    assert messages == before
    assert wire['requirements'] == policy
    assert wire['preparationSelectionOptions'] == state['preparationSelectionOptions']
    return wire['menuComparison'], policy


def test_precommit_schedule_reconstructs_both_exact_doses_and_obeys_structure():
    result, policy = comparison()
    assert len(result['options']) == 2
    for menu in result['options']:
        days = menu['schedule']['days']
        assert len(days) == 3 and all(1 <= len(day) <= 2 for day in days)
        assert menu['schedule']['setupChanges'] == sum(len(day) - 1 for day in days)
        assert {ref for day in days for ref, n in day} == set(menu['definition_ids'])
        assert all(2 <= n <= 3 for day in days for _, n in day)
        assert sum(n for day in days for ref, n in day if ref != 'LIBRARY_1') == 7
        assert sum(n for day in days for ref, n in day if ref != 'LIBRARY_0') == 4
    frontier = result['scheduleComparison']
    assert result['recommendedMenuId'] in frontier['nonDominatedIds']
    menus = copy.deepcopy(result['options'])
    for row in menus:
        row.pop('directPullPatterns', None)
    max(menus, key=lambda row: row['workingSets'])['directPullPatterns'] = ['vertical_pull']
    assert 'vertical_pull' in next(iter(compare_schedules(menus, policy)['deltas'].values()))['coverageAdded']


@pytest.mark.parametrize('flag', ['stale', 'mismatch'])
def test_unmatched_evidence_never_receives_projected_schedule(flag):
    result, _ = comparison(**{flag: True})
    assert result['options'] and all('schedule' not in row for row in result['options'])
    assert 'scheduleComparison' not in result
