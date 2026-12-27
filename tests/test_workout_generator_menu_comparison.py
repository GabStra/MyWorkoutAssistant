import copy

import pytest
from jsonschema import Draft7Validator

from workout_generator_pkg import session_drafting as drafting
from workout_generator_pkg.planning_tools import library_fingerprint, requirement_sources, source_message_context
from test_workout_generator_context_decisions import programming_choice_case
from test_workout_generator_planning_decisions import store
from test_workout_generator_weekly_shortlist import shortlist_case


def test_optional_menu_has_same_choice_domain_and_independent_preparation(monkeypatch):
    equipment, messages, arguments = shortlist_case(explicit_tradeoffs=True)
    alternative = copy.deepcopy(equipment['exerciseDefinitions'][0])
    alternative['id'] += '-alternative'
    equipment['exerciseDefinitions'].append(alternative)
    tool = drafting.prepare_workout_sessions_tool(messages, equipment,
        selection_options={'admissibleDefinitionIds': ['LIBRARY_0', 'LIBRARY_1']})
    validator = Draft7Validator(tool['function']['parameters'])
    choices = {'selectionMode': 'selected_menu', 'definition_ids': ['LIBRARY_0'],
        'alternative_definition_ids': ['LIBRARY_1']}
    validator.validate(choices)
    assert not validator.is_valid({**choices, 'alternative_definition_ids': ['invented']})
    assert not validator.is_valid({**choices, 'alternative_definition_ids': ['LIBRARY_1', 'LIBRARY_1']})
    assert not validator.is_valid({**choices, 'alternative_definition_ids': [['LIBRARY_1']]})
    seen = []
    def prepare(arguments, *args, **kwargs):
        seen.append(copy.deepcopy(arguments))
        return {**arguments, 'preparationId': str(len(seen))}
    monkeypatch.setattr(drafting, '_prepare_week', prepare)
    prepared = drafting.prepare_workout_sessions(choices, messages, equipment)
    assert len(seen) == 2
    assert seen[0]['semanticSelection']['definitionIds'] != seen[1]['semanticSelection']['definitionIds']
    assert prepared['semanticSelection'] == seen[0]['semanticSelection']
    assert prepared['alternativePreparation']['semanticSelection'] == seen[1]['semanticSelection']
    assert prepared['preparationArguments']['alternative_definition_ids'] == ['LIBRARY_1']
    with pytest.raises(drafting.PlanningInputError, match='alternative must change'):
        drafting.prepare_workout_sessions({**choices, 'alternative_definition_ids': ['LIBRARY_0']}, messages, equipment)


