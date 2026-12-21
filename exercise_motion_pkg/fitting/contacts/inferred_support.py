"""Bind inferred support coverage to a verified source audit and fit clock."""
from __future__ import annotations

import hashlib
import json

import numpy as np


_SOURCE_AUDIT_SEAL = object()


def inferred_support_candidate_identity(payload, points, names, *, frame_positions=None):
    """Build the exact source/clock/candidate binding consumed by the verifier.

    The candidate digest intentionally covers the actual 3-D coordinates and
    their joint ordering; it is not a signature and does not establish source
    approval. Callers must still run their normal source, anatomy, timing and
    playback gates against this same candidate.
    """
    points = np.asarray(points, dtype='<f8')
    names = list(names)
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
            or not len(points) or not np.isfinite(points).all()
            or not all(isinstance(name, str) and name for name in names)):
        raise ValueError('candidate geometry is malformed')
    reference = payload.get('sourcePoseCameraReference') or {}
    mapping = reference.get('sourceTimelineMapping') or {}
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold()
    clock_sha = str(mapping.get('selectedFrameClockReceiptSha256') or '').casefold()
    if (len(selected_sha) != 64 or len(clock_sha) != 64
            or mapping.get('verified') is not True):
        raise ValueError('exact selected source and frame clock are unavailable')
    if frame_positions is None:
        frame_positions = np.arange(len(points), dtype='<f8')
    positions = np.asarray(frame_positions, dtype='<f8')
    if positions.shape != (len(points),) or not np.isfinite(positions).all():
        raise ValueError('candidate frame positions are malformed')
    candidate_hash = hashlib.sha256()
    candidate_hash.update(json.dumps(names, separators=(',', ':')).encode('utf-8'))
    candidate_hash.update(positions.tobytes(order='C'))
    candidate_hash.update(points.tobytes(order='C'))
    return {
        'selectedSegmentSha256': selected_sha,
        'sourceFrameClockReceiptSha256': clock_sha,
        'candidateSha256': candidate_hash.hexdigest(),
    }


def inferred_support_source_identity(payload):
    """Return the candidate-independent identity authenticated by a source audit."""
    reference = payload.get('sourcePoseCameraReference') or {}
    mapping = reference.get('sourceTimelineMapping') or {}
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold()
    clock_sha = str(mapping.get('selectedFrameClockReceiptSha256') or '').casefold()
    if (mapping.get('verified') is not True or len(selected_sha) != 64
            or len(clock_sha) != 64):
        raise ValueError('exact selected source and frame clock are unavailable')
    # Bind source authority to the reviewed contract, observations and clock,
    # not to mutable fitted joint coordinates.  Video/clock alone would let
    # an audit be reused after replacing the review or exercise contract.
    source_context = {
        'mapping': mapping,
        'sourcePoseReference': payload.get('sourcePoseReference'),
        'sourceFootSupportEvidence': payload.get('sourceFootSupportEvidence'),
        'exerciseMotionContract': payload.get('exerciseMotionContract'),
        'jointNames': payload.get('jointNames'),
        'frameClock': [{key: frame.get(key) for key in
                        ('timeSec', 'sourceFrameIndex', 'sourceTimeSec', 'sourceJoints')}
                       for frame in payload.get('frames') or []],
    }
    digest = hashlib.sha256(json.dumps(
        source_context, sort_keys=True, separators=(',', ':'), allow_nan=False
    ).encode('utf-8')).hexdigest()
    return {'selectedSegmentSha256': selected_sha,
            'sourceFrameClockReceiptSha256': clock_sha,
            'sourceContextSha256': digest}


class _VerifiedInferredSupportAudit:
    """In-process audit token; its producer must validate the bound evidence."""

    __slots__ = ('identity', 'contradictions', 'status', 'allowed_requirements',
                 'phase_clock', '_seal')

    def __init__(self, identity, contradictions, seal, *, allowed_requirements=(),
                 phase_clock=None):
        if seal is not _SOURCE_AUDIT_SEAL:
            raise TypeError('source audits must be produced by audit_inferred_support_source')
        self.identity = identity
        self.contradictions = contradictions
        self.status = 'verified'
        self.allowed_requirements = frozenset(allowed_requirements)
        self.phase_clock = phase_clock
        self._seal = seal


def inferred_support_fit_contract(payload, *, source_audit, requirement):
    """Bind a minimal inferred-support fit prior to an audited requirement.

    One equivalent frame is a discrete optimization prior that prevents the
    all-off solution, not an observed contact duration or a physical verdict.
    """
    if (not isinstance(source_audit, _VerifiedInferredSupportAudit)
            or source_audit._seal is not _SOURCE_AUDIT_SEAL
            or source_audit.status != 'verified'
            or source_audit.contradictions != []
            or source_audit.identity != inferred_support_source_identity(payload)
            or not isinstance(requirement, (tuple, list))
            or tuple(requirement) not in source_audit.allowed_requirements):
        raise ValueError('inferred support coverage has no matching source authority')
    phases = source_audit.phase_clock
    if not phases:
        raise ValueError('inferred support coverage has no verified movement clock')
    frame_count = len(payload.get('frames') or [])
    start, end = phases[0][1], phases[-1][3]
    if (type(start) is not int or type(end) is not int
            or not 0 <= start <= end < frame_count):
        raise ValueError('verified movement clock does not cover the fit')
    return {
        'kind': 'inferred_support_fit_contract',
        'schemaVersion': 1,
        'sourceIdentity': dict(source_audit.identity),
        'requirement': list(requirement),
        'phaseClock': [list(phase) for phase in phases],
        'cycleFrameRange': [start, end],
        'fitFrameCount': frame_count,
        'surfaceModel': 'finite_planar_patch',
        'surfaceHalfExtentBoundsMeters': {'exclusiveMinimum': .01, 'inclusiveMaximum': 2.},
        'surfaceOrientation': 'orthonormal',
        'activationBounds': [0., 1.],
        'minimumEquivalentFrames': 1.,
        'coverageProvenance': 'inferred_discrete_required_support_prior',
        'sourceApproval': False,
    }


def inferred_support_coverage_margin(
        payload, activation_weights, *, source_audit, fit_contract):
    """Necessary support-coverage inequality and its exact timing Jacobian.

    This fit constraint is neither a source contact observation nor an
    admission verdict; physical geometry and playback remain independent.
    """
    if not isinstance(fit_contract, dict):
        raise ValueError('inferred support fit contract is missing')
    expected = inferred_support_fit_contract(
        payload, source_audit=source_audit, requirement=fit_contract.get('requirement'))
    if fit_contract != expected:
        raise ValueError('inferred support fit contract does not match source authority')
    frame_count = expected['fitFrameCount']
    weights = np.asarray(activation_weights, dtype=float)
    if (weights.shape != (frame_count,) or not np.isfinite(weights).all()
            or np.any(weights < 0.) or np.any(weights > 1.)):
        raise ValueError('support activation weights must be finite values in [0, 1]')
    start, end = expected['cycleFrameRange']
    jacobian = np.zeros(frame_count, dtype=float)
    jacobian[start:end + 1] = 1.
    margin = float(np.sum(weights[start:end + 1]) - expected['minimumEquivalentFrames'])
    return margin, jacobian
