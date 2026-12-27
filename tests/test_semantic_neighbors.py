from collections import defaultdict
from dataclasses import replace
import numpy as np
import pytest

from exercise_library_generator_pkg import catalogue_review, semantic_neighbors
from exercise_library_generator_pkg.motion_evidence import Motion, joint_directions
from exercise_library_generator_pkg.movement_signature import signature
from workout_generator_pkg.semantic_retrieval import cached_vectors


def row(key, text, load='x'):
    facts = dict(setupCue=text, executionCue='Pull', laterality='unilateral')
    return dict(id=key, name='Unrelated title', equipmentId=load, exerciseType='WEIGHT',
                muscleGroups=['BACK_UPPER_BACK'], planningProfile=dict(inferred=facts))


def motion():
    trace = dict(position='supported', contacts=['bench', 'free_load'],
                 phases=[dict(position='supported', action='pull')])
    phase = dict(coupling='free', objectMotion='lift', handSupport='bench', objectCount=1)
    return Motion.read(trace, dict(physicalModel=dict(phase=phase), profile=dict(quantities='one'),
                                   contactConstraints=dict(workingArm='one')))


def test_hybrid_retrieves_across_inventory_without_title_or_self(monkeypatch):
    rows = [row('a', 'Stand up'), row('b', 'Stand down'), row('c', 'Rise', 'other')]
    def cosine(texts):
        assert texts == ['Stand up Pull', 'Stand down Pull', 'Rise Pull']
        return np.array([[1., 0., .9], [0., 1., 0.], [.9, 0., 1.]])
    monkeypatch.setattr(semantic_neighbors, 'similarities', cosine)
    assert semantic_neighbors.shortlist(rows, limit=1)['a'] == ['c']
    monkeypatch.setattr(semantic_neighbors, 'similarities', lambda _: None)
    assert semantic_neighbors.shortlist(rows, limit=1)['a'] == ['b']


def test_unknown_or_contradictory_evidence_never_establishes_a_match():
    base = motion()
    assert base.comparable(replace(base, available=2))
    for other in (replace(base, working_arm='both'), replace(base, actions=('push',)),
                  replace(base, used=None), replace(base, support='floor'), replace(base, used=2)):
        assert not base.comparable(other)


@pytest.mark.parametrize('left,right', [('inside knees', 'outside knees'), ('behind hips', 'in front of hips')])
def test_spatial_opposites_veto_even_when_cues_are_near_identical(left, right):
    assert signature(row('a', left), {}, motion()).incompatible(signature(row('b', right), {}, motion()))


def test_cross_inventory_proof_is_review_only(monkeypatch):
    rows = [row('a', 'Brace against a bench'), row('b', 'Brace on the bench', 'other')]
    monkeypatch.setattr(catalogue_review, 'shortlist', lambda rows: {'a': ['b'], 'b': ['a']})
    monkeypatch.setattr(catalogue_review, '_compare', lambda requests, *args:
                        {key: dict(verdict='same', reason='Same movement') for key, _ in requests})
    disputes = defaultdict(dict)
    assert not catalogue_review.duplicates(rows, {}, None, 1, motions=dict(a=motion(), b=motion()), disputes=disputes)
    assert disputes['a']['b']['reverse']['verdict'] == 'same'


def test_joint_direction_does_not_bleed_into_another_phase():
    assert list(joint_directions('The elbows and shoulders flex. Both extend.')) == [
        ('flex', 'flex'), ('extend', 'extend')]
    for claim in ('Avoid extending the elbows and shoulders', 'Elbows flex. Shoulders extend.',
                  'Hold elbows fixed and shoulders extend', 'Elbow flexion and shoulder extension'):
        assert not list(joint_directions(claim))


def test_cache_partitions_embedding_revisions(monkeypatch, tmp_path):
    from workout_generator_pkg import semantic_retrieval
    monkeypatch.setattr(semantic_retrieval, 'CACHE_DIRECTORY', tmp_path)
    for revision, vector in [('first', [1., 0.]), ('second', [0., 1.])]:
        vectors = cached_vectors(['same'], 'model', revision, 2, lambda _: np.array([vector], dtype='float32'))
        assert vectors.tolist() == [vector]


def test_paired_joint_direction_is_independent_of_phase_order():
    press = replace(motion(), joint_pairs=(('extend', 'flex'), ('flex', 'extend')))
    assert not press.contradicts(replace(press, joint_pairs=press.joint_pairs[::-1]))
    assert not press.contradicts(motion())
    assert press.contradicts(replace(press, joint_pairs=(('extend', 'extend'),)))
