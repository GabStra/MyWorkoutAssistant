"""Direct workload trade-offs require an explicit, bounded and compatible policy."""
import json

import pytest

from test_workout_generator_structured_intake_review import intake
from workout_generator_pkg import plan_review, planning_tools
from workout_generator_pkg.programming_policy import normalize_programming_policy, programming_policy_errors


def _source(allowance):
    equipment, messages, _ = intake()
    marker, raw = messages[0]['content'].split('\n', 1)
    policy = json.loads(raw)
    policy.update(directWorkAllowance=allowance,
                  objectiveOrder=['workload_economy', 'session_set_balance', 'session_exercise_balance'])
    messages[0]['content'] = marker + '\n' + json.dumps(policy)
    return equipment, messages


@pytest.mark.parametrize('allowance', [1, 2])
def test_allowance_preserved_by_structured_review_and_confirmation(allowance, monkeypatch):
    equipment, messages = _source(allowance)
    candidate = planning_tools.set_workout_requirements({}, messages, equipment)
    monkeypatch.setattr(plan_review, '_review_call', lambda *a, **kw: pytest.fail('unexpected AI review'))
    result = plan_review.review_requirements(None, candidate, messages, equipment=equipment)
    assert result['sourceReview']['codeAnsweredChecks'][0]['check'] == 'exact_structured_volume_intake'
    assert normalize_programming_policy(result['requirements'])['directWorkAllowance'] == allowance
    assert f'up to {allowance} additional working set' in result['requirementsPreview']
    assert not planning_tools.requirements_approved(messages, result)
    candidate['requirements']['directWorkAllowance'] = 3 - allowance
    with pytest.raises(planning_tools.PlanningInputError, match='differs'):
        plan_review.review_requirements(None, candidate, messages, equipment=equipment)


@pytest.mark.parametrize('allowance', [0, 3, 1.5, True])
def test_invalid_allowance_cannot_enter_structured_policy(allowance):
    equipment, messages = _source(allowance)
    with pytest.raises(planning_tools.PlanningInputError, match='directWorkAllowance'):
        planning_tools.set_workout_requirements({}, messages, equipment)


@pytest.mark.parametrize('order,tiers', [
    ([], []), (['session_set_balance', 'workload_economy'], []),
    (['workload_economy', 'setup_economy'], []),
    (['workload_economy'], [[{'metric': 'session_set_balance', 'target': 0, 'scale': 1}]])])
def test_allowance_never_overrides_another_priority(order, tiers):
    errors = programming_policy_errors(dict(objectiveOrder=order, objectiveTiers=tiers, directWorkAllowance=2))
    assert any(error['path'] == '/directWorkAllowance' for error in errors)
