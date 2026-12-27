import json
from copy import deepcopy

import pytest

from exercise_library_generator_pkg.phase_kinematics import inspect
from exercise_library_generator_pkg.structured_discovery import assess_phases, reconstruction_errors


def action(joint, motion, start, end, pivot='none'):
    return dict(joint=joint, motion=motion, plane='sagittal', start=start, end=end, pivot=pivot)


def phase(mode, travel, *actions):
    return dict(mode=mode, travel=travel, connection='maintained', actions=list(actions))


def sequence():
    return dict(position='standing', contact='grip', gripHands=2, supportHands=0, supports=[],
                anchor='none', conflict=None, phases=[
                    phase('eccentric', 'down', action('hip', 'flex', 'neutral', 'flexed'),
                          action('knee', 'flex', 'straight_down', 'bent_down', 'moving')),
                    phase('effort', 'up', action('hip', 'extend', 'flexed', 'neutral'),
                          action('knee', 'extend', 'bent_down', 'straight_down', 'moving')),
                    phase('effort', 'up', action('elbow', 'flex', 'straight_down', 'bent_up', 'fixed_above')),
                    phase('eccentric', 'down', action('elbow', 'extend', 'bent_up', 'straight_down', 'fixed_above'))])


def plan():
    return dict(position='standing', contact='grip', gripHands=2, supportHands=0, supports={},
                mode='effort', travel='up', anchor='none', pattern='squat', joint='multiple',
                motion='compound', plane='sagittal', torso='moving', target='quads',
                extension=dict(kind='sequence', handoff='thigh', following=dict(
                    joint='elbow', motion='flex', plane='sagittal', pattern='isolation', travel='up')))


def test_ordered_efforts_use_different_pivots_and_preserve_raw_reading():
    row = sequence()
    original = deepcopy(row)
    assert not reconstruction_errors(plan(), row, phase_model=True)
    _, errors, trajectory = inspect(row)
    assert not errors and row == original
    assert trajectory[0]['joints']['knee'] == 'bent_down'
    assert trajectory[2]['joints'] == dict(knee='straight_down', hip='neutral', elbow='bent_up')
    assert [r['work'] for r in trajectory] == ['assists', 'opposes', 'opposes', 'assists']


@pytest.mark.parametrize('mutation', ['pivot', 'jump', 'regrip', 'load', 'missing', 'incomplete', 'order'])
def test_invalid_phase_cannot_borrow_evidence(mutation):
    row = sequence()
    phases = row['phases']
    if mutation == 'pivot':
        phases[2]['actions'][0]['pivot'] = 'fixed_below'
    elif mutation == 'jump':
        phases[3]['actions'][0]['start'] = 'bent_level'
    elif mutation == 'regrip':
        phases[2]['connection'] = 'changed'
    elif mutation == 'load':
        phases[-1]['travel'] = 'up'
    elif mutation == 'missing':
        phases.pop()
    elif mutation == 'incomplete':
        phases[2]['actions'][0].pop('end')
    else:
        phases[1], phases[2] = phases[2], phases[1]
    assert reconstruction_errors(plan(), row, phase_model=True)


def test_contact_loss_stays_in_review_after_clean_second_reading():
    row = sequence()
    row['phases'][2]['connection'] = 'changed'
    text = dict(name='Unlabeled', setupCue='Stand with the load.', executionCue='Rise then curl.',
                jointAction='Hip and knee extension then elbow flexion.')
    entry = dict(plan=plan(), description=text, rigid=False, primaryType='DUMBBELLS')

    def second(messages):
        payload = json.loads(messages[-1]['content'])
        assert set(payload['slots']['x']) == {'setupCue', 'executionCue'}
        return json.dumps({'x': sequence()})

    result = assess_phases(second, {'x': entry}, {'x': row})['x']
    assert result['status'] == 'REVIEW'
    assert result['secondErrors'] == []
    assert result['trajectory'][2]['connection'] == 'changed'


def test_diagonal_cable_work_must_be_consistent_in_both_directions():
    row = sequence()
    row.update(contact='rope', anchor=['back', 'down'], phases=row['phases'][2:])
    row['phases'][0]['travel'] = ['forward', 'up']
    row['phases'][1]['travel'] = ['back', 'down']
    assert not inspect(row)[1]
    row['phases'][1]['travel'] = ['forward', 'down']
    assert inspect(row)[1]


def test_stage_comparison_does_not_call_a_distinct_following_effort_a_contradiction():
    from exercise_library_generator_pkg.structured_discovery import _contradictions
    assert not _contradictions(plan(), sequence(), phase_model=True)


