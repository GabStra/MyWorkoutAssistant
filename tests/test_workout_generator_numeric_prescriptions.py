import copy
import json

import pytest
from jsonschema import ValidationError, validate

from workout_generator_pkg import session_drafting as drafting
from workout_generator_pkg.prescription_choices import (expand_recipe_choices, numeric_straight_choices,
    restore_straight_choices, unique_recipe_request)
from workout_generator_pkg.requirement_accounting import STRUCTURED_REQUIREMENTS_MARKER


def example():
    policy = dict(sessionsPerWeek=2, workingSetRIR=dict(minimum=1, maximum=2), executionRules=[
        dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=4),
        dict(kind='rest', coverageKey=None, context='straightSets', minimumSeconds=90, maximumSeconds=150)])
    sources = [dict(role='user', messageIndex=0, content=STRUCTURED_REQUIREMENTS_MARKER + '\n' + json.dumps(policy))]
    selections = [dict(exercises=[dict(definition_id='A', superset=None, numWorkSets=n)]) for n in (2, 4)]
    item = drafting._worker_response_schema(policy)['properties']['exercises']['items']
    recipes, full, bindings, reusable = unique_recipe_request(selections, {}, {}, item)
    candidate = dict(exerciseType='WEIGHT', exerciseCategory='HEAVY_COMPOUND', name='Bench press',
        planningProfile=dict(review='independent_pass', inferredOnly=dict(patterns=['horizontal_press'], laterality='bilateral')))
    payload = dict(requirements=policy, recipes=recipes, history={'A': dict(status='comparable_records')},
                   candidates={'A': candidate})
    wire = drafting._prescription_wire_schema(full, payload, sources, 'low')
    return payload, sources, selections, full, wire, bindings, reusable


def test_numeric_wire_keeps_rest_bounds_source_counts_and_restores_full_contract():
    payload, sources, selections, full, wire, bindings, reusable = example()
    original = copy.deepcopy(wire)
    numeric = numeric_straight_choices(wire, payload, drafting._structured_weight_rules(payload, sources))
    assert wire == original
    row = dict(minReps=6, maxReps=10, restBetweenSetsSeconds=120, restAfterExerciseSeconds=60)
    choice = {'RECIPE_0': row}
    validate(choice, numeric)
    for conflict in [dict(minReps=None), dict(targetWeight=10), dict(restBetweenSetsSeconds=151),
                     dict(restBetweenSetsSeconds=89), dict(repCountingMode='PER_SIDE')]:
        with pytest.raises(ValidationError):
            validate({'RECIPE_0': {**row, **conflict}}, numeric)
    restored = restore_straight_choices(choice, wire)
    sessions = expand_recipe_choices(selections, bindings, reusable, restored, full)
    for i, count in enumerate([2, 4]):
        assert sessions[str(i)]['exercises'][0] == dict(row, definition_id='A', numWorkSets=count, superset=None,
            durationSeconds=None, restAfterSupersetExerciseSeconds=0, targetWeight=None, targetCalories=None,
            targetDistanceMeters=None, repCountingMode='TOTAL')


@pytest.mark.parametrize('case', ['authored', 'paired', 'carry', 'superset', 'risk', 'bodyweight', 'unknown'])
def test_nonstandard_prescriptions_keep_the_original_path(case):
    payload, sources, _, _, wire, _, _ = example()
    if case == 'authored':
        sources.append(dict(role='user', content='Use 12 kg.'))
    elif case == 'paired':
        payload['recipes']['RECIPE_0']['repCountingMode'] = 'PER_SIDE'
    elif case == 'carry':
        payload['candidates']['A']['planningProfile']['inferredOnly']['patterns'] = ['carry']
    elif case == 'superset':
        payload['recipes']['RECIPE_0']['superset'] = 'pair'
    elif case == 'risk':
        payload['history']['A']['relatedCeilingRisk'] = True
    elif case == 'bodyweight':
        payload['candidates']['A']['exerciseType'] = 'BODY_WEIGHT'
    else:
        payload['candidates']['A'].pop('planningProfile')
    assert numeric_straight_choices(wire, payload, drafting._structured_weight_rules(payload, sources)) is None


