import copy
import json

from workout_generator_pkg import interactive_shell, plan_review, user_interaction
from test_workout_generator_single_review import request_data, response_for, setup_case


def test_recovery_blocker_asks_from_verified_sets_without_approving(monkeypatch):
    equipment, messages, audited, _ = setup_case()

    def respond(client, request, **options):
        data = request_data(request)
        finding = {'message': 'fatigue_recovery', 'reason': 'concentration_tradeoff',
                   'subjectRefs': ['EXERCISE_0'], 'evidenceRefs': [data['finalArtifact']['_reviewRef']],
                   'basis': 'material_uncertainty', 'disposition': 'unresolved_capability',
                   'errorKind': 'none', 'concernGroup': 'NEW', 'decisionId': 'none'}
        return json.dumps(response_for(data, options['output_schema'], [finding])), None, None

    monkeypatch.setattr(plan_review, '_review_call', respond)
    out = interactive_shell.handle_function_call(
        None, messages, 'audit_workout_plan', audited['submittedDraft'], equipment)
    result = json.loads(out['result'])
    assert out['waiting_for_user'], result['errors']
    assert not result['passed'] and 'planIndex' not in result and not out['draft_preview']
    assert result['errors'][0]['code'] == 'unresolved_review_capability'
    messages.extend([{'role': 'assistant', 'tool_calls': [
        {'id': 'audit', 'function': {'name': 'audit_workout_plan'}}]},
        {'role': 'tool', 'tool_call_id': 'audit', 'content': out['result']}])
    question = user_interaction.pending_question(messages)
    assert question['kind'] == 'clarification'
    subject = result['review']['findings'][0]['subjectFacts'][0]
    assert subject['name'] in question['question']
    for day in subject['sessionWorkingSets']:
        assert f"{day['session']} ({day['sets']})" in question['question']
    assert user_interaction.answer_question(question, '1') == 'My answer: ' + question['options'][0]
    stored = result.pop('userQuestion')
    assert user_interaction.review_clarification(result) == stored
    for field, value in [('action', 'repair'), ('reviewConcern', 'equipment_setup'),
                         ('severity', 'warning'), ('subjectFacts', [])]:
        changed = copy.deepcopy(result)
        changed['review']['findings'][0][field] = value
        assert user_interaction.review_clarification(changed) is None
    result['errors'].append({'code': 'review_execution_failed'})
    assert user_interaction.review_clarification(result) is None


def test_unconfirmed_recovery_blocker_cannot_be_offered_as_advisory(monkeypatch):
    from test_workout_generator_single_review import finding_variant

    _, messages, audited, context = setup_case()
    context['reviewChecklist'] = {'findings': {'CONCERN_SAVED': {
        'finding': {'message': 'Recovery unknown.', 'basis': 'material_uncertainty',
                    'reviewConcern': 'fatigue_recovery', 'reviewJudgment': 'overlap_tradeoff',
                    'action': 'repair', 'severity': 'blocking', 'concernGroupId': 'CONCERN_SAVED'},
        'changedDraftPaths': [], 'sourceCount': 1}}}

    def respond(client, request, **options):
        data = request_data(request)
        schema = options['output_schema']
        for disposition in ('advisory', 'repair', 'unresolved_capability'):
            groups = finding_variant(schema, disposition)['properties']['concernGroup']['enum']
            assert 'NEW' in groups
            assert ('ISSUE_0' in groups) == (disposition != 'advisory')
        proof = [data['finalArtifact']['_reviewRef']]
        finding = {'message': 'fatigue_recovery', 'reason': 'overlap_tradeoff',
                   'subjectRefs': ['EXERCISE_0'], 'evidenceRefs': proof,
                   'basis': 'material_uncertainty', 'disposition': 'unresolved_capability',
                   'errorKind': 'none', 'concernGroup': 'ISSUE_0', 'decisionId': 'none'}
        response = response_for(data, schema, [finding])
        response['blockerResolutions']['ISSUE_0'] = {'reason': 'overlap_tradeoff', 'evidenceRefs': proof}
        return json.dumps(response), None, None

    monkeypatch.setattr(plan_review, '_review_call', respond)
    result = plan_review._review_complete_draft(None, context, audited, messages, len(messages) - 1, None)
    assert result['findings'][0]['action'] == 'clarify'


