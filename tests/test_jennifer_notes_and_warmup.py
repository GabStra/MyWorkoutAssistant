import json
from pathlib import Path

import pytest

from workout_generator_pkg.domain_ops import (
    general_warmup_exercises, general_warmup_matches,
)
from workout_generator_pkg.exercise_contracts import EXERCISE_EMISSION_PROFILES
from workout_generator_pkg.planning_tools import build_draft_plan
from workout_generator_pkg.stage_prompts import EXERCISE_EXAMPLE
from test_workout_generator_planning_tools import planning_case


ROOT = Path(__file__).resolve().parents[1]


def _warmup_definition():
    return {
        'id': 'warmup-bike', 'name': 'Timed ride', 'exerciseType': 'COUNTDOWN',
        'equipmentId': None, 'bodyWeightPercentage': None,
        'requiredAccessoryEquipmentIds': [], 'muscleGroups': ['FRONT_QUADRICEPS'],
        'secondaryMuscleGroups': ['BACK_GLUTEAL'], 'exerciseCategory': None,
    }


def _warmup_plan(auto_start=None):
    day = {
        'id': 'W0', 'generalWarmupSeconds': 300,
        'generalWarmupDefinition': _warmup_definition(),
    }
    if auto_start is not None:
        day['generalWarmupAutoStart'] = auto_start
    return {'exercises': [], 'workouts': [day]}


def test_general_warmup_timer_starts_manually_by_default_and_honors_explicit_setting():
    default_timer = general_warmup_exercises(_warmup_plan())['W0']['sets'][0]
    assert default_timer['autoStart'] is False
    assert default_timer['autoStop'] is True

    configured = general_warmup_exercises(_warmup_plan(auto_start=True))['W0']
    assert configured['sets'][0]['autoStart'] is True
    assert general_warmup_matches(configured, configured['id'], 300, _warmup_definition(),
                                  auto_start=True)
    assert not general_warmup_matches(configured, configured['id'], 300, _warmup_definition())

    with pytest.raises(ValueError, match='boolean'):
        general_warmup_exercises(_warmup_plan(auto_start='yes'))

    assert EXERCISE_EXAMPLE['exercises'][0]['sets'][0]['autoStart'] is False
    countdown_example = EXERCISE_EMISSION_PROFILES['COUNTDOWN']['example_object']
    assert [item['autoStart'] for item in countdown_example['sets']
            if item['type'] == 'TimedDurationSet'] == [False, False]


def test_generated_notes_keep_effort_guidance_without_repeating_structured_quantities():
    equipment, requirements, _, draft = planning_case()
    plan = build_draft_plan(draft, equipment, requirements)
    notes = plan['exercises'][0]['notes']

    assert 'Working-set acceptance' in notes
    assert 'controlled range of motion' in notes
    assert 'complete all' not in notes
    assert 'working sets with' not in notes
    assert 'recovery rest' not in notes
    assert 'between sets' not in notes


def _artifact_exercises(workout):
    for component in workout['workoutComponents'][1:]:
        if component['type'] == 'Exercise':
            yield component
        elif component['type'] == 'Superset':
            yield from component['exercises']


def test_jennifer_artifact_notes_keep_rpe_and_athlete_cues_without_provenance():
    package = json.loads((ROOT / 'workouts/jennifer_4week_pdf_plan.json').read_text(encoding='utf-8'))
    spec = json.loads((ROOT / 'build/wod_session/resume_audit/pdf_prescription.json').read_text(encoding='utf-8'))
    forbidden = ('PDF pages', 'Photo correction', 'Notebook:', 'historical', 'source line')
    by_name = {}

    for workout, session in zip(package['workouts'], spec['sessions']):
        members = [member for block in session['blocks'] for member in block['members']]
        exercises = list(_artifact_exercises(workout))
        assert len(exercises) == len(members)
        for exercise, member in zip(exercises, members):
            notes = exercise['notes']
            assert f"RPE {member['rpe']['raw']}" in notes
            assert exercise['placementNotes'] == notes
            assert not any(marker in notes for marker in forbidden)
            assert 'complete all' not in notes
            assert len(notes) < 350
            expected_set_note = f"RPE {member['rpe']['raw']}.{' Reps per side.' if member['per_side'] else ''}"
            work_sets = [set_item for set_item in exercise['sets'] if set_item['type'] != 'RestSet']
            assert all(set_item['note'] == expected_set_note for set_item in work_sets)
            assert all(f"{member['reps']['raw']} reps" not in set_item['note'] for set_item in work_sets)
            by_name.setdefault(exercise['name'], []).append(notes)

    assert all('30 degrees' in note for note in by_name['CHEST SUPPORTED DUAL DB ROW'])
    assert all('hammer curl load per hand' in note
               for note in by_name['DUAL DB BICEPS CURL'])
    assert all('one dumbbell, not a pair' in note for note in by_name['DEAD BUG WITH DB'])
    assert all('not quantified in kg' in note for note in by_name['PALLOF PRESS CON ELASTICO'])


def test_jennifer_artifact_warmups_do_not_start_automatically():
    package = json.loads((ROOT / 'workouts/jennifer_4week_pdf_plan.json').read_text(encoding='utf-8'))
    warmups = [workout['workoutComponents'][0] for workout in package['workouts']]
    assert len(warmups) == 8
    assert all(warmup['name'] == warmup['nameOverride'] == 'Warm-up' for warmup in warmups)
    assert all(warmup['sets'][0]['autoStart'] is False for warmup in warmups)
    assert all(warmup['sets'][0]['autoStop'] is True for warmup in warmups)