@pytest.mark.parametrize('selection', ['baseline', 'candidate'])
@pytest.mark.parametrize('use_saved_alternative', [False, True])
def test_public_drafting_reuses_branch_work_then_selects_exact_membership(monkeypatch, selection, use_saved_alternative):
    from workout_generator_pkg import allocation, joint_planning
    equipment, record, candidate, comparison, messages, _ = programming_choice_case()
    other = copy.deepcopy(equipment['exerciseDefinitions'][0])
    other['id'] += '-other'
    equipment['exerciseDefinitions'].append(other)
    fingerprint = library_fingerprint(equipment)
    source_messages = source_message_context(requirement_sources(messages))
    identity = {'preparationId': 'menus', 'requirementsId': record['requirementsId'],
        'baseDraftId': None, 'libraryFingerprint': fingerprint, 'historyFingerprint': None,
        'draftingVersion': drafting.DRAFTING_VERSION, 'sourceMessages': source_messages,
        'candidates': {}, 'sessions': [], 'recipeSessions': [], 'definition_ids': [],
        'setAllocation': {'feasible': True}, 'sourceWorkingSetBudget': {'source': 'unbounded_by_user',
            'variableWeeklyWorkingSets': None}}
    primary = {**identity, 'semanticSelection': {'mode': 'selected_menu',
        'definitionIds': [equipment['exerciseDefinitions'][0]['id']]}}
    alternate = {**identity, 'preparationId': 'alternate', 'semanticSelection': {'mode': 'selected_menu',
        'definitionIds': [other['id']]}}
    prepared = {**primary, 'alternativePreparation': alternate}
    store(messages, 'prepare_workout_sessions', {}, prepared, 'menus')
    store(messages, 'draft_workout_sessions', {}, {'preparationId': 'prior-menu',
        'prescriptionResults': {'retained-recipe-hash': {'reps': 10}},
        'menuResults': {'baseline': {'submittedDraft': candidate['submittedDraft'],
            'jointPlanning': {'feasible': True}}}}, 'prior-work')
    monkeypatch.setattr(drafting, 'require_approved_requirements', lambda *args: None)
    monkeypatch.setattr(drafting, 'latest_draft_submission', lambda *args: (None, None))
    calls = []
    fail_alternate = [True]
    def run(client, arguments, messages, equipment, state, **kwargs):
        menu = kwargs['prepared_override']
        name = 'baseline' if menu['preparationId'] == 'menus' else 'candidate'
        calls.append(name)
        assert kwargs['compare_counts'] is False
        if name == 'baseline':
            assert kwargs['previous_override']['prescriptionResults']['retained-recipe-hash'] == {'reps': 10}
        if name == 'candidate':
            assert kwargs['previous_override']['prescriptionResults']['same-recipe-hash'] == {'reps': 8}
            assert kwargs['previous_override']['recipeQualification']['contracts'] == []
            if fail_alternate[0] or use_saved_alternative:
                return {**identity, 'passed': False, 'errors': [{'code': 'temporary_failure'}]}
        draft = copy.deepcopy(candidate['submittedDraft'])
        draft['workouts'][0]['name'] = name
        draft['workouts'][0]['exercises'][0]['definition_id'] = 'LIBRARY_0' if name == 'baseline' else 'LIBRARY_1'
        joint = {'feasible': True, 'proofOwner': name}
        if use_saved_alternative:
            sessions = copy.deepcopy(draft['workouts'])
            sessions[0]['name'] = 'candidate'
            sessions[0]['exercises'][0]['definition_id'] = 'LIBRARY_1'
            joint['completeCandidateRefinement'] = {'semanticMenuAlternative': {
                'sessions': sessions, 'semanticSelection': {**alternate['semanticSelection'], 'fixedWorkouts': []},
                'jointPlanning': {'feasible': True, 'proofOwner': 'candidate'}}}
        return {**identity, 'proposedSubmission': draft, 'jointPlanning': joint,
            'prescriptionResults': {'same-recipe-hash': {'reps': 8}},
            'recipeQualification': {'contracts': [], 'inputHashes': {}}}
    def audit(result, menu, *args):
        return {**identity, **result, 'submittedDraft': result['proposedSubmission'], 'audit': {'issues': [], 'errors': []},
            'semanticSelection': {**menu['semanticSelection'], 'fixedWorkouts': []}}
    monkeypatch.setattr(drafting, '_draft_workout_sessions', run)
    monkeypatch.setattr(drafting, '_audit_fresh_menu', audit)
    monkeypatch.setattr(allocation, '_joint_candidate_comparison_context', lambda *args, **kwargs: {})
    monkeypatch.setattr(joint_planning, 'compare_audited_joint_candidates', lambda *args, **kwargs: copy.deepcopy(comparison))
    first = drafting.draft_workout_sessions(None, {'preparationId': 'menus'}, messages, equipment, {})
    assert calls == ['baseline', 'candidate']
    if use_saved_alternative:
        pending = first
        assert pending['menuResults']['candidate']['errors']
    else:
        assert first['submittedDraft']['workouts'][0]['name'] == 'baseline'
        store(messages, 'draft_workout_sessions', {}, first, 'partial')
        assert drafting.accepted_fresh_programming_artifact(first, equipment, messages)['jointPlanning']['proofOwner'] == 'baseline'
        fail_alternate[0] = False
        pending = drafting.draft_workout_sessions(None, {'preparationId': 'menus'}, messages, equipment, {})
        assert calls == ['baseline', 'candidate', 'candidate']
    before_selection = calls.copy()
    assert len(pending['programmingDecisionChoices']) == 2
    store(messages, 'draft_workout_sessions', {}, pending, 'comparison')
    assert drafting.selected_fresh_programming_artifact(messages, equipment) is None
    from workout_generator_pkg import interactive_shell
    from workout_generator_pkg.planner_context import request_planning_state
    snapshot = copy.deepcopy(pending['jointCandidateComparison']['programmingArtifacts'])
    state = request_planning_state(interactive_shell._messages_for_api(messages, True, provided_equipment=equipment))
    menus = state['programmingChoice']['menus']
    assert menus['baseline']['workouts'][0]['exercises'][0]['definition_id'] == 'LIBRARY_0'
    assert menus['candidate']['workouts'][0]['exercises'][0]['definition_id'] == 'LIBRARY_1'
    assert set(state['exerciseCandidates']) >= {'LIBRARY_0', 'LIBRARY_1'}
    assert 'parallelSubmission' not in state
    assert pending['jointCandidateComparison']['programmingArtifacts'] == snapshot
    store(messages, 'audit_workout_plan', {}, {**identity, 'semanticSelection': {
        **prepared['semanticSelection'], 'fixedWorkouts': []}}, 'older-baseline-audit')
    identifier, choice = next((key, value) for key, value in pending['programmingDecisionChoices'].items()
        if value['selection'] == selection)
    store(messages, 'record_planning_decisions', {}, {'passed': True, 'decisionReview': {'passed': True},
        'decisions': {'DECISION_0': {'topic': 'Menu choice', 'choice': choice['label'],
            'sourceReferences': ['SOURCE_0'], 'acceptedConcernGroupId': identifier,
            'acceptedCandidateScope': choice['acceptedCandidateScope']}}}, 'selection')
    chosen = drafting.draft_workout_sessions(None, {'preparationId': 'menus'}, messages, equipment, {})
    assert calls == before_selection
    assert chosen['submittedDraft']['workouts'][0]['name'] == selection
    assert chosen['jointPlanning']['proofOwner'] == selection
    expected = prepared if selection == 'baseline' else alternate
    assert chosen['semanticSelection'] == {**expected['semanticSelection'], 'fixedWorkouts': []}
    assert drafting.current_semantic_selection(messages, equipment) == chosen['semanticSelection']
    replacement = alternate if selection == 'baseline' else primary
    admitted = {**replacement['semanticSelection'], 'fixedWorkouts': []}
    store(messages, 'audit_workout_plan', {}, {**identity, 'semanticSelection': admitted}, 'admitted-repair')
    assert drafting.current_semantic_selection(messages, equipment) == admitted


