"""Admission checks for reusing a controlled fit or its unchanged raw input."""
from __future__ import annotations

import numpy as np

from ...contracts.articulation_limits import intentional_open_loop_seam
from ...fit_identity import (
    _immutable_output_binding_matches,
    controlled_motion_fit_source_evidence,
    controlled_motion_fit_source_evidence_digest,
)
from .foot_patch_clock import source_foot_patch_clock_failure
from .native_material_proof import native_height_material_reuse_proof, native_typed_material_reuse_proof
from .pose_identity import pose_digest


CONTROLLED_MOTION_STRATEGY = 'fixed_rig_controlled_motion_v140_heel_authority'
# A repair window shorter than this never executed a bounded finalization
# owner; its checks measured a non-final pose.
FINALIZATION_WINDOW_MIN_REPAIR_BUDGET_SECONDS = 0.5
ADVISORY_FIT_CHECKS = frozenset({'sourceArticulation'})
REQUIRED_FIT_CHECKS = ('anatomy', 'contacts', 'trajectoryFit',
                       'sourceKneeEnvelope', 'rootTravel', 'jointRange', 'jointShake', 'settling', 'jerk',
                       'fixedRig', 'playback', 'relativeJointShake', 'bodyRotation', 'rootContinuity', 'equipment', 'motionDiscontinuity', 'bodySupport', 'supportAlignment', 'sourceSupportAuthority', 'sourceSupportTrajectory')


def controlled_fit_processing_incomplete(report):
    """A deadline is missing processing evidence, not a failed geometry check."""
    if not isinstance(report, dict) or report.get('applied'):
        return False
    if report.get('supportInitializationTimedOut') or report.get('reason') == 'support_initialization_timed_out':
        # The support solve ran out of wall-clock before it could decide feasibility.
        return True
    if report.get('termination') in EVIDENCE_TERMINATIONS:
        return False
    if (report.get('boundedRefinement') or {}).get('stopReason') in EVIDENCE_TERMINATIONS:
        return False
    if (report.get('optimizerTermination') in INCOMPLETE_OPTIMIZER_TERMINATIONS
            and fit_finalization_window_starved(report)):
        # The solve cutoff consumed the initial validation's bounded repair
        # window, so the deadline-guarded finalization owners never ran. The
        # published checks measured a half-finalized pose: that is missing
        # processing evidence, not a decisive geometry rejection, and a
        # retried fit (or the reclaimed window in the same fit) can complete
        # the movement on the same unweakened gates.
        return True
    # A validated reject is decisive even when the soft LS hit its phase budget.
    if report.get('reason') == 'fit_validation_failed' and report.get('checks'):
        return False
    if report.get('reason') in {
            'loop_requires_cycle_repair', 'playback_validation_failed'} and report.get('checks'):
        return False
    if report.get('optimizerTermination') == 'objective_stalled' and report.get('checks'):
        return False
    checks = report.get('checks')
    # Finished acceptance with at least one failed check is a decisive reject.
    # Do not keep retrying just because the soft LS watchdog fired.
    if isinstance(checks, dict) and checks and fit_failed_check_names(checks):
        return False
    return (report.get('reason') in {
                'fit_timeout', 'fit_evaluation_limit',
                'retained_interval_skipped_insufficient_validation_budget',
                'source_cycle_parent_phase_coverage_unresolved',
            }
            or report.get('optimizerTermination') in {'time_budget', 'evaluation_limit'}) or any(
        controlled_fit_processing_incomplete(attempt.get('fitReport', attempt))
        for attempt in report.get('cycleSelectionAttempts', [])
    )


def failed_check_names(checks):
    """Return admission failures; advisory measurements stay in the check map."""
    if not isinstance(checks, dict):
        return []
    return [key for key, passed in checks.items()
            if not passed and key not in ADVISORY_FIT_CHECKS]


EVIDENCE_TERMINATIONS = frozenset({
    'objective_stalled', 'acceptance_stalled', 'seam_playback_only',
    'seam_excess_needs_different_cycle', 'hard_trajectory_root_failure',
    'unreachable_conflict', 'polish_stalled', 'hard_polish_exhausted',
})
INCOMPLETE_OPTIMIZER_TERMINATIONS = frozenset({
    'time_budget', 'solve_phase_budget', 'evaluation_limit',
})


def fit_finalization_window_starved(report):
    """True when the initial validation never got its bounded repair window.

    Every deadline-guarded finalization owner inside ``_validate_solution_impl``
    (playback plants, spike projection, knee-hinge plane, native fullsole
    orientation, numerical anatomy polish, neck clearance) is skipped when the
    outer clock already passed the repair deadline. A report with a
    near-zero recorded repair budget therefore measured a non-final pose.
    """
    budget = report.get('initialValidationRepairBudgetSeconds')
    if isinstance(budget, bool) or not isinstance(budget, (int, float)):
        return False
    return float(budget) < FINALIZATION_WINDOW_MIN_REPAIR_BUDGET_SECONDS