@pytest.mark.parametrize('reason,observations,expected,match', [
    ('COMPLETED', [6], (6, 10), 'matched'),
    ('COMPLETED', [11], (8, 11), 'matched'),
    ('COMPLETED', [14], (8, 10), 'incompatible'),
    ('FINISHED_EARLY', [6, 5], (6, 10), 'unknown'),
    ('FINISHED_EARLY', [6], (8, 10), 'incompatible'),
    ('FINISHED_EARLY', [11, 11], (8, 10), 'incompatible'),
    ('INTERRUPTED', [6, 6], (8, 10), 'incompatible')])
def test_straight_choices_include_nearby_observations_without_upgrading_incomplete_history(
        reason, observations, expected, match):
    from workout_generator_pkg.progression_runway import prescription_progression
    payload, sources, _, _, wire, _, _ = example()
    history = payload['history']['A']
    history.update(loadHeadroom=dict(latestSessionHeaviestLoadKg=40, progression=dict(
        topReps=max(observations), repCountingMode='TOTAL', context='straightSets', latestEndReason=reason)),
        sessions=[dict(endReason=reason, performances=[
            dict(record=dict(loadKg=40, actualReps=n)) for n in observations] +
            [dict(record=dict(loadKg=35, actualReps=6))])])
    original = copy.deepcopy(payload)
    numeric = numeric_straight_choices(wire, payload, drafting._structured_weight_rules(payload, sources))
    row = dict(minReps=8, maxReps=10, restBetweenSetsSeconds=120, restAfterExerciseSeconds=60)
    choices = {'RECIPE_0': row}
    validate(choices, numeric)
    result = restore_straight_choices(choices, wire, payload=payload)['RECIPE_0']
    assert (result['minReps'], result['maxReps']) == expected
    assert prescription_progression(history, result)['status'] == match
    assert payload == original and (row['minReps'], row['maxReps']) == (8, 10)


@pytest.mark.parametrize('change', ['per_side', 'paired', 'superset', 'unavailable', 'schema'])
def test_recent_reps_cannot_override_counting_execution_eligibility_or_schema(change):
    payload, _, _, _, wire, _, _ = example()
    trend = dict(topReps=6, repCountingMode='TOTAL', context='straightSets', latestEndReason='COMPLETED')
    headroom = payload['history']['A']['loadHeadroom'] = dict(progression=trend)
    if change == 'per_side':
        trend['repCountingMode'] = 'PER_SIDE'
    elif change == 'paired':
        trend['intraSetRestInSeconds'] = 30
    elif change == 'superset':
        trend['context'] = 'superset'
    elif change == 'unavailable':
        headroom['latestObservedLoadsNotSelectableNow'] = [40]
    else:
        wire['properties']['RECIPE_0']['properties']['minReps']['minimum'] = 8
    row = dict(minReps=8, maxReps=10, restBetweenSetsSeconds=120, restAfterExerciseSeconds=60)
    result = restore_straight_choices({'RECIPE_0': row}, wire, payload=payload)['RECIPE_0']
    assert (result['minReps'], result['maxReps']) == (8, 10)


@pytest.mark.parametrize('case,expected', [
    ('completed_reference', (12, 20)), ('missing_reference', (10, 15)),
    ('unavailable', (10, 15)), ('per_side', (10, 15)), ('paired', (10, 15)),
    ('superset', (10, 15)), ('recent_median', (12, 20)), ('stale_median', (10, 15)),
    ('outlier', (10, 15)), ('no_records', (10, 15))])
