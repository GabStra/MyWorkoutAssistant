"""Soft ordering of otherwise interchangeable selected straight sets."""

import copy

import pytest

from workout_generator_pkg import joint_planning as joint, programming_guidelines as rules


def circuit(*members):
    blocks = []
    for group in members:
        definitions = [{'id': ref, 'exerciseCategory': category,
                        'muscleGroups': [primary], 'secondaryMuscleGroups': supporting}
                       for ref, category, primary, supporting in group]
        blocks.append({'recipe': {
            'identity': tuple(d['id'] for d in definitions),
            'orderPriority': rules.execution_block_priority(definitions),
            'interferencePerRound': rules.execution_interference_profile(
                definitions, [1] * len(definitions), [], {})}})
    size = len(blocks)
    blocks[0]['sequenceArcs'] = {(i, (i + 1) % (size + 1)): i for i in range(size + 1)}
    return blocks, [1] * (size + 1)


PRESS = ('press', 'HEAVY_COMPOUND', 'FRONT_CHEST', ['BACK_TRICEPS'])
CURL = ('curl', 'ISOLATION', 'FRONT_BICEPS', [])
ROW = ('row', 'MODERATE_COMPOUND', 'BACK_UPPER_BACK', ['FRONT_BICEPS'])
PUSHDOWN = ('pushdown', 'ISOLATION', 'BACK_TRICEPS', [])
POLICY = {'objectiveOrder': ['workload_economy', 'session_set_balance', 'session_exercise_balance']}


def test_heavy_before_moderate_and_isolation_even_in_two_block_session():
    blocks, chosen = circuit([PRESS], [CURL], [ROW])
    before = copy.deepcopy(blocks)
    assert joint._execution_order(blocks, chosen, POLICY) == [0, 2, 1]
    assert blocks == before
    blocks, chosen = circuit([PUSHDOWN], [ROW], [PRESS])
    assert joint._execution_order(blocks, chosen, POLICY) == [2, 1, 0]
    blocks, chosen = circuit([CURL], [PRESS])
    assert joint._execution_order(blocks, chosen, POLICY) == [1, 0]


@pytest.mark.parametrize('change', [
    {'objectiveOrder': ['workload_economy', 'setup_economy']},
    {'objectiveOrder': ['execution_order']},
    {'objectiveOrder': ['preservation']},
    {'orderingPreferences': {'phaseOrder': [['ISOLATION'], ['MODERATE_COMPOUND']]}},
    {'executionRules': [{'kind': 'order', 'before': 'elbow_flexion', 'after': 'upper_pull'}]},
    {'executionRules': [{'kind': 'rest', 'context': 'exerciseTransition'}]},
    {'objectiveTiers': [[{'metric': 'setup_economy', 'target': 0, 'scale': 1}]]},
])
def test_neutral_order_does_not_override_an_approved_sequence_or_setup_policy(change):
    blocks, chosen = circuit([CURL], [ROW])
    assert joint._execution_order(blocks, chosen, {**POLICY, **change}) == [0, 1]


def test_neutral_order_preserves_grouping_and_only_allows_noninterfering_buffers():
    blocks, chosen = circuit([CURL, PUSHDOWN], [ROW])
    assert joint._execution_order(blocks, chosen, POLICY) == [0, 1]
    heavy_row = (ROW[0], 'HEAVY_COMPOUND', *ROW[2:])
    for accessory in (CURL, ('rear fly', 'ISOLATION', 'BACK_DELTOIDS', ['BACK_UPPER_BACK'])):
        blocks, chosen = circuit([PRESS], [accessory], [heavy_row])
        assert joint._execution_order(blocks, chosen, POLICY) == [0, 2, 1]
    calf = ('calf', 'ISOLATION', 'BACK_CALVES', [])
    blocks, chosen = circuit([PRESS], [calf], [heavy_row])
    assert joint._execution_order(blocks, chosen, POLICY) == [0, 1, 2]


def test_accessory_assistance_before_direct_compound_moves_the_whole_accessory_run():
    fly = ('rear fly', 'ISOLATION', 'BACK_DELTOIDS', ['BACK_UPPER_BACK'])
    pullover = ('pullover', 'MODERATE_COMPOUND', 'BACK_UPPER_BACK', [])
    blocks, chosen = circuit([PUSHDOWN], [fly], [CURL], [pullover])
    assert joint._execution_order(blocks, chosen, POLICY) == [3, 0, 1, 2]


