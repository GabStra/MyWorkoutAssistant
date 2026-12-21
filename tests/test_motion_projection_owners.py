"""The measurement layer and public readers share one identity and one camera fit."""
from exercise_motion_pkg import pose_fidelity, source_metrics
from exercise_motion_pkg.contracts import pose_timeline, source_pose_digest
from exercise_motion_pkg.fitting.anatomy import pose_projection, projection_geometry
from exercise_motion_pkg.fitting.contacts import rig_reencoding


def test_projection_exports_preserve_runtime_identity():
    assert pose_fidelity._SOURCE_PHASE_ASSOCIATION_AUTHORITY is source_pose_digest._SOURCE_PHASE_ASSOCIATION_AUTHORITY
    assert source_metrics._SOURCE_PHASE_ASSOCIATION_AUTHORITY is source_pose_digest._SOURCE_PHASE_ASSOCIATION_AUTHORITY
    assert pose_fidelity._canonical_source_pose_timeline is pose_timeline._canonical_source_pose_timeline
    assert pose_fidelity._CAMERA_FIDELITY_CACHE is pose_projection._CAMERA_FIDELITY_CACHE
    assert pose_fidelity._CAMERA_FIDELITY_CACHE_LOCK is pose_projection._CAMERA_FIDELITY_CACHE_LOCK
    assert pose_fidelity.ANGLE_CHAINS is projection_geometry.ANGLE_CHAINS
    assert pose_fidelity.registered_camera_pose_fidelity_metrics is pose_projection.registered_camera_pose_fidelity_metrics
    assert source_metrics._fixed_rig_reproduction_error is rig_reencoding._fixed_rig_reproduction_error
    assert source_metrics._resync_fixed_rig_with_corrected_frames is rig_reencoding._resync_fixed_rig_with_corrected_frames
