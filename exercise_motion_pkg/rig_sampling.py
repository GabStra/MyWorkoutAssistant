"""Sample rig poses and project sibling sockets for playback and fit validation."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation
from .rig_coordinates import decode_rig, sample_rig_coordinates


def sample_rig_pose_coordinates(rig, cursors, *, wrap=False):
    """The actual interpolated FK coordinates, including the socket clamp."""
    coordinates = sample_rig_coordinates(rig, cursors, wrap=wrap)
    # Keyframe socket projection does not preserve the collar plane under
    # rotation interpolation. Re-apply the same analytic clamp on samples so
    # residual, export, and playback validate one consistent neck attachment.
    from .kinematic_policy import ANATOMY_FIT_MARGIN
    from .fit_geometry import project_neck_attachment_values
    from .anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
    names = list(rig['jointNames'])
    active = [names.index(name) for name in rig['rotationJointNames']]
    limit = SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN
    required = ('neck', 'head', 'left_collar', 'right_collar')
    if (all(name in names for name in required)
            and len({rig['parents'][names.index(name)]
                     for name in ('neck', 'left_collar', 'right_collar')}) == 1):
        coordinates = _project_sampled_sibling_socket(rig, coordinates, limit)
    else:
        coordinates = project_neck_attachment_values(
            coordinates, np.asarray(rig['offsets'], dtype=float), names, active, limit)
    return coordinates


def _project_sampled_sibling_socket(rig, coordinates, maximum_lateral_ratio):
    """Clamp against posed sibling collars, not their neutral offset plane."""
    from .fit_geometry import align_vectors

    names = rig['jointNames']
    slots = {name: 3 + 3*i for i, name in enumerate(rig['rotationJointNames'])}
    if 'neck' not in slots or 'head' not in slots:
        return coordinates
    values = coordinates.copy()
    offsets = np.asarray(rig['offsets'], dtype=float)

    def rotation(name):
        if name not in slots:
            return Rotation.identity(len(values))
        slot = slots[name]
        return Rotation.from_rotvec(values[:, slot:slot+3])

    def vector(name):
        return rotation(name).apply(np.tile(offsets[names.index(name)], (len(values), 1)))

    left, right, neck = (vector(name) for name in
                         ('left_collar', 'right_collar', 'neck'))
    span = right-left
    width = np.linalg.norm(span, axis=1)
    lateral = span / np.maximum(width[:, None], 1e-12)
    center = np.sum((left+right)*.5*lateral, axis=1)
    component = np.sum(neck*lateral, axis=1)
    limit = maximum_lateral_ratio*width
    active = (width > 1e-12) & (abs(component-center) > limit)
    if not np.any(active):
        return coordinates
    length = np.linalg.norm(offsets[names.index('neck')])
    corrected = np.clip(center + np.clip(component-center, -limit, limit),
                        -length, length)
    orthogonal = neck-component[:, None]*lateral
    magnitude = np.linalg.norm(orthogonal, axis=1)
    fallback = np.cross(lateral, np.eye(3)[np.argmin(abs(lateral), axis=1)])
    fallback /= np.maximum(np.linalg.norm(fallback, axis=1)[:, None], 1e-12)
    direction = np.where((magnitude > 1e-12)[:, None],
                         orthogonal/np.maximum(magnitude[:, None], 1e-12), fallback)
    target = (direction*np.sqrt(np.maximum(length**2-corrected**2, 0.))[:, None]
              + corrected[:, None]*lateral)
    old_neck, old_head = rotation('neck'), rotation('head')
    new_neck = Rotation.from_rotvec(align_vectors(neck[active], target[active])) * old_neck[active]
    neck_slot, head_slot = slots['neck'], slots['head']
    values[active, neck_slot:neck_slot+3] = new_neck.as_rotvec()
    values[active, head_slot:head_slot+3] = (
        new_neck.inv()*old_neck[active]*old_head[active]).as_rotvec()
    return values


def sample_rig(rig, cursors, *, wrap=False, native_foot_geometry=None, foot_scale=None,
               return_side_axes=False, _contact_reach_out=None):
    coordinates = sample_rig_pose_coordinates(rig, cursors, wrap=wrap)
    points = decode_rig(rig, coordinates)
    from .contact_sampling import sample_contact_foot_tracks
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
        from .material_axes import validate_material_frames
        validate_material_frames(rig)
        if len(payload.get('frames', ())) != len(rig['coordinates']):
            raise ValueError('materialFrames rig and payload frame clocks differ')
    support_tracks = None
    if 'supportJointTracks' in rig:
        from .support_joint_tracks import validate_support_joint_tracks
        support_tracks = validate_support_joint_tracks(
            rig['supportJointTracks'], list(rig['jointNames']),
            len(rig.get('coordinates') or []))
    tracks = rig.get('contactFootTracks')
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        if support_tracks is None:
            return rig
        return {**rig, '_supportJointTracksForSampling': support_tracks}
    from .shoe_geometry import foot_scale_from_pose
    from .native_foot_geometry import validated_native_foot_geometry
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