def test_menu_qualification_union_deduplicates_and_retains_conflicting_evidence():
    first = {'inputHashes': {'LIBRARY_0': 'same'}, 'contracts': [
        {'definition_id': 'LIBRARY_0', 'satisfiesCoverage': ['push']}]}
    second = {'inputHashes': {'LIBRARY_0': 'same', 'LIBRARY_1': 'other'}, 'contracts': [
        {'definition_id': 'LIBRARY_0', 'satisfiesCoverage': ['push']},
        {'definition_id': 'LIBRARY_1', 'satisfiesCoverage': ['pull']}]}
    merged = drafting._merge_menu_qualifications(first, second)
    assert merged['inputHashes'] == second['inputHashes']
    assert merged['contracts'] == second['contracts']
    assert 'qualificationConflicts' not in merged
    changed = copy.deepcopy(second)
    changed['inputHashes']['LIBRARY_0'] = 'conflicting-context'
    conflict = drafting._merge_menu_qualifications(first, changed)
    assert conflict['qualificationConflicts'] == [{'definition_id': 'LIBRARY_0',
        'retainedInputHash': 'same', 'conflictingInputHash': 'conflicting-context'}]


@pytest.mark.parametrize('retained_full_week', [False, True])
def test_omission_feedback_uses_saved_semantic_artifact_choice(monkeypatch, retained_full_week):
    from workout_generator_pkg import allocation, joint_planning
    from test_workout_generator_session_repetition import repetition_case
    from test_workout_generator_planning_tools import requirement_messages

    equipment, record, draft, context = repetition_case(monkeypatch)
    record['requirements']['executionRules'][0]['maximumSets'] = 6
    for item in draft['workouts'][0]['exercises']:
        item['allocationBounds']['maximum'] = 6
    if retained_full_week:
        record['requirements']['sessionsPerWeek'] = 3
        draft['workouts'] = [copy.deepcopy(draft['workouts'][0]) for _ in range(3)]
        for index, day in enumerate(draft['workouts']):
            day.update(name=f'Day {index}', trainingDays=[2 * index])
        monkeypatch.setattr(drafting, 'latest_draft_submission', lambda *_: (draft, 'RETAINED_WEEK'))
    selection = {'mode': 'selected_menu',
        'definitionIds': [item['id'] for item in equipment['exerciseDefinitions']], 'fixedWorkouts': []}
    prepared = {'semanticSelection': selection, 'sourceWorkingSetBudget': None}
    candidate = copy.deepcopy(draft['workouts'])
    for day in candidate:
        day['exercises'] = day['exercises'][:1]
        day['exercises'][0]['numWorkSets'] = 5
    revised = {'mode': 'selected_menu', 'definitionIds': [equipment['exerciseDefinitions'][0]['id']],
        'fixedWorkouts': []}
    joint = {'feasible': True, 'status': 'feasible', 'completeCandidateRefinement': {
        'semanticMenuAlternative': {'sessions': candidate, 'semanticSelection': revised,
            'jointPlanning': {'feasible': True, 'status': 'feasible'}}}}
    messages = requirement_messages(record)
    before = copy.deepcopy((draft, joint, prepared))

    result = drafting._fresh_semantic_menu_tradeoff(draft, joint, prepared, record,
        equipment, messages, None, {}, True)

    assert result['passed'] is False
    assert len(result['programmingDecisionChoices']) == 2
    comparison = result['jointCandidateComparison']
    assert comparison['decision'] == 'requires_programming_decision'
    assert comparison['baselineAuditErrors'] == comparison['candidateAuditErrors'] == []
    artifacts = comparison['programmingArtifacts']
    assert artifacts['baseline']['semanticSelection']['definitionIds'] == selection['definitionIds']
    assert artifacts['candidate']['semanticSelection'] == revised
    assert artifacts['baseline']['submittedDraft'] == draft
    assert artifacts['candidate']['submittedDraft']['workouts'] == candidate
    assert (draft, joint, prepared) == before


