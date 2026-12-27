import copy
import json
from types import SimpleNamespace

import pytest
from jsonschema import validate

from workout_generator_pkg.api_client import _strict_wire_schema
from workout_generator_pkg.menu_screening import menu_choice_tools, expand_menu_choices
from workout_generator_pkg.menu_tradeoffs import selection_review
from workout_generator_pkg.session_drafting import PREPARE_WORKOUT_SESSIONS_TOOL


def example():
    state = {'requirements': {'auditTargets': {'weeklyEffectiveSets': {'back': {'minimum': 6}}}},
             'preparationSelectionOptions': {'admissibleDefinitionIds': ['LIBRARY_0', 'LIBRARY_1', 'LIBRARY_2', 'LIBRARY_3', 'LIBRARY_4']}}
    baseline = dict(menuId='MENU_0', definition_ids=['LIBRARY_0', 'LIBRARY_2'], workingSets=6, directSets={'back': 6},
                    schedule=dict(unsupportedTrunkSets=4, minimumKnownRoomPct=73.44, minimumProgressionSteps=21,
                                  loadConcernSets=0, scarceHeadroomSets=0, unverifiedProgressionSets=0,
                                  peakSupportingSetsOnIsolationDay=4, setupChanges=3))
    limited = dict(baseline, menuId='MENU_1', definition_ids=['LIBRARY_1', 'LIBRARY_2'],
                   schedule=dict(baseline['schedule'], unsupportedTrunkSets=2, minimumKnownRoomPct=4.17,
                                 minimumProgressionSteps=3, scarceHeadroomSets=2))
    better = dict(baseline, menuId='MENU_2', definition_ids=['LIBRARY_3', 'LIBRARY_2'],
                  schedule=dict(baseline['schedule'], setupChanges=2))
    comparison = dict(recommendedMenuId='MENU_0', completeCatalog=True,
                      scheduleComparison={'nonDominatedIds': ['MENU_0', 'MENU_1', 'MENU_2']},
                      options=[baseline, limited, better])
    return state, comparison


def choose(state, comparison, value, benefit):
    review = selection_review(comparison, state)
    tool = copy.deepcopy(PREPARE_WORKOUT_SESSIONS_TOOL)
    schema = tool['function']['parameters']
    schema['properties'].pop('alternative_definition_ids')
    schema['properties']['definition_ids']['items']['enum'] = state['preparationSelectionOptions']['admissibleDefinitionIds']
    projected, choices = menu_choice_tools([tool], comparison, review=review)
    args = dict(selectionMode='selected_menu', definition_ids=value, selectionBenefit=benefit)
    validate(args, _strict_wire_schema(projected[0]['function']['parameters']))
    call = SimpleNamespace(function=SimpleNamespace(name='prepare_workout_sessions', arguments=json.dumps(args)))
    expand_menu_choices([call], choices, review=review, state=state)
    result = json.loads(call.function.arguments)
    validate(result, schema)
    assert 'selectionBenefit' not in result
    return set(result['definition_ids'])


@pytest.mark.parametrize('selection', ['MENU_1', ['LIBRARY_2', 'LIBRARY_1']])
def test_trunk_saving_alone_cannot_justify_a_new_load_bottleneck(selection):
    state, comparison = example()
    assert choose(state, comparison, selection, 'unsupportedTrunkSets') == {'LIBRARY_0', 'LIBRARY_2'}
    comparison['options'][1]['schedule']['peakSupportingSetsOnIsolationDay'] = 2
    assert choose(state, comparison, selection, 'peakSupportingSetsOnIsolationDay') == {'LIBRARY_1', 'LIBRARY_2'}


def test_only_measured_benefits_can_support_a_departure():
    state, comparison = example()
    assert choose(state, comparison, 'MENU_2', 'setupChanges') == {'LIBRARY_3', 'LIBRARY_2'}
    assert choose(state, comparison, 'MENU_2', 'unsupportedTrunkSets') == {'LIBRARY_0', 'LIBRARY_2'}
    comparison['options'][2]['directSets'] = {'back': 4}
    assert choose(state, comparison, 'MENU_2', 'setupChanges') == {'LIBRARY_0', 'LIBRARY_2'}


def test_custom_proposal_requires_its_own_schedule(monkeypatch):
    state, comparison = example()
    assert choose(state, comparison, ['LIBRARY_2', 'LIBRARY_4'], 'setupChanges') == {'LIBRARY_0', 'LIBRARY_2'}
    def screened(refs, current, equipment):
        assert current is state and set(refs) == {'LIBRARY_2', 'LIBRARY_4'}
        return dict(comparison['options'][2], definition_ids=refs)
    monkeypatch.setattr('workout_generator_pkg.menu_tradeoffs._custom_week', screened)
    assert choose(state, comparison, ['LIBRARY_2', 'LIBRARY_4'], 'setupChanges') == {'LIBRARY_4', 'LIBRARY_2'}


def test_no_automatic_replacement_for_partial_catalog_or_explicit_selections():
    state, comparison = example()
    assert selection_review(dict(comparison, completeCatalog=False), state) is None
    state['requirements']['exerciseSelection'] = {'requiredNames': ['Dumbbell Row']}
    assert selection_review(comparison, state) is None


def test_receipt_keeps_actual_membership_when_menu_labels_are_reused():
    from workout_generator_pkg.menu_tradeoffs import resolve_choice
    state, comparison = example()
    base, limited, _ = comparison['options']
    chosen, receipt = resolve_choice(limited['definition_ids'], 'unsupportedTrunkSets',
                                     selection_review(comparison, state), state, None)
    assert receipt['reason'] == 'unverifiedDeparture'
    assert receipt['chosenDefinitionIds'] == chosen == base['definition_ids']
    assert receipt['proposedDefinitionIds'] == limited['definition_ids']
    assert receipt['screened']['MENU_1']['minimumKnownRoomPct'] == 4.17
    assert receipt['screened'][receipt['recommended']]['definitionIds'] == chosen


def test_setup_saving_cannot_hide_regressions():
    state, comparison = example()
    base, _, better = comparison['options']
    for metric, before, after in [('sharedAccessoryChangeDays', 0, 1), ('directMuscleDays', 3, 2),
                                  ('minimumKnownRoomPct', 12, 4)]:
        better['schedule'] = dict(base['schedule'], setupChanges=2)
        base['schedule'][metric] = before
        better['schedule'][metric] = after
        assert choose(state, comparison, 'MENU_2', 'setupChanges') == set(base['definition_ids'])


def test_swapping_which_target_is_short_does_not_preserve_direct_work():
    state, comparison = example()
    state['requirements']['auditTargets']['weeklyEffectiveSets']['chest'] = {'minimum': 6}
    comparison['options'][2]['directSets'] = {'back': 0, 'chest': 6}
    assert choose(state, comparison, 'MENU_2', 'setupChanges') == {'LIBRARY_0', 'LIBRARY_2'}
