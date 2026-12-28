import json

import pytest

from exercise_library_generator_pkg.plan_claims import assess_claims
from exercise_library_generator_pkg.structured_discovery import enumerate_plans


def example():
    plan = next(p for p in enumerate_plans(dict(id='x', type='DUMBBELL'), {})
                if p['position'] == 'standing' and p['motion'] == 'flex' and p['joint'] == 'elbow'
                and p['gripHands'] == 1 and 'extension' not in p)
    text = dict(name='Hidden name', setupCue='Stand holding a dumbbell at your side.',
                executionCue='Bend the elbow and raise the load, then return under control.',
                jointAction='Hidden joint action')
    entry = dict(plan=plan, description=text, primaryType='DUMBBELL')
    reading = dict(position='standing', contact='grip', anchor='none', gripHands=1,
                   supportHands=0, supports=[], conflict=None, phases=[
                       dict(mode='effort', travel='up', connection='maintained',
                            actions=[['elbow', 'flex', 'sagittal']]),
                       dict(mode='eccentric', travel='down', connection='maintained',
                            actions=[['elbow', 'extend', 'sagittal']])])
    return entry, reading


def test_claims_are_blind_batched_and_keep_explicit_conflicts():
    entry, reading = example()
    calls = []

    def invoke(messages):
        data = json.loads(messages[-1]['content'])
        calls.append(data)
        assert set(data) == {'slots', 'terms', 'roles'}
        assert data['slots'].keys() == {'a', 'b'}
        assert all(set(slot) == {'setupCue', 'executionCue'} for slot in data['slots'].values())
        return json.dumps(dict(a=reading, b=dict(reading, conflict='Instruction releases load')))

    results = assess_claims(invoke, dict(a=entry, b=entry))
    assert len(calls) == 1
    assert results['a']['status'] == 'PASS'
    assert results['b']['status'] == 'REVIEW'
    assert results['b']['errors'] == ['Instruction releases load']


@pytest.mark.parametrize('change', [
    {'supports': ['hang']}, {'gripHands': True}, {'position': 'seated'}, {'anchor': 'up'},
    {'phases': []}, {'supportHands': 1}, {'contact': 'body'}, {'unknownField': 3},
])
def test_unconfirmed_claims_require_full_assessment(change):
    entry, reading = example()
    assert assess_claims(lambda _: json.dumps(dict(a=dict(reading, **change))), dict(a=entry)) == {}


@pytest.mark.parametrize('change', [
    {'travel': 'up'}, {'connection': 'lost'}, {'mode': 'effort'},
    {'actions': [['elbow', 'flex', 'sagittal']]}, {'actions': [['knee', 'extend', 'sagittal']]},
    {'actions': [['elbow', 'extend', 'frontal']]}, {'actions': [{}]},
])
def test_return_must_reverse_the_loaded_joint_and_maintain_contact(change):
    entry, reading = example()
    reading['phases'][1].update(change)
    assert assess_claims(lambda _: json.dumps(dict(a=reading)), dict(a=entry)) == {}


def test_complex_and_physically_conflicting_plans_use_full_checks():
    entry, _ = example()
    plan = entry['plan']
    variants = [dict(plan, extension={'kind': 'base'}), dict(plan, target='triceps'),
                dict(plan, supports={'s': 'balance'})]
    assert assess_claims(None, {str(i): dict(entry, plan=p) for i, p in enumerate(variants)}) == {}
