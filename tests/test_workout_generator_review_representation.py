import copy
import json

import pytest

from workout_generator_pkg import plan_review
from workout_generator_pkg.generation_audit import render_plan_disclosures
from workout_generator_pkg.planning_tools import (
    PlanningInputError, _bind_effort_acceptance, audit_workout_plan, effort_acceptance_guidance,
)
from test_workout_generator_planning_tools import planning_case, capability_requirement_messages


CRITERIA = {'acceptanceCriterion': 'Count only repetitions with controlled lowering.',
    'terminationCriterion': 'Stop when controlled lowering can no longer be maintained.'}


def test_selected_review_definitions_preserve_sourced_execution_and_range_caveats(monkeypatch):
    from workout_generator_pkg import recipe_contracts
    equipment, _, _, _ = planning_case()
    identifier = equipment['exerciseDefinitions'][0]['id']
    annotation = {'exerciseFamilyId': 'reviewed_press_family',
        'source': 'https://example.com/press',
        'basis': 'Range is limited by floor contact; equal stimulus is not established.',
        'execution': {'limbMode': 'bilateral', 'source': 'https://example.com/execution',
            'basis': 'The described execution uses both arms together.'}}
    monkeypatch.setattr(recipe_contracts, '_reviewed_exercise_annotations_by_definition',
        lambda: {identifier: annotation})
    plan = {'exercises': [{'id': f'EXERCISE_{index}', 'libraryDefinitionId': identifier,
        'name': 'Press', 'numWorkSets': 2} for index in range(2)]}
    before = copy.deepcopy((equipment, plan, annotation))

    compact = plan_review._compact_review_draft(plan, equipment)

    definition = compact['libraryDefinitions']['LIBRARY_0']
    assert definition['reviewedExerciseFamily'] == {
        key: annotation[key] for key in ('exerciseFamilyId', 'source', 'basis')}
    assert definition['reviewedExecution'] == annotation['execution']
    assert 'reviewedExerciseFamily' not in compact['exercises'][0]
    assert (equipment, plan, annotation) == before
    monkeypatch.setattr(recipe_contracts, '_reviewed_exercise_annotations_by_definition', lambda: {})
    unknown = plan_review._compact_review_draft(plan, equipment)['libraryDefinitions']['LIBRARY_0']
    assert 'reviewedExerciseFamily' not in unknown and 'reviewedExecution' not in unknown


@pytest.mark.parametrize('kind', ['rir_range', 'technical_criteria'])
def test_approved_rir_and_technical_criteria_coexist_and_render(kind):
    exercise = {'effortAcceptance': {'kind': kind, **CRITERIA}}
    raw_rendered = effort_acceptance_guidance(exercise['effortAcceptance'], {'minimum': 1, 'maximum': 2})
    assert '1–2 RIR' in raw_rendered and all(value in raw_rendered for value in CRITERIA.values())
    draft = {'workouts': [{'exercises': [exercise]}]}
    _bind_effort_acceptance(draft, {'minimum': 1, 'maximum': 2})
    acceptance = exercise['effortAcceptance']
    assert acceptance == {'kind': 'rir_range', 'minimumRIR': 1, 'maximumRIR': 2, **CRITERIA}
    rendered = effort_acceptance_guidance(acceptance, {'minimum': 1, 'maximum': 2})
    assert '1–2 RIR' in rendered
    assert all(value in rendered for value in CRITERIA.values())


@pytest.mark.parametrize('acceptance,code', [
    ({'kind': 'rir_range', 'minimumRIR': 2, 'maximumRIR': 3}, 'effort_acceptance_conflicts_with_requirement'),
    ({'kind': 'rir_range', 'minimumRIR': True, 'maximumRIR': 2}, 'invalid_effort_acceptance'),
    ({'kind': 'invented'}, 'invalid_effort_acceptance'),
    ({'kind': 'rir_range', 'acceptanceCriterion': CRITERIA['acceptanceCriterion']}, 'invalid_effort_acceptance'),
])
def test_combining_criteria_does_not_weaken_validation(acceptance, code):
    with pytest.raises(PlanningInputError) as raised:
        _bind_effort_acceptance({'workouts': [{'exercises': [{'effortAcceptance': acceptance}]}]},
            {'minimum': 1, 'maximum': 2})
    assert raised.value.code == code


