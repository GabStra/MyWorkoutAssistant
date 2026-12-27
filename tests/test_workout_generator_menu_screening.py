import copy
import json

import pytest

from workout_generator_pkg.menu_screening import screen_menus
from workout_generator_pkg.planner_context import compact_planner_request, request_planning_state


def selection():
    def row(pattern, muscle, experience=0, **extra):
        return {'exerciseType': 'WEIGHT', 'name': pattern, 'creditsPerWorkingSet': {
            muscle: {'direct': 1, 'indirect': 0}, **extra},
            'planningProfile': {'review': 'independent_pass', 'inferredOnly': {'patterns': [pattern]}},
            'trainingEvidence': {'status': 'comparable_records' if experience else 'no_comparable_records',
                                 'totalSessions': experience}}

    candidates = {'LIBRARY_0': row('press', 'chest', 10), 'LIBRARY_1': row('row', 'back', 5),
                  'LIBRARY_2': row('press', 'chest'),
                  'LIBRARY_3': row('pull', 'back', 0, chest={'direct': 1, 'indirect': 0}),
                  'LIBRARY_4': row('excluded', 'back', 100, chest={'direct': 1, 'indirect': 0})}
    return {'requirementsApproved': True, 'constructionTask': {'stage': 'choose_movements'},
            'candidateRetrieval': {'semanticCoverage': 'unqualified'},
            'preparationSelectionOptions': {'admissibleDefinitionIds': list(candidates)[:4]},
            'exerciseCandidates': candidates,
            'requirements': {'sessionsPerWeek': 3, 'objectiveOrder': ['workload_economy'],
                'executionRules': [{'kind': 'workSets', 'coverageKey': None, 'minimumSets': 2, 'maximumSets': 3}],
                'auditTargets': {'weeklyEffectiveSets': {'chest': {'minimum': 7, 'maximum': 7},
                                                         'back': {'minimum': 4, 'maximum': 4}}}}}


def test_precommit_compares_familiar_and_economical_menus_without_changing_eligibility():
    state = selection()
    messages = [{'role': 'system', 'content': 'Current planning state\n' + json.dumps(state)}]
    original = copy.deepcopy(messages)
    wire = request_planning_state(compact_planner_request(messages))
    assert messages == original
    assert wire['preparationSelectionOptions'] == state['preparationSelectionOptions']
    assert wire['exerciseCandidates'].keys() == state['exerciseCandidates'].keys()
    assert wire['exerciseCandidates']['LIBRARY_0'] == state['exerciseCandidates']['LIBRARY_0']
    assert [(row['definition_ids'], row['workingSets']) for row in wire['menuComparison']['options']] == [
        (['LIBRARY_0', 'LIBRARY_1'], 11), (['LIBRARY_0', 'LIBRARY_3'], 7)]
    assert wire['menuComparison']['options'][1]['familiar'] == ['LIBRARY_0']
    familiar, cheaper = wire['menuComparison']['options']
    assert 'sharedDirectSets' not in familiar
    assert cheaper['sharedDirectSets'] == {'LIBRARY_3': {'sets': 4, 'targets': ['back', 'chest']}}
    assert cheaper['directSets'] == familiar['directSets'] == {'chest': 7, 'back': 4}


def test_secondary_credit_alone_does_not_create_direct_work_or_imply_infeasibility():
    state = selection()
    state['preparationSelectionOptions']['admissibleDefinitionIds'] = ['LIBRARY_3']
    state['exerciseCandidates']['LIBRARY_3']['creditsPerWorkingSet']['back'] = {'direct': 0, 'indirect': 0.5}
    state['requirements']['auditTargets']['weeklyEffectiveSets']['back'] = {'minimum': 3, 'maximum': 4}
    assert screen_menus(state) == []


@pytest.mark.parametrize('objective', ['setup_economy', 'session_heavy_set_balance', 'session_heavy_exercise_balance'])
def test_economy_first_screen_keeps_setup_and_balance_priorities_for_the_final_solve(objective):
    state = selection()
    state['requirements']['objectiveOrder'].extend([objective, 'session_set_balance'])
    for row in state['exerciseCandidates'].values():
        row.update(equipmentName='Barbell', accessoryNames=['Rack'])
    state['exerciseCandidates']['LIBRARY_1']['accessoryNames'] = ['Rack', 'Bench']
    messages = [{'role': 'system', 'content': 'Current planning state\n' + json.dumps(state)}]
    wire = request_planning_state(compact_planner_request(messages))
    assert wire['requirements'] == state['requirements']
    assert wire['preparationSelectionOptions'] == state['preparationSelectionOptions']
    assert {tuple(m['definition_ids']): m['distinctEquipmentSetups']
            for m in wire['menuComparison']['options']} == {
                ('LIBRARY_0', 'LIBRARY_1'): 2, ('LIBRARY_0', 'LIBRARY_3'): 1}