def test_setup_and_recovery_questions_share_one_pause_and_keep_related_repair(monkeypatch):
    equipment, messages, audited, _ = setup_case()

    def respond(client, request, **options):
        data = request_data(request)
        def concern(topic, judgment):
            return {'message': topic, 'reason': judgment, 'subjectRefs': ['EXERCISE_0'],
                    'evidenceRefs': [data['finalArtifact']['_reviewRef']],
                    'basis': 'material_uncertainty', 'disposition': 'unresolved_capability',
                    'errorKind': 'none', 'concernGroup': 'NEW', 'decisionId': 'none'}
        findings = [concern('equipment_setup', 'setup_floor_clearance_uncertainty'),
                    concern('fatigue_recovery', 'overlap_tradeoff')]
        return json.dumps(response_for(data, options['output_schema'], findings)), None, None

    monkeypatch.setattr(plan_review, '_review_call', respond)
    out = interactive_shell.handle_function_call(
        None, messages, 'audit_workout_plan', audited['submittedDraft'], equipment)
    result = json.loads(out['result'])
    assert out['waiting_for_user'] and not result['passed'] and len(result['errors']) == 2
    assert 'planIndex' not in result and not out['draft_preview']
    question = result.pop('userQuestion')
    assert 'clear space' in question['question'] and 'recover' in question['question']
    assert user_interaction.answer_question(question, '1').startswith('My answer: I’m unsure')
    assert user_interaction.review_clarification(result, {}) is None
    # A missing physical fact remains a question even if the reviewer
    # classifies both uncertainties as repairs under practical execution.
    proposed = copy.deepcopy(result)
    proposed['review']['findings'][0]['reviewConcern'] = 'practical_execution'
    for finding, group, error in zip(proposed['review']['findings'],
            proposed['review']['assessment']['groups'], proposed['errors'], strict=True):
        finding['action'] = group['disposition'] = 'repair'
        error['code'] = 'independent_review_finding'
    snapshot = copy.deepcopy(proposed)
    assert user_interaction.review_clarification(proposed, equipment) == question
    assert proposed == snapshot
    proposed['review']['findings'][0]['basis'] = 'established_violation'
    assert user_interaction.review_clarification(proposed, equipment) is None

    review = result['review']
    review['findings'][1].update(action='repair', reviewConcern='practical_execution',
                                 reviewJudgment='unsupported_behavior', basis='established_violation')
    review['assessment']['groups'][1]['disposition'] = 'repair'
    result['errors'][1]['code'] = 'independent_review_finding'
    original = copy.deepcopy(result)
    question = user_interaction.review_clarification(result, equipment)
    assert 'failed repetition' in question['question'] and result == original
    review['findings'][1]['subjectFacts'][0]['definitionRef'] = 'LIBRARY_999'
    assert user_interaction.review_clarification(result, equipment) is None



def test_material_movement_tradeoffs_ask_for_priority_without_approving_or_repairing(monkeypatch):
    equipment, messages, audited, _ = setup_case()

    def respond(client, request, **options):
        data = request_data(request)
        def concern(judgment, basis):
            return {'message': 'movement_coverage', 'reason': judgment, 'subjectRefs': ['EXERCISE_0'],
                    'evidenceRefs': [data['finalArtifact']['_reviewRef']],
                    'basis': basis, 'disposition': 'unresolved_capability',
                    'errorKind': 'none', 'concernGroup': 'NEW', 'decisionId': 'none'}
        findings = [concern('overlap_tradeoff', 'established_violation'),
                    concern('emphasis_tradeoff', 'material_uncertainty')]
        return json.dumps(response_for(data, options['output_schema'], findings)), None, None

    monkeypatch.setattr(plan_review, '_review_call', respond)
    out = interactive_shell.handle_function_call(
        None, messages, 'audit_workout_plan', audited['submittedDraft'], equipment)
    result = json.loads(out['result'])
    assert out['waiting_for_user'] and not result['passed'] and len(result['errors']) == 2
    assert 'planIndex' not in result and not out['draft_preview']
    question = result.pop('userQuestion')
    assert 'priority' in question['question'] and 'muscle emphasis' in question['question']
    subject = result['review']['findings'][0]['subjectFacts'][0]
    assert subject['name'] in question['question']
    assert user_interaction.answer_question(question, '1').startswith('My answer: I have no preference')
    original = copy.deepcopy(result)
    assert user_interaction.review_clarification(result, equipment) == question and result == original
    result['review']['findings'][1]['basis'] = 'established_violation'
    assert user_interaction.review_clarification(result, equipment) is None
    result['review']['findings'][1].update(basis='material_uncertainty', reviewConcern='fatigue_recovery',
                                           reviewJudgment='overlap_tradeoff')
    assert user_interaction.review_clarification(result, equipment) is None


