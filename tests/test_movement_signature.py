from exercise_library_generator_pkg.movement_signature import signature
from exercise_library_generator_pkg.phase_review import observed_conflicts
from exercise_library_generator_pkg.reconciliation import PHASES, _phase_conflicts


def test_motion_identity_requires_matching_load_contacts_and_grip():
    def read(grip='', load='x', surface='rings', pattern='row', action='pull'):
        facts = dict(setupCue=f'Lean back with feet supported {grip}', patterns=[pattern], laterality='bilateral')
        row = dict(equipmentId=load, exerciseType='BODY_WEIGHT', planningProfile=dict(inferred=facts))
        trace = dict(position='hanging', contacts=[surface], phases=[dict(action=action)])
        return signature(row, {}, trace)

    base = read('underhand')
    assert base.identifiable() and base == read('supinated')
    assert all(base.incompatible(s) for s in (read('overhand'), read(load='y'), read(surface='fixed_hang_bar')))
    assert not read(pattern='vertical_pull').identifiable()
    assert not read(action='hold').identifiable()


def test_reversed_phase_order_preserves_real_conflicts():
    motion = dict(dict.fromkeys(PHASES, 'unknown'), elbow_first='flex', elbow_return='extend', armSide='both')
    obs = dict(motion=motion, claim=dict(motion, elbow_first='extend', elbow_return='flex'))
    facts = dict(executionCue='Pull then lower', jointAction='Extend to lower then flex to pull')
    assert not _phase_conflicts(obs, facts)
    assert _phase_conflicts(obs, dict(facts, jointAction='Extend to pull then flex to lower'))


def test_press_direction_requires_support_and_joint_evidence():
    trace = dict(position='supported', contacts=['rings'], phases=[
        dict(position='supported', action='lower', elbows='bent', drivers=[]),
        dict(position='supported', action='push', elbows='straight', drivers=['chest'])])
    row = dict(planningProfile=dict(inferred=dict(patterns=['horizontal_press'])))
    assert list(observed_conflicts(row, {}, trace))
    trace['contacts'].append('foot_floor')
    assert not list(observed_conflicts(row, {}, trace))


def test_relations_compare_same_phase_and_ignore_ambiguous_or_negated_travel():
    def read(setup='', execution=''):
        facts = dict(setupCue=setup, executionCue=execution)
        return signature(dict(exerciseType='BODY_WEIGHT', planningProfile=dict(inferred=facts)), {}, {})

    lateral = read('Arms straight', 'Lift your arms out to the sides.')
    assert lateral.incompatible(read('', 'Raise both hands forward.'))
    assert lateral.incompatible(read('Elbows bent'))
    assert not lateral.incompatible(read('Elbows extended', 'Lift arms sideways without moving forward.'))
    assert not lateral.incompatible(read('', 'Raise arms forward, then sweep arms laterally.'))
    assert not lateral.incompatible(read('', 'Finish with elbows bent.'))
    assert read('Hands on a bench').incompatible(read('Palms on the ground'))
    assert not read('Forearms on box').incompatible(read('Hands on floor'))
    assert not read('Outside your knees').incompatible(read('Behind the knees'))


def test_summary_aside_does_not_assign_return_phase():
    motion = dict(dict.fromkeys(PHASES, 'unknown'), shoulder_first='extend', shoulder_return='flex', armSide='both')
    obs = dict(motion=motion, claim=dict(motion, shoulder_return='unknown'))
    assert not _phase_conflicts(obs, dict(jointAction='Bend then straighten, along with shoulder extension.'))
    assert _phase_conflicts(obs, dict(jointAction='Bend then straighten with shoulder extension.'))