def test_compact_pool_keeps_a_familiar_accessory_without_inferred_patterns():
    state = selection()
    rows = state['exerciseCandidates']
    rows['LIBRARY_1']['creditsPerWorkingSet'] = {'calves': {'direct': 1, 'indirect': 0}}
    rows['LIBRARY_1']['planningProfile']['inferredOnly'].pop('patterns')
    targets = state['requirements']['auditTargets']['weeklyEffectiveSets']
    targets['calves'] = targets['back']
    targets['back'] = targets['chest']
    options = screen_menus(state)
    assert [m['definition_ids'] for m in options] == [['LIBRARY_1', 'LIBRARY_3']]
    assert options[0]['directSets'] == {'chest': 7, 'back': 7, 'calves': 4}
    assert options[0]['familiar'] == ['LIBRARY_1']
    rows['LIBRARY_3']['trainingEvidence']['loadSuitabilityConcerns'] = ['unavailable load']
    assert screen_menus(state) == []


@pytest.mark.parametrize('change', [
    {'exerciseSelection': {'requiredNames': ['press']}},
    {'preferenceResolution': 'explicit_tradeoffs'},
    {'objectiveOrder': ['session_set_balance', 'workload_economy']},
    {'requiredCoverage': [{'key': 'squat'}]},
])
def test_preserves_other_selection_contracts(change):
    state = selection()
    state['requirements'].update(change)
    assert screen_menus(state) == []


def test_projection_compares_setup_and_support_without_turning_hints_into_facts():
    state = selection()
    for ref, accessories in [('LIBRARY_0', ['Bench']), ('LIBRARY_1', ['Rack'])]:
        state['exerciseCandidates'][ref].update(equipmentName='Barbell', accessoryNames=accessories,
            reviewedExecution={'supportingMuscles': ['abs']})
        state['exerciseCandidates'][ref]['planningProfile']['inferredOnly']['stabilizers'] = ['grip']
    messages = [{'role': 'system', 'content': 'Current planning state\n' + json.dumps(state)}]
    wire = request_planning_state(compact_planner_request(messages))
    menu = wire['menuComparison']['options'][0]
    assert menu['differentAccessorySetups'] == {'Barbell': 2}
    assert menu['repeatedReviewedSupport'] == {'abs': 2}
    assert menu['repeatedProfileHints'] == ['grip']
    assert menu['directSets'] == {'chest': 7, 'back': 4}


def test_menu_labels_expand_before_standard_validation_and_preserve_custom_choices():
    from types import SimpleNamespace
    from jsonschema import validate
    from workout_generator_pkg.api_client import _strict_wire_schema
    from workout_generator_pkg.menu_screening import menu_choice_tools, expand_menu_choices
    from workout_generator_pkg.session_drafting import PREPARE_WORKOUT_SESSIONS_TOOL

    state = selection()
    tool = copy.deepcopy(PREPARE_WORKOUT_SESSIONS_TOOL)
    schema = tool['function']['parameters']
    schema['properties'].pop('alternative_definition_ids', None)
    schema['properties']['definition_ids']['items']['enum'] = state['preparationSelectionOptions']['admissibleDefinitionIds']
    messages = [{'role': 'system', 'content': 'Current planning state\n' + json.dumps(state)}]
    comparison = request_planning_state(compact_planner_request(messages))['menuComparison']
    tools, choices = menu_choice_tools([tool], comparison)
    assert choices['MENU_0'] == ['LIBRARY_0', 'LIBRARY_1']
    wire = _strict_wire_schema(tools[0]['function']['parameters'])
    for value in ('MENU_0', ['LIBRARY_1', 'LIBRARY_2']):
        args = {'definition_ids': value, 'selectionMode': 'selected_menu'}
        validate(args, wire)
        call = SimpleNamespace(function=SimpleNamespace(name='prepare_workout_sessions', arguments=json.dumps(args)))
        expand_menu_choices([call], choices)
        expanded = json.loads(call.function.arguments)
        validate(expanded, schema)
        assert expanded['definition_ids'] == (choices[value] if isinstance(value, str) else value)
    schema['properties']['definition_ids']['items']['enum'] = ['LIBRARY_0']
    assert menu_choice_tools([tool], comparison) == ([tool], {})


