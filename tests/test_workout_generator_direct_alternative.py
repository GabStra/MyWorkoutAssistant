import copy

from workout_generator_pkg.menu_screening import _compare_direct_alternative, _probe
from workout_generator_pkg.menu_scheduling import _schedule
from workout_generator_pkg.muscle_roles import muscle_credits_per_set


def test_complementary_actions_reduce_secondary_reliance_without_changing_approved_policy():
    def row(pattern, main, secondary=None):
        credits = {main: dict(direct=1, indirect=0)}
        if secondary:
            credits[secondary] = dict(direct=0, indirect=.5)
        return dict(exerciseType='WEIGHT', exerciseCategory='MODERATE_COMPOUND' if secondary else 'ISOLATION',
                    creditsPerWorkingSet=credits, trainingEvidence={'status': 'no_comparable_records'},
                    planningProfile={'review': 'independent_pass', 'inferredOnly': {'patterns': [pattern]}})

    candidates = {'press': row('horizontal_press', 'chest', 'triceps'), 'row': row('row', 'back', 'biceps'),
                  'curl': row('flexion', 'biceps'), 'extension': row('extension', 'triceps')}
    policy = dict(sessionsPerWeek=2, objectiveOrder=['workload_economy'],
        executionRules=[dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=4)],
        auditTargets={'weeklyEffectiveSets': {m: dict(minimum=n, maximum=n)
            for m, n in [('chest', 6), ('back', 6), ('biceps', 5), ('triceps', 5)]}})
    before = copy.deepcopy(policy)
    base = _probe(candidates, policy, require_members=True)
    assert base['workingSets'] == 16
    candidates.update(fly=row('isolation', 'chest'), pullover=row('straight_arm_pull', 'back'))
    menus = [base]
    _compare_direct_alternative(menus, candidates, policy)
    option, original = menus
    assert original == base and option['directAlternative']
    assert option['directSets'] == dict(chest=6, back=6, biceps=3, triceps=3)
    assert option['workingSets'] == 18
    assert policy == before
    for new in ('fly', 'pullover'):
        candidates[new]['trainingEvidence']['relatedCeilingRisk'] = True
    menus = [base]
    _compare_direct_alternative(menus, candidates, policy)
    assert menus == [base]


def test_daily_placement_can_separate_reconfigured_shared_station_on_balance_tie():
    import time

    definitions = {ref: dict(id=ref, exerciseType='WEIGHT', equipmentId=ref, exerciseCategory='MODERATE_COMPOUND',
                             requiredAccessoryEquipmentIds=gear, muscleGroups=[tag])
                   for ref, gear, tag in [('press', ['bench', 'rack'], 'FRONT_CHEST'),
                                          ('row', ['bench'], 'BACK_UPPER_BACK'),
                                          ('curl', [], 'FRONT_BICEPS'), ('extension', [], 'BACK_TRICEPS')]}
    pool = {ref: dict(exerciseType='WEIGHT', creditsPerWorkingSet=muscle_credits_per_set(d))
            for ref, d in definitions.items()}
    policy = dict(sessionsPerWeek=2, objectiveOrder=['workload_economy', 'session_set_balance'],
        executionRules=[dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=2)],
        auditTargets={'weeklyEffectiveSets': {m: dict(minimum=2, maximum=2)
            for m in ['chest', 'back', 'biceps', 'triceps']}})
    menu = _probe(pool, policy, require_members=True)
    _schedule(menu, pool, policy, definitions, time.monotonic() + 3)
    assert menu['schedule']['sharedAccessoryChangeDays'] == 0
    assert menu['schedule']['setSpread'] == 0
    for day in menu['schedule']['days']:
        assert not {'press', 'row'} <= {ref for ref, count in day}


def test_split_direct_fraction_beats_fewer_shared_sets_only_at_equal_approved_cost():
    from fractions import Fraction
    from workout_generator_pkg.cp_solver import SolverSession
    from workout_generator_pkg.joint_planning import _direct_floor_tie, _shared_primary_costs

    # Two equal-workload distributions. Each press or pull contributes
    # secondary arm work. Pullover sets split their credit between two floors.
    definitions = {
        'p': dict(muscleGroups=['FRONT_CHEST'], secondaryMuscleGroups=['BACK_TRICEPS']),
        'r': dict(muscleGroups=['BACK_UPPER_BACK'], secondaryMuscleGroups=['FRONT_BICEPS']),
        's': dict(muscleGroups=['FRONT_CHEST', 'BACK_UPPER_BACK']),
        'b': dict(muscleGroups=['FRONT_BICEPS']),
        't': dict(muscleGroups=['BACK_TRICEPS'])}
    targets = {k: {'minimum': v} for k, v in dict(chest=9, back=9, biceps=6, triceps=6).items()}
    options = [(i, 0, None, dict(items=[{'definition_id': r}], count=n))
               for i, counts in enumerate(([6, 6, 3, 3, 3], [4, 4, 5, 4, 4]))
               for r, n in zip('prsbt', counts, strict=True)]
    sessions = [{'timesCompletedInAWeek': 1}]
    shared = _shared_primary_costs(options, sessions, definitions, targets)
    # Model each movement separately and link the five selections in a dose.
    options = [(i, day, slot, block) for i, (_, day, slot, block) in enumerate(options)]
    variables = [dict(lower=0, upper=1) for _ in options]
    rows = [(('choose',), 1, 1, 0, {0: 1, 5: 1})]
    for i in range(10):
        if i % 5:
            rows.append((('linked', i), 0, 0, 0, {i: 1, i - i % 5: -1}))
    costs = _shared_primary_costs(options, sessions, definitions, targets)
    scale = _direct_floor_tie(variables, rows, costs, options, sessions, definitions, targets, 21)
    assert shared == {0: 3, 1: 5}
    model = [{**v, 'objectiveCost': costs.get(i, 0)} for i, v in enumerate(variables)]
    status, choice = SolverSession(stable_search=True).solve(model, rows)
    assert status == 'optimal' and choice[:10] == [0] * 5 + [1] * 5
    assert Fraction(choice[-1], scale) == Fraction(2, 3)
    model[5]['objectiveCost'] += (scale + 1) * 22 ** 2
    status, choice = SolverSession(stable_search=True).solve(model, rows)
    assert status == 'optimal' and choice[0] == 1
