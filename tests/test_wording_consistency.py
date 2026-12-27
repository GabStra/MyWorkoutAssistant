from copy import deepcopy
from pathlib import Path

import pytest

from exercise_library_generator_pkg.phase_review import observed_conflicts
from exercise_library_generator_pkg.evidence_gaps import reconcile, Gap
from exercise_library_generator_pkg.mechanics import SECOND_LINE


@pytest.fixture
def benchmark(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'benchmarks/exercise_generalization'))
    import consistency
    import score_consistency
    return consistency, score_consistency


def test_rewrite_preserves_metadata_and_evidence_availability(benchmark):
    runner, _ = benchmark
    original = dict(n=1, setupCue='Stand', executionCue='Lift', jointAction=None)
    row = dict(id='x', planningProfile=dict(inferred=dict(setupCue='Stand', executionCue='Lift', bench='flat')))
    new = runner.render(row, original, dict(original, executionCue='Raise'))
    assert new['planningProfile']['inferred'] == dict(setupCue='Stand', executionCue='Raise', bench='flat')
    assert row['planningProfile']['inferred']['executionCue'] == 'Lift'
    for invalid in [dict(original, n=2), dict(original, jointAction='Flex'), dict(original, executionCue='')]:
        with pytest.raises(ValueError):
            runner.render(row, original, invalid)


def test_wrong_consensus_and_control_flips_are_distinct(benchmark):
    _, scorer = benchmark
    decision = dict(id='x', status='PASS', reasons=[])
    batches = {k: [dict(n=1, name='test', expected='issue', inputHash=k if k!='repeat' else 'source',
                        mechanics=decision, execution=decision, catalogue=decision)] for k in scorer.VARIANTS}
    batches['repeat'][0]['catalogue'] = dict(decision, status='REVIEW', reasons=['gap'])
    r = scorer.score(batches)
    assert r['stable'] == r['alwaysWrong'] == r['repeatFlip'] == 1
    assert r['correct'] == r['wordingFlips'] == 0
    batches['repeat'][0]['inputHash'] = 'other'
    with pytest.raises(ValueError):
        scorer.score(batches)


def test_hand_load_must_be_exclusive_and_simultaneous():
    facts = dict(laterality='bilateral')
    row = dict(planningProfile=dict(inferred=facts))
    result = dict(contactConstraints=dict(workingArm='both', supportHands='none', driver='elbow'),
                  profile=dict(sharedGrip='no'), contract=dict(requirements=dict(hand_loads='single')),
                  physicalModel=dict(phase=dict(segment='forearm', coupling='free', objectCount=1)))
    trace = dict(position='standing', contacts=['free_load'], phases=[dict(position='standing', action='flex')])
    assert list(observed_conflicts(row, result, trace))
    for shared in ('yes', 'unknown'):
        result['profile']['sharedGrip'] = shared
        assert not list(observed_conflicts(row, result, trace))
    result['profile']['sharedGrip'] = 'no'
    facts['executionCue'] = 'Switch sides.'
    assert not list(observed_conflicts(row, result, trace))


def test_supported_location_requires_contact_and_stays_a_gap():
    row = dict(name='Rail-supported balance', planningProfile=dict(inferred=dict(setupCue='Stand beside the rail.')))
    result = dict(contactConstraints=dict(supportHands='none', assistance='absent', torso='free'),
                  contract=dict(requirements=dict(supports=['rail'])), physicalModel=dict(phase=dict(torso='free')))
    trace = dict(position='standing', contacts=[], phases=[dict(position='standing', action='hold')])
    result.update(status='REVIEW', reasons=list(observed_conflicts(row, result, trace)))
    reconcile(result, row)
    assert result['evidenceGaps'] == [Gap.SUPPORT_CONTACT] and not result['findings']
    result['contactConstraints']['supportHands'] = 'one'
    assert not list(observed_conflicts(row, result, trace))


def test_single_line_proof_cannot_clear_a_second_line_or_other_warning():
    trace = dict(position='standing', contacts=['cable_grip'], phases=[dict(position='standing', action='pull')])
    result = dict(status='REVIEW', reasons=[SECOND_LINE, 'Other'], movementTrace=dict(trace=trace),
                  contacts=dict(identity='matches', control='one_hand'), checks=dict(compatible=True),
                  profile=dict(independentLoads='one'), contract=dict(requirements=dict(hand_loads='single')),
                  physicalModel=dict(phase=dict(coupling='line')))
    row = dict(planningProfile=dict(inferred=dict(executionCue='Draw the handle toward you.')))
    changed = deepcopy(result)
    changed['movementTrace']['trace']['contacts'].append('two_lines')
    reconcile(changed, row)
    assert changed['reasons'] == result['reasons']
    reconcile(result, row)
    assert result['reasons'] == ['Other'] and result['physicalClaims'][SECOND_LINE]['role'] == 'single_line'


