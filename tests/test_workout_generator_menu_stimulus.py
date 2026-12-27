import time

from test_workout_generator_menu_screening import selection
from workout_generator_pkg.menu_catalog import _compare_option, prefer_distribution
from workout_generator_pkg.menu_scheduling import _schedule
from workout_generator_pkg.menu_screening import summarize_doses
from workout_generator_pkg.menu_stimulus import covered, stimulus_groups
from workout_generator_pkg.muscle_roles import muscle_credits_per_set


def test_regional_credit_and_position_hints_are_distinct():
    def row(credits, **hints):
        return dict(creditsPerWorkingSet=credits, exerciseCategory='ISOLATION',
                    planningProfile=dict(review='independent_pass', inferredOnly=hints))

    direct = {'direct': 1}
    curl = dict(biceps=direct)
    pool = dict(raise_side=row(dict(deltoid_lateral=direct)),
                press=row(dict(deltoid_anterior={'indirect': .5})),
                hammer=row(curl, setupCue='Use neutral grip'),
                incline=row(curl, setupCue='Arms hanging, palms forward', bench='incline'))
    weekly = {m: dict(minimum=4) for m in ['biceps', 'shoulders']}
    groups = stimulus_groups(pool, weekly)
    menu = dict(schedule=dict(days=[[('raise_side', 2), ('press', 2), ('hammer', 2)]]))
    assert covered(menu, groups) == {'deltoid_lateral'}
    menu['schedule']['days'].append([('incline', 2)])
    assert covered(menu, groups) == {'deltoid_lateral', 'curl_grips', 'incline_curl_pair'}
    pool['incline']['planningProfile']['review'] = 'pending'
    assert covered(menu, stimulus_groups(pool, weekly)) == {'deltoid_lateral'}


def test_equal_distribution_can_gain_complementary_positions_without_more_sets():
    policy = selection()['requirements']
    weekly = {'triceps': dict(minimum=6, maximum=6)}
    policy['auditTargets']['weeklyEffectiveSets'] = weekly
    definitions = {r: dict(id=r, name=r, equipmentId='gear', exerciseType='WEIGHT',
                           exerciseCategory='ISOLATION', muscleGroups=['BACK_TRICEPS'])
                   for r in ['pushdown', 'overhead extension']}
    pool = {r: dict(d, creditsPerWorkingSet=muscle_credits_per_set(d), trainingEvidence={},
                    planningProfile=dict(review='independent_pass', inferredOnly=dict(family=r)))
            for r, d in definitions.items()}
    base = summarize_doses(pool, weekly, dict(pushdown=6))
    _schedule(base, {'pushdown': pool['pushdown']}, policy, definitions, time.monotonic() + 2)
    menus = [base]
    _compare_option(menus, base, pool, policy, definitions, time.monotonic() + 3, distribute=True)
    _, option = menus
    assert option['catalogSearch']['stimulusCoverageAdded'] == ['triceps_positions']
    assert option['directSets'] == base['directSets'] == {'triceps': 6}
    base['menuId'], option['menuId'] = 'old', 'new'
    frontier = dict(nonDominatedIds=['old', 'new'])
    assert prefer_distribution(menus, frontier, pool, weekly) == 'new'
    option['schedule']['unverifiedProgressionSets'] += 2
    assert prefer_distribution(menus, frontier, pool, weekly) == 'old'


def test_frontier_preserves_a_region_even_when_another_menu_saves_a_setup():
    from test_workout_generator_menu_frontier import POLICY, option
    from workout_generator_pkg.menu_frontier import compare_schedules

    menus = [option('a', setupChanges=1), option('b', setupChanges=2)]
    result = compare_schedules(menus, POLICY, stimulus={'a': set(), 'b': {'pectoralis_clavicular'}})
    assert result['nonDominatedIds'] == ['a', 'b']
    assert result['deltas']['b']['stimulusAdded'] == ['pectoralis_clavicular']


def test_sibling_balance_preserves_breadth_without_freezing_the_largest_dose():
    from workout_generator_pkg.training_anatomy import regional_rank, retains_regions
    weekly = {'shoulders': {'minimum': 9}}
    baseline = {'deltoid_lateral': 2, 'deltoid_posterior': 4}
    balanced = {'deltoid_lateral': 3, 'deltoid_posterior': 3}
    missing = {'deltoid_anterior': 3, 'deltoid_posterior': 3}
    assert regional_rank(balanced, weekly) < regional_rank(baseline, weekly)
    assert retains_regions(dict(directRegionalSets=baseline), dict(directRegionalSets=balanced), weekly)
    assert not retains_regions(dict(directRegionalSets=baseline), dict(directRegionalSets=missing), weekly)
    assert regional_rank(baseline, {'back': {'minimum': 10}}) == regional_rank({}, weekly)


def test_same_parent_subdivisions_survive_screening_and_indirect_work_stays_separate():
    from workout_generator_pkg.menu_screening import _distinct_movements, _rank_direct_coverage
    from workout_generator_pkg.training_anatomy import training_roles

    def row(region):
        return dict(creditsPerWorkingSet=training_roles([region], ['deltoid_posterior']))

    pool = {'a': row('latissimus_dorsi'), 'b': row('upper_back')}
    weekly = {'back': {'minimum': 6}, 'shoulders': {'minimum': 4}}
    assert set(_distinct_movements(pool, weekly, by_primary=True)) == set(pool)
    both = summarize_doses(pool, weekly, {'a': 3, 'b': 3})
    one = summarize_doses(pool, weekly, {'a': 6})
    assert both['directRegionalSets'] == {'latissimus_dorsi': 3, 'upper_back': 3}
    assert both['directSets'] == {'back': 6, 'shoulders': 0}
    assert both['indirectSets'] == {'shoulders': 3}
    menus = [one, both]
    _rank_direct_coverage(menus, pool, weekly)
    assert menus[0] is both
    both['schedule'] = {'nearLimitSets': 3}
    _rank_direct_coverage(menus, pool, weekly)
    assert menus[0] is one