def test_same_prescription_inherits_one_criterion_without_overwriting_explicit_variants():
    first = {'definition_id': 'LIBRARY_0', 'minReps': 5, 'maxReps': 8, 'numWorkSets': 3,
        'placementNotes': 'Set up near the wall.', 'effortAcceptance': {'kind': 'rir_range', **CRITERIA}}
    second = {**copy.deepcopy(first), 'numWorkSets': 2, 'placementNotes': 'Set up on the mat.'}
    second.pop('effortAcceptance')
    draft = {'workouts': [{'exercises': [first, second]}]}
    _bind_effort_acceptance(draft, {'minimum': 1, 'maximum': 2})
    assert first['effortAcceptance'] == second['effortAcceptance']
    assert [first['numWorkSets'], second['numWorkSets']] == [3, 2]
    assert second['placementNotes'] == 'Set up on the mat.'
    second['effortAcceptance']['acceptanceCriterion'] = 'Count only repetitions reaching the marked depth.'
    third = {**copy.deepcopy(first), 'effortAcceptance': {'kind': 'rir_range'}}
    draft['workouts'][0]['exercises'].append(third)
    _bind_effort_acceptance(draft, {'minimum': 1, 'maximum': 2})
    assert second['effortAcceptance']['acceptanceCriterion'] != first['effortAcceptance']['acceptanceCriterion']
    assert third['effortAcceptance']['acceptanceCriterion'] is None


def test_discovery_sees_typed_criteria_and_the_same_code_disclosure_as_preview(monkeypatch):
    equipment, _, requirements, draft = planning_case()
    first = draft['workouts'][0]['exercises'][0]
    first['numWorkSets'] = 3
    second = copy.deepcopy(first)
    second.update(numWorkSets=2, placementNotes='Use the same controlled range on the mat.')
    draft['workouts'][0]['exercises'].append(second)
    messages = capability_requirement_messages(requirements, equipment)
    audited = audit_workout_plan(draft, equipment, messages)
    assert audited['passed']
    calls = []
    def respond(client, request, **kwargs):
        data = json.loads(request[-1]['content']); calls.append(data)
        text = data['coachingComparison']
        assert first['placementNotes'] not in text and second['placementNotes'] not in text
        assert 'placementNotes' not in json.dumps(data)
        assert 'effortAcceptance' in text
        assert all(e['id'] in text for e in data['draft']['exercises'])
        disclosures = render_plan_disclosures(audited['audit'], requirements['requirements']['auditTargets']['weeklyEffectiveSets'], draft)
        assert disclosures in data['finalArtifact']['programGuidance'] and disclosures in audited['preview']
        assert 'renderedDisclosures' not in data
        def text_leaves(value):
            if isinstance(value, dict):
                return [text for child in value.values() for text in text_leaves(child)]
            if isinstance(value, list):
                return [text for child in value for text in text_leaves(child)]
            return [value] if isinstance(value, str) else []
        assert sum(text.count(disclosures) for text in text_leaves(data)) == 1
        return json.dumps({'findings': []}), None, None
    monkeypatch.setattr(plan_review, '_review_call', respond)
    assert plan_review.review_draft(None, audited, messages, equipment, two_pass=True)['passed']
    assert len(calls) == 1


