"""Admit rigid scene changes only after validating the transformed rig."""
from exercise_motion_pkg.fitting.contacts.rig_placement import _heading_snap, _transform_scene, stationary_support_yaw
from exercise_motion_pkg.fitting.contacts.pose_identity import pose_digest


def normalize_scene_placement(payload, *, placement_override=None):
    """Publish a rigid placement only when the placed rig passes playback."""
    result = _transform_scene(payload, placement_override=placement_override)
    if result is payload:
        return payload
    from exercise_motion_pkg.rig_playback import validate_rig_playback
    playback = validate_rig_playback(result)
    if not playback['passed']:
        return payload
    if result.get('controlledMotionFit'):
        result['controlledMotionFit']['playback'] = playback
        result['controlledMotionFit']['outputPoseDigest'] = pose_digest(result)
    return result
