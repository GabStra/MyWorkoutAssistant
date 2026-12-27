"""Model-free routing is reserved for unambiguous, already supplied choices."""
import copy
import json

import pytest

from workout_generator_pkg import interactive_shell as shell, planning_tools, session_drafting
from workout_generator_pkg.requirement_accounting import STRUCTURED_REQUIREMENTS_MARKER
from test_workout_generator_planning_tools import planning_case


def test_standalone_policy_keeps_source_numbers_and_needs_approval():
    equipment, policy, _, _ = planning_case()
    policy.pop('notes')
    source = STRUCTURED_REQUIREMENTS_MARKER + '\n' + json.dumps(policy)
    messages = [{'role': 'user', 'content': source}]
    args = shell._initial_structured_intake(messages)
    assert args == {}
    result = planning_tools.set_workout_requirements(args, messages, equipment)
    assert result['requirements']['auditTargets'] == policy['auditTargets']
    assert not planning_tools.requirements_approved(messages, result)
    assert not result.get('sourceReview')
    for extra in ('Also avoid overhead presses.\n' + source, source + '\nMake Wednesday easier.'):
        assert shell._initial_structured_intake([{'role': 'user', 'content': extra}]) is None
    assert shell._initial_structured_intake([{'role': 'user', 'content': 'No pressing.'}, *messages]) is None
    assert shell._initial_structured_intake([{**messages[0], 'imageAttachments': [{'id': 'image'}]}]) is None
    assert shell._initial_structured_intake([{'role': 'user', 'content': 'Three days a week.'}]) is None


@pytest.mark.parametrize('days', [1, 3])
def test_named_menu_requires_exact_current_eligible_set_and_approval(days):
    equipment, *_ = planning_case()
    second = {**equipment['exerciseDefinitions'][0], 'id': 'a', 'name': 'Squat'}
    equipment['exerciseDefinitions'].append(second)
    state = {'requirementsId': 'REQ', 'requirementsApproved': True,
             'requirements': {'exerciseSelection': {'requiredNames': ['Push-Up', 'Squat']}},
             'constructionTask': {'stage': 'choose_movements', 'action': 'create_first_session',
                                  'remainingWeeklySessions': days},
             'preparationSelectionOptions': {'admissibleDefinitionIds': ['LIBRARY_0', 'LIBRARY_1']}}
    tool = (session_drafting.prepare_workout_session_tool if days == 1
            else session_drafting.prepare_workout_sessions_tool)
    tools = [tool([], equipment, selection_options=state['preparationSelectionOptions'])]
    name, args = shell._required_menu(state, equipment, tools)
    assert name == tools[0]['function']['name']
    assert args['definition_ids'] == ['LIBRARY_0', 'LIBRARY_1']
    if days == 1:
        assert args['requirementsId'] == 'REQ' and args['baseDraftId'] is None
    else:
        assert args['selectionMode'] == 'selected_menu'
    assert shell._required_menu(state, equipment, []) is None
    for changes in ({'requirementsApproved': False}, {'currentDraftId': 'REVISION_1'},
                    {'planningDecisionNeeded': True}, {'newInstructionPending': True},
                    {'preparationSelectionOptions': {'admissibleDefinitionIds': ['LIBRARY_0']}},
                    {'preparationSelectionOptions': {**state['preparationSelectionOptions'],
                        'unresolvedConfigurations': {'LIBRARY_0': ['capability']}}},
                    {'requirements': {'exerciseSelection': {'requiredNames': ['Squat']}}},
                    {'requirements': {'exerciseSelection': {'requiredNames': ['Squat', 'Missing']}}}):
        assert shell._required_menu({**state, **changes}, equipment, tools) is None


def test_recipe_wire_reuses_only_identical_evidence_and_keeps_history_legend():
    facts = {'region': {'source': 'supplied evidence' * 8, 'effectiveSets': 0}}
    payload = {'historyFormat': {'fields': ['reps']}, 'history': {}, 'candidates': {
        'A': {'regionalMuscleFacts': facts}, 'B': {'regionalMuscleFacts': copy.deepcopy(facts)},
        'C': {'regionalMuscleFacts': {'region': {**facts['region'], 'effectiveSets': None}}}}}
    original = copy.deepcopy(payload)
    wire = session_drafting._prescription_request_payload(payload)
    assert payload == original and 'historyFormat' not in wire
    assert wire['candidates']['B']['regionalMuscleFacts'] == {'factsRef': 'candidates.A.regionalMuscleFacts'}
    assert wire['candidates']['C'] == payload['candidates']['C']
    payload['history']['A'] = {'sessions': []}
    assert session_drafting._prescription_request_payload(payload)['historyFormat'] == payload['historyFormat']


def test_direct_prescription_requires_fixed_rules_and_no_qualitative_or_historical_context():
    policy = {'sessionsPerWeek': 2, 'workingSetRIR': {'minimum': 1, 'maximum': 3},
              'executionRules': [
                  {'kind': 'workSets', 'coverageKey': None, 'minimumSets': 4, 'maximumSets': 4},
                  {'kind': 'rest', 'coverageKey': None, 'context': 'straightSets',
                   'minimumSeconds': 120, 'maximumSeconds': 120}]}
    payload = {'requirements': policy, 'history': {}, 'recipes': {'R': {'superset': None}},
               'candidates': {'A': {'exerciseType': 'WEIGHT'}}}
    sources = [{'role': 'user', 'messageIndex': 0,
                'content': STRUCTURED_REQUIREMENTS_MARKER + '\n' + json.dumps(policy)}]
    effort = session_drafting._prescription_effort
    assert effort(payload, sources) is None
    assert effort(payload, [*sources, {'role': 'user', 'content': 'Use a slower tempo'}]) == 'low'
    for change in ({'history': {'A': {'sessions': []}}}, {'recipes': {'R': {'superset': 'pair'}}},
                   {'candidates': {'A': {'exerciseType': 'BODY_WEIGHT'}}},
                   {'requirements': {**policy, 'workingSetRIR': None}},
                   {'requirements': {**policy, 'notes': 'Avoid grip fatigue.'}}):
        assert effort({**payload, **change}, sources) == 'low'
    policy['executionRules'][0]['maximumSets'] = 5
    assert effort(payload, sources) == 'low'


def test_straight_weight_wire_disallows_null_reps_per_set_overrides_and_altered_rest():
    from jsonschema import ValidationError, validate
    policy = {'workingSetRIR': {'minimum': 1, 'maximum': 2},
              'executionRules': [{'kind': 'rest', 'minimumSeconds': 120, 'maximumSeconds': 120}]}
    exercise = session_drafting._worker_response_schema(policy)['properties']['exercises']['items']
    full = {'type': 'object', 'properties': {'R': exercise}}
    wire = session_drafting._straight_weight_schema(full, policy)
    row = dict(definition_id='LIBRARY_0', minReps=8, maxReps=12, durationSeconds=None,
               restBetweenSetsSeconds=120, restAfterExerciseSeconds=60,
               superset=None, restAfterSupersetExerciseSeconds=0)
    validate({'R': row}, wire)
    validate({'R': row}, full)
    assert 'targetSetPrescriptions' in exercise['properties']
    for change in ({'minReps': None}, {'maxReps': None}, {'durationSeconds': 30},
                   {'targetSetPrescriptions': [{'reps': 8}]}, {'restBetweenSetsSeconds': 90}):
        with pytest.raises(ValidationError):
            validate({'R': {**row, **change}}, wire)
