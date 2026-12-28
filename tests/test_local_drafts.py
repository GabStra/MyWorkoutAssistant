"""Isolated drafts own identity locally and never prove their own muscle assignment."""
import json

import pytest

from exercise_library_generator_pkg import generator as g
from test_stage_roles import inputs


def draft(call, target=None):
    library, plans = inputs()
    row, = library.pop('exerciseDefinitions')
    candidate = {k: v for k, v in row.items() if k not in ('id', 'muscleGroups', 'secondaryMuscleGroups')}
    candidate['equipmentId'] = library['equipments'][0]['id'] = 'private-gear-id'
    plan = plans['r']['plan']
    plan.pop('extension')
    plan['target'] = target
    record = dict(plan=plan, cues={'executionCue': 'Move through the working range.'})
    rows, errors = g._emit_definition_batch(
        None, [candidate], equipment=library, use_reasoner=False, call_reasoner=None, call_chat=call,
        physical_plans={g._candidate_key(candidate): record} if target else {}, isolated=True)
    assert not errors, errors
    library['exerciseDefinitions'] = rows
    return library, {rows[0]['id']: record}


def test_projected_region_never_serves_as_review_evidence():
    library, plans = draft(lambda *a, **k: pytest.fail('Unexpected draft call'), 'biceps')
    row, = library['exerciseDefinitions']
    assert row['muscleGroups'] == ['FRONT_BICEPS']

    def independent(client, messages, *args, **kwargs):
        item, = json.loads(messages[-1]['content'])['definitions']
        assert item['loadedStage']['joint'] == 'elbow'
        assert 'currentMuscleGroups' not in item and 'target' not in item['loadedStage']
        return json.dumps(dict(reviews=[dict(reference=item['reference'], muscleGroups=['FRONT_DELTOIDS'],
                                             secondaryMuscleGroups=['FRONT_BICEPS'])]))

    reviewed, = g.review_library_muscle_semantics(
        None, library, review_call=independent, physical_plans=plans, isolated_reviews=True)['exerciseDefinitions']
    assert reviewed['muscleGroups'] == ['FRONT_DELTOIDS']
    assert reviewed['secondaryMuscleGroups'] == ['FRONT_BICEPS']
    assert '_loadedStages' not in reviewed


@pytest.mark.parametrize('target', [None, 'shoulders'])
def test_unresolved_region_asks_for_muscles_only_and_rejects_rebinding(target):
    calls = []

    def respond(client, messages, *args, **kwargs):
        calls.append(messages[1]['content'])
        assert 'private-gear-id' not in calls[-1] and 'candidateId' not in calls[-1]
        result = dict(muscleGroups=['FRONT_DELTOIDS'], secondaryMuscleGroups=[])
        if len(calls) == 1:
            result['equipmentId'] = 'other'
        return json.dumps(result)

    library, _ = draft(respond, target)
    row, = library['exerciseDefinitions']
    assert len(calls) == 2 and row['equipmentId'] == 'private-gear-id'
    assert row['exerciseCategory'] == 'MODERATE_COMPOUND'
    assert row['id'] == g.build_exercise_definition_id(row)
