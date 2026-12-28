from copy import deepcopy

import pytest

from exercise_library_generator_pkg.muscle_roles import apply_plan_roles
from workout_generator_pkg.library_profiles import muscle_participation


@pytest.fixture
def row():
    return dict(muscleGroups=['BACK_UPPER_BACK', 'BACK_LOWER_BACK', 'FRONT_ABS', 'BACK_TRAPEZIUS'],
                secondaryMuscleGroups=['BACK_DELTOIDS'])


PLAN = dict(target='back', torso='braced', mode='effort', joint='multiple')


def test_moving_target_keeps_assistants_and_bracing_credit(row):
    apply_plan_roles(row, PLAN)
    apply_plan_roles(row, PLAN)
    assert row['muscleGroups'] == ['BACK_UPPER_BACK', 'BACK_TRAPEZIUS']
    assert row['secondaryMuscleGroups'] == ['BACK_DELTOIDS', 'BACK_LOWER_BACK', 'FRONT_ABS']
    assert muscle_participation(row) == dict(primary=['back', 'traps'],
                                             secondary=['abs', 'lowerBack', 'shoulders'])


@pytest.mark.parametrize('change', [
    dict(target='abs'), dict(target='chest'), dict(mode='brace'), dict(mode='cyclic'),
    dict(torso='moving'), dict(joint='trunk'), dict(joint=None),
    dict(extension=dict(kind='sequence', following=dict(PLAN, target='lowerBack'))),
])
def test_role_uncertainty_or_direct_trunk_work_preserves_input(row, change):
    original = deepcopy(row)
    apply_plan_roles(row, dict(PLAN, **change))
    assert row == original


def test_sourced_correction_retains_priority(row, monkeypatch):
    monkeypatch.setattr('exercise_library_generator_pkg.muscle_roles.reviewed_muscle_correction',
                        lambda _: {'primary': ['FRONT_ABS']})
    original = deepcopy(row)
    apply_plan_roles(row, PLAN)
    assert row == original
