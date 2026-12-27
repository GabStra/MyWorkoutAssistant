"""Only the exact first-turn numeric intake can use the deterministic source check."""
import json

import pytest

from test_workout_generator_planning_tools import planning_case
from workout_generator_pkg import plan_review, planning_tools
from workout_generator_pkg.requirement_accounting import STRUCTURED_REQUIREMENTS_MARKER


def intake(change=None):
    equipment, policy, _, _ = planning_case()
    policy.pop('notes')
    policy.update(trainingDays=[0], minimumRestDaysBetweenSessions=1,
                  workingSetRIR={'minimum': 1, 'maximum': 2}, objectiveOrder=['workload_economy'],
                  executionRules=[dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=4),
                                  dict(kind='rest', context='straightSets', coverageKey=None,
                                       minimumSeconds=90, maximumSeconds=150)])
    if change == 'partial':
        policy.pop('workingSetRIR')
    source = STRUCTURED_REQUIREMENTS_MARKER + '\n' + json.dumps(policy)
    if change == 'extra':
        source += '\nAvoid overhead work.'
    messages = [dict(role='user', content=source),
                dict(role='assistant', tool_calls=[dict(id='intake', function=dict(
                    name='set_workout_requirements', arguments='{}'))]),
                dict(role='tool', tool_call_id='intake', content='Pending intake')]
    candidate = planning_tools.set_workout_requirements({}, messages, equipment)
    return equipment, messages, candidate


def test_pending_tool_checkpoint_allows_verified_intake_without_auto_approval(monkeypatch):
    equipment, messages, candidate = intake()
    monkeypatch.setattr(plan_review, '_review_call', lambda *a, **kw: pytest.fail('unexpected AI review'))
    result = plan_review.review_requirements(None, candidate, messages, equipment=equipment)
    assert result['passed']
    assert result['sourceReview']['codeAnsweredChecks'][0]['check'] == 'exact_structured_volume_intake'
    assert result['requirements'] == candidate['requirements']
    assert result['intakeNormalization'] == candidate['intakeNormalization']
    assert not planning_tools.requirements_approved(messages, result)


@pytest.mark.parametrize('change', ['partial', 'extra', 'preview', 'library', 'defaults'])
def test_nonmatching_intake_keeps_independent_source_review(monkeypatch, change):
    equipment, messages, candidate = intake(change)
    if change == 'preview':
        candidate['requirementsPreview'] += ' Unrequested change'
    if change == 'library':
        candidate['libraryFingerprint'] = 'stale'
    if change == 'defaults':
        candidate['intakeNormalization']['applicationDefaults'] = []
    calls = []
    def review(*args, **kwargs):
        calls.append(True)
        return '{"findings":[]}', None, None
    monkeypatch.setattr(plan_review, '_review_call', review)
    result = plan_review.review_requirements(None, candidate, messages, equipment=equipment)
    assert calls == [True] and result['passed']


def test_altered_user_number_fails_before_review():
    equipment, messages, candidate = intake()
    candidate['requirements']['workingSetRIR']['minimum'] = 0
    with pytest.raises(planning_tools.PlanningInputError, match='differs'):
        plan_review.review_requirements(None, candidate, messages, equipment=equipment)
