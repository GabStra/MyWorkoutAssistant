import json

import pytest

from workout_generator_pkg import plan_review as review
from workout_generator_pkg.review_subjects import (
    confirmed_straight_clearance, requires_straight_clearance, unresolved_straight_transitions)
from test_workout_generator_single_review import request_data, response_for, setup_case


def clearance_case():
    _, messages, audit, context = setup_case()
    draft = context['draft']
    item = draft['exercises'][0]
    definition = draft['libraryDefinitions'][item['libraryDefinitionId']]
    definition.update(id='p', equipmentId='bar', requiredAccessoryEquipmentIds=['bench', 'rack'])
    draft['libraryDefinitions']['LIBRARY_1'] = dict(definition, name='Row', id='r',
        equipmentId='dumbbell', requiredAccessoryEquipmentIds=['bench'])
    draft['exercises'].append(dict(item, id='row', libraryDefinitionId='LIBRARY_1'))
    draft['workouts'][0]['exerciseIds'].append('row')
    components = context['finalArtifact']['workouts'][0]['components']
    components.extend([{'type': 'Rest'}, {'type': 'Exercise', 'id': 'row'}])
    context['unconfirmedAccessoryTransitions'] = list(unresolved_straight_transitions(context, []))
    return messages, audit, context


def binding(after):
    return {'definitionId': 'r', 'afterDefinitionId': after, 'sourceReferences': ['SOURCE_0']}


@pytest.mark.parametrize('volunteer', [False, True])
def test_same_transition_requires_one_question_with_or_without_model_finding(monkeypatch, volunteer):
    messages, audit, context = clearance_case()
    calls = []
    pair = ['EXERCISE_0', 'EXERCISE_1']

    def respond(client, request, **options):
        calls.append(1)
        data = request_data(request)
        finding = {'message': 'equipment_setup', 'reason': 'setup_floor_clearance_uncertainty',
            'subjectRefs': [*pair, 'LIBRARY_0', 'LIBRARY_1'], 'evidenceRefs': ['FINAL_BLOCK_A_0', 'FINAL_BLOCK_A_2'],
            'basis': 'material_uncertainty', 'disposition': 'unresolved_capability',
            'errorKind': 'none', 'concernGroup': 'NEW', 'decisionId': 'none'}
        return json.dumps(response_for(data, options['output_schema'], [finding] if volunteer else [])), None, None

    monkeypatch.setattr(review, '_review_call', respond)
    receipt = review._review_complete_draft(None, context, audit, messages, len(messages) - 1, None)
    assert len(calls) == 1
    assert [(f['subjectRefs'], f['action']) for f in receipt['findings']] == [(pair, 'clarify')]
    review.validate_review_subjects(receipt, context)
    with pytest.raises(ValueError, match='Missing clearance'):
        review.validate_review_subjects({'findings': []}, context)


def test_intervening_exercise_never_proves_clearance_for_earlier_station():
    _, _, context = clearance_case()
    context['straightSetupBindings'] = [binding('p')]
    assert confirmed_straight_clearance(context, ['EXERCISE_1'])
    assert not list(unresolved_straight_transitions(context, []))
    draft = context['draft']
    draft['libraryDefinitions']['LIBRARY_2'] = {'id': 'c', 'equipmentId': 'cable'}
    draft['exercises'].append({'id': 'curl', 'libraryDefinitionId': 'LIBRARY_2'})
    day = context['finalArtifact']['workouts'][0]
    day['components'].insert(1, {'type': 'Exercise', 'id': 'curl'})
    for after in ('c', 'p'):
        context['straightSetupBindings'] = [binding(after)]
        assert not confirmed_straight_clearance(context, ['EXERCISE_1'])
        assert list(unresolved_straight_transitions(context, [])) == [['EXERCISE_0', 'EXERCISE_2', 'EXERCISE_1']]
    context['straightSetupBindings'] = [binding('p'), binding('c')]
    assert confirmed_straight_clearance(context, ['EXERCISE_1'])
    assert not list(unresolved_straight_transitions(context, []))


def test_unrelated_station_and_other_day_are_outside_shared_setup_rule():
    _, _, context = clearance_case()
    before, after = context['draft']['libraryDefinitions'].values()
    assert requires_straight_clearance(before, after)
    assert not requires_straight_clearance(before, dict(after, equipmentId='bar'))
    assert not requires_straight_clearance(before, dict(after, requiredAccessoryEquipmentIds=['mat']))
    assert not requires_straight_clearance(before, dict(after, requiredAccessoryEquipmentIds=['rack', 'bench']))
    day = context['finalArtifact']['workouts'][0]
    context['finalArtifact']['workouts'].append({'components': [day['components'].pop()]})
    assert not list(unresolved_straight_transitions(context, []))


def layout_case():
    messages, audit, context = clearance_case()
    context.pop('unconfirmedAccessoryTransitions')
    context['layoutReview'] = 'Room layout remains unknown.'
    context['resolvedDecisions'] = {}
    context['draft']['libraryDefinitions']['LIBRARY_0']['requiredAccessoryEquipmentIds'] = []
    day = context['finalArtifact']['workouts'][0]
    for component in day['components']:
        if component['type'] == 'Exercise':
            component.update(exerciseType='WEIGHT', equipmentId='dumbbell' if component['id'] == 'row' else 'bar')
    context['programmingSummary']['sessions'][0]['setupEvidence'].update(
        resourceIdentityComplete=True, physicalRequiredChanges=0, sharedResourceRoleRestores=0,
        supersetGroupCount=0, resourceReferenceReturnCount=0)
    return messages, audit, context