def test_front_anchor_requires_exclusively_pulling_phases():
    row = dict(planningProfile=dict(inferred=dict(patterns=['horizontal_press'])))
    decision = dict(physicalModel=dict(phase=dict(coupling='line', force='ahead')))
    step = dict(position='standing', action='pull', drivers=['upper_back'], elbows='bent')
    trace = dict(position='standing', contacts=[], phases=[step])
    assert list(observed_conflicts(row, decision, trace))
    trace['phases'].append(dict(step, action='push', elbows='straight'))
    assert not list(observed_conflicts(row, decision, trace))


def test_reversed_press_claim_requires_same_phase():
    row = dict(planningProfile=dict(inferred={}))
    claim = dict(elbow_first='flex', shoulder_first='extend', elbow_return='extend', shoulder_return='flex')
    decision = dict(reconciliation=dict(evidence=dict(claim=claim)))
    step = dict(position='supine', action='push', elbows='straight', drivers=['chest'])
    trace = dict(position='supine', contacts=[], phases=[step])
    assert not list(observed_conflicts(row, decision, trace))
    claim['shoulder_return'] = 'extend'
    assert list(observed_conflicts(row, decision, trace))


@pytest.mark.parametrize('position,action,claim,valid,phase', [
    ('plank', 'hold', 'Resist trunk flexion', 'Resist trunk extension',
     dict(mode='brace', coupling='none', handSupport='floor')),
    ('kneeling', 'pull', 'Controlled spinal extension', 'Prevent spinal extension',
     dict(objectMotion='roll', handSupport='implement', handFixed=False)),
])
def test_bracing_direction_and_negation(position, action, claim, valid, phase):
    facts = dict(jointAction=claim, executionCue='Keep the hips from sagging.')
    row = dict(planningProfile=dict(inferred=facts))
    result = dict(physicalModel=dict(phase=phase), contactConstraints=dict(torso='free'))
    trace = dict(position=position, contacts=['foot_floor'], phases=[
        dict(position=position, action=action, elbows='straight')])
    assert list(observed_conflicts(row, result, trace))
    facts['jointAction'] = valid
    assert not list(observed_conflicts(row, result, trace))


def test_planted_contact_needs_linked_capability_even_if_confirmation_is_empty():
    from exercise_library_generator_pkg.movement_contract import support_conflicts

    row = dict(equipmentId='load')
    items = dict(load=dict(type='DUMBBELL', capabilities=[]), seat=dict(capabilities=['BENCH']))
    phase = dict(handSupport='bench', handFixed=True)
    evidence = dict(physicalModel=dict(phase=phase), contactConstraints=dict(supportHands='one', assistance='hand'),
                    contract=dict(requirements=dict(supports=['bench']), confirmed=dict(necessary=[])))
    assert list(support_conflicts(row, items, evidence))
    phase['handFixed'] = False
    assert not list(support_conflicts(row, items, evidence))
    phase['handFixed'] = True
    row['requiredAccessoryEquipmentIds'] = ['seat']
    assert not list(support_conflicts(row, items, evidence))


def test_a_moving_bar_does_not_remove_a_separate_hanging_requirement():
    from exercise_library_generator_pkg.movement_contract import _missing_capability

    row = dict(planningProfile=dict(inferred=dict(executionCue='Draw the load to the ribs')))
    trace = dict(position='hinged', contacts=['free_bar'], phases=[dict(position='hinged', action='pull')])
    result = dict(status='REVIEW', reasons=[_missing_capability('bar')], movementTrace=dict(trace=trace),
                  contacts=dict(identity='matches', control='shared'), checks=dict(compatible=True),
                  profile=dict(location='hands'), physicalModel=dict(phase=dict(coupling='rigid', objectMotion='lift')))
    fixed = deepcopy(result)
    fixed['movementTrace']['trace']['contacts'].append('fixed_hang_bar')
    reconcile(fixed, row)
    assert fixed['status'] == 'REVIEW'
    reconcile(result, row)
    assert result['status'] == 'PASS'