def test_code_disclosures_ignore_legacy_advice_and_reductions_fail_numeric_audit():
    equipment, _, stored, draft = planning_case()
    draft['programGuidance'] = 'Recovery adjustment: remove one working set; do not compensate elsewhere.'
    messages = capability_requirement_messages(stored, equipment)
    result = audit_workout_plan(draft, equipment, messages)
    assert result['passed']
    context = plan_review._context(result, messages, equipment, None, len(messages)-1)
    guidance = context['finalArtifact']['programGuidance']
    assert draft['programGuidance'] not in guidance and draft['programGuidance'] not in result['preview']
    from workout_generator_pkg.repair_capabilities import RECOVERY_ADJUSTMENT_GUIDANCE
    assert context['repairCapabilityContract']['codeOwnedBehaviors']['recovery_adjustment'] == RECOVERY_ADJUSTMENT_GUIDANCE
    assert RECOVERY_ADJUSTMENT_GUIDANCE in guidance
    assert 'request a re-audit before changing set counts' in guidance
    assert 'the audit rejects reductions that breach them' in guidance
    assert guidance in result['preview']
    reduced = copy.deepcopy(draft)
    reduced['workouts'][0]['exercises'][0]['numWorkSets'] -= 1
    failed = audit_workout_plan(reduced, equipment, messages)
    assert not failed['passed']
    assert any(e.get('muscle') == 'chest' and e.get('actual') == 4 and e.get('minimum') == 5 for e in failed['errors'])
    assert stored['requirements']['auditTargets']['weeklyEffectiveSets']['chest']['minimum'] == 5


@pytest.mark.parametrize('change', ['order', 'sets', 'guidance'])
def test_reviewed_artifact_detects_changes_after_materialization(change):
    from workout_generator_pkg.domain_ops import reviewable_workout_artifact
    equipment, _, stored, draft = planning_case()
    first = draft['workouts'][0]['exercises'][0]
    first['numWorkSets'] = 3
    second = copy.deepcopy(first)
    second['numWorkSets'] = 2
    draft['workouts'][0]['exercises'].append(second)
    result = audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert result['passed']
    expected = reviewable_workout_artifact(result['planIndex'], 'Reviewed guidance')
    actual = {'workouts': [{**day, 'workoutComponents': copy.deepcopy(day['components'])} for day in expected['workouts']]}
    assert reviewable_workout_artifact(result['planIndex'], 'Reviewed guidance', actual) == expected
    components = actual['workouts'][0]['workoutComponents']
    if change == 'order':
        components.reverse()
    elif change == 'sets':
        components[0]['sets'][0]['reps'] += 1
    else:
        components[0]['notes'] += ' Unreviewed advice.'
    assert reviewable_workout_artifact(result['planIndex'], 'Reviewed guidance', actual) != expected


@pytest.mark.parametrize('invalid', [None, 'omitted_requirement', 'unsupported_correction'])
def test_legacy_qualitative_requirement_coverage_is_explicit_without_inventing_capacity(monkeypatch, invalid):
    from workout_generator_pkg.review_assessment import assessment_hash, validate_assessment
    equipment, _, stored, draft = planning_case()
    messages = capability_requirement_messages(stored, equipment)
    result = audit_workout_plan(draft, equipment, messages)
    assert result['passed'], result['errors']
    context = plan_review._context(result, messages, equipment, None, len(messages)-1)
    context['requirements']['requirementAccounting'] = [
        {'instruction': 'Balance movement patterns without exact set equality.', 'enforcement': 'semantic_check', 'sourceReferences': ['SOURCE_0']},
        {'instruction': 'Manage recovery and individual fatigue.', 'enforcement': 'semantic_check', 'sourceReferences': ['SOURCE_0']}]
    calls = []

    def respond(client, request, **options):
        calls.append(request)
        assert 'requirementAssessments' not in options['output_schema']['properties']
        return json.dumps({'findings': []}), None, None

    monkeypatch.setattr(plan_review, '_review_call', respond)
    review = plan_review._review_complete_draft(None, context, result, messages, len(messages)-1, None)
    assert len(calls) == 1
    # Current discovery emits findings only. Persisted legacy reviews still require
    # complete checks whose correction references resolve to actual findings.
    checks = review['requirementAssessments'] = {
        '0': {'status': 'supported', 'reason': 'No exact-equality requirement or ban on repeated exercises.'},
        '1': {'status': 'insufficient_evidence', 'reason': 'Personal recovery and performance are unknown.'}}
    if invalid == 'omitted_requirement':
        checks.pop('1')
    elif invalid == 'unsupported_correction':
        checks['1'].update(status='needs_correction', findingIndexes=[0])
    review['assessment']['inputHash'] = assessment_hash(review)
    if invalid:
        with pytest.raises(ValueError, match='explicit assessment|Invalid qualitative requirement'):
            validate_assessment(review, context)
    else:
        validate_assessment(review, context, require_confirmation=True)
        checks['1']['status'] = 'supported'
        with pytest.raises(ValueError, match='stale'):
            validate_assessment(review, context)