def test_count_consolidation_cannot_bypass_committed_semantic_menu(monkeypatch):
    from test_workout_generator_session_repetition import repetition_case
    from test_workout_generator_planning_tools import requirement_messages

    equipment, record, draft, _ = repetition_case(monkeypatch)
    record['requirements']['executionRules'][0]['maximumSets'] = 6
    for item in draft['workouts'][0]['exercises']:
        item['allocationBounds']['maximum'] = 6
    selection = {'mode': 'selected_menu',
        'definitionIds': [item['id'] for item in equipment['exerciseDefinitions']], 'fixedWorkouts': []}
    monkeypatch.setattr(drafting, 'current_semantic_selection', lambda *args, **kwargs: selection)
    before = copy.deepcopy(draft)

    result = drafting._fresh_development_tradeoff(draft, record, equipment,
        requirement_messages(record), None, None, {})

    assert result['jointCandidateSearchDiagnostic']['status'] == 'no_audited_count_tradeoff'
    assert 'proposedSubmission' not in result
    assert 'programmingDecisionChoices' not in result
    assert draft == before


@pytest.mark.parametrize('infeasible_reference', ['LIBRARY_0', 'LIBRARY_1'])
def test_proven_preparation_conflict_preserves_the_other_menu(monkeypatch, infeasible_reference):
    equipment, messages, _ = shortlist_case()
    alternative = copy.deepcopy(equipment['exerciseDefinitions'][0])
    alternative['id'] += '-alternative'
    equipment['exerciseDefinitions'].append(alternative)
    def prepare(arguments, *args, **kwargs):
        references = {item['definition_id'] for day in arguments['sessions'] for item in day['exercises']}
        if references == {infeasible_reference}:
            raise drafting.PlanningInputError('infeasible_set_allocation', 'Proven fixture menu conflict.',
                '/sessions', 'Select another menu.', errors=[{'code': 'infeasible_set_allocation'}])
        return {**arguments, 'preparationId': 'feasible'}
    monkeypatch.setattr(drafting, '_prepare_week', prepare)
    result = drafting.prepare_workout_sessions({'selectionMode': 'selected_menu',
        'definition_ids': ['LIBRARY_0'], 'alternative_definition_ids': ['LIBRARY_1']}, messages, equipment)
    assert 'alternativePreparation' not in result
    assert 'menuPreparationErrors' in result
    assert {item['definition_id'] for day in result['sessions'] for item in day['exercises']} == (
        {'LIBRARY_1'} if infeasible_reference == 'LIBRARY_0' else {'LIBRARY_0'})