@pytest.mark.parametrize('sessions', [0, 3])
def test_same_action_substitution_compares_whole_menu_before_history_tiebreak(sessions):
    state = selection()
    rows = state['exerciseCandidates']
    state['preparationSelectionOptions']['admissibleDefinitionIds'] = list(rows)[:3]
    for ref, accessories in [('LIBRARY_0', ['Rack']), ('LIBRARY_1', ['Bench']), ('LIBRARY_2', ['Bench'])]:
        row = rows[ref]
        row.update(equipmentName='Barbell', accessoryNames=accessories)
        row['planningProfile']['inferredOnly']['demands'] = ['unsupported_trunk']
        row['reviewedExecution'] = {'supportingMuscles': ['abs'] if ref != 'LIBRARY_2' else ['grip']}
    rows['LIBRARY_2']['programmingDemandFacts'] = {'unsupported_trunk': {'status': 'absent'}}
    if sessions:
        rows['LIBRARY_2']['trainingEvidence'] = {'status': 'comparable_records', 'totalSessions': sessions}
    messages = [{'role': 'system', 'content': 'Current planning state\n' + json.dumps(state)}]
    wire = request_planning_state(compact_planner_request(messages))
    better, original = wire['menuComparison']['options']
    assert better['definition_ids'] == ['LIBRARY_1', 'LIBRARY_2']
    assert better['familiar'] == (['LIBRARY_1', 'LIBRARY_2'] if sessions else ['LIBRARY_1'])
    assert better['repeatedDemands'] == better['differentAccessorySetups'] == {}
    assert original['repeatedDemands'] == {'unsupported_trunk': 2}
    assert original['differentAccessorySetups'] == {'Barbell': 2}
    assert original['directSets'] == better['directSets'] == {'chest': 7, 'back': 4}
    assert wire['preparationSelectionOptions'] == state['preparationSelectionOptions']

    rows['LIBRARY_2']['trainingEvidence']['loadSuitabilityConcerns'] = ['unavailable load']
    assert [m['definition_ids'] for m in screen_menus(state)] == [['LIBRARY_0', 'LIBRARY_1']]


def test_complete_menu_retains_clarification_and_custom_ids_without_redundant_search():
    from workout_generator_pkg.menu_screening import menu_choice_tools, project_menu_comparison
    from workout_generator_pkg.session_drafting import PREPARE_WORKOUT_SESSIONS_TOOL
    from workout_generator_pkg.user_interaction import ASK_USER_TOOL

    state = selection()
    state['candidateRetrieval']['equipmentAndRestrictions'] = 'passed'
    prepare = copy.deepcopy(PREPARE_WORKOUT_SESSIONS_TOOL)
    fields = prepare['function']['parameters']['properties']
    fields.pop('alternative_definition_ids', None)
    allowed = state['preparationSelectionOptions']['admissibleDefinitionIds']
    fields['definition_ids']['items']['enum'] = allowed
    search = {'function': {'name': 'search_exercise_library'}}
    tools = [prepare, ASK_USER_TOOL, search]
    project_menu_comparison(state)
    assert search in menu_choice_tools(tools, state['menuComparison'])[0]
    state['exerciseCandidates'].pop('LIBRARY_4')
    project_menu_comparison(state)
    projected, choices = menu_choice_tools(tools, state['menuComparison'])
    assert choices and [x['function']['name'] for x in projected] == ['prepare_workout_sessions', 'ask_user']
    custom = projected[0]['function']['parameters']['properties']['definition_ids']['anyOf'][1]
    assert custom['items']['enum'] == allowed


def test_untried_heavy_duplicate_is_not_promoted_over_a_complete_familiar_menu():
    state = selection()
    rows = state['exerciseCandidates']
    compound = rows['LIBRARY_3']
    compound['exerciseCategory'] = 'HEAVY_COMPOUND'
    compound['planningProfile']['inferredOnly']['patterns'] = ['press', 'pull']
    assert [m['definition_ids'] for m in screen_menus(state)] == [['LIBRARY_0', 'LIBRARY_1']]
    assert 'LIBRARY_3' in state['preparationSelectionOptions']['admissibleDefinitionIds']
    # Preserve the screen when the familiar-only option cannot meet the weekly targets.
    state['preparationSelectionOptions']['admissibleDefinitionIds'].remove('LIBRARY_1')
    assert [m['definition_ids'] for m in screen_menus(state)] == [['LIBRARY_0', 'LIBRARY_3']]