def test_fixed_ranges_use_only_comparable_history_and_validate_restoration(case, expected):
    from workout_generator_pkg.prescription_choices import bind_rep_ranges
    payload, sources, selections, full, wire, bindings, reusable = example()
    payload['candidates']['A']['exerciseCategory'] = 'ISOLATION'
    trend = dict(topReps=13, repCountingMode='TOTAL', context='straightSets', latestEndReason='FINISHED_EARLY')
    prior = dict(trend, date='2026-05-28', topReps=16, latestEndReason='COMPLETED')
    headroom = payload['history']['A']['loadHeadroom'] = dict(progression=trend, completedReference=prior)
    if case == 'missing_reference':
        headroom.pop('completedReference')
    elif case == 'unavailable':
        headroom['latestObservedLoadsNotSelectableNow'] = [40]
    elif case == 'per_side':
        prior['repCountingMode'] = 'PER_SIDE'
    elif case == 'paired':
        prior['intraSetRestInSeconds'] = 30
    elif case == 'superset':
        prior['context'] = 'superset'
    elif case.endswith('_median'):
        trend['latestEndReason'] = 'COMPLETED'
        headroom.update(latestSessionHeaviestLoadKg=40, strengthReference=dict(
            referenceOnly=case == 'stale_median',
            sameLoadFirstSets=dict(loadKg=40, recentSnapshotDates=3, recentMedianReps=17)))
    elif case == 'outlier':
        prior['topReps'] = 55
    elif case == 'no_records':
        payload['history']['A'] = dict(status='no_comparable_records')
    numeric = numeric_straight_choices(wire, payload, drafting._structured_weight_rules(payload, sources))
    original = copy.deepcopy(numeric)
    schema, fixed = bind_rep_ranges(numeric, payload)
    assert numeric == original and (schema, fixed) == bind_rep_ranges(numeric, payload)
    assert fixed['RECIPE_0'] == dict(minReps=expected[0], maxReps=expected[1])
    rests = dict(restBetweenSetsSeconds=120, restAfterExerciseSeconds=90)
    validate({'RECIPE_0': rests}, schema)
    with pytest.raises(ValidationError):
        validate({'RECIPE_0': dict(rests, maxReps=7)}, schema)
    restored = restore_straight_choices({'RECIPE_0': rests}, wire, ranges=fixed)
    sessions = expand_recipe_choices(selections, bindings, reusable, restored, full)
    for day in sessions.values():
        item = day['exercises'][0]
        assert (item['minReps'], item['maxReps']) == expected
    numeric['properties']['RECIPE_0']['properties']['minReps']['minimum'] = 25
    assert bind_rep_ranges(numeric, payload) == (numeric, {})


@pytest.mark.parametrize('category,limits,expected', [
    ('HEAVY_COMPOUND', (90, 150), 150), ('MODERATE_COMPOUND', (90, 150), 120),
    ('ISOLATION', (90, 150), 90), ('ISOLATION', (150, 210), 150),
    ('HEAVY_COMPOUND', (75, 75), 75)])
def test_fixed_interset_rest_preserves_approved_bounds_and_leaves_transition(category, limits, expected):
    from workout_generator_pkg.prescription_choices import bind_rep_ranges, bind_straight_rests
    payload, sources, selections, full, wire, bindings, reusable = example()
    payload['candidates']['A']['exerciseCategory'] = category
    payload['requirements']['executionRules'][1].update(minimumSeconds=limits[0], maximumSeconds=limits[1])
    numeric = numeric_straight_choices(wire, payload, drafting._structured_weight_rules(payload, sources))
    schema, ranges = bind_rep_ranges(numeric, payload)
    projected, fixed = bind_straight_rests(schema, payload, ranges)
    assert 'restBetweenSetsSeconds' not in ranges['RECIPE_0']
    assert fixed['RECIPE_0']['restBetweenSetsSeconds'] == expected
    choice = {'RECIPE_0': dict(restAfterExerciseSeconds=60)}
    validate(choice, projected)
    with pytest.raises(ValidationError):
        validate({'RECIPE_0': dict(restAfterExerciseSeconds=60, restBetweenSetsSeconds=expected)}, projected)
    restored = restore_straight_choices(choice, wire, ranges=fixed)
    sessions = expand_recipe_choices(selections, bindings, reusable, restored, full)
    for day in sessions.values():
        assert day['exercises'][0]['restBetweenSetsSeconds'] == expected
        assert day['exercises'][0]['restAfterExerciseSeconds'] == 60


