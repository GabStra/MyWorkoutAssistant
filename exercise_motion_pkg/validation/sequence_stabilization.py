"""Exercise-independent, bounded sequence stabilization in skeletal coordinates.

No exercise names or preferred planes: smooth trajectories are preserved
while rapid variation is attenuated regardless of amplitude or coordination. The proposed
trajectory is projected jointly back to bones/contacts and independently checked.
"""
from __future__ import annotations

from exercise_motion_pkg.sequence_geometry import (
    _fit_scope_state_indices, _stance_intent, canonical_stance_compatibility, contact_mask,
    fit_contact_mask, frame_basis, model_intent_contact_mask, model_intent_planar_mask, pose_digest,
    stance_contact_residuals, unit,
)
from exercise_motion_pkg.fitting.contacts.sequence_features import SkeletalCoordinates, denoise_features
from exercise_motion_pkg.reconstruction.sequence_projection import _propose_stabilized_sequence


def stabilize_exported_sequence(payload, *, max_evaluations=35, timeout_seconds=30.):
    """Return an atomic candidate or the original payload, never a partial repair."""
    candidate, report = _propose_stabilized_sequence(
        payload, max_evaluations=max_evaluations, timeout_seconds=timeout_seconds,
    )
    if candidate is payload:
        return payload, report
    from exercise_motion_pkg.candidate_validation import compute_kinematic_plausibility_metrics_from_payload
    final_metrics = compute_kinematic_plausibility_metrics_from_payload(candidate)
    if final_metrics['severeArtifact']:
        # Only a defect class the input itself did not carry is a regression:
        # the input was selected through the same gate family, so pre-existing
        # severe classes (fidelity against its own noisy tracks, tolerated at
        # selection) must not veto denoising them.
        input_metrics = compute_kinematic_plausibility_metrics_from_payload(payload)
        introduced = sorted(
            reason for reason in (final_metrics.get('artifactReasons') or [])
            if reason not in set(input_metrics.get('artifactReasons') or []))
        if introduced:
            return payload, {**report, 'applied': False, 'reason': 'final_kinematic_gate_rejected',
                             'artifactReasons': introduced}
    report['outputPoseDigest'] = pose_digest(candidate)
    return candidate, report
