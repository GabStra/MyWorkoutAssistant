"""Old sampling paths resolve to the same numerical owners."""
import numpy as np
import pytest

from exercise_motion_pkg import (
    body_surface_contacts, contact_exposures, cuda_clipping, foot_geometry,
    foot_kinematics, heel_contacts, native_material_frames, periodic_phase,
    rig_sampling, support_contacts,
)
from exercise_motion_pkg.contracts import body_surface_contacts as contact_records
from exercise_motion_pkg.contracts import exposure_clock
from exercise_motion_pkg.fitting.anatomy import (
    cuda_clipping as clipping, foot_shell, foot_side_axes, leg_motion,
    material_transforms, phase_sampling, socket_sampling,
)


def test_sampling_exports_are_identical():
    assert body_surface_contacts.normalize_body_surface_contact is contact_records.normalize_body_surface_contact
    assert contact_exposures._INVALID_SOURCE_TIMELINE_MAPPING is exposure_clock._INVALID_SOURCE_TIMELINE_MAPPING
    assert support_contacts._foot_patch_times_in_parent_clock is exposure_clock._foot_patch_times_in_parent_clock
    assert cuda_clipping.native_min_signed_distance_cuda is clipping.native_min_signed_distance_cuda
    assert foot_geometry.native_foot_shell_vertices is foot_shell.native_foot_shell_vertices
    assert foot_kinematics.source_knee_angle_bounds is leg_motion.source_knee_angle_bounds
    assert heel_contacts.resolved_foot_side_axes is foot_side_axes.resolved_foot_side_axes
    assert native_material_frames.place_material_frames is material_transforms.place_material_frames
    assert periodic_phase.sample_phase_track is phase_sampling.sample_phase_track
    assert rig_sampling.sample_rig_pose_coordinates is socket_sampling.sample_rig_pose_coordinates


def test_bad_present_mapping_is_never_an_identity_mapping():
    payload = {"sourcePoseCameraReference": {"sourceTimelineMapping": None}}
    mapping = exposure_clock._source_timeline_mapping_for_payload(payload)
    assert exposure_clock._foot_patch_times_in_parent_clock({}, mapping, [1.0]) is None
    np.testing.assert_array_equal(exposure_clock._foot_patch_times_in_parent_clock({}, None, [1.0]), [1.0])


def test_cuda_unavailable_preserves_explicit_failure(monkeypatch):
    from exercise_motion_pkg.body_surface_geometry import native_min_signed_distance

    monkeypatch.setenv("EXERCISE_MOTION_CUDA", "1")
    monkeypatch.setattr(clipping, "cuda_available", lambda: False)
    triangle = np.array([[0., 0., 0.], [1., 0., 0.], [0., 0., 1.]])
    with pytest.raises(RuntimeError, match="CUDA clipping requested"):
        native_min_signed_distance(triangle[None], [[0, 1, 2]], [0., 1., 0.], 0., triangle)