def test_final_artifact_audit_includes_superset_members_and_their_timing():
    from workout_generator_pkg.domain_ops import reviewable_workout_artifact
    from workout_generator_pkg.generation_audit import audit_workout_package
    equipment, _, stored, draft = planning_case()
    first = draft['workouts'][0]['exercises'][0]
    first.update(numWorkSets=3, superset='PAIR', restBetweenSetsSeconds=0,
                 restAfterSupersetExerciseSeconds=60, repDurationSeconds=5)
    second = copy.deepcopy(first)
    draft['workouts'][0]['exercises'].append(second)
    audited = audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert audited['passed']
    artifact = reviewable_workout_artifact(audited['planIndex'], '')
    group = next(c for c in artifact['workouts'][0]['components'] if c['type'] == 'Superset')
    assert all(e['type'] == 'Exercise' for e in group['exercises'])
    report = audit_workout_package({'workouts': [{**day, 'workoutComponents': day['components']}
        for day in artifact['workouts']]}, stored['requirements']['auditTargets'])
    assert report['weeklyWorkingSets'] == 6
    assert group['restSecondsByExercise'] == {e['id']: 60 for e in group['exercises']}
    # The package carries actual sets and rests. Tempo belongs to the reviewed prescription.
    tempo = {e['id']: e['repDurationSeconds'] for e in audited['planIndex']['exercises']}
    assert sum(tempo[e['id']] * work['reps'] for e in group['exercises']
               for work in e['sets'] if work['type'] == 'BodyWeightSet') == 240


@pytest.mark.parametrize('explicit_criteria', [False, True])
def test_definition_replacement_does_not_inherit_old_movement_criteria(explicit_criteria):
    from workout_generator_pkg.planning_tools import compile_coordinated_repair
    from workout_generator_pkg.json_patching import apply_json_patch
    equipment, _, stored, draft = planning_case()
    item = draft['workouts'][0]['exercises'][0]
    item['effortAcceptance'] = {'kind': 'rir_range', 'minimumRIR': 1, 'maximumRIR': 2,
        'acceptanceCriterion': 'Fly with soft elbows.', 'terminationCriterion': 'Stop when the fly range shortens.'}
    fields = {'definition_id': 'LIBRARY_1'}
    if explicit_criteria:
        fields['effortAcceptance'] = {'kind': 'rir_range', 'minimumRIR': 1, 'maximumRIR': 2,
            'acceptanceCriterion': 'Row toward the torso.', 'terminationCriterion': 'Stop when the torso rocks.'}
    task = {'requirementsId': stored['requirementsId'], 'baseDraftId': 'REVISION_0', 'currentDraft': draft,
        'preferSparseEdits': True, 'replacementDefinitionReferences': ['LIBRARY_1'],
        'recipeDefinitions': {'LIBRARY_0': equipment['exerciseDefinitions'][0],
                              'LIBRARY_1': dict(equipment['exerciseDefinitions'][0], id='row', name='Inverted Row',
                                                muscleGroups=['BACK_UPPER_BACK'])}}
    args = {'requirementsId': stored['requirementsId'], 'baseDraftId': 'REVISION_0',
        'edits': {'exerciseUpdates': [{'exerciseRef': 'EXERCISE_0', 'setFields': fields}]}}
    compiled, _ = compile_coordinated_repair(args, task, draft)
    after = apply_json_patch(draft, compiled['patch'])['workouts'][0]['exercises'][0]['effortAcceptance']
    assert after['minimumRIR'] == 1 and after['maximumRIR'] == 2
    assert after.get('acceptanceCriterion') == ('Row toward the torso.' if explicit_criteria else None)
    assert draft['workouts'][0]['exercises'][0]['effortAcceptance']['acceptanceCriterion'] == 'Fly with soft elbows.'


