"""Bind fit receipts to the stored pose and canonical motion-space contacts."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy

from ...caching.fit_digests import _immutable_output_binding_matches
from ...support_contacts import _without_fit_local_timing_metadata, motion_space_support_evidence


def pose_digest(payload):
    # Temporary fit constraints must not change the stored artifact's identity.
    support = _without_fit_local_timing_metadata(motion_space_support_evidence(
        payload, evidence_override=payload.get('sourceFootSupportEvidence') or {}))
    contents = {'fps': payload.get('fps'), 'jointNames': payload.get('jointNames'),
                'frames': [{k: f.get(k) for k in ('timeSec', 'joints', 'sourceJoints', 'cameraPlacementReferenceJoints', 'controlledSourceJoints', 'controlledArticulationReferenceJoints', 'correctedAnatomicalReferenceJoints', 'supportCorrectedReferenceJoints', 'supportContactReferenceJoints', 'supportAlignmentReferenceJoints', 'shoeOrientation')} for f in payload.get('frames', [])],
                'supports': support, 'floor': payload.get('renderFloorY'),
                'fixedRig': payload.get('fixedRig'), 'loop': payload.get('loop'),
                'footRestPitchRadians': payload.get('footRestPitchRadians')}
    if 'anatomicalSourceRepair' in payload:
        contents['anatomicalSourceRepair'] = payload['anatomicalSourceRepair']
    if 'equipmentConstraints' in payload:
        contents['equipmentConstraints'] = payload['equipmentConstraints']
    if 'scenePlacement' in payload:
        contents['scenePlacement'] = payload['scenePlacement']
    return hashlib.sha256(json.dumps(contents, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def invalidate_changed_controlled_motion_receipt(payload):
    """Keep the original proof as provenance, not as proof for edited geometry."""
    report = payload.get('controlledMotionFit')
    if not isinstance(report, dict) or report.get('applied') is not True:
        return payload
    current_digest = pose_digest(payload)
    if (report.get('outputPoseDigest') == current_digest
            and _immutable_output_binding_matches(payload, report)):
        return payload
    return {
        **payload,
        'controlledMotionFit': {
            'applied': False,
            'strategy': report.get('strategy'),
            'reason': 'post_fit_pose_requires_validation',
            'unvalidatedPoseDigest': current_digest,
            'upstreamFitReceipt': deepcopy(report),
        },
    }
