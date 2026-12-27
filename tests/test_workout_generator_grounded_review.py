import copy

import pytest

from workout_generator_pkg.history_relevance import return_guidance, return_to_training
from workout_generator_pkg.review_subjects import advisory_evidence, ground_advisories


def test_repeated_curls_and_audited_primary_work_replace_unverified_claims():
    ids = ['press', 'curl1', 'pull', 'curl2']
    context = dict(requirements=dict(auditTargets=dict(weeklyEffectiveSets={'biceps': {}, 'hamstrings': {}})),
        draft=dict(exercises=[dict(id=k, libraryDefinitionId=k.rstrip('12')) for k in ids],
                   libraryDefinitions={r: dict(name=r.title()) for r in ['press', 'pull', 'curl']}),
        audit=dict(workouts=[dict(volume=dict(biceps=dict(direct=n), hamstrings=dict(direct=0)),
                                  contributions=[dict(exerciseId=k, credits=dict(biceps=dict(direct=n)))])
                             for k, n in [('curl1', 2), ('curl2', 3)]]),
        finalArtifact=dict(workouts=[dict(name=name, components=[dict(type='Exercise', id=k) for k in day])
                                     for name, day in [('Monday', ids[:2]), ('Friday', ids[2:])]]))
    original = 'All five hamstring sets are together. Both curls immediately follow pulling work.'
    finding = dict(reviewJudgment='concentration_tradeoff', action='advisory',
                   subjectExerciseRefs=['EXERCISE_1', 'EXERCISE_3'], qualitativeRationale=original)
    review = dict(findings=[finding])
    ground_advisories(review, context)
    assert 'Biceps direct sets in session order are 2, 3' in finding['qualitativeRationale']
    assert 'Curl follows Press' in finding['qualitativeRationale']
    assert 'Curl follows Pull' in finding['qualitativeRationale']
    assert 'hamstring' not in finding['qualitativeRationale']
    assert review['unverifiedReviewerComments'][0]['text'] == original
    assert advisory_evidence(dict(finding, action='repair'), context) is None


@pytest.mark.parametrize('age,expected', [(None, False), (90, False), (91, True)])
def test_gap_guidance_uses_only_strength_work_and_approved_rir(age, expected):
    plan = dict(exercises=[dict(id='press', exerciseType='WEIGHT', numWorkSets=3),
                           dict(id='bike', exerciseType='COUNTDOWN', numWorkSets=5)],
                workouts=[dict(exerciseIds=['press', 'bike'], timesCompletedInAWeek=2)])
    policy = dict(workingSetRIR=dict(minimum=1, maximum=2))
    before = copy.deepcopy((plan, policy))
    assessment = return_to_training(plan, policy, dict(strength=dict(daysSinceLatest=age, latest='2026-07-21')))
    assert bool(assessment) == expected
    if expected:
        assert assessment['weeklyStrengthSets'] == 6 and assessment['peakSessionStrengthSets'] == 3
        assert 'Start at 2 RIR' in return_guidance(assessment)
    assert (plan, policy) == before


def test_gap_preserves_minimum_and_defers_only_discretionary_sets():
    from types import SimpleNamespace
    from workout_generator_pkg.direct_work import improve_direct_work
    from test_workout_generator_joint_prescriptions import prescription_case
    equipment, policy, sessions = prescription_case()
    policy['directWorkAllowance'] = 2
    seed = dict(sessions=sessions, audit=dict(weeklyWorkingSets=12), directPlacement={})
    history = SimpleNamespace(exposure=dict(strength=dict(daysSinceLatest=159, latest='2026-07-21')))
    result = improve_direct_work(seed, sessions, policy, equipment, dict(training_history=history))
    assert result['directWorkTradeoff']['addedSets'] == 0
    assert result['directWorkTradeoff']['minimumWorkingSets'] == 12
    assert result['sessions'] == sessions and 'directWorkTradeoff' not in seed