@pytest.mark.parametrize('middle_recipient', [False, True])
def test_economical_repeat_replacement_requires_audited_choice(monkeypatch, middle_recipient):
    from test_workout_generator_session_repetition import repetition_case
    from test_workout_generator_planning_tools import requirement_messages
    from workout_generator_pkg.planner_context import _menu_training_summary

    equipment, record, draft, context = repetition_case(monkeypatch)
    equipment['exerciseDefinitions'][0].update(muscleGroups=['FRONT_CHEST'], exerciseCategory='COMPOUND')
    context['libraryFingerprint'] = library_fingerprint(equipment)
    context['qualifiedRoleEvidence']['LIBRARY_0'] = ['horizontal_push']
    policy = record['requirements']
    policy['sessionsPerWeek'] = 3
    policy['requiredCoverage'][0]['scope'] = 'weekly'
    policy['requiredCoverage'].append({'key': 'horizontal_push', 'scope': 'weekly',
        'intent': 'inclusion', 'description': 'Fixture press.'})
    policy['auditTargets']['weeklyEffectiveSets']['chest'] = {
        'minimum': 0, 'maximum': None, 'preferredMinimum': 3, 'preferredMaximum': 8}
    day = draft['workouts'][0]
    press, calf = day['exercises']
    press.update(satisfiesCoverage=['horizontal_push'], restBetweenSetsSeconds=120)
    calf.update(restBetweenSetsSeconds=60)
    placements = [press, calf, press] if middle_recipient else [press, press, calf]
    draft['workouts'] = [dict(day, name=f'Day {i}', trainingDays=[i * 2], exercises=[copy.deepcopy(item)])
        for i, item in enumerate(placements)]
    prepared = {'semanticSelection': {'mode': 'selected_menu', 'definitionIds': ['a', 'b'], 'fixedWorkouts': []}}
    result = drafting._fresh_semantic_menu_tradeoff(draft, {'feasible': True}, prepared, record,
        equipment, requirement_messages(record), None, {}, True)
    assert result and not result['passed'] and len(result['programmingDecisionChoices']) == 2
    artifacts = result['jointCandidateComparison']['programmingArtifacts']
    assert artifacts['baseline']['submittedDraft'] == draft
    candidate = artifacts['candidate']
    assert candidate['semanticSelection'] == prepared['semanticSelection']
    summary = _menu_training_summary(candidate)
    assert summary['programmedRecoverySecondsBySession'] == [60, 240, 60]
    assert summary['targetMuscles']['calves']['directSetsBySession'] == [2, 0, 2]
    assert summary['targetMuscles']['chest']['belowPreferredBy'] == 0
    assert summary['shortestRepeatGapCalendarDays'] == {'LIBRARY_1': 3}
    if middle_recipient:
        assert result['weeklyRefinement']['selectedMove'] == 'rotation'
        assert result['weeklyRefinement']['eligibleCount'] > 1
    policy['auditTargets']['weeklyEffectiveSets']['chest']['preferredMinimum'] = 6
    protected = drafting._fresh_semantic_menu_tradeoff(draft, {'feasible': True}, prepared, record,
        equipment, requirement_messages(record), None, {}, True)
    if middle_recipient:
        assert protected is None
    else:
        # With both press days protected, spacing can still improve across Sunday.
        assert protected['weeklyRefinement']['selectedMove'] == 'exchange'
        assert protected['audit']['weeklyVolume']['chest']['direct'] == 6
        assert _menu_training_summary(protected)['shortestRepeatGapCalendarDays'] == {'LIBRARY_0': 3}


