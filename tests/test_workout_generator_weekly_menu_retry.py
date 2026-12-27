import copy

import pytest

from workout_generator_pkg import interactive_shell as shell, session_drafting
from test_workout_generator_weekly_shortlist import shortlist_case, store_preparation


def rejected_week():
    equipment, messages, args = shortlist_case()
    args.update(selectionMode='selected_menu', definition_ids=['LIBRARY_1', 'LIBRARY_2'])
    failure = {'preparationArguments': args, 'errors': [{'code': 'infeasible_set_allocation'}]}
    store_preparation(messages, args, failure)
    task = session_drafting.preparation_repair_task(messages, equipment)
    task['allowedDefinitionIds'] = ['LIBRARY_0', 'LIBRARY_1', 'LIBRARY_2', 'LIBRARY_3']
    state = {'requirementsApproved': True, 'preparationRepairTask': task,
             'preparationSelectionOptions': {'admissibleDefinitionIds': ['LIBRARY_0', 'LIBRARY_1', 'LIBRARY_2']}}
    screens = {args['requirementsId']: [{'definition_ids': refs} for refs in (
        ['LIBRARY_2', 'LIBRARY_1'], ['LIBRARY_3'], ['LIBRARY_0'])]}
    return equipment, messages, state, screens


def retry(equipment, messages, state, screens):
    tools = shell._preparation_repair_tools(state['preparationRepairTask'])
    return shell._weekly_menu_retry(state, messages, tools, equipment, None, screens)


def test_rejected_week_rechecks_next_eligible_menu_through_live_patch_contract():
    equipment, messages, state, screens = rejected_week()
    original = copy.deepcopy((messages, state, screens))
    args, pause = retry(equipment, messages, state, screens)
    assert not pause
    assert args == {'selectionMode': 'selected_menu', 'definition_ids': ['LIBRARY_0'],
                    'basePreparationId': state['preparationRepairTask']['basePreparationId']}
    assert original == (messages, state, screens)
    prepared = session_drafting.prepare_workout_sessions(args, messages, equipment)
    assert prepared['requirementsId'] == next(iter(screens))
    assert len(prepared['sessions']) == 3 and not prepared.get('errors')
    assert 'planIndex' not in prepared and 'preview' not in prepared


def test_rejected_week_stops_repair_cycle_without_repeating_an_older_menu():
    equipment, messages, state, screens = rejected_week()
    task = state['preparationRepairTask']
    task['arguments']['definition_ids'] = ['LIBRARY_0']
    correction = {'basePreparationId': task['basePreparationId'], 'definition_ids': ['LIBRARY_0'],
                  'selectionMode': 'selected_menu'}
    store_preparation(messages, correction, {'errors': task['errors']})
    args, pause = retry(equipment, messages, state, screens)
    assert args is None and 'infeasible' in pause
    messages.append({'role': 'user', 'content': '/continue'})
    assert retry(equipment, messages, state, screens) == (None, None)


@pytest.mark.parametrize('change', [
    {'baseDraftId': 'DRAFT_1'}, {'requirementsId': 'other'},
    {'alternative_definition_ids': ['LIBRARY_0']}, {'sessions': []},
])
def test_retry_preserves_other_authorities(change):
    equipment, messages, state, screens = rejected_week()
    state['preparationRepairTask']['arguments'].update(change)
    assert retry(equipment, messages, state, screens) == (None, None)


def test_retry_never_bypasses_a_personal_capability_question():
    equipment, messages, state, screens = rejected_week()
    state['preparationRepairTask']['errors'][0]['action'] = 'clarify'
    assert retry(equipment, messages, state, screens) == (None, None)


def test_weekly_retry_rechecks_current_history_for_both_menu_and_patch():
    from types import SimpleNamespace
    from workout_generator_pkg.planning_tools import PlanningInputError

    equipment, messages, args = shortlist_case()
    # Remove the fixture's explicit capability decision. Only history can resolve this setup.
    messages = messages[:next(i for i, m in enumerate(messages) if m.get('content') == 'CONFIRM REQUIREMENTS') + 1]
    args.update(selectionMode='selected_menu', definition_ids=['LIBRARY_1'])
    store_preparation(messages, args, {'preparationArguments': args, 'errors': [{'code': 'infeasible_set_allocation'}]})
    history = SimpleNamespace(fingerprint='current', evidence=lambda query, equipment: {
        'exercises': [{'reference': ref, 'loadSuitabilityConcerns': []} for ref in query['definition_ids']]})
    task = session_drafting.preparation_repair_task(messages, equipment, history)
    assert task['allowedDefinitionIds'] == ['LIBRARY_0']
    patch = {'basePreparationId': task['basePreparationId'], 'selectionMode': 'selected_menu',
             'definition_ids': ['LIBRARY_0']}
    assert session_drafting.resolve_preparation_patch(patch, messages, equipment, history)['definition_ids'] == ['LIBRARY_0']
    for unresolved in (None, SimpleNamespace(evidence=lambda *_: {'exercises': [{'reference': 'LIBRARY_0',
            'loadSuitabilityConcerns': [{'code': 'recorded_load_exceeds_current_capacity'}]}]})):
        assert session_drafting.preparation_repair_task(messages, equipment, unresolved)['allowedDefinitionIds'] == []
        with pytest.raises(PlanningInputError):
            session_drafting.resolve_preparation_patch(patch, messages, equipment, unresolved)
