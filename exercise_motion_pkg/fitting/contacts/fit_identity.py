"""Compatibility imports for fit digests, evidence, sampling and pose receipts."""

from exercise_motion_pkg.caching.fit_digests import (
    _immutable_output_binding_matches,
    _solver_digest_text,
    canonical_solver_input_digest,
    immutable_fit_output_digest,
)
from exercise_motion_pkg.fitting.anatomy.fit_source_evidence import (
    _canonical_fit_source_interval_evidence,
    _fit_payload_declares_source_interval,
    _fit_source_interval_selection,
    _materialized_fit_source_interval,
    _optional_fit_evidence_float,
    controlled_motion_fit_source_evidence,
    controlled_motion_fit_source_evidence_digest,
)
from exercise_motion_pkg.fitting.anatomy.fit_rig_sampling import (
    INTERPOLATION,
    _sampling_payload,
    exact_mirrored_arm_coordinate_jacobian,
    exact_mirrored_arm_coordinates,
    joint_dependencies,
)
from exercise_motion_pkg.fitting.contacts.pose_identity import (
    invalidate_changed_controlled_motion_receipt,
    pose_digest,
)
