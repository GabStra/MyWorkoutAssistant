import copy

from test_workout_generator_joint_prescriptions import prescription_case
from workout_generator_pkg import joint_planning as joint


def test_indivisible_proven_week_keeps_selection_proof_and_rejects_stale_values():
    equipment, requirements, sessions = prescription_case()
    sessions = sessions[:2]
    requirements.update(sessionsPerWeek=2,
        objectiveOrder=['workload_economy', 'session_set_balance', 'session_exercise_balance'],
        executionRules=[dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=4)])
    requirements['auditTargets'] = dict(weeklyEffectiveSets=dict(chest=dict(minimum=5, maximum=5)),
                                         perSessionEffectiveSets={})
    for day in sessions:
        day['exercises'][0]['numWorkSets'] = 3
    result = joint.solve_prescribed_week(sessions, requirements, equipment,
        semantic_selection=dict(mode='selected_menu', definitionIds=['press']))

    assert result['status'] == result['jointModelStatus'] == 'optimal'
    assert not result['audit']['errors']
    assert [stage['value'] for stage in result['objectiveProgress']] == [5, 1, 0]
    assert sorted(day['workingSets'] for day in result['audit']['workouts']) == [2, 3]
    assert not joint._needs_session_rebalancing(result, requirements, equipment=equipment)
    assert 'finalOrdering' not in result
    for changes in ({'status': 'feasible'}, {'priorObjectiveBoundsProven': False}, {'value': 2}):
        stale = copy.deepcopy(result)
        stale['objectiveProgress'][1].update(changes)
        assert joint._needs_session_rebalancing(stale, requirements, equipment=equipment)
    result['sessions'][0]['exercises'][0]['numWorkSets'] += 2
    assert joint._needs_session_rebalancing(result, requirements, equipment=equipment)
