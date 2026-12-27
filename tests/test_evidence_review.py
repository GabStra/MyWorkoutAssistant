import json
from copy import deepcopy

import pytest

from exercise_library_generator_pkg.evidence_review import adjudicate, evidence
from exercise_library_generator_pkg.planning_profiles import _cue_reviews
from exercise_library_generator_pkg.structured_discovery import _matching_trajectories


PLAN = dict(contact='handle', anchor='down', travel='up', gripHands=1, supportHands=0,
            supports={'S1': 'bench_flat'}, mode='effort', position='seated', joint='shoulder', motion='flex')
CUES = dict(setupCue='Sit on a flat bench with a low pulley.', executionCue='Lift the handle up.',
            jointAction='Shoulder flexion.')
VOTE = dict(claim='cable_shortens', objectionQuote='shortens the cable', cueQuote='Lift the handle up',
            reason='Upward travel increases distance from a low pulley.')


@pytest.mark.parametrize('second', [None, dict(VOTE, claim='missing_equipment_role'),
                                    dict(VOTE, cueQuote='not in the cues'), dict(VOTE, objectionQuote='invented'),
                                    dict(VOTE, claim='other'), dict(VOTE, reason=''), VOTE])
def test_two_grounded_votes_or_original_hold(second):
    responses = iter([VOTE, second])
    receipt = adjudicate(lambda _: json.dumps(next(responses)), {}, PLAN, CUES,
                         {'fidelity': 'Raising the hand shortens the cable.'})
    assert receipt['cleared'] is (second == VOTE)
    assert receipt['objections']['fidelity'].startswith('Raising')


def test_cannot_infer_opposition_from_mixed_axes_or_invent_support():
    facts = evidence(dict(PLAN, supports={}, extension=dict(kind='diagonal',
                          anchor=['down', 'forward'], travel=['up', 'forward'])))
    assert 'cable_shortens' not in facts and 'missing_equipment_role' not in facts
    assert 'floor_requires_equipment' in evidence(dict(PLAN, position='kneeling'))
    assert 'fixed_elbow_prevents_translation' in evidence(dict(
        PLAN, position='prone', joint='scapula', motion='retract', anchor='none', contact='grip'))


def test_cue_conflict_has_priority_and_disputes_are_recorded():
    for text, clear in [(CUES, True), (dict(CUES, jointAction='Shoulder'), False)]:
        disputes = {}
        reviews = dict.fromkeys(CUES, 'ok')
        reviews['executionCue'] = 'Raising the hand shortens the cable.'
        replies = iter([{'M0': reviews}] + ([VOTE, VOTE] if clear else []))
        slots = dict(M0=dict(physicalPlan=dict(plan=PLAN, cues=text)))
        result = _cue_reviews(None, lambda *a, **k: json.dumps(next(replies)), slots, disputes)
        assert (result['M0']['executionCue'] == 'ok') == clear
        assert bool(disputes) == clear


def test_only_incidental_constant_states_can_be_omitted():
    path = [dict(travel='up', startJoints=dict(hip='flexed'), joints=dict(hip='neutral'))]
    extra = deepcopy(path)
    extra[0]['joints']['knee'] = extra[0]['startJoints']['knee'] = 'bent'
    assert _matching_trajectories(path, extra)
    assert not _matching_trajectories(path, [dict(path[0], travel='down')])
    conflicting = deepcopy(extra)
    conflicting[0]['joints']['knee'] = conflicting[0]['startJoints']['knee'] = 'straight'
    assert not _matching_trajectories(extra, conflicting)
    extra[0]['joints']['knee'] = 'straight'
    assert not _matching_trajectories(path, extra)


def test_unilateral_side_language_preserves_paired_cues():
    from exercise_library_generator_pkg.plan_cues import oriented_action

    cue = 'Draw your elbow down toward your sides.'
    plan = dict(PLAN, pattern='vertical_pull', laterality='unilateral', plane='frontal')
    assert oriented_action(plan, cue).endswith('toward your side.')
    assert oriented_action(plan, 'Move out to the sides.') == 'Move out to the side.'
    assert oriented_action(dict(plan, gripHands=2, laterality='bilateral'), cue) == cue


def test_disjoint_errors_need_two_clean_blind_readings():
    from exercise_library_generator_pkg.structured_discovery import assess_phases
    from test_phase_kinematics import plan, sequence

    first = sequence()
    first['phases'][2]['actions'][0]['pivot'] = 'fixed_below'
    second = dict(sequence(), supports=['balance'])
    entry = dict(plan=plan(), description=dict(CUES, name='Unknown', setupCue='Stand with the load.',
                 executionCue='Rise then curl.'), rigid=False, primaryType='DUMBBELLS')

    def check(last):
        replies = iter([second, sequence(), last])
        def read(messages):
            slots = json.loads(messages[-1]['content'])['slots']
            key, = slots
            assert set(slots[key]) == {'setupCue', 'executionCue'}
            return json.dumps({key: next(replies)})
        return assess_phases(read, {'x': entry}, {'x': first}, evidence_review=True)['x']

    result = check(sequence())
    assert result['status'] == 'PASS' and len(result['confirmations']) == 2
    assert result['errors'] and result['secondErrors']
    assert check(second)['status'] == 'REVIEW'
