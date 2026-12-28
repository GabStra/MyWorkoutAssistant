import json

import pytest

from exercise_library_generator_pkg.catalogue_review import _frames
from exercise_library_generator_pkg.structured_relations import Fact, frame_change, gravity_match, orientation_change


def frame(**values):
    return dict(dict(moving='arm', fixed='unknown', movingSide='unknown', fixedSide='unknown',
                     reference='unknown', distance='unknown', direction='unknown', quote='Move'), **values)


@pytest.mark.parametrize('anchor,opposite', [('left', 'right'), ('right', 'left'),
                                             ('forward', 'backward'), ('backward', 'forward')])
def test_anchor_projection_is_symmetric(anchor, opposite):
    absolute = frame(reference=anchor, direction=opposite, quote='Move ' + opposite)
    away = frame(reference=anchor, distance='away', direction=anchor, quote='Move farther away')
    toward = frame(reference=anchor, distance='toward', quote='Move closer')
    for a, b in ((absolute, away), (away, absolute)):
        assert frame_change(a, b, 'travel') == 'unchanged'
    assert frame_change(absolute, toward, 'travel') == 'reversed'
    assert frame_change(absolute, dict(away, reference=opposite), 'travel') is None
    assert frame_change(absolute, dict(away, quote='Move ' + anchor), 'travel') is None
    assert frame_change(absolute, away, 'support') is None


def test_a_role_change_must_bind_the_same_segment():
    a = frame(moving='knee', fixed='foot', fixedSide='left')
    b = frame(moving='foot', movingSide='left')
    assert frame_change(a, b, 'role') == frame_change(b, a, 'role') == 'substituted'
    assert frame_change(a, dict(b, movingSide='right'), 'role') is None
    assert frame_change(a, frame(moving='leg'), 'role') is None
    assert frame_change(a, None, 'role') is None


def test_opposite_sides_require_evidence_of_a_fixed_side():
    a, b = frame(movingSide='left'), frame(movingSide='right')
    assert frame_change(a, b, 'side') is None
    assert frame_change(dict(a, fixedSide='right', fixed='hand'), b, 'side') == 'substituted'


def test_frame_reads_are_independent_deduplicated_and_cited():
    cues = {'a': ['Move right'], 'b': ['Move right'], 'c': ['Move left']}
    seen = []

    def call(messages):
        text = json.loads(messages[-1]['content'])['slots']['M0']
        seen.append(text)
        return json.dumps(frame(quote='Move right'))

    assert set(_frames(cues, cues, call, 1)) == {'a', 'b'}
    assert seen == ['Move right', 'Move left']


@pytest.mark.parametrize('posture,vertical,relative', [
    ('prone', 'up', 'backward'), ('supine', 'up', 'forward'),
    ('prone', 'down', 'forward'), ('supine', 'down', 'backward'),
])
def test_gravity_requires_a_shared_pose_and_stroke(posture, vertical, relative):
    proof = dict(actor='arm', phase='effort')

    def reading(direction, pose=posture, side='both', phase='effort', mode='perform'):
        return [Fact('body', 'unknown', 'start', 'posture', pose, 'none', 'perform'),
                Fact('arm', side, phase, 'travel', direction, 'none', mode)]

    left, right = reading(vertical), reading(relative)
    assert gravity_match(proof, left, right) and gravity_match(proof, right, left)
    assert not gravity_match(proof, left, right[1:])
    for mismatch in (dict(pose='standing'), dict(side='left'), dict(phase='return'), dict(mode='avoid')):
        assert not gravity_match(proof, left, reading(relative, **mismatch))


def orientation(**values):
    return dict(dict(support='unknown', owner='unknown', joint='unknown', side='unknown',
                     turn='unknown', surface='unknown', facing='unknown'), **values)


def test_support_ownership_is_separate_from_joint_motion():
    a = orientation(support='leg', owner='left', joint='knee', turn='flex')
    b = dict(a, owner='right')
    proof = dict(actor='foot', axis='side')
    assert orientation_change(a, b, proof) == 'substituted'
    assert orientation_change(a, dict(b, support='arm'), proof) is None
    assert orientation_change(a, dict(b, owner='unknown'), proof) is None
    assert orientation_change(a, b, dict(proof, axis='travel')) is None


def test_relative_travel_requires_a_common_reference():
    toward = frame(reference='forward', distance='toward')
    away = frame(reference='forward', distance='away')
    assert frame_change(toward, away, 'travel') == frame_change(away, toward, 'travel') == 'reversed'
    assert frame_change(toward, dict(away, reference='backward'), 'travel') is None
    assert frame_change(toward, toward, 'travel') is None


@pytest.mark.parametrize('joint,side,a,b', [('forearm', 'left', 'supinate', 'pronate'),
                                           ('shoulder', 'both', 'internal', 'external'),
                                           ('trunk', 'unknown', 'left', 'right')])
def test_opposing_turns_require_matching_joint_and_side(joint, side, a, b):
    left = orientation(joint=joint, side=side, turn=a)
    right = dict(left, turn=b)
    proof = dict(actor=joint, axis='joint')
    assert orientation_change(left, right, proof) == orientation_change(right, left, proof) == 'reversed'
    assert orientation_change(left, dict(right, side='right'), proof) is None
    assert orientation_change(left, dict(right, joint='hip'), proof) is None
    assert orientation_change(left, dict(right, turn='unknown'), proof) is None


def test_surface_normalization_does_not_hide_a_reversed_turn():
    a = orientation(side='right', joint='forearm', surface='palm', facing='up')
    b = dict(a, surface='dorsum', facing='down')
    proof = dict(actor='hand', axis='side')
    assert orientation_change(a, b, proof) == 'unchanged'
    assert orientation_change(a, dict(b, facing='up'), proof) == 'substituted'
    assert orientation_change(a, dict(b, facing='unknown'), proof) is None
    assert orientation_change(a, dict(b, side='left'), proof) is None
    assert orientation_change(dict(a, turn='supinate'), dict(b, turn='pronate'), proof) == 'reversed'
