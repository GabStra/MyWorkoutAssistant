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

def _digest_bound_payload():
    return {
        'fps': 30.,
        'jointNames': ['pelvis', 'left_foot'],
        'frames': [
            {
                'timeSec': index / 30.,
                'sourceFrameIndex': index,
                'joints': {'pelvis': [0., 0., 1.], 'left_foot': [0., 0., 0.]},
            }
            for index in range(6)
        ],
        'sourceFootSupportEvidence': {
            'contacts': [{
                'jointName': 'left_foot', 'contactState': 'toe_only',
                'startRatio': 0., 'endRatio': 1.,
            }],
        },
    }


def _digest_capture(payload, *, digest=None):
    digest = digest or canonical_solver_input_digest(payload)
    return {
        'candidatePayload': {'jointNames': [], 'frames': []},
        'report': {
            'applied': False,
            'solverInputPayloadDigest': digest,
            'rootTravelEvidence': {
                'targetRangeMeters': .1,
                'targetAuthority': 'fit_target',
                'targetAuthorityAvailable': True,
            },
            'trajectoryFitTarget': [[[0., 0., 0.], [0., 0., 0.]]],
            'trajectoryFitTargetInputDigest': digest,
        },
    }


def test_trajectory_digest_binding_uses_actual_payload_not_report():
    from exercise_motion_pkg.controlled_motion import _trajectory_input_digest_binding

    payload = _digest_bound_payload()
    original = canonical_solver_input_digest(payload)
    assert _trajectory_input_digest_binding(payload, original)[1] is None
    assert _trajectory_input_digest_binding(payload, None)[1] is None

    # Every mutation changes the actual solver input, so the original digest
    # must be refused even though a report may still declare it.
    altered_fps = copy.deepcopy(payload)
    altered_fps['fps'] = 60.
    altered_joints = copy.deepcopy(payload)
    altered_joints['frames'][2]['joints']['left_foot'] = [0.01, 0., 0.]
    eroded_support = copy.deepcopy(payload)
    eroded_support.pop('sourceFootSupportEvidence')
    for changed in (altered_fps, altered_joints, eroded_support):
        actual, failure = _trajectory_input_digest_binding(changed, original)
        assert actual == canonical_solver_input_digest(changed)
        assert actual != original
        assert failure is not None and failure['passed'] is False
        assert failure['reason'] == 'trajectory_input_digest_mismatch'
        assert failure['provided'] == original
        assert failure['actualSolverInputDigest'] == actual


def test_validation_entry_fails_closed_on_digest_override_mismatch():
    from exercise_motion_pkg import controlled_motion as motion

    payload = _digest_bound_payload()
    original = canonical_solver_input_digest(payload)
    altered = copy.deepcopy(payload)
    altered['fps'] = 60.
    candidate = {'jointNames': [], 'frames': []}
    _, report = motion.validate_controlled_motion_candidate(
        altered, candidate, timeout_seconds=5., trajectory_input_digest=original)
    assert report['applied'] is False
    assert report['reason'] == 'trajectory_input_digest_mismatch'
    assert report['trajectoryInputDigestBinding']['actualSolverInputDigest'] == (
        canonical_solver_input_digest(altered))