def test_typed_holds_and_inferred_stationary_joints():
    raw = sequence()
    raw['phases'][0]['actions'][0].pop('pivot')
    _, errors, trajectory = inspect(raw)
    assert not errors
    assert trajectory[0]['startJoints']['elbow'] == 'straight_down'
    assert trajectory[2]['startJoints'] == trajectory[1]['joints']
    assert trajectory[0]['startJoints'] == trajectory[-1]['joints']
    raw['phases'] = [phase('brace', 'stationary', action('elbow', 'hold', 'bent_up', 'bent_up', 'fixed_above'))]
    assert not inspect(raw)[1]
    raw['phases'][0]['actions'][0]['end'] = 'straight_down'
    assert inspect(raw)[1]


def test_ankle_coordinates_require_direction_plane_and_contact():
    reading = dict(sequence(), contact='body', gripHands=0, supportHands=1, supports=['balance'],
                   phases=[phase('effort', 'up', action('ankle', 'extend', 'neutral', 'plantarflexed')),
                           phase('eccentric', 'down', action('ankle', 'flex', 'plantarflexed', 'neutral'))])
    assert not inspect(reading)[1]
    for change in (dict(motion='flex'), dict(plane='frontal'), dict(pivot='moving'),
                   dict(joint='wrist'), dict(start='bent_down'), dict(end='dorsiflexed')):
        broken = deepcopy(reading)
        broken['phases'][0]['actions'][0].update(change)
        assert inspect(broken)[1]
    reading['phases'][1]['connection'] = 'unknown'
    assert inspect(reading)[1]


def test_light_support_recovers_only_a_literal_missing_count():
    from exercise_library_generator_pkg.plan_evidence import recover_support
    reading = dict(supports=['balance'], supportHands=0, gripHands=0, conflict=None)
    text = dict(setupCue='Stand with one hand lightly on the rack.')
    assert recover_support(text, reading, count_balance=True)['supportHands'] == 1
    assert recover_support(dict(setupCue='Stand without one hand lightly on the rack.'),
                           reading, count_balance=True) == reading
    for changes in (dict(supportHands=2), dict(gripHands=2), dict(supports=['hang']), dict(conflict='lost')):
        original = dict(reading, **changes)
        assert recover_support(text, original, count_balance=True) == original


def test_continuous_joint_segments_may_meet_only_at_neutral_on_one_axis():
    def segment(start, end):
        return dict(action('scapula', 'protract', start, end), plane='transverse')
    row = dict(sequence(), phases=[
        phase('effort', 'up', segment('retracted', 'neutral'), segment('neutral', 'protracted')),
        phase('eccentric', 'down', dict(segment('protracted', 'retracted'), motion='retract'))])
    projected, errors, trace = inspect(row)
    assert not errors and len(projected['phases'][0]['actions']) == 1
    assert trace[0]['joints']['scapula'] == 'protracted'
    for change in (dict(start='retracted'), dict(plane='frontal'), dict(motion='retract'),
                   dict(end='neutral'), dict(end='retracted')):
        invalid = deepcopy(row)
        invalid['phases'][0]['actions'][1].update(change)
        assert inspect(invalid)[1]


def test_cycle_keeps_hinge_translation_separate_from_joint_endpoints():
    knee = action('knee', 'cycle', 'cycle', 'cycle', 'moving')
    hip = action('hip', 'cycle', 'cycle', 'cycle')
    row = dict(sequence(), position='seated', contact='pedals', gripHands=0,
               phases=[phase('cyclic', 'cyclic', hip, knee)])
    assert not inspect(row)[1]
    for change in (dict(pivot='unknown'), dict(joint='ankle'), dict(start='bent_down')):
        assert inspect(dict(row, phases=[phase('cyclic', 'cyclic', hip, dict(knee, **change))]))[1]
    assert inspect(dict(row, phases=[phase('effort', 'up', hip, knee)]))[1]


def test_worn_contact_requires_literally_worn_load_and_clean_independent_evidence():
    task = dict(plan(), contact='torso', gripHands=0)
    task.pop('extension')
    reading = dict(sequence(), contact='body', gripHands=0, phases=sequence()['phases'][:2])

    def assess(setup, kind='WEIGHTVEST', second_contact='torso', **changes):
        description = dict(name='Movement', setupCue=setup, executionCue='Lower then stand.',
                           jointAction='Hip and knee flexion and extension.')
        entry = dict(plan=task, description=description, primaryType=kind, rigid=False)
        second = dict(reading, contact=second_contact)
        return assess_phases(lambda _: json.dumps({'x': second}), {'x': entry},
                             {'x': dict(reading, **changes)})['x']

    worn = 'Stand wearing a weighted vest.'
    result = assess(worn)
    assert result['status'] == 'PASS' and result['resolvedContact'] == 'torso'
    assert result['observed']['contact'] == 'body'
    for setup in ('Stand tall.', 'Stand without wearing a weighted vest.', 'Stand holding a weight vest.'):
        assert assess(setup)['status'] != 'PASS'
    assert assess(worn, kind=None)['status'] != 'PASS'
    assert assess(worn, second_contact='body')['status'] != 'PASS'
    assert assess(worn, supportHands=1)['status'] != 'PASS'
    assert assess(worn, conflict='Unclear contact')["status"] != 'PASS'