def test_qualitative_correction_links_native_finding_without_model_indexes(monkeypatch):
    equipment, _, stored, draft = planning_case()
    messages = capability_requirement_messages(stored, equipment)
    result = audit_workout_plan(draft, equipment, messages)
    context = plan_review._context(result, messages, equipment, None, len(messages)-1)
    context['requirements']['requirementAccounting'] = [
        {'instruction': 'Use the approved effort.', 'enforcement': 'semantic_check', 'sourceReferences': ['SOURCE_0']}]
    def respond(client, request, **options):
        from test_workout_generator_single_review import request_data, response_for
        data = request_data(request)
        schema = options['output_schema']
        assert 'findingIndexes' not in json.dumps(schema)
        ref = data['draft']['exercises'][0]['_reviewRef']
        source_ref = data['sourceMessages']['SOURCE_0']['_reviewRef']
        artifact_modes = [component.get('progressionMode')
            for day in data['finalArtifact']['workouts'] for component in day['components']
            if component.get('type') == 'Exercise']
        assert artifact_modes == ['DOUBLE_PROGRESSION']
        assert 'app_native_rep_load_progression' in data['repairCapabilityContract']['codeOwnedBehaviors']
        finding = dict(concernGroup='NEW', basis='established_violation', disposition='repair',
                       decisionId='none', message='source_compliance', reason='source_conflict',
                       qualitativeRationale='Effort conflicts with the approved target.',
                       subjectRefs=['EXERCISE_0'], evidenceRefs=[ref, source_ref],
                       repairDimensions=['prescription'])
        return json.dumps(response_for(data, schema, [finding])), None, None

    monkeypatch.setattr(plan_review, '_review_call', respond)
    reviewed = plan_review._review_complete_draft(None, context, result, messages, len(messages)-1, None)
    assert reviewed['assessment']['groups'][0]['findingIndexes'] == [0]
    assert {'/draft/exercises/0', '/sourceMessages/SOURCE_0'} <= set(reviewed['findings'][0]['evidencePaths'])
    assert reviewed['assessment']['groups'][0]['disposition'] == 'unresolved_capability'


def test_exposure_change_citation_tracks_structured_source_identity():
    equipment, _, stored, draft = planning_case()
    messages = capability_requirement_messages(stored, equipment)
    result = audit_workout_plan(draft, equipment, messages)
    context = plan_review._context(result, messages, equipment, None, len(messages)-1)
    path = '/programmingSummary/exposures/LIBRARY_0'
    assert plan_review._blocker_change_cited(path,
        {'changedDraftPaths': ['/workouts/0/exercises/0/numWorkSets']}, context, result)
    assert not plan_review._blocker_change_cited(path,
        {'changedDraftPaths': ['/workouts/0/description']}, context, result)
    assert not plan_review._blocker_change_cited('/programmingSummary/exposures/LIBRARY_99',
        {'changedDraftPaths': ['/workouts/0/exercises/0/numWorkSets']}, context, result)
    assert not plan_review._blocker_change_cited(path, {'changedDraftPaths': []}, context, result)


def test_programming_summary_preserves_same_library_occurrence_identity():
    equipment, _, stored, draft = planning_case()
    first = draft['workouts'][0]['exercises'][0]
    first['numWorkSets'] = 3
    second = copy.deepcopy(first)
    second.update(numWorkSets=2, minReps=6, maxReps=8, restBetweenSetsSeconds=120)
    draft['workouts'][0]['exercises'].append(second)
    messages = capability_requirement_messages(stored, equipment)

    result = audit_workout_plan(draft, equipment, messages)
    assert result['passed'], result['errors']
    context = plan_review._context(result, messages, equipment, None, len(messages) - 1)
    summary = context['programmingSummary']

    assert set(summary) == {'sessions', 'exposures', 'executionTimeVerified', 'muscleCreditReliance',
        'regionalMuscleSummary', 'demandEvidence', 'techniqueLimitations', 'personalRecoveryAndTolerance',
        'coverageRequirements', 'coverageBalanceEvidence', 'volumeCreditCoupling'}
    assert summary['executionTimeVerified'] is False
    exposure = summary['exposures']['LIBRARY_0']
    assert exposure['weeklyWorkingSets'] == 5
    assert [(item['exercise'], item['sets']) for item in exposure['occurrences']] == [
        ('EXERCISE_0', 3), ('EXERCISE_1', 2)]
    assert set(summary['sessions'][0]) == {'name', 'muscles', 'movementSets',
        'finalExerciseOrder', 'setupEvidence', 'interferenceEvidence'}
    assert summary['sessions'][0]['muscles']['chest'] == {
        'direct': 5, 'indirect': 0, 'effective': 5}