def test_direct_role_screens_keep_approved_dose_distinct_from_effective_credit():
    state = selection()
    rows = state['exerciseCandidates']
    state['preparationSelectionOptions']['admissibleDefinitionIds'] = ['LIBRARY_0', 'LIBRARY_1']
    rows['LIBRARY_0']['creditsPerWorkingSet']['back'] = {'direct': 0, 'indirect': 0.5}
    policy = state['requirements']
    policy['auditTargets']['weeklyEffectiveSets']['back'] = {'minimum': 5, 'maximum': 10}
    policy['requiredCoverage'] = [{'key': 'back', 'scope': 'weekly', 'intent': 'inclusion'}]
    assert screen_menus(state)[0]['directSets']['back'] == 2
    policy['requiredCoverage'][0]['minimumWeeklySets'] = 5
    assert screen_menus(state)[0]['directSets']['back'] == 5
    policy['requiredCoverage'][0]['scope'] = 'eachSession'
    assert screen_menus(state)[0]['directSets']['back'] == 6
    policy['auditTargets']['weeklyEffectiveSets']['back']['maximum'] = 9
    assert screen_menus(state) == []


@pytest.mark.parametrize('role', [
    {'key': 'back', 'scope': 'weekly', 'minimumSessions': 2},
    {'key': 'back', 'scope': 'weekly', 'intent': 'development'},
    {'key': 'vertical_pull', 'scope': 'weekly'},
    {'key': 'latissimus_dorsi', 'scope': 'eachSession'},
])
def test_unqualified_roles_keep_the_existing_semantic_selection_path(role):
    state = selection()
    state['requirements']['requiredCoverage'] = [role]
    assert screen_menus(state) == []


def test_complementary_pulls_match_workload_and_respect_eligibility_and_history():
    state = selection()
    rows = state['exerciseCandidates']
    vertical = rows['LIBRARY_3']
    vertical['planningProfile']['inferredOnly']['patterns'] = ['vertical_pull']
    vertical['creditsPerWorkingSet'].pop('chest')
    before = copy.deepcopy(state)
    menus = screen_menus(state)
    assert state == before
    matched = next(m for m in menus if m.get('complementaryPullPatterns'))
    assert matched['definition_ids'] == ['LIBRARY_0', 'LIBRARY_1', 'LIBRARY_3']
    assert matched['workingSets'] == 11 and matched['directSets'] == {'chest': 7, 'back': 4}
    assert matched['familiar'] == ['LIBRARY_0', 'LIBRARY_1']
    for change in ('excluded', 'ceiling', 'indirect', 'insufficient'):
        variant = copy.deepcopy(state)
        candidate = variant['exerciseCandidates']['LIBRARY_3']
        if change == 'excluded':
            variant['preparationSelectionOptions']['admissibleDefinitionIds'].remove('LIBRARY_3')
        elif change == 'ceiling':
            candidate['trainingEvidence']['relatedCeilingRisk'] = True
        elif change == 'indirect':
            candidate['creditsPerWorkingSet']['back'] = {'direct': 0, 'indirect': 0.5}
        else:
            variant['requirements']['auditTargets']['weeklyEffectiveSets']['back'] = {'minimum': 3, 'maximum': 3}
        assert not any(m.get('complementaryPullPatterns') for m in screen_menus(variant))


def test_shared_credit_shortcut_does_not_displace_established_menu_or_restrict_eligibility():
    state = selection()
    rows = state['exerciseCandidates']
    # The supported pool can replace a familiar pair with an unfamiliar
    # multi-target movement and also requires a new arm exercise.
    rows['LIBRARY_2']['creditsPerWorkingSet'] = {'biceps': {'direct': 1, 'indirect': 0}}
    rows['LIBRARY_2']['planningProfile']['inferredOnly']['patterns'] = ['flexion']
    rows['LIBRARY_4'] = copy.deepcopy(rows['LIBRARY_2'])
    rows['LIBRARY_4']['planningProfile']['inferredOnly']['support'] = 'unsupported'
    rows['LIBRARY_4']['trainingEvidence'] = {'status': 'comparable_records', 'totalSessions': 10}
    state['preparationSelectionOptions']['admissibleDefinitionIds'].append('LIBRARY_4')
    targets = state['requirements']['auditTargets']['weeklyEffectiveSets']
    targets['biceps'] = {'minimum': 4, 'maximum': 4}
    original = copy.deepcopy(state)
    menus = screen_menus(state)
    assert menus and all(len(set(m['definition_ids']) - set(m['familiar'])) < 2 for m in menus)
    assert state == original
    state['preparationSelectionOptions']['admissibleDefinitionIds'].remove('LIBRARY_4')
    assert any({'LIBRARY_2', 'LIBRARY_3'} <= set(m['definition_ids']) for m in screen_menus(state))


