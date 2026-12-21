"""Bind support tracks and sample contact-corrected rig poses."""
from __future__ import annotations

import numpy as np
from exercise_motion_pkg.rig_coordinates import decode_rig, sample_rig_coordinates


from exercise_motion_pkg.fitting.anatomy.socket_sampling import (
    sample_rig_pose_coordinates,
    _project_sampled_sibling_socket,
)


def sample_rig(rig, cursors, *, wrap=False, native_foot_geometry=None, foot_scale=None,
               return_side_axes=False, _contact_reach_out=None):
    coordinates = sample_rig_pose_coordinates(rig, cursors, wrap=wrap)
    points = decode_rig(rig, coordinates)
    from exercise_motion_pkg.contact_sampling import sample_contact_foot_tracks
    if native_foot_geometry is None:
        native_foot_geometry = rig.get('_nativeFootGeometryForSampling')
    if foot_scale is None:
        foot_scale = rig.get('_nativeFootScaleForSampling')
    return sample_contact_foot_tracks(
        rig, cursors, points, wrap=wrap,
        native_foot_geometry=native_foot_geometry, foot_scale=foot_scale,
        sampled_coordinates=coordinates if 'materialPhaseTrack' in rig else None,
        return_side_axes=return_side_axes, _contact_reach_out=_contact_reach_out)


def _native_sampling_rig(payload):
    """Attach top-level geometry authority only to this ephemeral sampling view."""
    rig = payload['fixedRig']
    if 'materialFrames' in rig:
        from exercise_motion_pkg.material_axes import validate_material_frames
        validate_material_frames(rig)
        if len(payload.get('frames', ())) != len(rig['coordinates']):
            raise ValueError('materialFrames rig and payload frame clocks differ')
    support_tracks = None
    if 'supportJointTracks' in rig:
        from exercise_motion_pkg.support_joint_tracks import validate_support_joint_tracks
        support_tracks = validate_support_joint_tracks(
            rig['supportJointTracks'], list(rig['jointNames']),
            len(rig.get('coordinates') or []))
    tracks = rig.get('contactFootTracks')
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        if support_tracks is None:
            return rig
        return {**rig, '_supportJointTracksForSampling': support_tracks}
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
    names = list(rig['jointNames'])
    frames = payload.get('frames') or []
    if not frames:
        raise ValueError('native material sampling requires canonical frame-zero scale')
    geometry = validated_native_foot_geometry(payload.get('nativeFootGeometry'))
    if geometry is None:
        raise ValueError('native material sampling requires root nativeFootGeometry')
    points0 = np.asarray([frames[0]['joints'][name] for name in names], dtype=float)
    canonical_execution = payload.get('canonicalExecution')
    result = {**rig,
            '_nativeMaterialPayloadForSampling': payload,
            '_canonicalExecutionForSampling': (
                dict(canonical_execution) if isinstance(canonical_execution, dict) else {}),
            '_nativeFootGeometryForSampling': geometry,
            '_nativeFootScaleForSampling': float(foot_scale_from_pose(points0, names))}
    if support_tracks is not None:
        result['_supportJointTracksForSampling'] = support_tracks
    return result
