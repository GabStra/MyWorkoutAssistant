"""Role constraints must hold from approved intake through the exported set audit."""
import copy

import pytest

from test_workout_generator_planning_tools import planning_case
from test_workout_generator_programming_audit import _exercise, _package
from test_workout_generator_joint_prescriptions import prescription_case
from workout_generator_pkg.allocation import allocate_prepared_sets
from workout_generator_pkg.generation_audit import (
    audit_workout_package, validate_audit_targets, weekly_volume_within_bounds)
from workout_generator_pkg.joint_planning import solve_prescribed_week
from workout_generator_pkg.plan_contract import ContractValidationError
from workout_generator_pkg.planning_tools import set_workout_requirements, workout_requirements_tool


def test_independent_weekly_limits_survive_intake_and_do_not_create_session_limits():
    gear, requirements, *_ = planning_case()
    weekly = requirements['auditTargets']['weeklyEffectiveSets']
    weekly['triceps'] = dict(minimum=0, maximum=None, minimumDirect=2, maximumIndirect=2.5)
    source = [{'role': 'user', 'content': 'Require 2 direct triceps sets, at most 2.5 weighted indirect.'}]
    result = set_workout_requirements(copy.deepcopy(requirements), source, gear)
    assert result['requirements']['auditTargets'] == requirements['auditTargets']
    assert 'direct ≥ 2, weighted indirect ≤ 2.5' in result['requirementsPreview']
    schema = workout_requirements_tool(gear)['function']['parameters']['properties']['auditTargets']
    for key in ('minimumDirect', 'maximumIndirect'):
        assert key in schema['properties']['weeklyEffectiveSets']['properties']['triceps']['properties']
        assert key not in schema['properties']['perSessionEffectiveSets']['properties']['triceps']['properties']


@pytest.mark.parametrize('bad', [
    {'minimumDirect': -1}, {'minimumDirect': True}, {'minimumDirect': 1.5},
    {'minimumDirect': 7}, {'maximumIndirect': -1}, {'maximumIndirect': .25},
    {'maximumIndirect': False}, {'maximumIndirect': float('nan')}])
def test_invalid_role_limits_fail_closed(bad):
    with pytest.raises(ContractValidationError):
        validate_audit_targets(dict(weeklyEffectiveSets=dict(chest=dict(minimum=0, maximum=6, **bad))))


def test_equal_effective_doses_can_violate_both_roles_and_zero_cap_is_binding():
    package = _package(_exercise('curl', 10, 2, primary=['FRONT_BICEPS']),
                       _exercise('row', 10, 4, primary=['BACK_UPPER_BACK'], secondary=['FRONT_BICEPS']))
    bounds = dict(minimum=4, maximum=4, minimumDirect=3, maximumIndirect=0)
    targets = dict(weeklyEffectiveSets=dict(biceps=bounds), perSessionEffectiveSets={})
    report = audit_workout_package(package, targets)
    assert report['weeklyVolume']['biceps'] == dict(direct=2, indirect=2, effective=4)
    assert not weekly_volume_within_bounds(report['weeklyVolume']['biceps'], bounds)
    assert {issue['code'] for issue in report['errors']} == {
        'weekly_direct_below_minimum', 'weekly_indirect_above_maximum'}
    replacement = _package(_exercise('curl', 10, 4, primary=['FRONT_BICEPS']))
    assert not audit_workout_package(replacement, targets)['errors']
    with pytest.raises(ContractValidationError):
        validate_audit_targets(dict(perSessionEffectiveSets=dict(biceps=bounds)))


def test_preparation_counts_frequency_and_rejects_missing_direct_work():
    sessions = [dict(timesCompletedInAWeek=2, exercises=[
        dict(definition_id='LIBRARY_0', numWorkSets=2, superset=None, allocationBounds=dict(minimum=1, maximum=5))])]
    pool = dict(LIBRARY_0=dict(creditsPerWorkingSet={'chest': {'direct': 1}, 'triceps': {'indirect': .5}}))
    limits = dict(chest=dict(minimum=0, maximum=None, minimumDirect=6),
                  triceps=dict(minimum=0, maximum=None, maximumIndirect=3))
    requirements = dict(auditTargets=dict(weeklyEffectiveSets=limits, perSessionEffectiveSets={}))
    result = allocate_prepared_sets(sessions, pool, requirements, select_movements=True)
    assert result['feasible'] and result['sessions'][0]['exercises'][0]['numWorkSets'] == 3
    limits['triceps']['maximumIndirect'] = 2.5
    assert not allocate_prepared_sets(sessions, pool, requirements, select_movements=True)['feasible']
    limits['triceps'] = dict(minimum=0, maximum=None, minimumDirect=1)
    assert not allocate_prepared_sets(sessions, pool, requirements, select_movements=True)['feasible']


def test_joint_solver_enforces_weighted_caps_alongside_original_range():
    equipment, requirements, days = prescription_case()
    limits = requirements['auditTargets']['weeklyEffectiveSets']
    limits['triceps'] = dict(minimum=0, maximum=None, maximumIndirect=7.5)
    result = solve_prescribed_week(days, requirements, equipment)
    assert result['feasible'] and result['audit']['weeklyVolume']['triceps']['indirect'] == 7.5
    limits['chest']['minimumDirect'] = 16
    assert not solve_prescribed_week(days, requirements, equipment)['feasible']