def test_regional_comparison_preserves_shoulders_cap_and_needs_direct_evidence():
    state = selection()
    rows = state['exerciseCandidates']
    targets = state['requirements']['auditTargets']['weeklyEffectiveSets']
    targets['chest'] = {'minimum': 6, 'maximum': 6}
    targets['shoulders'] = {'minimum': 4, 'maximum': 6}
    rows['LIBRARY_0']['creditsPerWorkingSet']['shoulders'] = {'direct': 0, 'indirect': 0.5}
    for ref, region in [('LIBRARY_2', 'deltoid_lateral'), ('LIBRARY_3', 'deltoid_posterior')]:
        rows[ref]['trainingEvidence'] = {'status': 'comparable_records', 'totalSessions': 3}
        rows[ref]['planningProfile']['inferredOnly']['patterns'] = ['isolation']
        rows[ref]['creditsPerWorkingSet'] = {k: {'direct': 1, 'indirect': 0} for k in ('shoulders', region)}
    # Six presses plus two sets for each region would exceed the cap.
    assert not any(m.get('regionalComparison') for m in screen_menus(state))
    relief = rows['LIBRARY_4']
    relief['exerciseType'] = 'WEIGHT'
    relief['creditsPerWorkingSet'] = {'chest': {'direct': 1, 'indirect': 0}}
    relief['trainingEvidence'] = {'status': 'no_comparable_records'}
    state['preparationSelectionOptions']['admissibleDefinitionIds'].append('LIBRARY_4')
    saved = copy.deepcopy(state)
    menus = screen_menus(state)
    assert state == saved
    option = next(m for m in menus if m.get('regionalComparison'))
    assert option['directDeltSets'] == {'deltoid_lateral': 2, 'deltoid_posterior': 2}
    assert option['workingSets'] == 14 and len(option['definition_ids']) == 5
    assert 'sharedDirectSets' not in option
    assert option['indirectSets']['shoulders'] + option['directSets']['shoulders'] <= 6
    assert any(m['workingSets'] == 12 for m in menus)
    for reason in ('ceiling', 'excluded', 'indirect', 'setup'):
        variant = copy.deepcopy(state)
        if reason == 'ceiling':
            variant['exerciseCandidates']['LIBRARY_4']['trainingEvidence']['relatedCeilingRisk'] = True
        elif reason == 'excluded':
            variant['preparationSelectionOptions']['admissibleDefinitionIds'].remove('LIBRARY_4')
        elif reason == 'setup':
            variant['requirements']['objectiveOrder'].append('setup_economy')
        else:
            variant['exerciseCandidates']['LIBRARY_3']['creditsPerWorkingSet']['deltoid_posterior'] = {
                'direct': 0, 'indirect': 0.5}
        assert not any(m.get('regionalComparison') for m in screen_menus(variant))


def test_anterior_and_posterior_do_not_imply_lateral_coverage_or_shared_targets():
    from workout_generator_pkg.menu_screening import _probe

    state = selection()
    policy = state['requirements']
    policy['auditTargets']['weeklyEffectiveSets'] = {
        'shoulders': {'minimum': 6, 'maximum': 6},
        'deltoid_anterior': {'minimum': 2, 'maximum': 3}}
    pool = {ref: state['exerciseCandidates'][ref] for ref in ('LIBRARY_0', 'LIBRARY_1')}
    for row, region in zip(pool.values(), ('deltoid_anterior', 'deltoid_posterior')):
        row['creditsPerWorkingSet'] = {key: {'direct': 1, 'indirect': 0} for key in ('shoulders', region)}
    option = _probe(pool, policy, require_members=True)
    assert 'sharedDirectSets' not in option
    assert set(option['directDeltSets']) == {'deltoid_anterior', 'deltoid_posterior'}
    assert sum(option['directDeltSets'].values()) == option['workingSets'] == 6


