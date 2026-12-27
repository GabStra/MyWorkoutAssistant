import copy
import json

import pytest

import workout_user_memory as store
from workout_generator_pkg import plan_review, review_subjects
from workout_generator_pkg.interactive_shell import handle_function_call
from workout_generator_pkg.planning_decisions import confirmed_setup_access, propose_decisions
from workout_generator_pkg.planning_tools import PlanningInputError
from workout_generator_pkg.user_memory_context import bind_user_memory
from test_workout_generator_single_review import setup_case, request_data, response_for


def test_straight_setup_review_persists_exact_direction_and_invalidates_changed_equipment(tmp_path, monkeypatch):
    equipment = {'equipments': [{'id': 'bar', 'name': 'Bar', 'type': 'BARBELL'}],
        'accessoryEquipments': [{'id': 'bench', 'name': 'Bench'}],
        'exerciseDefinitions': [
            {'id': 'p', 'name': 'Press', 'equipmentId': 'bar', 'requiredAccessoryEquipmentIds': ['bench']},
            {'id': 'r', 'name': 'Row', 'requiredAccessoryEquipmentIds': ['bench']}]}
    monkeypatch.setenv('MYWORKOUT_USER_MEMORY_DIR', str(tmp_path))
    profile = store.create_profile('Test')['profileId']
    messages = [{'role': 'user', 'content': 'I have space for presses and can move the bench for rows afterwards.'}]
    bind_user_memory(messages, profile, equipment)
    decisions = [{'topic': 'Clearance ' + exercise, 'choice': 'Enough room for ' + exercise,
                  'sourceReferences': ['SOURCE_0'],
                  'confirmedStraightSetup': {'exercise': exercise, 'afterExercise': previous}}
                 for exercise, previous in [('Press', None), ('Row', 'Press')]]
    calls = []

    def review(*args, **kwargs):
        calls.append(1)
        return '{"findings":[]}', None, None

    monkeypatch.setattr(plan_review, 'chat_call', review)
    result = json.loads(handle_function_call(None, messages, 'record_planning_decisions',
        {'decisions': decisions}, equipment)['result'])
    assert result['passed'] and len(calls) == 1
    assert len(store.load_profile(profile)['facts']) == 2
    fresh = []
    bind_user_memory(fresh, profile, equipment)
    bound = confirmed_setup_access(fresh, equipment, {})
    assert bound['straightBindings'] == [
        {'definitionId': 'p', 'afterDefinitionId': None, 'sourceReferences': ['SOURCE_0']},
        {'definitionId': 'r', 'afterDefinitionId': 'p', 'sourceReferences': ['SOURCE_1']}]
    assert not bound['bindings']
    changed = copy.deepcopy(equipment)
    changed['exerciseDefinitions'][1]['requiredAccessoryEquipmentIds'] = []
    with pytest.raises(PlanningInputError, match='no longer matches'):
        confirmed_setup_access(fresh, changed, {})
    decisions[1]['confirmedStraightSetup']['afterExercise'] = 'Row'
    with pytest.raises(PlanningInputError, match='distinct exercises'):
        propose_decisions({'decisions': [decisions[1]]}, messages, equipment)


def test_directional_clearance_never_implies_reverse_superset_or_unconfirmed_occurrence():
    context = {'draft': {'exercises': [{'id': n, 'libraryDefinitionId': n} for n in ('p', 'r')],
                        'libraryDefinitions': {n: {'id': n} for n in ('p', 'r')}},
               'straightSetupBindings': [{'definitionId': 'p', 'afterDefinitionId': None, 'sourceReferences': ['SOURCE_0']},
                                         {'definitionId': 'r', 'afterDefinitionId': 'p', 'sourceReferences': ['SOURCE_1']}],
               'finalArtifact': {'workouts': [{'components': [{'type': 'Exercise', 'id': 'p'}, {'type': 'Rest'},
                                                               {'type': 'Exercise', 'id': 'r'}]}]}}
    refs = ['EXERCISE_0', 'EXERCISE_1']
    assert review_subjects.confirmed_straight_clearance(context, refs)
    assert not review_subjects.confirmed_superset_access(context, refs)
    components = context['finalArtifact']['workouts'][0]['components']
    repeated = copy.deepcopy(context)
    repeated['draft']['exercises'].append({'id': 'p2', 'libraryDefinitionId': 'p'})
    repeated['finalArtifact']['workouts'].append({'components': [{'type': 'Exercise', 'id': 'p2'}]})
    assert review_subjects.confirmed_straight_clearance(repeated, [*refs, 'EXERCISE_2'])
    repeated['finalArtifact']['workouts'][1]['components'].insert(0, {'type': 'Superset'})
    assert not review_subjects.confirmed_straight_clearance(repeated, [*refs, 'EXERCISE_2'])
    components.reverse()
    assert not review_subjects.confirmed_straight_clearance(context, refs)
    components[:] = [{'type': 'Superset', 'exercises': [components[0], components[-1]]}]
    assert not review_subjects.confirmed_straight_clearance(context, refs)


def test_straight_setup_withdrawal_is_bound_to_matching_floor_fact(monkeypatch, tmp_path):
    equipment, messages, audited, context = setup_case()
    binding = {'definitionId': 'press', 'afterDefinitionId': None, 'sourceReferences': ['SOURCE_0']}
    profile = store.create_profile('Test', root=tmp_path)['profileId']
    store.record_fact(profile, kind='straight_setup',
        value={'definitionId': 'press', 'afterDefinitionId': None},
        source={'role': 'user', 'statement': 'I have clear floor space for push-ups.'},
        scope=store.capture_scope(equipment, definition_ids=['press']), root=tmp_path)
    bind_user_memory(messages, profile, equipment, root=tmp_path)
    current = plan_review._context(audited, messages, equipment, None, len(messages) - 1)
    assert current['straightSetupBindings'] == [binding]

    def respond(client, request, **options):
        data = request_data(request)
        finding = {'message': 'equipment_setup', 'reason': 'setup_floor_clearance_uncertainty',
            'subjectRefs': ['EXERCISE_0'], 'evidenceRefs': [data['finalArtifact']['_reviewRef']],
            'basis': 'material_uncertainty', 'disposition': 'unresolved_capability',
            'errorKind': 'none', 'concernGroup': 'NEW', 'decisionId': 'none'}
        return json.dumps(response_for(data, options['output_schema'], [finding])), None, None

    monkeypatch.setattr(plan_review, '_review_call', respond)
    result = plan_review._review_complete_draft(None, current, audited, messages, len(messages) - 1, None)
    assert result['assessment']['groups'][0]['disposition'] == 'withdrawn_review_error'
    assert '/straightSetupBindings/0' in result['findings'][0]['evidencePaths']
    assert 'straightSetupBindings' not in context