def test_replayable_effort_cues_preserve_approved_bounds_and_exclude_freeform_requests():
    from workout_generator_pkg.planning_tools import _bind_effort_acceptance, exercise_coaching_notes
    payload, sources, selections, *_ = example()
    policy = payload['requirements']
    candidates = drafting._structured_effort_candidates(payload, payload, selections, sources)
    assert candidates == payload['candidates']
    assert not drafting._structured_effort_candidates(payload, payload, selections,
        sources + [dict(role='user', content='Keep my original technique instructions.')])
    for category, cue in [('HEAVY_COMPOUND', 'brace'), ('MODERATE_COMPOUND', 'range'), ('ISOLATION', 'strict')]:
        candidates['A']['exerciseCategory'] = category
        day = copy.deepcopy(selections[0])
        for _ in range(2):
            drafting._canonical_worker_session(selections[0], day, {}, policy, effort_candidates=candidates)
            _bind_effort_acceptance({'workouts': [day]}, policy['workingSetRIR'])
            item = day['exercises'][0]
            text = exercise_coaching_notes(item, {}, policy['workingSetRIR'])
            assert text.count('1–2 RIR') == 1 and '2 RIR.' in text and cue in text
        assert item['effortAcceptance']['minimumRIR'] == 1 and item['effortAcceptance']['maximumRIR'] == 2


def test_transition_only_batch_can_be_completed_without_model_and_still_validates():
    from workout_generator_pkg.prescription_choices import bind_rep_ranges, bind_straight_rests, transition_choices

    payload, sources, selections, full, wire, bindings, reusable = example()
    numeric = numeric_straight_choices(wire, payload, drafting._structured_weight_rules(payload, sources))
    schema, fixed = bind_rep_ranges(numeric, payload)
    schema, fixed = bind_straight_rests(schema, payload, fixed)
    automatic = transition_choices(schema, payload, fixed)
    assert automatic == {'RECIPE_0': {'restAfterExerciseSeconds': 180}}
    restored = restore_straight_choices(automatic, wire, ranges=fixed)
    sessions = expand_recipe_choices(selections, bindings, reusable, restored, full)
    assert sessions['0']['exercises'][0]['restBetweenSetsSeconds'] == 150
    schema['properties']['RECIPE_0']['properties']['restAfterExerciseSeconds']['maximum'] = 75
    assert transition_choices(schema, payload, fixed) is None


def test_recovery_uses_ordered_overlap_and_preserves_explicit_rules():
    from workout_generator_pkg.prescription_choices import apply_transition_recovery
    from workout_generator_pkg.generation_audit import MUSCLES

    def definition(primary, secondary=None):
        return dict(exerciseCategory='ISOLATION', muscleGroups=[next(iter(MUSCLES[primary]))],
                    secondaryMuscleGroups=[next(iter(MUSCLES[secondary]))] if secondary else [])

    definitions = dict(a=definition('biceps'), b=definition('biceps', 'shoulders'),
                       c=definition('shoulders'), d=definition('chest'))
    items = [dict(definition_id=k, superset=None, numWorkSets=2, restAfterExerciseSeconds=90)
             for k in definitions]
    original = copy.deepcopy(items)
    apply_transition_recovery(items, definitions, dict(executionRules=[dict(context='exerciseTransition')]))
    assert items == original
    apply_transition_recovery(items, definitions, {})
    assert [item['restAfterExerciseSeconds'] for item in items] == [180, 120, 90, 90]
    items[0]['restAfterExerciseSeconds'] = 210
    apply_transition_recovery(items, definitions, {})
    assert items[0]['restAfterExerciseSeconds'] == 210


def test_heavy_support_exposure_survives_an_intervening_isolation():
    from workout_generator_pkg.prescription_choices import apply_transition_recovery
    from workout_generator_pkg.generation_audit import MUSCLES

    definitions = {k: dict(exerciseCategory='ISOLATION', muscleGroups=[next(iter(MUSCLES[k]))])
                   for k in ('back', 'shoulders', 'biceps')}
    definitions['back'].update(exerciseCategory='HEAVY_COMPOUND',
                               secondaryMuscleGroups=[next(iter(MUSCLES['biceps']))])
    items = [dict(definition_id=k, numWorkSets=3, restAfterExerciseSeconds=90) for k in definitions]
    items[0]['restAfterExerciseSeconds'] = 180
    apply_transition_recovery(items, definitions, {})
    assert items[1]['restAfterExerciseSeconds'] == 120