def can_reuse_controlled_motion(payload):
    from ...equipment_scene import check_scene_contract
    try:
        check_scene_contract(payload.get("exerciseMotionContract"), payload.get("equipmentConstraints") or {})
    except (ValueError, KeyError, TypeError, IndexError):
        return False
    from ...feco_contact import missing_bilateral_evidence
    if missing_bilateral_evidence(payload):
        return False
    from .support_measurements import validate_support_geometry, validate_supported_shoe_orientation
    from ...support_alignment import validate_payload_alignment
    from ...contact_constraints import source_support_mapping_unresolved
    from .canonical_evidence import mirrored_arm_policy_evidence, canonical_execution_policy_evidence
    from ...foot_geometry import canonical_material_shoe_evidence
    if (source_support_mapping_unresolved(payload)
            or source_foot_patch_clock_failure(payload)
            or source_foot_patch_pose_binding_failure(payload)):
        return False
    report = payload.get('controlledMotionFit') or {}
    if not _immutable_output_binding_matches(payload, report):
        return False
    from .bar_hinge import close_bar_hinge_required
    if (close_bar_hinge_required(payload)
            and (payload.get('equipmentConstraints') or {}).get('distanceSource') == 'robust_reconstruction_estimate'
            and not report.get('standingBarReference')
            and not report.get('standingBarReferenceUnavailable')):
        return False
    authority = report.get('sourceSupportAuthority') or {}
    if authority.get('status') == 'unresolved':
        diag_support = report.get('diagnosticSourceSupport') or {}
        floor_proof = authority.get('candidateBoundInferredFloorProof') or {}
        if not (
            authority.get('required') is False
            and authority.get('reason') == 'stationary_contact_evidence_unavailable'
            and diag_support.get('acceptanceEligible') is True
            and diag_support.get('provenance') == 'candidate_bound_inferred_floor_support'
            and diag_support.get('sourceApproval') is False
            and floor_proof.get('passed') is True
            and floor_proof.get('sourceApproval') is False
        ):
            return False
    checks = report.get('checks') or {}
    open_seam = intentional_open_loop_seam(payload)
    # Open-seam accepts waive only wrap checks; body/contact checks still bind.
    waived = {'loopSeam'} | ({'playback'} if open_seam else set())
    required_ok = all(
        checks.get(key) is True for key in REQUIRED_FIT_CHECKS if key not in waived)
    checks_ok = all(
        value is True for key, value in checks.items()
        if key not in waived and key not in ADVISORY_FIT_CHECKS)
    seam_ok = open_seam or (
        not (payload.get('loop') or {}).get('enabled') or checks.get('loopSeam') is True)
    fit_source_evidence_digest = report.get('fitSourceEvidenceDigest')
    source_evidence_ok = (
        fit_source_evidence_digest == controlled_motion_fit_source_evidence_digest(payload)
        if isinstance(fit_source_evidence_digest, str)
        else not controlled_motion_has_source_fit_evidence(payload)
    )
    return bool(payload.get('fixedRig') and report.get('applied')
                and trajectory_fit_reuse_proof(report, payload)
                and report.get('strategy') == CONTROLLED_MOTION_STRATEGY
                and required_ok and checks_ok and seam_ok
                and source_evidence_ok
                and native_height_material_reuse_proof(payload)
                and native_typed_material_reuse_proof(payload)
                and report.get('canonicalExecution', {}) == payload.get('canonicalExecution', {})
                and validate_support_geometry(payload)['passed']
                and validate_payload_alignment(payload)['passed']
                and validate_supported_shoe_orientation(payload)['passed']
                and mirrored_arm_policy_evidence(payload)['passed']
                and canonical_execution_policy_evidence(payload)['passed']
                and canonical_material_shoe_evidence(payload)['passed']
                and report.get('outputPoseDigest') == pose_digest(payload))


def trajectory_fit_reuse_proof(report, payload):
    """Do not reuse fits that never retained their independent trajectory target."""
    if not isinstance(report, dict) or not isinstance(payload, dict):
        return False
    digest = report.get('trajectoryFitTargetInputDigest')
    source_digest = report.get('trajectoryFitTargetSourceDigest')
    outer_digest = report.get('trajectoryFitTargetOuterSourceDigest')
    solver_digest = report.get('solverInputPayloadDigest')
    if (not isinstance(digest, str) or len(digest) != 64
            or any(c not in '0123456789abcdef' for c in digest.lower())
            or (source_digest is not None and (
                not isinstance(source_digest, str) or len(source_digest) != 64
                or any(c not in '0123456789abcdef' for c in source_digest.lower())))
            or (outer_digest is not None and (
                not isinstance(outer_digest, str) or len(outer_digest) != 64
                or any(c not in '0123456789abcdef' for c in outer_digest.lower())))
            or (solver_digest is not None and solver_digest not in (digest, source_digest, outer_digest))):
        return False
    try:
        target = np.asarray(report.get('trajectoryFitTarget'), dtype=float)
    except (TypeError, ValueError):
        return False
    shape = (len(payload.get('frames') or []), len(payload.get('jointNames') or []), 3)
    return bool(shape[0] and shape[1] and target.shape == shape and np.isfinite(target).all())