def test_recovery_includes_final_member_transition_but_not_final_round_rest():
    member = dict(superset='pair', numWorkSets=3, restAfterExerciseSeconds=0)
    day = {'exercises': [dict(member, restAfterSupersetExerciseSeconds=10, intraSetRestInSeconds=30),
        dict(member, restAfterSupersetExerciseSeconds=90, restAfterExerciseSeconds=60)]}
    assert drafting.session_recovery_seconds(day) == 3 * (10 + 30) + 2 * 90 + 60


def test_prescribed_time_counts_both_sides_without_guessing_tempo_or_timed_rounds():
    from workout_generator_pkg.weekly_refinement import prescribed_time_bounds, session_work
    paired = dict(numWorkSets=2, minReps=8, maxReps=10, intraSetRestInSeconds=0,
        restBetweenSetsSeconds=90, restAfterExerciseSeconds=0)
    day = {'exercises': [paired]}
    assert session_work(day)['prescribedActiveSecondsRange'] is None
    assert prescribed_time_bounds([day]) is None
    assert session_work(day)['repRangeIncludingBothSides'] == [32, 40]
    paired.update(repDurationSeconds=3)
    assert session_work(day)['prescribedActiveSecondsRange'] == [96, 120]
    paired.update(targetSetPrescriptions=[{'reps': 9}, {'reps': 8}])
    assert session_work(day)['prescribedActiveSecondsRange'] == [102, 102]
    assert prescribed_time_bounds([day]) == [[192, 192]]
    day['supersetModes'] = [{'superset': 'timed', 'timeCapSeconds': 180}]
    assert drafting.session_recovery_seconds(day) is None
    assert session_work(day)['prescribedActiveSecondsRange'] is None


@pytest.mark.parametrize('reverse', [False, True])
def test_weekly_ranking_respects_approved_dose_before_faster_work(reverse):
    from workout_generator_pkg.weekly_refinement import select_weekly_tradeoff

    def option(gap, rest):
        days = [{'exercises': [dict(definition_id='LIBRARY_0', numWorkSets=2,
            restBetweenSetsSeconds=rest, restAfterExerciseSeconds=0)]}]
        return {'submittedDraft': {'workouts': days}, 'jointCandidateComparison': {
            'objectiveCosts': {'candidate': {'volume_target': gap, 'workload_economy': 2}}}}

    faster, closer = option(2, 60), option(1, 90)
    options = [('replacement', faster), ('set_transfer', closer)]
    if reverse:
        options.reverse()
    result = select_weekly_tradeoff(options, {'objectiveOrder': ['volume_target', 'workload_economy']}, {})
    assert result is closer


