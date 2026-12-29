import copy

import pytest

from workout_generator_pkg.menu_scheduling import (
    _comparable_action, _headroom, _menu_neighbors, _progression_counts, _progression_rank, _progression_variant)


def movement(gear, current, maximum, steps, action='Elbow flexion with neutral forearm'):
    return dict(exerciseCategory='ISOLATION', exerciseType='WEIGHT', equipmentId=gear,
                creditsPerWorkingSet={'biceps': {'direct': 1, 'indirect': 0}},
                planningProfile=dict(review='independent_pass', inferredOnly=dict(
                    family='Elbow flexion', patterns=['isolation'], jointAction=action)),
                trainingEvidence=dict(status='comparable_records', loadHeadroom=dict(
                    latestSessionHeaviestLoadKg=current, maximumSelectableLoadKg=maximum,
                    nextHigherSelectableLoadKg=current + 0.5, higherLoadOptionCount=steps)))


def test_matching_credits_and_family_cannot_erase_a_change_in_joint_action():
    old = movement('dumbbell', 14, 25, 21, 'Elbow flexion with neutral forearm, shoulder stabilization.')
    reverse = movement('cable', 10, 40, 40, 'Flex elbows with forearms pronated.')
    hammer = movement('cable', 10, 40, 40)
    hammer['planningProfile']['inferredOnly']['family'] = 'Hammer curl'
    assert not _comparable_action(old, reverse)
    assert _comparable_action(old, hammer)
    hammer['planningProfile']['inferredOnly'].pop('jointAction')
    assert not _comparable_action(old, hammer)


@pytest.mark.parametrize('bad', [
    {'status': 'no_comparable_records'}, {'loadSuitabilityConcerns': ['problem']},
    {'relatedCeilingRisk': True}, {'loadHeadroom': {'higherLoadOptionCount': 100}},
])
def test_unverified_capacity_cannot_outrank_comparable_history(bad):
    old = movement('a', 24, 25, 2)
    extra = movement('b', 25, 100, 150)
    days = [[('a', 2)]]
    baseline = _progression_counts(days, {'a': old})
    assert _progression_rank(_progression_counts(days, {'a': extra})) < _progression_rank(baseline)
    extra['trainingEvidence'].update(bad)
    assert _headroom(extra) is None
    assert _progression_rank(_progression_counts(days, {'a': extra})) > _progression_rank(baseline)


def test_reviewed_same_family_can_offer_more_load_room_without_losing_regions():
    old = movement('dumbbell', 24, 25, 3)
    new = movement('barbell', 41.5, 111, 139, 'Hip hinge and elbow flexion')
    for item in (old, new):
        item['reviewedExerciseFamily'] = {'exerciseFamilyId': 'row'}
        item['exerciseCategory'] = 'MODERATE_COMPOUND'
        item['planningProfile']['inferredOnly']['patterns'] = ['row']
        item['creditsPerWorkingSet'] = {'back': {'direct': 1, 'indirect': 0}}
    new['exerciseCategory'] = 'HEAVY_COMPOUND'
    new['programmingDemandFacts'] = {'unsupported_trunk': {'status': 'present'}}
    assert _progression_variant(old, new)
    assert not _progression_variant(new, old)
    assert _progression_counts([[('x', 2)]], {'x': new})['unsupportedTrunkSets'] == 2
    old['creditsPerWorkingSet']['upper_back'] = {'direct': 1, 'indirect': 0}
    assert not _progression_variant(old, new)


def test_two_changes_can_save_a_station_even_when_neither_one_does_alone():
    rows = {name: movement(gear, 10, 25, 30) for name, gear in
            [('a', 'dumbbell'), ('b', 'barbell'), ('x', 'cable'), ('y', 'cable')]}
    for ref in ('b', 'y'):
        rows[ref]['creditsPerWorkingSet'] = {'triceps': {'direct': 1, 'indirect': 0}}
    days = [[('a', 2), ('b', 2)]]
    base = dict(definition_ids=['a', 'b'], schedule=dict(days=days, setupChanges=1,
                                                       **_progression_counts(days, rows)))
    before = copy.deepcopy(base)
    trials = _menu_neighbors(base, rows, ['x', 'y'], rows)
    assert len(trials) == 1 and dict(trials[0][-1]) == {'a': 'x', 'b': 'y'}
    assert base == before


def test_one_transition_can_restore_verified_progression_but_not_unknown_capacity():
    rows = {'a': movement('same', 24, 25, 3), 'b': movement('same', 10, 25, 30),
            'x': movement('other', 13, 30, 30)}
    rows['b']['creditsPerWorkingSet'] = {'triceps': {'direct': 1, 'indirect': 0}}
    days = [[('a', 2), ('b', 2)]]
    base = dict(definition_ids=['a', 'b'], schedule=dict(days=days, setupChanges=0,
                                                       **_progression_counts(days, rows)))
    trials = _menu_neighbors(base, rows, ['x'], rows)
    assert len(trials) == 1 and dict(trials[0][-1]) == {'a': 'x'}
    rows['x']['trainingEvidence'] = dict(status='no_comparable_records')
    assert not _menu_neighbors(base, rows, ['x'], rows)


def test_default_shortlist_prefers_usable_progression_over_visit_count():
    from workout_generator_pkg.menu_screening import _distinct_movements
    capped = movement('a', 24, 25, 2)
    capped['trainingEvidence']['totalSessions'] = 35
    room = movement('b', 25, 100, 150)
    room['trainingEvidence']['totalSessions'] = 3
    pool = {'frequent': capped, 'adjustable': room}
    assert set(_distinct_movements(pool, {'biceps'}, by_primary=True)) == {'adjustable'}
    room['trainingEvidence']['loadHeadroom']['strengthReference'] = {'referenceOnly': True}
    assert set(_distinct_movements(pool, {'biceps'}, by_primary=True)) == {'frequent'}


def test_default_shortlist_prefers_adjustability_without_claiming_capacity():
    from workout_generator_pkg.menu_screening import _distinct_movements
    fixed = movement('a', 10, 25, 30)
    fixed.pop('trainingEvidence')
    fixed['supportsLoadProgression'] = False
    adjustable = dict(fixed, supportsLoadProgression=True)
    pool = {'a': fixed, 'b': adjustable}
    assert set(_distinct_movements(pool, {'biceps'}, by_primary=True)) == {'b'}
    assert _headroom(adjustable) is None


def test_supported_choice_precedes_extra_capacity_but_not_a_load_concern():
    from workout_generator_pkg.menu_screening import _distinct_movements
    supported = movement('a', 14, 25, 21)
    unsupported = movement('b', 14, 100, 150)
    supported['planningProfile']['inferredOnly']['support'] = 'bench'
    unsupported['programmingDemandFacts'] = {'unsupported_trunk': {'status': 'present'}}
    pool = {'unsupported': unsupported, 'supported': supported}
    assert set(_distinct_movements(pool, {'biceps'}, by_primary=True)) == {'supported'}
    supported['trainingEvidence']['loadSuitabilityConcerns'] = ['unresolved']
    assert set(_distinct_movements(pool, {'biceps'}, by_primary=True)) == {'unsupported'}
