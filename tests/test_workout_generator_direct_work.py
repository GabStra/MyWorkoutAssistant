import pytest

from test_workout_generator_joint_prescriptions import prescription_case
from workout_generator_pkg.joint_planning import solve_prescribed_week


class History:
    fingerprint = 'history'

    def __init__(self, room, weekly_sets=6, peak_sets=3):
        self.room = room
        self.dose = dict(weeklySets=weekly_sets, peakSessionSets=peak_sets) if weekly_sets else {}

    def evidence(self, arguments, equipment):
        return {'exercises': [dict(reference=ref, status='comparable_records', loadHeadroom=dict(
            latestSessionHeaviestLoadKg=10, maximumSelectableLoadKg=self.room,
            nextHigherSelectableLoadKg=11, higherLoadOptionCount=10,
            strengthReference=dict(referenceOnly=False, repeatedDose=self.dose)))
            for ref in arguments['definition_ids']]}

    def load_suitability_errors(self, *args):
        return []


@pytest.mark.parametrize('allowance,history,cap,expected', [(None, History(20), 6, 2), (1, History(20), 6, 3),
    (2, History(20), 6, 3), (2, History(10), 6, 2), (2, History(20), 4, 2),
    (2, History(20, 0), 6, 2), (2, History(20, 2), 6, 2), (2, History(20, 3, 1), 6, 2)])
def test_direct_allowance_requires_progression_and_respects_effective_cap(allowance, history, cap, expected):
    equipment, policy, sessions = prescription_case()
    equipment['exerciseDefinitions'].append(dict(equipment['exerciseDefinitions'][0], id='triceps',
        name='Extension', muscleGroups=['BACK_TRICEPS'], secondaryMuscleGroups=[], exerciseCategory='ISOLATION'))
    sessions = sessions[:2]
    for day in sessions:
        day['exercises'][0]['numWorkSets'] = 2
        day['exercises'].append(dict(day['exercises'][0], definition_id='LIBRARY_1'))
    policy.update(sessionsPerWeek=2, objectiveOrder=['workload_economy', 'session_set_balance'],
        executionRules=[dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=4)],
        auditTargets=dict(weeklyEffectiveSets=dict(chest=dict(minimum=4, maximum=4),
            triceps=dict(minimum=4, maximum=cap)), perSessionEffectiveSets={}))
    if allowance:
        policy['directWorkAllowance'] = allowance
    result = solve_prescribed_week(sessions, policy, equipment, training_history=history,
        semantic_selection=dict(mode='selected_menu', definitionIds=['press', 'triceps']))
    assert result['feasible'] and not result['audit']['errors']
    assert result['audit']['weeklyVolume']['triceps']['direct'] == expected
    assert result['audit']['weeklyVolume']['triceps']['indirect'] == 2
    assert result['audit']['weeklyWorkingSets'] == expected + 4
    assert result.get('directWorkTradeoff', {}).get('addedSets', 0) == expected - 2


def test_projected_direct_set_uses_order_and_checks_session_limits():
    from workout_generator_pkg.direct_work import project_week
    definitions = {r: dict(id=r, equipmentId='station', exerciseType='WEIGHT', exerciseCategory=kind,
                           muscleGroups=[primary], planningProfile=dict(review='independent_pass',
                               inferred={'demands': ['grip'] if r != 'press' else []}))
                   for r, kind, primary in [('row', 'MODERATE_COMPOUND', 'BACK_UPPER_BACK'),
                                           ('press', 'MODERATE_COMPOUND', 'FRONT_CHEST'),
                                           ('curl', 'ISOLATION', 'FRONT_BICEPS')]}
    days = [[('row', 2), ('curl', 2)], [('press', 2), ('curl', 2)]]
    policy = dict(objectiveOrder=['workload_economy'], directWorkAllowance=1,
                  auditTargets=dict(weeklyEffectiveSets=dict(biceps=dict(minimum=5, maximum=7))))
    # The tied days need a one-set allowance without widening the existing spread.
    days.append([('press', 5)])
    menu = dict(directSets={'biceps': 4}, schedule=dict(days=days, setupChanges=0))
    source = dict(variables=[dict(members=[dict(day=i, reference=r)], minimumWhenSelected=2, upper=5)
                             for i, day in enumerate(days) for r, _ in day], features=[])
    pool = {r: dict(d, trainingEvidence=History(20).evidence({'definition_ids': [r]}, {})['exercises'][0])
            for r, d in definitions.items()}
    project_week(menu, pool, policy, definitions, source)
    assert menu['schedule']['projectedAdditions'] == [[1, 'curl', 'biceps']]
    assert menu['schedule']['sequenceCost'][-1] == 4
    source['features'].append(('cap', 0, 2, 0, [0, 0, 0, 1, 0]))
    project_week(menu, pool, policy, definitions, source)
    assert menu['schedule']['projectedAdditions'] == [[0, 'curl', 'biceps']]
    assert menu['schedule']['sequenceCost'][-1] == 5
