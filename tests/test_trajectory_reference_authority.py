import copy
import json
from pathlib import Path

import numpy as np

from exercise_motion_pkg.controlled_motion import (
    _trajectory_fit_target_from_authority,
    canonical_solver_input_digest,
    root_travel_authority_from_generation_fit_report,
    trajectory_fit_evidence,
    trajectory_fit_reuse_proof,
)


def test_trajectory_reference_requires_the_bound_input_and_valid_shape():
    payload = {'frames': [{'joints': {'pelvis': [0., 0., 0.]}}]}
    target = [[[0., 1., 2.]]]
    report = {
        'rootTravelEvidence': {
            'targetAuthority': 'fit_target', 'targetAuthorityAvailable': True,
            'targetRangeMeters': 1.,
        },
        'trajectoryFitTarget': target,
        'trajectoryFitTargetInputDigest': canonical_solver_input_digest(payload),
    }
    authority = root_travel_authority_from_generation_fit_report(
        report, solver_input_payload=payload)
    assert np.array_equal(_trajectory_fit_target_from_authority(
        authority, payload, (1, 1, 3)), target)
    assert _trajectory_fit_target_from_authority(
        authority, {'frames': []}, (1, 1, 3)) is None
    assert _trajectory_fit_target_from_authority(
        authority, payload, (2, 1, 3)) is None
    authority['trajectoryFitTarget'] = [[[float('nan'), 0., 0.]]]
    assert _trajectory_fit_target_from_authority(
        authority, payload, (1, 1, 3)) is None
    assert authority['provenance']['solverInputPayloadDigest'] == canonical_solver_input_digest(payload)


def test_bound_trajectory_exposes_error_hidden_by_self_comparison():
    payload = {'frames': [{'joints': {'pelvis': [0., 0., 0.]}}]}
    report = {
        'rootTravelEvidence': {
            'targetAuthority': 'fit_target', 'targetAuthorityAvailable': True,
            'targetRangeMeters': 1.,
        },
        'trajectoryFitTarget': [[[0., 0., 0.]]],
        'trajectoryFitTargetInputDigest': canonical_solver_input_digest(payload),
    }
    authority = root_travel_authority_from_generation_fit_report(
        report, solver_input_payload=payload)
    reference = _trajectory_fit_target_from_authority(authority, payload, (1, 1, 3))
    candidate = np.array([[[0.1, 0., 0.]]])
    kwargs = dict(root_index=0, pinned=np.zeros((1, 1), dtype=bool),
                  support_evidence={}, source_projection_constraint={}, source_camera={})
    assert trajectory_fit_evidence(candidate, candidate, ['pelvis'], 1., **kwargs)['passed']
    assert not trajectory_fit_evidence(candidate, reference, ['pelvis'], 1., **kwargs)['passed']


def test_generation_persists_target_in_bound_authority():
    from exercise_motion_pkg import controlled_motion as motion

    fixture = json.loads((Path(__file__).parent / 'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    frames = [
        {'timeSec': index / 30., 'joints': dict(fixture['joints'])}
        for index in range(12)
    ]
    payload = {'fps': 30., 'jointNames': names, 'frames': frames}
    original_payload = copy.deepcopy(payload)
    _, report = motion._fit_controlled_motion(payload, max_evaluations=0, timeout_seconds=20.)
    authority = root_travel_authority_from_generation_fit_report(
        report, solver_input_payload=payload)
    assert authority is not None
    assert _trajectory_fit_target_from_authority(authority, payload, (12, len(names), 3)) is not None
    assert _trajectory_fit_target_from_authority(authority, original_payload, (12, len(names), 3)) is not None
    unrelated = copy.deepcopy(original_payload)
    unrelated['fps'] = 60.
    assert _trajectory_fit_target_from_authority(authority, unrelated, (12, len(names), 3)) is None
    source_authority = root_travel_authority_from_generation_fit_report(
        report, solver_input_payload=original_payload)
    assert _trajectory_fit_target_from_authority(
        source_authority, original_payload, (12, len(names), 3)) is not None
    report['solverInputPayloadDigest'] = canonical_solver_input_digest(original_payload)
    assert trajectory_fit_reuse_proof(report, payload)
    legacy = dict(report)
    legacy.pop('trajectoryFitTarget')
    assert not trajectory_fit_reuse_proof(legacy, original_payload)
    mismatched = {**report, 'solverInputPayloadDigest': '0' * 64}
    assert not trajectory_fit_reuse_proof(mismatched, original_payload)