def test_review_distinguishes_selected_menu_from_equipment_eligible_library():
    equipment, _, stored, draft = planning_case()
    equipment['exerciseDefinitions'].extend([
        {'id': 'z_row', 'name': 'Row', 'exerciseType': 'REPS', 'equipmentId': None,
         'requiredAccessoryEquipmentIds': [], 'muscleGroups': ['BACK'], 'secondaryMuscleGroups': [],
         'exerciseCategory': 'MODERATE_COMPOUND'},
        {'id': 'zz_loaded', 'name': 'Loaded press', 'exerciseType': 'REPS', 'equipmentId': 'UNOWNED',
         'requiredAccessoryEquipmentIds': [], 'muscleGroups': ['FRONT_CHEST'], 'secondaryMuscleGroups': [],
         'exerciseCategory': 'HEAVY_COMPOUND'},
    ])
    messages = capability_requirement_messages(stored, equipment)
    result = audit_workout_plan(draft, equipment, messages)
    assert result['passed'], result['errors']

    context = plan_review._context(result, messages, equipment, None, len(messages) - 1)
    scope = context['librarySelectionScope']

    assert scope == {
        'eligibilityBasis': ['owned_equipment', 'required_accessories', 'approved_exclusions'],
        'eligibleDefinitionCount': 2,
        'selectedEligibleDefinitionCount': 1,
        'unselectedEligibleDefinitionCount': 1,
        'unselectedByMuscleGroup': {'BACK': 1},
        'eligibilityEstablishesSuitability': False,
    }
    from workout_generator_pkg.review_assessment import _CURRENT_DATA_ROOTS, _evidence_categories
    for projected in (context,):
        assert projected['librarySelectionScope'] == scope
        _, facts = plan_review._with_review_refs(projected)
        scope_refs = [reference for reference, path in facts.items() if path == '/librarySelectionScope']
        _, current_data = _evidence_categories(facts)
        assert scope_refs and scope_refs[0] in current_data
    assert '/librarySelectionScope' in _CURRENT_DATA_ROOTS


@pytest.mark.parametrize('provided', [False, True])
def test_export_parity_uses_reviewed_resource_identity_for_uuid_conversion(provided):
    from workout_generator_pkg.domain_ops import reviewable_workout_artifact
    equipment, _, stored, draft = planning_case()
    gear_uuid = '11111111-1111-4111-8111-111111111111'
    accessory_uuid = '22222222-2222-4222-8222-222222222222'
    gear_id = gear_uuid if provided else 'EQUIPMENT_0'
    accessory_id = accessory_uuid if provided else 'ACCESSORY_0'
    equipment['equipments'] = [{'id': gear_id, 'name': 'Weight vest', 'type': 'WEIGHTVEST',
        'availableWeights': [{'weight': 1}, {'weight': 2}]}]
    equipment['accessoryEquipments'] = [{'id': accessory_id, 'name': 'Support', 'type': 'ACCESSORY'}]
    equipment['exerciseDefinitions'][0].update(equipmentId=gear_id, requiredAccessoryEquipmentIds=[accessory_id])
    audited = audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert audited['passed'], audited['errors']
    plan = audited['planIndex']
    expected = reviewable_workout_artifact(plan, 'Reviewed guidance')
    mapping = {'EQUIPMENT_0': gear_uuid, 'ACCESSORY_0': accessory_uuid,
        'EXERCISE_0': '33333333-3333-4333-8333-333333333333',
        'WORKOUT_0': '44444444-4444-4444-8444-444444444444'}
    def convert(value):
        if isinstance(value, dict):
            return {mapping.get(k, k): convert(v) for k, v in value.items()}
        if isinstance(value, list):
            return [convert(v) for v in value]
        return mapping.get(value, value) if isinstance(value, str) else value
    actual = convert({'workouts': [{**day, 'workoutComponents': day['components']} for day in expected['workouts']]})
    assert reviewable_workout_artifact(plan, 'Reviewed guidance', actual, mapping) == expected
    actual['workouts'][0]['workoutComponents'][0]['equipmentId'] = '55555555-5555-4555-8555-555555555555'
    assert reviewable_workout_artifact(plan, 'Reviewed guidance', actual, mapping) != expected


