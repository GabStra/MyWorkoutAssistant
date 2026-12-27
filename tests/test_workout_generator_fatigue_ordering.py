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


def test_selected_order_defers_only_isolations_that_share_compound_work():
    blocks, chosen = circuit([PRESS], [CURL], [ROW])
    before = copy.deepcopy(blocks)
    assert joint._execution_order(blocks, chosen, POLICY) == [0, 2, 1]
    assert blocks == before
    blocks, chosen = circuit([PUSHDOWN], [ROW], [PRESS])
    assert joint._execution_order(blocks, chosen, POLICY) == [1, 2, 0]
    blocks, chosen = circuit([CURL], [PRESS])
    assert joint._execution_order(blocks, chosen, POLICY) == [0, 1]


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


def test_neutral_order_preserves_grouping_and_heavy_separation():
    blocks, chosen = circuit([CURL, PUSHDOWN], [ROW])
    assert joint._execution_order(blocks, chosen, POLICY) == [0, 1]
    heavy_row = (ROW[0], 'HEAVY_COMPOUND', *ROW[2:])
    blocks, chosen = circuit([PRESS], [CURL], [heavy_row])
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
    assert joint._execution_order(blocks, chosen, POLICY) == [2, 0, 1, 3]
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
