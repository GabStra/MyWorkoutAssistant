from copy import deepcopy

from workout_generator_pkg.menu_screening import _compatible_band, _rank_direct_coverage, _shared_excess


def test_two_floors_must_depend_on_same_exercise_and_sets_count_only_once():
    weekly = {key: {'minimum': n} for key, n in [('chest', 9), ('back', 10), ('shoulders', 7)]}
    menu = {'sharedDirectSets': {'a': {'sets': 5, 'targets': ['chest', 'back']},
                                 'b': {'sets': 6, 'targets': list(weekly)}}}
    assert _shared_excess(menu, weekly) == 2


def test_schedule_prefers_compatible_prescription_and_preserves_credit():
    row = dict(exerciseType='WEIGHT', exerciseCategory='HEAVY_COMPOUND',
               trainingEvidence=dict(status='comparable_records', latestComparableSession={
                   'performances': [{'repCountingMode': 'TOTAL'}]}, loadHeadroom={'progression': {
                       'topReps': 8, 'repCountingMode': 'TOTAL', 'context': 'straightSets',
                       'latestEndReason': 'COMPLETED'}}))
    assert _compatible_band(row)
    other = deepcopy(row)
    other['trainingEvidence']['loadHeadroom']['progression']['topReps'] = 18
    assert not _compatible_band(other)
    menus = [dict(definition_ids=[ref], directSets={'chest': 4}, workingSets=4,
                  schedule={'days': [[[ref, 4]]]}) for ref in ('other', 'matched')]
    _rank_direct_coverage(menus, {'other': other, 'matched': row}, {'chest': {'minimum': 4}})
    assert [m['schedule']['unmatchedBandSets'] for m in menus] == [0, 4]
    assert all(m['directSets'] == {'chest': 4} for m in menus)


def test_joint_tie_compares_weekly_dependency_and_daily_heavy_work_after_balance():
    from workout_generator_pkg.cp_solver import SolverSession
    from workout_generator_pkg.joint_planning import _shared_concentration_tie

    definitions = {
        'p': dict(muscleGroups=['FRONT_CHEST'], exerciseCategory='HEAVY_COMPOUND'),
        'r': dict(muscleGroups=['BACK_UPPER_BACK'], exerciseCategory='HEAVY_COMPOUND'),
        's': dict(muscleGroups=['FRONT_CHEST', 'BACK_UPPER_BACK'], exerciseCategory='MODERATE_COMPOUND')}
    weekly = {'chest': dict(minimum=6, minimumDirect=4), 'back': dict(minimum=6)}
    sessions = [{'timesCompletedInAWeek': 1}] * 2
    # All choices have ten sets, at least six direct sets on each target.
    # First stacks both heavy movements. Second uses four shared sets.
    # Third separates the two lifts with only two shared sets.
    weeks = [[('p', 0, 4), ('r', 0, 4), ('s', 1, 2)],
             [('p', 0, 3), ('r', 1, 3), ('s', 0, 4)],
             [('p', 0, 4), ('r', 1, 4), ('s', 1, 2)]]
    options = [(i, day, None, dict(items=[{'definition_id': ref}], count=count))
               for i, week in enumerate(weeks) for ref, day, count in week]
    model = [dict(lower=0, upper=1) for _ in weeks]
    rows = [(('choose',), 1, 1, 0, {0: 1, 1: 1, 2: 1})]
    costs = {}
    _shared_concentration_tie(model, rows, costs, options, sessions, definitions, weekly, 10, 6, 2)
    for i, row in enumerate(model):
        row['objectiveCost'] = costs.get(i, 0)
    solver = SolverSession(stable_search=True)
    status, choice = solver.solve(model, rows)
    assert status == 'optimal' and choice[:3] == [0, 0, 1]
    # A binding user choice cannot be displaced by the soft penalty.
    status, choice = solver.solve(model, rows + [(('required',), 1, 1, 0, {0: 1})])
    assert status == 'optimal' and choice[:3] == [1, 0, 0]


def test_complete_schedules_rank_by_heavy_exposure_before_history_ties():
    weekly = {'chest': {'minimum': 4, 'minimumDirect': 2}}
    menu = dict(definition_ids=['press'], directSets={'chest': 4}, workingSets=4)
    schedule = dict(days=[[['press', 4]]], sharedAccessoryChangeDays=0, mainMovementDays=1)
    menus = [deepcopy(menu)] + [dict(menu, schedule=dict(schedule, sequenceCost=[0, n, 0, 0, 0, 0, 0]))
                                for n in (4, 0)]
    _rank_direct_coverage(menus, {'press': {}}, weekly)
    assert [m.get('schedule', {}).get('sequenceCost', [None, None])[1] for m in menus] == [0, 4, None]
