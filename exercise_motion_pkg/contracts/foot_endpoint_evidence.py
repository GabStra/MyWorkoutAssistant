"""Check foot endpoint evidence and review bindings without loading a detector."""

import hashlib
import json
import math


def evidence_digest(value):
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, separators=(',', ':'), allow_nan=False,
    ).encode('utf-8')).hexdigest()


def foot_endpoint_evidence_status(observation, side):
    """Separate direct visibility, bounded temporal inference and predictions.

    The five code-bound source exposures bracket inferred interior occlusions.
    A reviewer must independently establish identity continuity; detector
    confidence never supplies it. This does not assert contact or stationarity.
    """
    observation = observation or {}
    proof = observation.get('footEndpointEvidence') or {}
    frames = proof.get('frames') or []
    side_proof = (proof.get('sides') or {}).get(side) or {}
    visibility = side_proof.get('visibility') or []
    invalid = {'sufficient': False, 'basis': 'estimator_prediction',
               'reason': 'physical_endpoint_visibility_unresolved'}
    if (proof.get('sourceVideoSha256') != observation.get('sourceVideoSha256')
            or not proof.get('sourceVideoSha256') or len(frames) < 2
            or len(visibility) != len(frames)
            or side_proof.get('identityContinuity') != 'supported'
            or any(value not in {'visible', 'occluded', 'unknown'} for value in visibility)):
        return invalid
    try:
        times = [float(row['nativeTimeSec']) for row in frames]
        if (any(not math.isfinite(t) for t in times)
                or any(a >= b for a, b in zip(times, times[1:]))
                or any(len(row['unmodifiedPixelsSha256']) != 64 for row in frames)):
            return invalid
    except (KeyError, TypeError, ValueError):
        return invalid
    if all(value == 'visible' for value in visibility):
        return {'sufficient': True, 'basis': 'reviewed_visible_endpoints'}
    if visibility[0] == visibility[-1] == 'visible' and 'unknown' not in visibility:
        return {'sufficient': True, 'basis': 'temporally_inferred_between_visible_endpoints'}
    return invalid


def source_foot_endpoint_readiness(evidence):
    """New producer evidence must qualify endpoints before ray constraints."""
    evidence = evidence or {}
    patch = evidence.get('footPatchEvidence') or {}
    if patch.get('endpointEvidencePolicyVersion') != 1:
        return {'required': False, 'passed': True, 'legacyEvidence': True}
    required = [side for side in ('left', 'right')
                if (patch.get('feet', {}).get(side, {}).get('rayObservations') or [])]
    # Exact-cut endpoint reviews can be retained without importing a body
    # contact answer. A supplied independent review must pass on its own.
    observation = evidence.get(
        'sourceFootEndpointObservation', evidence.get('bodySupportObservation'))
    observation = observation if isinstance(observation, dict) else {}
    statuses = {side: foot_endpoint_evidence_status(observation, side) for side in required}
    if not observation.get('sourceVideoSha256'):
        # No review exists at all: not a contradiction of the patch's video.
        statuses = {side: {'sufficient': False, 'reason': 'source_endpoint_observation_missing'}
                    for side in required}
    elif observation.get('sourceVideoSha256') != patch.get('sourceVideoSha256'):
        statuses = {side: {'sufficient': False, 'reason': 'source_video_mismatch'}
                    for side in required}
    return {'required': bool(required), 'passed': all(
        row['sufficient'] for row in statuses.values()),
        'sides': statuses, 'rawObservationsPreserved': True}


def source_observability_review_failure(payload):
    review = payload.get('sourceObservabilityReview')
    if review is None:
        return None
    evidence = payload.get('sourceFootSupportEvidence') or {}
    patch = evidence.get('footPatchEvidence') or {}
    invalid = {'reason': 'source_observability_review_binding_invalid'}
    try:
        if (not isinstance(review, dict) or review.get('schemaVersion') != 1
                or review.get('footPatchEvidenceSha256') != evidence_digest(patch)
                or not patch.get('sourceVideoSha256')
                or review.get('sourceVideoSha256') != patch['sourceVideoSha256']):
            return invalid
        findings = review.get('unresolvedEndpoints')
        if not isinstance(findings, list) or not findings:
            return invalid
        for finding in findings:
            if (finding.get('side') not in ('left', 'right')
                    or finding.get('endpoint') not in ('ankle', 'toe')
                    or not finding.get('reason')
                    or len(finding.get('frameSha256', '')) != 64):
                return invalid
            rows = (patch.get('feet', {}).get(finding['side'], {})
                    .get('rayObservations', []))
            matched = [row for row in rows if (
                row.get('sourceFrameIndex') == finding.get('sourceFrameIndex')
                and row.get('sourceTimeSec') == finding.get('sourceTimeSec'))]
            if len(matched) != 1 or evidence_digest(matched[0]) != finding.get('raySha256'):
                return invalid
        return {
            'reason': 'source_observability_unresolved',
            'reviewSha256': evidence_digest(review),
            'sourceVideoSha256': patch['sourceVideoSha256'],
            'unresolvedEndpoints': findings,
            'rawObservationsPreserved': True,
        }
    except (TypeError, ValueError, AttributeError):
        return invalid