def test_retained_entry_rejects_override_for_any_changed_input(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    payload = _digest_bound_payload()
    original = canonical_solver_input_digest(payload)
    capture = _digest_capture(payload)
    called = []
    monkeypatch.setattr(
        motion, 'validate_controlled_motion_candidate',
        lambda *args, **kwargs: called.append((args, kwargs)))
    changed = copy.deepcopy(payload)
    changed['frames'][1]['joints']['pelvis'] = [0.2, 0., 1.]
    result, report = motion.validate_retained_rejected_candidate(
        capture, changed, trajectory_input_digest=original)
    assert not called
    assert result['controlledMotionFit']['applied'] is False
    assert report['reason'] == 'trajectory_input_digest_mismatch'


def test_retained_entry_passes_solver_input_and_matching_digest(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    payload = _digest_bound_payload()
    digest = canonical_solver_input_digest(payload)
    capture = _digest_capture(payload)
    seen = {}

    def record(passed_payload, candidate, *, timeout_seconds=None,
               root_travel_target_authority=None, trajectory_input_digest=None):
        seen['payload'] = passed_payload
        seen['digest'] = trajectory_input_digest
        seen['authority'] = root_travel_target_authority
        return {'ok': True}, {'applied': True}

    monkeypatch.setattr(motion, 'validate_controlled_motion_candidate', record)
    motion.validate_retained_rejected_candidate(
        capture, payload, trajectory_input_digest=digest)
    assert seen['payload'] is payload
    assert seen['digest'] == digest
    assert seen['authority'] is not None
    assert seen['authority']['targetRangeMeters'] == .1
    assert seen['authority']['provenance']['solverInputPayloadDigest'] == digest


def test_generation_entry_refuses_unequal_digest_override():
    from exercise_motion_pkg import controlled_motion as motion

    payload = _digest_bound_payload()
    original = canonical_solver_input_digest(payload)
    changed = copy.deepcopy(payload)
    changed.pop('sourceFootSupportEvidence')
    returned, report = motion.fit_controlled_motion(
        changed, _trajectory_input_digest=original)
    assert returned is changed
    assert report['applied'] is False
    assert report['reason'] == 'trajectory_input_digest_mismatch'
    assert report['failureStage'] == 'trajectory_input_digest_binding'


def _calibrated_lineage_payload():
    return {
        'fps': 30.,
        'jointNames': ['pelvis', 'left_foot'],
        'frames': [
            {
                'timeSec': index / 30.,
                'sourceFrameIndex': index,
                'joints': {'pelvis': [0., 0., 1.], 'left_foot': [0., 0., 0.]},
            }
            for index in range(6)
        ],
        'sourceFootSupportEvidence': {
            'contacts': [{
                'jointName': 'left_foot', 'contactState': 'toe_only',
                'startRatio': 0., 'endRatio': 1.,
            }],
        },
    }


def _calibrated_lineage_report(outer_payload, calibrated_payload, target):
    return {
        'rootTravelEvidence': {
            'targetAuthority': 'fit_target', 'targetAuthorityAvailable': True,
            'targetRangeMeters': .1,
        },
        'solverInputPayloadDigest': canonical_solver_input_digest(calibrated_payload),
        'trajectoryFitTargetInputDigest': canonical_solver_input_digest(calibrated_payload),
        'trajectoryFitTargetSourceDigest': canonical_solver_input_digest(outer_payload),
        'trajectoryFitTargetOuterSourceDigest': canonical_solver_input_digest(outer_payload),
        'trajectoryFitTarget': target,
    }


def test_calibrated_generation_report_binds_producer_outer_lineage():
    """A fit that recalibrates foot pitch records the calibrated digest; the
    producer-stamped outer digest must still bind the authority to the exact
    pre-calibration input, without any caller-supplied digest override."""
    outer = _calibrated_lineage_payload()
    calibrated = copy.deepcopy(outer)
    calibrated['footRestPitchRadians'] = [0.1, 0.2]
    target = [[[0., 0., 0.]]]
    report = _calibrated_lineage_report(outer, calibrated, target)
    outer_digest = canonical_solver_input_digest(outer)

    authority = root_travel_authority_from_generation_fit_report(
        report, solver_input_payload=outer)
    assert authority is not None
    assert authority['provenance']['solverInputPayloadDigest'] == outer_digest
    assert np.array_equal(_trajectory_fit_target_from_authority(
        authority, outer, (1, 1, 3)), target)

    # Any changed outer input is refused even though the calibrated digest is
    # unchanged in the report.
    for mutate in (
            lambda payload: payload.__setitem__('fps', 60.),
            lambda payload: payload['frames'][2]['joints'].__setitem__(
                'left_foot', [0.01, 0., 0.]),
            lambda payload: payload.pop('sourceFootSupportEvidence')):
        altered = copy.deepcopy(outer)
        mutate(altered)
        assert root_travel_authority_from_generation_fit_report(
            report, solver_input_payload=altered) is None

    # Both producer-owned outer stamps are required.
    for key in ('trajectoryFitTargetSourceDigest',
                'trajectoryFitTargetOuterSourceDigest'):
        broken = dict(report)
        broken.pop(key)
        assert root_travel_authority_from_generation_fit_report(
            broken, solver_input_payload=outer) is None

    # The calibrated digest must be the report's own trajectory-target input
    # digest, not an arbitrary value next to a matching outer stamp.
    broken = dict(report, trajectoryFitTargetInputDigest=outer_digest)
    assert root_travel_authority_from_generation_fit_report(
        broken, solver_input_payload=outer) is None

    # An explicit caller digest is still compared with the actual input.
    assert root_travel_authority_from_generation_fit_report(
        report, solver_input_payload=outer,
        source_payload_digest=canonical_solver_input_digest(calibrated)) is None


def test_retained_replay_uses_capture_fit_geometry_for_the_exact_candidate(monkeypatch):
    """A calibrated generation pose must replay against its own fit geometry.

    The fit calibrates native foot geometry before solving and records that
    block in the candidate. Replaying against the pre-calibration input fails
    immutable validation before the measured gates. The capture's actual-fit
    context is the authority, but only when its digest and candidate identity
    match exactly.
    """
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.fit_context import _context_digest
    from exercise_motion_pkg.sequence_stabilization import pose_digest

    fixture = json.loads((Path(__file__).parent / 'fixtures/native_foot_geometry_v1.json').read_text())
    input_geometry = fixture['reference']
    candidate_geometry = copy.deepcopy(input_geometry)
    candidate_geometry['modelSha256'] = 'a' * 64
    payload = {
        'fps': 30.,
        'jointNames': ['pelvis', 'left_foot'],
        'frames': [{'timeSec': index / 30.,
                    'joints': {'pelvis': [0., 0., 1.], 'left_foot': [0., 0., 0.]}}
                   for index in range(3)],
        'nativeFootGeometry': input_geometry,
    }
    candidate = {'jointNames': [], 'frames': [],
                 'nativeFootGeometry': candidate_geometry}
    context = {
        'contextOrigin': 'actual_fit',
        'complete': True,
        'candidatePoseDigest': pose_digest(candidate),
        'nativeFootGeometry': candidate_geometry,
    }
    context['contextDigest'] = _context_digest(context)
    capture = {'candidatePayload': candidate,
               'report': {'applied': False, 'fitContext': context}}
    seen = {}

    def record(passed_payload, passed_candidate, *, timeout_seconds=None,
               root_travel_target_authority=None, trajectory_input_digest=None):
        seen['payload'] = passed_payload
        seen['digest'] = trajectory_input_digest
        return {'ok': True}, {'applied': False}

    monkeypatch.setattr(motion, 'validate_controlled_motion_candidate', record)
    motion.validate_retained_rejected_candidate(capture, payload)
    assert seen['payload'] is not payload
    assert seen['payload']['nativeFootGeometry'] == candidate_geometry
    # No caller override: validation recomputes the digest from the rebound
    # payload, which is the exact capture-bound solver input.
    assert seen['digest'] is None

    # A context digest or pose that does not prove this candidate must not
    # rebind the input; the original payload is validated.
    tampered = copy.deepcopy(capture)
    tampered['report']['fitContext']['contextDigest'] = '0' * 64
    motion.validate_retained_rejected_candidate(tampered, payload)
    assert seen['payload'] is payload