@pytest.mark.parametrize('specific', [True, False])
def test_layout_summary_is_advisory_but_block_evidence_retains_question(monkeypatch, specific):
    messages, audit, context = layout_case()

    def respond(client, request, **options):
        data = request_data(request)
        finding = {'message': 'equipment_setup', 'reason': 'setup_floor_clearance_uncertainty',
            'subjectRefs': ['WORKOUT_0', 'EXERCISE_0', 'EXERCISE_1'],
            'evidenceRefs': ['FINAL_BLOCK_A_0'] if specific else ['FINAL_SESSION_A', 'AVAILABLE_EQUIPMENT'],
            'basis': 'material_uncertainty', 'disposition': 'unresolved_capability',
            'errorKind': 'none', 'concernGroup': 'NEW', 'decisionId': 'none'}
        return json.dumps(response_for(data, options['output_schema'], [finding])), None, None

    monkeypatch.setattr(review, '_review_call', respond)
    receipt = review._review_complete_draft(None, context, audit, messages, len(messages) - 1, None)
    assert not receipt.get('failure'), receipt.get('failure')
    review.validate_review_subjects(receipt, context)
    finding, = receipt['findings']
    assert finding['action'] == ('clarify' if specific else 'advisory')
    assert finding['severity'] == ('blocking' if specific else 'warning')
    assert ('/layoutReview' in finding['evidencePaths']) == (not specific)
    assert not context.get('straightSetupBindings')


def test_generic_layout_guard_cannot_clear_a_conflict_or_unknown_resource():
    from workout_generator_pkg.review_subjects import session_layout_only
    _, _, context = layout_case()
    refs = ['EXERCISE_0', 'EXERCISE_1']
    paths = ['/finalArtifact/workouts/0']
    assert session_layout_only(context, refs, paths)
    assert not session_layout_only(context, refs[:1], paths)
    assert not session_layout_only(context, refs, [*paths, '/sourceMessages/SOURCE_0'])
    assert not session_layout_only({**context, 'resolvedDecisions': {'D': {}}}, refs, paths)
    assert not session_layout_only({**context, 'layoutReview': None}, refs, paths)
    setup = context['programmingSummary']['sessions'][0]['setupEvidence']
    for field in ('resourceIdentityComplete', 'physicalRequiredChanges', 'sharedResourceRoleRestores',
                  'supersetGroupCount', 'resourceReferenceReturnCount'):
        prior = setup[field]
        setup[field] = False if field == 'resourceIdentityComplete' else 1
        assert not session_layout_only(context, refs, paths)
        setup[field] = prior
    context['draft']['libraryDefinitions']['LIBRARY_0']['requiredAccessoryEquipmentIds'] = ['rack', 'bench']
    assert not session_layout_only(context, refs, paths)


@pytest.mark.parametrize('case', ['sequential', 'material', 'individual', 'accessory', 'source', 'station'])
def test_changeover_pair_cannot_establish_or_erase_physical_clearance(monkeypatch, case):
    messages, audit, context = layout_case()
    context['equipment']['equipments'] = [
        {'id': 'bar', 'name': 'First', 'type': 'DUMBBELL' if case != 'station' else 'PLATELOADEDCABLE'},
        {'id': 'dumbbell', 'name': 'Second', 'type': 'DUMBBELLS' if case != 'station' else 'PLATELOADEDCABLE'}]
    for block in context['finalArtifact']['workouts'][0]['components']:
        if block['type'] == 'Exercise':
            accessories = ['bench'] if case == 'accessory' else []
            block['requiredAccessoryEquipmentIds'] = accessories
            ref = 'LIBRARY_1' if block['id'] == 'row' else 'LIBRARY_0'
            context['draft']['libraryDefinitions'][ref]['requiredAccessoryEquipmentIds'] = accessories

    def respond(client, request, **options):
        data = request_data(request)
        evidence = ['SUMMARY_SESSION_A', 'FINAL_BLOCK_A_0', 'AVAILABLE_EQUIPMENT']
        if case != 'individual':
            evidence.append('FINAL_BLOCK_A_2')
        if case == 'source':
            evidence.append('SOURCE_0')
        finding = {'message': 'equipment_setup', 'reason': 'setup_floor_clearance_uncertainty',
            'subjectRefs': ['EXERCISE_0', 'EXERCISE_1'], 'evidenceRefs': evidence,
            'basis': 'material_uncertainty' if case == 'material' else 'uncertainty',
            'disposition': 'repair', 'repairDimensions': ['ordering', 'exercise_selection'],
            'concernGroup': 'NEW', 'decisionId': 'none'}
        return json.dumps(response_for(data, options['output_schema'], [finding])), None, None

    monkeypatch.setattr(review, '_review_call', respond)
    receipt = review._review_complete_draft(None, context, audit, messages, len(messages) - 1, None)
    review.validate_review_subjects(receipt, context)
    finding, = receipt['findings']
    assert finding['action'] == ('advisory' if case == 'sequential' else 'clarify')
    assert finding['severity'] == ('warning' if case == 'sequential' else 'blocking')
    if case == 'sequential':
        assert 'allow repositioning' in finding['qualitativeRationale']
        assert 'remain unverified' in finding['qualitativeRationale']
    assert not context.get('straightSetupBindings')