def source_foot_patch_pose_binding_failure(payload, evidence=None):
    """Do not calibrate shoes from landmark tracks associated to another pose."""
    from ...contracts.foot_pose_binding import foot_patch_pose_binding_failure

    source = evidence if isinstance(evidence, dict) else (
        payload.get('sourceFootSupportEvidence') or {})
    pose = (payload.get('sourcePoseCameraReference') or {}).get('sourcePose')
    if not isinstance(pose, dict):
        pose = payload.get('sourcePoseReference')
    detail = foot_patch_pose_binding_failure(source.get('footPatchEvidence'), pose)
    if detail == 'foot_patch_classification_stale':
        return {'reason': 'source_foot_patch_classification_stale', 'detail': detail}
    if detail:
        return {'reason': 'source_foot_patch_pose_binding_invalid', 'detail': detail}
    return None


def controlled_motion_has_source_fit_evidence(payload):
    evidence = controlled_motion_fit_source_evidence(payload)
    has_direct_source_evidence = any(
        value is not None
        for key, value in evidence.items()
        if key != 'sourceFrameProvenance'
    )
    return has_direct_source_evidence


def controlled_motion_fit_raw_fallback(payload):
    """Allow a failed, no-op fit to reach independent artifact validation.

    The fallback is limited to a complete fit rejection on the exact unchanged
    pose, with a passing raw-RECONSTRUCTION gate recorded for this candidate. All later
    source, physical, support, playback, render, and review gates still apply.
    """
    report = payload.get('controlledMotionFit') or {}
    evidence = payload.get('rawMotionFallbackEvidence') or {}
    if report.get('applied') is not False or report.get('reason') not in {
        'fit_validation_failed',
        'retained_interval_skipped_after_unreachable_core_cycle_failure',
    } or controlled_fit_processing_incomplete(report):
        return None
    fit_failures = [report] if report.get('reason') == 'fit_validation_failed' else [
        attempt.get('fitReport')
        for attempt in report.get('cycleSelectionAttempts') or []
        if isinstance(attempt, dict)
        and isinstance(attempt.get('fitReport'), dict)
        and attempt['fitReport'].get('reason') == 'fit_validation_failed'
    ]
    complete_failure = next((
        fit_report for fit_report in fit_failures
        if fit_report.get('applied') is False
        and isinstance(fit_report.get('checks'), dict)
        and all(type(fit_report['checks'].get(name)) is bool
                for name in (*REQUIRED_FIT_CHECKS, *ADVISORY_FIT_CHECKS))
        and not controlled_fit_processing_incomplete(fit_report)
    ), None)
    if complete_failure is None:
        return None
    checks = complete_failure['checks']
    if evidence.get('schemaVersion') != 1 or evidence.get('rawReconstructionMotionGatePassed') is not True:
        return None
    gate_fingerprint = evidence.get('rawReconstructionMotionGateFingerprint')
    if (not isinstance(gate_fingerprint, str) or len(gate_fingerprint) != 64
            or any(character not in '0123456789abcdef' for character in gate_fingerprint.lower())):
        return None
    fit_input_digest = report.get('fitInputPoseDigest')
    if not isinstance(fit_input_digest, str) or fit_input_digest != pose_digest(payload):
        return None
    source_evidence_digest = report.get('fitSourceEvidenceDigest')
    if isinstance(source_evidence_digest, str):
        if source_evidence_digest != controlled_motion_fit_source_evidence_digest(payload):
            return None
    elif controlled_motion_has_source_fit_evidence(payload):
        return None
    return {
        'used': True,
        'reason': 'unmodified_raw_reconstruction_after_terminal_fit_rejection',
        'fitFailureReason': complete_failure.get('reason'),
        'fitSelectionReason': report.get('reason'),
        'failedChecks': sorted(name for name, passed in checks.items() if passed is False),
        'rawReconstructionMotionGateFingerprint': gate_fingerprint,
        'fitInputPoseDigest': fit_input_digest,
    }


def fit_failed_check_names(checks):
    """Return admission failures, excluding advisory source-deviation evidence."""
    return failed_check_names(checks)
