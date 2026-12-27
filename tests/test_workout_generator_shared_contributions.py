import json
from fractions import Fraction

from workout_generator_pkg.generation_audit import audit_workout_package
from workout_generator_pkg.menu_screening import summarize_doses
from workout_generator_pkg.muscle_roles import (
    direct_coverage_rank, muscle_credits_per_set, split_direct_per_set, split_direct_totals)


def test_primary_split_counts_only_distinct_broad_positive_direct_targets():
    targets = {key: {'minimum': 3} for key in ('chest', 'back', 'shoulders', 'biceps', 'deltoid_lateral')}
    targets['triceps'] = {'minimum': 0, 'maximum': 4}
    credits = {key: {'direct': 1, 'indirect': 0} for key in targets}
    credits['biceps'] = {'direct': 0, 'indirect': .5}
    assert split_direct_per_set(credits, targets) == dict.fromkeys(('chest', 'back', 'shoulders'), Fraction(1, 3))
    assert split_direct_per_set(credits, {'biceps': targets['biceps']}) == {}
    menu = summarize_doses({'movement': {'creditsPerWorkingSet': credits}}, targets, {'movement': 2, 'unused': 0})
    assert menu['definition_ids'] == ['movement']
    assert menu['directDeltSets'] == {'deltoid_lateral': 2}
    assert menu['indirectSets'] == {'biceps': 1}
    totals = split_direct_totals(menu['directSets'], menu['sharedDirectSets'], targets)
    assert totals == {'chest': Fraction(2, 3), 'back': Fraction(2, 3), 'shoulders': Fraction(2, 3),
                      'biceps': 0, 'deltoid_lateral': 2}
    assert direct_coverage_rank(menu['directSets'], menu['sharedDirectSets'], targets) == (
        1, Fraction(7, 9), Fraction(7, 9), Fraction(7, 9), Fraction(1, 3))


def test_menu_and_audit_use_same_split_without_changing_effective_sets():
    exercise = {'id': 'a', 'name': 'Multi', 'type': 'Exercise', 'exerciseType': 'WEIGHT',
                'libraryDefinitionId': 'definition', 'muscleGroups': ['FRONT_CHEST', 'BACK_UPPER_BACK', 'FRONT_DELTOIDS'],
                'secondaryMuscleGroups': ['FRONT_BICEPS'],
                'sets': [{'type': 'WeightSet', 'reps': 8, 'subCategory': 'WorkSet'}]}
    weekly = {key: {'minimum': 2, 'maximum': 2} for key in ('chest', 'back', 'shoulders')}
    weekly['biceps'] = {'minimum': 1, 'maximum': 1}
    pool = {'a': {'creditsPerWorkingSet': muscle_credits_per_set(exercise)}}
    menu = summarize_doses(pool, weekly, {'a': 2})
    split = split_direct_totals(menu['directSets'], menu['sharedDirectSets'], weekly)
    report = audit_workout_package(
        {'workouts': [{'name': 'Day', 'timesCompletedInAWeek': 2, 'workoutComponents': [exercise]}]},
        {'weeklyEffectiveSets': weekly, 'perSessionEffectiveSets': {}, 'maximumSessionSeconds': None})
    assert report['weeklyWorkingSets'] == 2
    for target in report['muscleCreditReliance']['weeklyTargets']:
        muscle = target['muscle']
        assert target['status'] == 'within_target'
        assert target['auditedEffectiveSets'] == weekly[muscle]['minimum']
        comparison = target['directCoverageComparison']
        assert comparison['directSets'] == menu['directSets'][muscle]
        assert comparison['weightedIndirectSets'] == menu['indirectSets'].get(muscle, 0)
        assert comparison['indirectCreditNeeded'] == (1 if muscle == 'biceps' else 0)
        assert Fraction(comparison['splitDirectSets']) == split[muscle]
    json.dumps(report)
