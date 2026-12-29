"""One set of hard weekly constraints from recipe selection through the exported audit."""
import json
from pathlib import Path

from workout_generator_pkg import generation_pipeline, joint_planning


def exposure(session, reference, low, high, quality):
    return dict(session=session, movement='horizontal push', quality=quality,
                exerciseReferences=[reference], minimumSets=5, maximumSets=6,
                minimumReps=low, maximumReps=high)


def test_solver_rotates_the_same_movement_across_three_full_sessions():
    from test_workout_generator_joint_prescriptions import prescription_case

    equipment, requirements, sessions = prescription_case()
    rows = []
    for day, (lo, hi, quality) in zip(sessions, [(4, 6, 'strength'), (8, 10, 'size'), (12, 15, 'endurance')]):
        day['exercises'][0].update(minReps=lo, maxReps=hi, numWorkSets=5)
        rows.append(exposure(day['name'], 'press', lo, hi, quality))
    # Make the source placement wrong while retaining a feasible menu.
    sessions[0]['exercises'], sessions[1]['exercises'] = sessions[1]['exercises'], sessions[0]['exercises']
    requirements['auditTargets'].update(trainingRotation=rows, maximumSessionSeconds=1200)
    result = joint_planning._solve_prescribed_week(sessions, requirements, equipment, _selection_only=True)
    assert result['feasible'], result
    assert [s['exercises'][0]['minReps'] for s in result['sessions']] == [4, 8, 12]
    assert all(r['qualifyingSets'] >= 5 for r in result['audit']['trainingRotation'])


def test_approved_week_survives_review_and_compilation(tmp_path, monkeypatch):
    from test_workout_generator_compiler_export import confirmed_recipe
    from test_workout_generator_planning_tools import planning_case

    def constrained_case():
        equipment, requirements, stored, draft = planning_case()
        requirements['auditTargets'].update(maximumSessionSeconds=660,
            trainingRotation=[exposure('Day A', 'LIBRARY_0', 8, 10, 'hypertrophy')])
        draft['workouts'][0]['exercises'][0]['repDurationSeconds'] = 5
        return equipment, requirements, stored, draft

    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case', constrained_case)
    equipment, messages = confirmed_recipe(monkeypatch)
    assert '11m 00s' in messages[-2]['content'] and 'hypertrophy' in messages[-2]['content']
    result = generation_pipeline.execute_workout_generation(None, messages, provided_equipment=equipment,
                                                            script_dir=str(tmp_path))
    assert result['success'], result.get('error')
    report = json.loads(Path(result['filepath']).with_suffix('.audit.json').read_text())
    assert not report['errors']
    assert report['trainingRotation'][0]['qualifyingSets'] == 5
    assert report['workouts'][0]['durationEstimate']['seconds'] == 660


def test_solver_charges_preparation_once_and_only_nonterminal_recovery():
    from test_workout_generator_joint_prescriptions import two_recipe_order_case
    from test_workout_generator_deterministic_emission import _warmup_library

    equipment, requirements, sessions = two_recipe_order_case()
    warmup = _warmup_library()
    equipment['exerciseDefinitions'].append(warmup)
    equipment['equipments'] = [dict(id=warmup['equipmentId'], name='Bike', type='CARDIO_MACHINE')]
    requirements.update(generalWarmupSeconds=300, generalWarmupDefinitionId=warmup['id'])
    for item in sessions[0]['exercises']:
        item['restAfterExerciseSeconds'] = 60
    requirements['auditTargets']['maximumSessionSeconds'] = 1500
    solved = joint_planning.solve_prescribed_week(sessions, requirements, equipment)
    assert solved['feasible'], solved
    estimate = solved['audit']['workouts'][0]['durationEstimate']
    assert estimate['seconds'] == 1500
    assert estimate['breakdown']['warmupSeconds'] == 300
    assert estimate['breakdown']['setupSeconds'] == 20
    assert estimate['breakdown']['transitionSeconds'] == 60
    requirements['auditTargets']['maximumSessionSeconds'] = 1499
    rejected = joint_planning.solve_prescribed_week(sessions, requirements, equipment)
    assert not rejected['feasible'] and rejected['status'] == 'infeasible'


def test_only_stable_references_can_survive_across_blocks():
    import pytest
    from workout_generator_pkg.periodization import PlanSpec

    with pytest.raises(ValueError, match='stable definition IDs'):
        PlanSpec(goals=['strength'], start_date='2031-01-01', weeks=4, sessions_per_week=1,
                 training_rotation=[exposure('A', 'LIBRARY_0', 4, 6, 'strength')])


def test_reused_export_respects_prescribed_tempo_and_new_ceiling(tmp_path, monkeypatch):
    import pytest
    import workout_generator_mcp as server
    from test_workout_generator_compiler_export import confirmed_recipe
    from test_workout_generator_planning_tools import planning_case

    def slow_press():
        equipment, requirements, stored, draft = planning_case()
        draft['workouts'][0]['exercises'][0]['repDurationSeconds'] = 5
        return equipment, requirements, stored, draft

    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case', slow_press)
    equipment, messages = confirmed_recipe(monkeypatch)
    result = generation_pipeline.execute_workout_generation(None, messages, provided_equipment=equipment,
                                                            script_dir=str(tmp_path))
    assert result['success'], result.get('error')
    monkeypatch.setattr(server, 'get_generation_status', lambda _: dict(status='completed', filepath=result['filepath']))
    assert server._completed_prescription('saved', dict(maximumSessionSeconds=660))['weekly_strength_sets'] == 5
    with pytest.raises(ValueError, match='exceeds 659s'):
        server._completed_prescription('saved', dict(maximumSessionSeconds=659))


def test_unavailable_rotation_is_reported_at_intake():
    import pytest
    from workout_generator_pkg.planning_tools import PlanningInputError, set_workout_requirements
    from test_workout_generator_planning_tools import planning_case

    equipment, requirements, _, _ = planning_case()
    requirements['auditTargets']['trainingRotation'] = [exposure('A', 'unknown', 4, 6, 'strength')]
    with pytest.raises(PlanningInputError, match='No approved exercise'):
        set_workout_requirements(requirements, [dict(role='user', content='Use my approved rotation.')], equipment)
