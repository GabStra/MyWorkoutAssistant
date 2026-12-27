"""Check both local execution order and the actual joint solver's selected session."""

import pytest

from test_workout_generator_programming_guidelines import case
from workout_generator_pkg.joint_planning import _execution_order, solve_prescribed_week
from workout_generator_pkg.programming_guidelines import (
    execution_block_priority, execution_interference_profile, execution_order_is_admissible,
    execution_block_order_key,
)


ROW = dict(id='row', name='Row', exerciseCategory='HEAVY_COMPOUND',
           muscleGroups=['BACK_UPPER_BACK'], secondaryMuscleGroups=['FRONT_BICEPS'])
CURL = dict(id='curl', name='Curl', exerciseCategory='ISOLATION',
            muscleGroups=['FRONT_BICEPS'], secondaryMuscleGroups=[])
PRESS = dict(id='press', name='Press', exerciseCategory='HEAVY_COMPOUND',
             muscleGroups=['FRONT_CHEST'], secondaryMuscleGroups=['BACK_TRICEPS'])


def _block(index, role, definition):
    recipe = dict(roles={role}, identity=(definition['id'],), definitionRecords=[definition],
                  orderPriority=execution_block_priority([definition]),
                  interferencePerRound=execution_interference_profile([definition], [1], [], {}))
    option = dict(items=[dict(numWorkSets=2)], count=2, setupProfiles=[])
    return dict(options=[index], optionValues={index: option}, recipe=recipe)


def test_current_priorities_classify_accessories_core_and_mixed_supersets():
    assert execution_block_priority([CURL]) == 2
    assert execution_block_priority([dict(CURL, muscleGroups=['FRONT_CALVES'])]) == 2
    assert execution_block_priority([dict(CURL, muscleGroups=['FRONT_ABS'])]) == 3
    assert execution_block_priority([ROW]) == 0
    assert execution_block_priority([CURL, ROW]) == execution_block_priority([ROW, CURL]) == 0


def test_ready_compounds_keep_stable_identity_order_within_the_approved_phase():
    policy = {'orderingPreferences': {'phaseOrder': [['HEAVY_COMPOUND'], ['ISOLATION']]}}
    blocks = [_block(0, 'accessory', CURL), _block(1, 'pull', ROW), _block(2, 'push', PRESS)]
    assert _execution_order(blocks, [1, 1, 1], policy) == [2, 1, 0]
    assert _execution_order(blocks, [1, 1, 0], policy) == [1, 0]


@pytest.mark.parametrize('explicit, expected', [(False, [1, 0]), (True, [0, 1])])
def test_local_and_solved_order_protect_the_row_unless_explicitly_overridden(explicit, expected):
    rules = [dict(kind='straightSets', coverageKey=key) for key in ('priority', 'accessory')]
    if explicit:
        rules.append(dict(kind='order', before='accessory', after='priority'))
    equipment, requirements, _, draft = case(rules)
    requirements['objectiveOrder'] = ['workload_economy']
    blocks = [_block(0, 'accessory', CURL), _block(1, 'priority', ROW)]
    assert _execution_order(blocks, [1, 1], requirements) == expected
    roles = [block['recipe']['roles'] for block in blocks]
    keys = [execution_block_order_key([definition]) for definition in (CURL, ROW)]
    assert execution_order_is_admissible(expected, roles, keys, requirements)
    if explicit:
        assert not execution_order_is_admissible(expected[::-1], roles, keys, requirements)

    # Use the real week solver, forcing both blocks via requiredCoverage. Library
    # references sort by definition ID, so the curl is first in both inputs.
    template = equipment['exerciseDefinitions'][0]
    equipment['exerciseDefinitions'] = [dict(template, **definition) for definition in (CURL, ROW)]
    exercises = draft['workouts'][0]['exercises']
    exercises.reverse()
    for index, item in enumerate(exercises):
        item['definition_id'] = f'LIBRARY_{index}'
        item.pop('placementNotes', None)
    result = solve_prescribed_week(draft['workouts'], requirements, equipment)
    assert result['feasible'] and result['status'] == 'optimal', result.get('errors')
    assert result['audit']['errors'] == []
    selected = result['sessions'][0]['exercises']
    assert [item['definition_id'] for item in selected] == [f'LIBRARY_{i}' for i in expected]
    assert [item['satisfiesCoverage'] for item in selected] == [exercises[i]['satisfiesCoverage'] for i in expected]
