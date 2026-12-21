"""Fit support evidence must be derived from the finalized floor, like immutable replay."""
import contextlib

import numpy as np

from exercise_motion_pkg import controlled_motion as cm
from exercise_motion_pkg.fitting.contacts import sole_support


def _floor_dependent_evidence(payload):
    evidence = {'contacts': [{'jointName': 'left_foot'}], '_private': np.zeros(2)}
    if payload.get('renderFloorY') is not None:
        evidence['bodySupport'] = {'status': 'confirmed', 'stationaryJoints': ['left_ankle']}
    return evidence


def test_floor_effect_flags_only_floor_dependent_public_evidence(monkeypatch):
    monkeypatch.setattr(sole_support, 'materialize_stationary_sole_support',
                        _floor_dependent_evidence)
    floored = {'renderFloorY': -.7, 'renderFloorProvenance': {'observedFloorHeight': False}}
    effect = cm._floor_support_evidence_effect({}, floored)
    assert effect['changed'] and effect['changedEvidenceKeys'] == ['bodySupport']
    monkeypatch.setattr(sole_support, 'materialize_stationary_sole_support',
                        lambda payload: {'contacts': [], '_private': np.ones(payload.get('n', 1))})
    assert not cm._floor_support_evidence_effect({'n': 1}, {'n': 3, 'renderFloorY': 0.})['changed']


def test_wrapper_restarts_once_with_floored_evidence(monkeypatch):
    monkeypatch.setattr(sole_support, 'materialize_stationary_sole_support',
                        _floor_dependent_evidence)
    import exercise_motion_pkg.contact_constraints as constraints
    import exercise_motion_pkg.foot_geometry as foot_geometry
    monkeypatch.setattr(constraints, 'fit_motion_space_support_evidence_scope',
                        lambda *_: contextlib.nullcontext())
    monkeypatch.setattr(foot_geometry, '_build_shoe_orientation_context', lambda _: None)
    monkeypatch.setattr(foot_geometry, 'shoe_orientation_context',
                        lambda _: contextlib.nullcontext())
    monkeypatch.setattr(cm, 'canonical_solver_input_digest', lambda _: 'digest')
    floored = {'renderFloorY': -.7, 'renderFloorSource': 'inferred'}
    calls = []

    def impl(payload, *, fit_support_evidence, finalized_floor_report=None,
             source_identity_payload=None, **_):
        calls.append((payload, fit_support_evidence, finalized_floor_report, source_identity_payload))
        if finalized_floor_report is None:
            return payload, {'floorFinalizationRestart': {
                'payload': floored, 'floorReport': {'sides': ['left']}, 'summary': {'changed': True}}}
        return payload, {'applied': True}

    monkeypatch.setattr(cm, '_fit_controlled_motion_impl', impl)
    source = {'frames': []}
    _, report = cm._fit_controlled_motion(source)
    assert len(calls) == 2 and report['applied'] and 'floorFinalizationRestart' not in report
    assert 'bodySupport' not in calls[0][1] and calls[1][1]['bodySupport']['status'] == 'confirmed'
    assert calls[1][0] is floored and calls[1][3] is source
    assert calls[1][2] == {'sides': ['left']} and report['floorFinalization'] == {'changed': True}