def test_fixed_dose_placement_splits_heavy_pulls_without_changing_prescriptions():
    from ortools.sat.python import cp_model
    from workout_generator_pkg.weekly_frontier import _place_prescriptions

    model = cp_model.CpModel()
    days = [{'timesCompletedInAWeek': 1}] * 2
    doses = [3, 2, 3, 2, 2, 3]
    muscles = ['BACK_UPPER_BACK', 'BACK_UPPER_BACK', 'FRONT_CHEST', 'FRONT_QUADRICEPS',
               'FRONT_ABS', 'BACK_CALVES']
    definitions = {ref: {'exerciseCategory': 'HEAVY_COMPOUND' if ref < 4 else 'ISOLATION',
                         'muscleGroups': [muscle]} for ref, muscle in enumerate(muscles)}
    items, counts, present = {}, {}, {}
    for i in range(2):
        for ref in definitions:
            items[i, ref] = dict(definition_id=ref, satisfiesCoverage=[], restBetweenSetsSeconds=90)
            present[i, ref] = model.new_bool_var('')
            counts[i, ref] = model.new_int_var(0, 3, '')
            model.add(counts[i, ref] >= present[i, ref])
            model.add(counts[i, ref] <= 3 * present[i, ref])
        model.add(sum(present[i, ref] for ref in definitions) == 3)
    initial = model.clone()
    for (i, ref), count in counts.items():
        initial.add(count == (doses[ref] if ref // 3 == i else 0))
    seed = cp_model.CpSolver()
    assert seed.solve(initial) == cp_model.OPTIMAL
    policy = {'objectiveOrder': ['session_heavy_set_balance', 'execution_order'],
              'orderingPreferences': {'protectionOrder': ['heavy_direct']}}
    result = _place_prescriptions(cp_model, model, seed, days, items, counts, present,
                                  policy, definitions, sum(doses), ())
    for ref, dose in enumerate(doses):
        assert sorted(result.value(counts[i, ref]) for i in range(2)) == [0, dose]
    for i in range(2):
        assert sum(result.value(counts[i, ref]) for ref in range(4)) == 5
        assert sum(result.value(present[i, ref]) for ref in (0, 1)) == 1


def test_joint_weekly_search_and_exact_multi_option_approval(monkeypatch):
    from workout_generator_pkg import recipe_contracts
    from workout_generator_pkg.planning_decisions import propose_decisions
    from workout_generator_pkg.repair_execution import resolved_programming_selection
    from workout_generator_pkg.user_interaction import pending_question, answer_question, answered_programming_decision
    from test_workout_generator_session_repetition import repetition_case
    from test_workout_generator_planning_tools import requirement_messages

    equipment, record, draft, context = repetition_case(monkeypatch)
    definitions = equipment['exerciseDefinitions']
    definitions[0].update(muscleGroups=['FRONT_CHEST'])
    definitions.extend([dict(definitions[0], id='c', name='Core', muscleGroups=['FRONT_ABS']),
        dict(definitions[0], id='d', name='Legs', muscleGroups=['FRONT_QUADRICEPS'])])
    library = recipe_contracts.library_definitions_by_reference(equipment)
    context.update(libraryFingerprint=library_fingerprint(equipment), setupDefinitions=library,
        qualifiedRoleEvidence={ref: [] for ref in library})
    policy = record['requirements']
    policy.update(sessionsPerWeek=3, requiredCoverage=[], objectiveOrder=['volume_target', 'workload_economy'],
        objectiveTiers=[])
    policy['auditTargets']['weeklyEffectiveSets'] = {
        muscle: {'minimum': 0, 'maximum': None, 'preferredMinimum': target, 'preferredMaximum': 12}
        for muscle, target in [('chest', 5), ('calves', 6), ('abs', 4), ('quads', 2)]}
    day = draft['workouts'][0]
    def exercise(ref, count):
        return dict(day['exercises'][0], definition_id=f'LIBRARY_{ref}', satisfiesCoverage=[],
            numWorkSets=count, restBetweenSetsSeconds=120 if ref == 3 else 60)
    draft['workouts'] = [dict(day, name=f'Day {i}', trainingDays=[i * 2],
        exercises=[exercise(i, 3 if i == 2 else 2), exercise(3, 3)]) for i in range(3)]
    prepared = {'semanticSelection': {'mode': 'selected_menu', 'definitionIds': ['a', 'b', 'c', 'd'], 'fixedWorkouts': []}}
    messages = requirement_messages(record)
    result = drafting._fresh_semantic_menu_tradeoff(draft, {'feasible': True}, prepared, record,
        equipment, messages, None, {}, True)
    comparison = result['jointCandidateComparison']
    artifacts = comparison['programmingArtifacts']
    assert {'baseline', 'balanced', 'compact'} <= artifacts.keys()
    compact = artifacts['compact']
    assert compact['audit']['weeklyWorkingSets'] < artifacts['baseline']['audit']['weeklyWorkingSets']
    assert all(compact['audit']['weeklyVolume'][key]['direct'] > 2 for key in ('chest', 'calves'))
    assert compact['audit']['weeklyVolume']['quads']['effective'] >= 2
    assert compact['audit']['errors'] == []
    store(messages, 'draft_workout_sessions', {}, result, 'choices')
    question = pending_question(messages)
    option = next(i for i, choice in enumerate(result['programmingDecisionChoices'].values(), 1)
        if choice['selection'] == 'compact')
    messages.append({'role': 'user', 'content': answer_question(question, str(option)),
        'userInteraction': {'question': question, 'input': str(option)}})
    answer = answered_programming_decision(messages, equipment)
    proposal = propose_decisions(answer, messages, equipment)
    store(messages, 'record_planning_decisions', {}, {'passed': True, 'decisionReview': {'passed': True},
        'decisions': proposal['decisions']}, 'choice')
    assert resolved_programming_selection(messages, result, comparison)['selection'] == 'compact'
    modified = copy.deepcopy(comparison)
    modified['programmingArtifacts']['compact']['submittedDraft']['workouts'][0]['exercises'][0]['numWorkSets'] += 1
    assert resolved_programming_selection(messages, result, modified) is None
    modified = copy.deepcopy(comparison)
    modified['weeklyComparisons']['compact']['programmingTradeoff']['volumeChanges'] = []
    assert resolved_programming_selection(messages, result, modified) is None


def test_practical_week_crosses_menus_only_as_audited_choice(monkeypatch):
    from test_workout_generator_session_repetition import repetition_case
    from test_workout_generator_planning_tools import requirement_messages

    equipment, record, draft, _ = repetition_case(monkeypatch)
    policy = record['requirements']
    policy.update(sessionsPerWeek=3, objectiveOrder=['goal_tier_0', 'workload_economy'],
        objectiveTiers=[[{'metric': 'weekly_volume:calves', 'target': 0, 'scale': 5},
            {'metric': 'coverage:calves', 'target': -4, 'scale': 4}]])
    day = draft['workouts'][0]
    messages = requirement_messages(record)
    def menu(index):
        item = dict(day['exercises'][index], numWorkSets=2, restBetweenSetsSeconds=60,
                    restAfterExerciseSeconds=0)
        submission = dict(draft, workouts=[dict(day, name=f'Day {i}', trainingDays=[i * 2],
            exercises=[item.copy()]) for i in range(3)])
        selection = {'mode': 'selected_menu', 'definitionIds': [equipment['exerciseDefinitions'][index]['id']],
            'fixedWorkouts': []}
        return drafting._audit_fresh_menu({'proposedSubmission': submission}, {'semanticSelection': selection},
            record, equipment, messages, None, True)
    baseline, other = menu(0), menu(1)
    prepared = {'semanticSelection': baseline['semanticSelection']}
    pair = drafting._compare_fresh_menus(baseline, other, prepared, record, equipment, messages, None, {})
    result = drafting._practical_menu_choice(baseline, pair, prepared, record, equipment, messages, None, {}, True)
    assert result['programmingDecisionChoices']
    assert result['jointCandidateComparison']['decision'] == 'requires_programming_decision'
    assert not result['audit']['errors']
    assert len(result['semanticSelection']['definitionIds']) == 2
    assert len(baseline['semanticSelection']['definitionIds']) == 1