def test_unrelated_opening_isolations_follow_first_compound_only_on_neutral_ties():
    raise_side = ('lateral raise', 'ISOLATION', 'BACK_DELTOIDS', [])
    pullover = ('pullover', 'MODERATE_COMPOUND', 'BACK_UPPER_BACK', [])
    blocks, chosen = circuit([raise_side], [CURL], [pullover])
    assert joint._execution_order(blocks, chosen, POLICY) == [2, 0, 1]
    explicit = {**POLICY, 'objectiveOrder': ['execution_order']}
    assert joint._execution_order(blocks, chosen, explicit) == [0, 1, 2]
    blocks, chosen = circuit([raise_side], [CURL], [PRESS], [PRESS])
    assert joint._execution_order(blocks, chosen, POLICY) == [2, 0, 3, 1]
    blocks, chosen = circuit([raise_side], [CURL], [PUSHDOWN])
    assert joint._execution_order(blocks, chosen, POLICY) == [0, 1, 2]


def test_unrelated_accessory_separates_overlapping_compounds_and_preserves_heavy_opener():
    pullover = ('pullover', 'MODERATE_COMPOUND', 'BACK_UPPER_BACK', [])
    blocks, chosen = circuit([PUSHDOWN], [ROW], [pullover])
    assert joint._execution_order(blocks, chosen, POLICY) == [1, 0, 2]
    lateral = ('raise', 'ISOLATION', 'FRONT_DELTOIDS', [])
    press = (*PRESS[:3], ['FRONT_DELTOIDS', 'BACK_TRICEPS'])
    blocks, chosen = circuit([press], [lateral], [CURL])
    assert joint._execution_order(blocks, chosen, POLICY) == [0, 2, 1]
    row = (*ROW[:3], ['FRONT_DELTOIDS', 'FRONT_BICEPS'])
    blocks, chosen = circuit([row], [press], [PUSHDOWN])
    assert joint._execution_order(blocks, chosen, POLICY) == [1, 0, 2]


def test_equipment_tie_avoids_return_trip_but_preserves_fatigue_priority():
    from workout_generator_pkg.generation_audit import setup_resource_profile

    calf = ('calf', 'ISOLATION', 'BACK_CALVES', [])
    for last, expected in ((calf, [0, 2, 1]), (PUSHDOWN, [0, 1, 2])):
        blocks, chosen = circuit([PRESS], [CURL], [last])
        for i, gear in enumerate(('station', 'dumbbell', 'station')):
            profile = setup_resource_profile({'equipmentId': gear, 'exerciseType': 'WEIGHT'})
            blocks[i]['optionValues'] = {i: {'setupProfiles': [profile]}}
        assert joint._execution_order(blocks, chosen, POLICY) == expected
        explicit = {**POLICY, 'objectiveOrder': ['setup_economy']}
        assert joint._execution_order(blocks, chosen, explicit) == [0, 1, 2]


@pytest.mark.parametrize('movement,arm,action', [
    ('row', 'FRONT_BICEPS', 'flexion'),
    ('horizontal_press', 'BACK_TRICEPS', 'extension'),
])
def test_local_action_breaks_broad_support_tie_only_with_reviewed_evidence(movement, arm, action):
    from workout_generator_pkg.menu_scheduling import _order
    from workout_generator_pkg.direct_work import sequence_cost

    def lift(key, muscle, pattern):
        return dict(id=key, equipmentId=key, exerciseType='WEIGHT',
                    exerciseCategory='HEAVY_COMPOUND' if key == 'main' else 'ISOLATION',
                    muscleGroups=[muscle],
                    planningProfile=dict(review='independent_pass', inferred=dict(patterns=[pattern])))

    definitions = {
        'main': lift('main', 'BACK_UPPER_BACK' if movement == 'row' else 'FRONT_CHEST', movement),
        'arm': lift('arm', arm, action),
        'raise': lift('raise', 'FRONT_DELTOIDS', 'isolation')}
    definitions['main']['secondaryMuscleGroups'] = [arm, 'FRONT_DELTOIDS']
    before = [('main', 4), ('arm', 2), ('raise', 3)]
    after = [before[0], before[2], before[1]]
    assert sequence_cost([before], definitions) == sequence_cost([after], definitions)
    assert _order(before, definitions, POLICY) == _order(after, definitions, POLICY) == after
    definitions['arm']['planningProfile']['review'] = 'pending'
    assert _order(before, definitions, POLICY) == before
