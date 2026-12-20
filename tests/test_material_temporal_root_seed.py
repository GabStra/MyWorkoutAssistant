"""Focused material-manifold temporal initialization regressions."""
from time import monotonic
import os

import numpy as np
import pytest

from exercise_motion_pkg.joint_plant_initialization import _coupled_temporal_root_seed


def test_paired_seed_preserves_gap_and_rejects_moving_or_observed_pivot():
    from types import SimpleNamespace
    from exercise_motion_pkg.joint_plant_initialization import _paired_material_seed

    toe = dict(mode='stationary', regionRole='forefoot', worldXyzObserved=False,
               primitiveId='shoe', triangleIndex=2, barycentric=[0., 0., 1.],
               materialOffsetLocalMeters=[.15, 0., 0.], surfaceNormal=[0., 1., 0.],
               planeOffsetMeters=0.)
    episodes = [dict(toe, anchorId=f'inferred-{i}', targetWorld=[i * .012, 0., 0.],
                     startFrame=i * 4, endFrame=i * 4 + 2) for i in range(2)]
    region = dict(side='right', regionRole='forefoot', reference='registered_scene',
                  cursors=[2., 4.], positionsPixels=[[1., 2.], [1., 2.]], uncertaintyRadiusPixels=[1., 1.])
    problem = SimpleNamespace(
        observations=dict(mirroredLegs=True, regions=[region]), count=7, bench_pads=[{}],
        pins=np.zeros((7, 4), bool), admission_context={'reference': np.zeros((7, 4, 3))},
        rig=SimpleNamespace(names=['left_ankle', 'right_ankle', 'left_foot', 'right_foot']),
        tracks={'left': dict(active=[True]*7),
                'right': dict(active=[True]*3 + [False] + [True]*3, episodes=episodes)},
        anchor_groups=[(('right', e['anchorId']), [i]) for i, e in enumerate(episodes)],
        anchor_bases=[np.eye(3)[:, [0, 2]]]*2, pose_size=0, anchor_end=4)
    seed, bounds = np.zeros(4), np.full(4, .12)
    np.testing.assert_allclose(_paired_material_seed(problem, seed, bounds), [.006, 0., -.006, 0.])
    assert not problem.tracks['right']['active'][3] and not seed.any()
    episodes[0]['worldXyzObserved'] = True
    assert _paired_material_seed(problem, seed, bounds) is seed
    episodes[0]['worldXyzObserved'] = False
    region['positionsPixels'][1][0] += 5.
    assert _paired_material_seed(problem, seed, bounds) is seed


def test_temporal_root_seed_moves_root_and_material_together():
    roots = np.zeros((7, 3))
    roots[3, 0] = .07
    nodes = []
    for frame in range(len(roots)):
        # A fixed material anchor couples root X to a foot articulation DOF.
        def evaluate(value):
            margin = 1e-8 - abs(value[0] - value[3])
            return np.array([margin]), value[None, :3].copy()

        value = np.r_[roots[frame], roots[frame, 0], 0., 0.]
        nodes.append({'value': value, 'bounds': np.ones(6) * .2,
                      'evaluate': evaluate})
    result, report = _coupled_temporal_root_seed(
        nodes, roots, cyclic=False, deadline=monotonic() + 10.)
    assert report['applied']
    assert np.max(np.abs(np.diff(result[:, 0], n=2))) < .07
    for node in nodes:
        assert node['evaluate'](node['value'])[0].min() >= -1e-8
    assert any(abs(node['value'][3]) > 1e-4 for node in nodes[:3])


def test_temporal_root_seed_does_not_replace_feasible_pose_with_failed_projection():
    roots = np.zeros((3, 3))
    roots[1, 0] = .07
    nodes = []
    for root in roots:
        def evaluate(value, fixed=root.copy()):
            return np.array([-np.linalg.norm(value[:3] - fixed)]), value[None, :3]
        nodes.append({'value': root.copy(), 'bounds': np.ones(3) * .2,
                      'evaluate': evaluate})
    result, _ = _coupled_temporal_root_seed(
        nodes, roots, cyclic=False, deadline=monotonic() + 10.)
    np.testing.assert_allclose(result, roots, atol=1e-8)


