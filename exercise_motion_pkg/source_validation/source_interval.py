"""Historical source validation API for exact-cut receipts and materialized bounds."""

from exercise_motion_pkg.contracts.artifact_lineage import (
    BOUNDED_MOVEMENT_SELECTION, CYCLE_SELECTION, FULL_CLIP_BAKE, baked_payload_identity,
    bounded_movement_selection_evidence,
)
from exercise_motion_pkg.contracts.exercise_definition import exercise_motion_contract_prompt_identity_matches
from exercise_motion_pkg.contracts.materialized_interval import (
    _interval_is_within_parent, _materialized_source_interval,
    selection_evidence_for_materialized_interval,
)
from exercise_motion_pkg.contracts.measurement_values import parse_optional_float, parse_optional_int
from exercise_motion_pkg.contracts.phase_receipt import (
    EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION, SOURCE_POSE_ENDPOINT_EVIDENCE_POLICY_VERSION,
    RETAINED_SOURCE_MAPPING_IDENTITY_KEYS, _action_evidence_rejections, _retained_source_mapping,
    canonical_json_text, exact_camera_rejection_reasons, exact_phase_authority_sha256,
    exact_source_endpoint_mismatch_is_hard_reject, source_body_anchor_observability_passed,
    source_pose_endpoint_evidence_policy_version,
)
from exercise_motion_pkg.contracts.reconstruction_metadata import loads_reconstruction_metadata
from exercise_motion_pkg.fitting.anatomy.pose_reference import file_sha256
from exercise_motion_pkg.fitting.anatomy.retained_phase import (
    _retained_source_clock, exact_source_validation_effectively_passed,
    source_pose_audit_uncertainty_is_verified_and_masked, verified_full_cut_source_phase,
)
from exercise_motion_pkg.fitting.contacts.fit_interval import attach_materialized_source_interval