def test_region_disclosure_is_code_owned_and_does_not_invent_subregion_attribution():
    from workout_generator_pkg.generation_audit import render_plan_disclosures
    report = {'weeklyVolume': {key: {'effective': 0, 'direct': 0, 'indirect': 0}
        for key in ('back', 'shoulders')}, 'workouts': [], 'weeklyWorkingSets': 0}
    original = copy.deepcopy(report)
    text = render_plan_disclosures(report)
    assert 'lats versus upper back' in text and 'separate exercise attribution' in text
    assert 'anterior, lateral and rear deltoids' in text
    assert 'anterior-delt-specific attribution and relative head development remain unverified' in text
    assert 'These descriptions add no credits or quotas.' in text
    assert report == original
    assert 'Shoulder detail' not in render_plan_disclosures(report, muscles=['back'])


def test_review_straight_blocks_follow_session_order_and_separate_transition_rest():
    equipment, _, _, _ = planning_case()
    identifier = equipment['exerciseDefinitions'][0]['id']
    plan = dict(exercises=[dict(id=ref, libraryDefinitionId=identifier, name='Press',
                                numWorkSets=n, restBetweenSetsSeconds=90)
                           for ref, n in [('second', 3), ('first', 2)]],
                workouts=[dict(exerciseIds=['first', 'second'], restToNextSeconds=[120, 0],
                               supersetGroups=[])])
    compact = plan_review._compact_review_draft(plan, equipment)
    assert compact['workouts'][0]['straightSetBlocks'] == [['first', 2, 90, 120], ['second', 3, 90, 0]]
    assert 'straightSetBlocks' not in plan['workouts'][0]
    plan['workouts'][0]['supersetGroups'] = [dict(exerciseIds=['first', 'second'])]
    assert 'straightSetBlocks' not in plan_review._compact_review_draft(plan, equipment)['workouts'][0]


def test_review_distinguishes_inclusive_straight_rests_from_transitions():
    rule = dict(kind='rest', context='straightSets', minimumSeconds=90, maximumSeconds=150, _reviewRef='RULE')
    blocks = [['bench', 4, 90, 45], ['row', 2, 150, 0], ['single', 1, 0, 0]]
    context = dict(requirements=dict(executionRules=[rule, dict(rule, coverageKey='selective')]),
                   draft=dict(workouts=[dict(straightSetBlocks=blocks)]))
    checks = plan_review._compact_final_review_request(context)['straightSetRestComparisons']
    assert checks == [dict(rule='RULE', inclusiveSeconds=[90, 150], observedSeconds=[90, 150], outsideBounds=[])]
    blocks[0][2] = 89
    assert plan_review._straight_rest_comparisons(context)[0]['outsideBounds'] == [89]


def test_timed_technical_instructions_survive_mixed_week_strength_rir():
    from workout_generator_pkg.planning_tools import exercise_coaching_notes
    target = {'minimum': 1, 'maximum': 2}
    timed = {'durationSeconds': 600, 'effortAcceptance': {'kind': 'technical_criteria',
        'acceptanceCriterion': 'Alternate easy jogging and walking.',
        'terminationCriterion': 'Walk if talking becomes difficult.'}}
    lift = {'minReps': 6, 'maxReps': 8}
    _bind_effort_acceptance({'workouts': [{'exercises': [timed, lift]}]}, target)
    assert timed['effortAcceptance']['kind'] == 'technical_criteria'
    assert exercise_coaching_notes(timed, {}, target) == (
        'Alternate easy jogging and walking. Walk if talking becomes difficult.')
    assert exercise_coaching_notes(lift, {}, target) == '1–2 RIR'
