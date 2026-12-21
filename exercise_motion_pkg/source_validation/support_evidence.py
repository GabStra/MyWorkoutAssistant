"""Historical exports for source support, geometry and playback proofs."""
from exercise_motion_pkg.fitting.contacts.inferred_support import (
    _SOURCE_AUDIT_SEAL, _VerifiedInferredSupportAudit,
    inferred_support_candidate_identity, inferred_support_coverage_margin,
    inferred_support_fit_contract, inferred_support_source_identity,
)
from exercise_motion_pkg.fitting.contacts.inferred_playback import (
    _INFERRED_PLAYBACK_PROOF_SEAL, _InferredPlaybackProof, _inferred_payload_digest,
    _inferred_playback_proof, _inferred_proof_matches, _inferred_surface_sample_indices,
    _polygon_signed_area, _verified_phase_fit_clock, audit_inferred_support_source,
    inferred_finite_body_support_residuals, validate_inferred_body_support_playback,
    verify_inferred_support_geometry,
)
from exercise_motion_pkg.fitting.contacts.support_readiness import (
    _body_surface_source_review_errors, _same_source_time, _support_readiness_result,
    _unresolved_continuous_full_sole_claims, declare_support_requirements,
    pre_reconstruction_source_support_readiness, reviewed_source_support_veto,
    source_support_contact_conflicts, support_contact_readiness,
)
from exercise_motion_pkg.fitting.contacts.support_measurements import (
    POLICY_VERSION, _body_surface_contact_columns, _body_surface_contact_frame_map,
    _body_surface_contact_residuals, _body_surface_contact_validation, _body_surface_penetration,
    _floor_material_region, _independent_reviewed_sole_evidence, _material_sole_plane_error,
    _missing_material_sole_pitch_sides, _native_foot_material_contact_residuals,
    _native_fullsole_coverage, _resolved_sole_contact_side, _stationary_geometry_contact_masks,
    _surface_polygon_outside_distances, _validate_skeletal_support_geometry,
    candidate_material_evidence, chain_support_plane, full_sole_contact_masks, geometry_errors,
    validate_final_support_geometry, validate_support_geometry, validate_supported_shoe_orientation,
)