def test_equal_audit_totals_prefer_direct_work_on_weakest_target():
    from workout_generator_pkg.menu_screening import _rank_direct_coverage

    # Both menus reach 8 chest and 4 arm credits. More total direct sets on
    # the first menu must not disguise that half its arm target is indirect.
    weekly = {'chest': {'minimum': 8}, 'biceps': {'minimum': 4}, 'back': {'minimum': 0}}
    weaker = dict(definition_ids=[], workingSets=10, directSets={'chest': 8, 'biceps': 2},
                  indirectSets={'biceps': 2})
    stronger = dict(definition_ids=[], workingSets=11, directSets={'chest': 6, 'biceps': 3},
                    indirectSets={'chest': 2, 'biceps': 1})
    menus = [weaker, stronger]
    _rank_direct_coverage(menus, {}, weekly)
    assert menus[0] is stronger and stronger['extraWorkingSets'] == 1
    assert stronger['indirectCreditNeeded'] == {'chest': 2, 'biceps': 1}
    assert weaker['indirectCreditNeeded'] == {'biceps': 2}


def test_rank_requires_direct_and_reviewed_pull_evidence_and_distinct_regions():
    from workout_generator_pkg.menu_screening import _rank_direct_coverage

    rows = selection()['exerciseCandidates']
    for ref in ('LIBRARY_2', 'LIBRARY_3', 'LIBRARY_4'):
        rows[ref]['planningProfile']['inferredOnly']['patterns'] = ['vertical_pull']
    rows['LIBRARY_2']['creditsPerWorkingSet']['back'] = {'direct': 0, 'indirect': .5}
    rows['LIBRARY_4']['planningProfile']['review'] = 'unreviewed'
    weekly = {'shoulders': {'minimum': 4}, 'back': {'minimum': 4}}

    def menu(other, regions):
        return dict(workingSets=8, definition_ids=['LIBRARY_1', other],
                    directSets={'shoulders': 4, 'back': 4}, directDeltSets=regions)

    both = {'deltoid_lateral': 2, 'deltoid_posterior': 2}
    unknown = menu('LIBRARY_4', both)
    supporting = menu('LIBRARY_2', both)
    one_region = menu('LIBRARY_3', {'deltoid_lateral': 4})
    varied = menu('LIBRARY_3', both)
    menus = [one_region, unknown, supporting, varied]
    _rank_direct_coverage(menus, rows, weekly)
    assert menus == [varied, unknown, supporting, one_region]
    assert varied['directPullPatterns'] == ['row', 'vertical_pull']
    assert unknown['directPullPatterns'] == supporting['directPullPatterns'] == ['row']


def test_recommendation_leaves_explicit_setup_priority_and_custom_selection_intact():
    from workout_generator_pkg.menu_screening import project_menu_comparison

    state = selection()
    saved = copy.deepcopy(state)
    project_menu_comparison(state)
    assert state['menuComparison']['recommendedMenuId'] == 'MENU_0'
    assert state['preparationSelectionOptions'] == saved['preparationSelectionOptions']
    saved['requirements']['objectiveOrder'].append('setup_economy')
    project_menu_comparison(saved)
    assert 'recommendedMenuId' not in saved['menuComparison']
    assert all('extraWorkingSets' not in m for m in saved['menuComparison']['options'])


def test_shared_sets_are_split_once_for_ranking_only():
    from workout_generator_pkg.menu_screening import _rank_direct_coverage

    weekly = {key: {'minimum': 6} for key in ('chest', 'back', 'triceps')}
    shared = dict(definition_ids=[], workingSets=12, directSets=dict.fromkeys(weekly, 6),
                  sharedDirectSets={'multi': {'sets': 3, 'targets': list(weekly)}})
    # Three shared sets give each target one comparison set plus three exclusive
    # sets. A 4/6 direct menu must tie it even with additional indirect credit.
    def exclusive(dose):
        return dict(definition_ids=[], workingSets=3 * dose, directSets=dict.fromkeys(weekly, dose),
                    indirectSets=dict.fromkeys(weekly, 6 - dose))

    better, tied, worse = map(exclusive, (5, 4, 3))
    for pair in ([shared, tied], [tied, shared]):
        menus = [worse, *pair, better]
        _rank_direct_coverage(menus, {}, weekly)
        assert menus == [better, *pair, worse]
    assert shared['directSets'] == dict.fromkeys(weekly, 6)
    assert shared['indirectCreditNeeded'] == {}
    assert tied['indirectCreditNeeded'] == dict.fromkeys(weekly, 2)
