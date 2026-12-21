"""Validate an exported rig with the production sampler and physical checks."""
from __future__ import annotations

from exercise_motion_pkg.fitting.contacts.playback_measurements import (
    measure_rig_playback,
    _native_sampling_rig,
    _project_sampled_sibling_socket,
    sample_rig,
    sample_rig_pose_coordinates,
    PLAYBACK_CONTACT_LIMIT_METERS,
    _decode_rig_coordinate_motion,
    _decode_rig_matrices,
    _sample_rig_coordinates,
    decode_rig,
    native_material_sampling_payload,
    sample_rig_coordinates,
    Rotation,
    NATIVE_SHOE_SOLE_RING_VERTICES,
    angles,
    body_scale,
    validate_physical_motion,
    source_hinge_direction_authority,
    PLAYBACK_FLOOR_LIMIT_METERS,
    contact_mask,
    stationary_target_track,
    stationary_contact_anchor_ids,
    observed_ground_contact_mask,
    motion_support_contacts,
    fit_frame_foot_patch_states_by_side,
    interpolated_contact_mask,
    calibrate_shared_contact_pair,
    InfeasibleContactCorrection,
    height_only_contact_contract,
    height_only_contract_heights,
    height_only_contract_sample_residuals,
    contact_frame_bounds,
    PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS,
    RIG_NUMERICAL_CONSISTENCY_METERS,
    playback_reference_samples,
    sample_contact_reach_margins,
    _inferred_flat_sole_ankle_target,
    inferred_full_sole_ankle_episodes,
    rig_contact_targets,
    bind_playback_pins,
    final_pose_contract_state,
    unanchored_floor_clearance_lift,
    free_joint_floor_clearance_lift,
    native_active_contact_ownership,
    _free_material_sampling_rig,
    free_material_floor_clearance_lift,
    mirrored_arm_policy_evidence,
    canonical_pose_margins,
    canonical_execution_policy_evidence,
    playback_joint_contact_binding,
    sample_native_phase_joint_motion,
    _playback_loop_reference_tracks,
    _unreachable_playback,
    _native_height_grid_coverage,
    _classify_playback_loop_events,
)


def validate_rig_playback(payload, *, subdivisions=4, dense_margins_out=None,
                          sample_offset=0., temporal_margins_out=None, _prepared_hinge=None,
                          _sample_playback=None):
    """Validate playback on the nominal grid or a separate subframe holdout.

    The offset is measured in sample steps. A shifted holdout does not replace
    nominal admission: stored-knot checks still use the original knot clock.
    """
    return measure_rig_playback(
        payload, subdivisions=subdivisions, dense_margins_out=dense_margins_out,
        sample_offset=sample_offset, temporal_margins_out=temporal_margins_out,
        _prepared_hinge=_prepared_hinge,
        _sample_playback=sample_rig if _sample_playback is None else _sample_playback,
        _physical_check=validate_physical_motion,
    )