def test_temporal_root_seed_constrains_playback_during_proposal():
    roots = np.zeros((3, 3))
    roots[1, 0] = .07
    nodes = [
        {'value': root.copy(), 'bounds': np.ones(3) * .2,
         'evaluate': lambda value: (np.ones(1), value[None].copy())}
        for root in roots
    ]
    probes = []

    def playback(value, frame):
        probes.append(value.copy())
        # A legal key pose can still violate a neighboring sampled contact.
        return np.atleast_1d(.001 - abs(value[frame, 0] - roots[frame, 0]))

    result, report = _coupled_temporal_root_seed(
        nodes, roots, cyclic=False, deadline=monotonic() + 10.,
        playback_margins=playback)
    assert probes and report['applied']
    assert np.max(np.abs(result - roots)) <= .001 + 1e-8
    assert np.max(np.abs(np.diff(result[:, 0], n=2))) < .14


def test_temporal_root_seed_solves_infeasible_neighboring_transition_together():
    roots = np.zeros((3, 3))
    roots[1, 0] = .07
    nodes = [
        {'value': root.copy(), 'bounds': np.ones(3) * .2,
         'evaluate': lambda value: (np.ones(1), value[None].copy())}
        for root in roots
    ]

    def playback(value, frames):
        # Both adjacent keys must move to clear the transition. A single-key
        # proposal cannot pass this constraint regardless of its root cost.
        return value[[0, 2], 0] - .005

    result, report = _coupled_temporal_root_seed(
        nodes, roots, cyclic=False, deadline=monotonic() + 10.,
        playback_margins=playback)
    assert report['applied']
    assert np.min(playback(result, None)) >= -1e-8
    assert np.max(np.abs(np.diff(result[:, 0], n=2))) < .14
    np.testing.assert_allclose(np.array([node['value'] for node in nodes]), result)


@pytest.mark.skipif(not os.environ.get('LUNGE_TEMPORAL_ROOT_REPLAY'),
                    reason='explicit retained 50:64 transition diagnostic only')
def test_retained_temporal_root_transition(monkeypatch):
    from exercise_motion_pkg import joint_plant_initialization as plant
    from test_native_contact_transition_window import test_retained_material_transition_window

    base = '.scratch/source-return-45797465-review/initializer-performance/'
    for key, value in {
        'LUNGE_TRANSITION_RIGHT_CANDIDATE': '22:2',
        'LUNGE_TRANSITION_LEFT_CANDIDATE': '28:2',
        'LUNGE_TRANSITION_WINDOW': '50:64',
        'LUNGE_TRANSITION_LABEL': 'temporal-playback-window',
        'LUNGE_TRANSITION_COORDINATE_REPLAY': (
            base + 'transition-window-22-2-full-projection-replay-left-28-2-'
            'transition-clearance-8.json'),
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv('LUNGE_TRANSITION_FULL_SEQUENCE', '1')
    monkeypatch.delenv('LUNGE_TRANSITION_PRODUCTION_FIT', raising=False)

    def window(nodes, encoded, **kwargs):
        nodes = [node for node in nodes if 50 <= node['frame'] < 64]
        frames = [node['frame'] for node in nodes]
        initial = encoded[frames].copy()
        production_margins = kwargs.pop('playback_margins')

        def playback(value, frame):
            full = encoded.copy()
            full[frames] = value
            return production_margins(full, np.asarray(frames)[frame])

        result, report = _coupled_temporal_root_seed(
            nodes, initial, playback_margins=playback,
            **{**kwargs, 'cyclic': False})
        before = np.linalg.norm(np.diff(initial[:, :3], n=2, axis=0), axis=1).max()
        after = np.linalg.norm(np.diff(result[:, :3], n=2, axis=0), axis=1).max()
        assert before == pytest.approx(.06971874948675686)
        assert after < before
        assert all(node['evaluate'](node['value'])[0].min() >= -1e-8 for node in nodes)
        report.update(initialPeakRootSecondDifferenceMeters=float(before),
                      finalPeakRootSecondDifferenceMeters=float(after))
        print(report)
        output = encoded.copy()
        output[frames] = result
        return output, report

    monkeypatch.setattr(plant, '_coupled_temporal_root_seed', window)
    test_retained_material_transition_window(monkeypatch)