def test_setup_question_lists_only_the_reviewed_exercises_active_in_each_session():
    equipment = {'exerciseDefinitions': [
        {'id': 'a', 'name': 'Row', 'equipmentId': 'cable'},
        {'id': 'b', 'name': 'Squat', 'equipmentId': 'bar'}],
        'equipments': [{'id': 'cable', 'name': 'Cable'}, {'id': 'bar', 'name': 'Barbell'}]}
    finding = {'reviewJudgment': 'setup_floor_clearance_uncertainty',
               'executionFacts': [{'session': 'A'}, {'session': 'B'}],
               'subjectFacts': [{'definitionRef': f'LIBRARY_{i}', 'name': name,
                                 'sessionWorkingSets': [{'session': 'A', 'sets': 2 if not i else 0},
                                                        {'session': 'B', 'sets': 3 if i else 0}]}
                                for i, name in enumerate(['Row', 'Squat'])]}
    rows = user_interaction._setup_rows([finding], equipment)
    assert rows[:2] == ['A — Row (Cable)', 'B — Squat (Barbell)']


def test_session_cap_conflict_uses_audited_values_and_keeps_both_blockers():
    finding = dict(basis='established_violation', severity='blocking',
                   subjectFacts=[{'name': 'Bench press'}], reviewConcern='source_compliance',
                   reviewJudgment='source_conflict',
                   evidencePaths=['/requirements/auditTargets/perSessionEffectiveSets'])
    audit = dict(targets={'perSessionEffectiveSets': {'chest': {'minimum': 0, 'maximum': 5}}},
                 workouts=[{'volume': {'chest': {'effective': count}}} for count in (4, 4, 1)],
                 errors=[], issues=[])
    result = dict(passed=False, audit=audit,
        review=dict(reviewedArtifact={'workouts': [{}]},
            findings=[dict(finding, action='repair'), dict(finding, action='clarify')],
            assessment={'groups': [dict(disposition='repair', findingIndexes=[0]),
                                   dict(disposition='unresolved_capability', findingIndexes=[1])]}),
        errors=[dict(code='independent_review_finding', findingIndex=0),
                dict(code='unresolved_review_capability', findingIndex=1)])
    original = copy.deepcopy(result)
    question = user_interaction.review_clarification(result)
    assert 'chest 4, 4, 1 (allowed 0–5)' in question['question']
    assert result == original
    for value in (None, 6, False):
        audit['workouts'][0]['volume']['chest']['effective'] = value
        assert user_interaction.review_clarification(result) is None
    audit['workouts'][0]['volume']['chest']['effective'] = 4
    result['review']['findings'][0]['evidencePaths'] = ['/requirements']
    assert user_interaction.review_clarification(result) is None


def test_unassigned_per_side_load_pauses_before_repair_without_clearing_blocker():
    finding = dict(reviewConcern='load_suitability', reviewJudgment='unsupported_behavior',
        subjectExerciseRefs=['e'], severity='blocking', action='repair', subjectFacts=[{'name': 'Row'}])
    item = dict(id='e', name='Row', requiresLoadCalibration=True, repCountingMode='PER_SIDE',
        minReps=8, maxReps=12, sets=[dict(type='WeightSet', subCategory='WorkSet', weight=0),
            dict(type='RestSet', subCategory='WorkSet'), dict(type='WeightSet', subCategory='WorkSet', weight=0)])
    result = dict(passed=False, errors=[dict(code='independent_review_finding', findingIndex=0)],
        review=dict(reviewedArtifact=dict(workouts=[dict(components=[item])]), findings=[finding],
            assessment=dict(groups=[dict(disposition='repair', findingIndexes=[0])])))
    original = copy.deepcopy(result)
    question = user_interaction.review_clarification(result)
    assert '2 × 8–12 reps per side' in question['question']
    assert result == original
    item['sets'][0]['weight'] = 10
    assert user_interaction.review_clarification(result) is None
