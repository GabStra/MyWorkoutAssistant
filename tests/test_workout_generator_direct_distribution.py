from math import inf
from fractions import Fraction

from workout_generator_pkg.direct_distribution import _profile, _ranked
from workout_generator_pkg.direct_work import _addition_choices
from test_workout_generator_direct_work import History


def _lift(ref, muscles):
    return dict(id=ref, exerciseType='WEIGHT', exerciseCategory='ISOLATION', muscleGroups=muscles,
                equipmentId='station')


def test_equal_weekly_sets_move_from_four_two_to_three_three_without_extra_visits():
    definitions = {'a': _lift('a', ['FRONT_BICEPS']), 'b': _lift('b', ['BACK_TRICEPS'])}
    targets = {m: dict(minimum=6) for m in ['biceps', 'triceps']}
    original = [dict(a=4, b=2), dict(a=2, b=4)]
    best = _ranked(original, definitions, targets, [0, 3], inf)[0]
    assert best == [dict(a=3, b=3)] * 2
    assert _ranked(best, definitions, targets, [0, 3], inf) == []
    assert original == [dict(a=4, b=2), dict(a=2, b=4)]


def test_calendar_includes_week_boundary_and_preserves_direct_days():
    definitions = {'a': _lift('a', ['FRONT_BICEPS']), 'b': _lift('b', ['BACK_TRICEPS'])}
    targets = {m: dict(minimum=4) for m in ['biceps', 'triceps']}
    days = [dict(a=2), dict(b=2), dict(a=2)]
    best = _ranked(days, definitions, targets, [0, 3, 6], inf)[0]
    assert 'a' in best[1]
    assert not _ranked(best, definitions, targets, [0, 3, 6], inf)
    assert not _ranked(days, definitions, targets, [], inf)


def test_secondary_credit_cannot_fill_a_direct_day_or_replace_split_work():
    shares = {'both': {'chest': Fraction(1, 2), 'back': Fraction(1, 2)}, 'press': {'chest': 1}}
    credits = {'both': {}, 'press': {'back': {'indirect': .5}}}
    peaks, spread, _, _ = _profile([dict(both=2), dict(press=4)], credits, shares, [])
    assert peaks[:4] == [-1, 2, 1, 2]
    assert peaks[4:] == [-2, 4, 4, 4]
    assert spread == [1, 1, Fraction(17, 25), Fraction(5, 9)]


def test_optional_direct_set_prefers_less_concentrated_day_on_volume_tie():
    definitions = {'curl': _lift('curl', ['FRONT_BICEPS']), 'fly': _lift('fly', ['FRONT_CHEST'])}
    days = [dict(timesCompletedInAWeek=1, exercises=[dict(definition_id=r, numWorkSets=n)
             for r, n in entries]) for entries in [[('curl', 3), ('fly', 2)], [('curl', 2), ('fly', 3)], [('fly', 6)]]]
    policy = dict(directWorkAllowance=1, executionRules=[dict(kind='workSets', coverageKey=None,
                  minimumSets=2, maximumSets=6)], auditTargets=dict(weeklyEffectiveSets=dict(
                  biceps=dict(minimum=6, maximum=8))))
    audit = dict(workouts=[dict(workingSets=n) for n in [5, 5, 6]], weeklyVolume=dict(biceps=dict(direct=5, effective=6)))
    def pool(refs):
        return {r: dict(definitions[r], trainingEvidence=History(20).evidence({'definition_ids': [r]}, {})['exercises'][0])
                for r in refs}
    choices = list(_addition_choices(days, audit, policy, definitions, pool))
    assert choices[0][-1] == ((1, 'curl', 'biceps'),)
