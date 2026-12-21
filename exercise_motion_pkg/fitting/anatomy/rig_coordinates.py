"""Decode rig transforms and interpolate serialized coordinates."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation


# Mid-sample contact tolerance for hermite-interpolated samples. The fit's
# keyframe anchor standard stays at 0.5mm (a solver-precision demand the
# optimizer satisfies); the spline overshoots between keyframes, so this
# limit is calibrated to the rendering-perception scale instead — 3mm is
# sub-pixel at wear-preview resolution and ~100x below visible skating.
PLAYBACK_CONTACT_LIMIT_METERS = .003


def decode_rig(rig, coordinates):
    values = np.asarray(coordinates,dtype=float)
    rotations = Rotation.from_rotvec(values[:,3:].reshape(-1,3)).as_matrix().reshape(
        len(values), len(rig['rotationJointNames']), 3, 3)
    return _decode_rig_matrices(rig, values[:, :3], rotations)


def _decode_rig_matrices(rig, roots, rotations, *, velocity=None):
    """Share forward kinematics without round-tripping interpolated rotations."""
    names, parents = rig['jointNames'], rig['parents']
    slots = {names.index(n):i for i,n in enumerate(rig['rotationJointNames'])}
    points=np.empty((len(roots),len(names),3));matrices={}
    identity = np.broadcast_to(np.eye(3), (len(roots), 3, 3))
    if velocity is not None:
        point_rates = np.empty_like(points)
        angular_rates = np.empty_like(points)
        local_rates = velocity[:, 3:].reshape(len(roots), len(slots), 3)
    for joint in rig['order']:
        parent=parents[joint]
        local=rotations[:,slots[joint]] if joint in slots else identity
        matrices[joint]=local if parent<0 else matrices[parent]@local
        if parent < 0:
            points[:, joint] = roots
        else:
            arm = np.einsum('fij,j->fi', matrices[joint], rig['offsets'][joint])
            points[:, joint] = points[:, parent] + arm
        if velocity is not None:
            omega = local_rates[:, slots[joint]] if joint in slots else np.zeros_like(roots)
            if parent < 0:
                angular_rates[:, joint] = omega
                point_rates[:, joint] = velocity[:, :3]
            else:
                angular_rates[:, joint] = angular_rates[:, parent] + np.einsum(
                    'fij,fj->fi', matrices[parent], omega)
                point_rates[:, joint] = point_rates[:, parent] + np.cross(
                    angular_rates[:, joint], arm)
    return points if velocity is None else (points, point_rates, angular_rates)


def _decode_rig_coordinate_motion(rig, pose, velocity):
    slots = len(rig['rotationJointNames'])
    rotations = Rotation.from_rotvec(pose[:, 3:].reshape(-1, 3)).as_matrix()
    rotations = rotations.reshape(len(pose), slots, 3, 3)
    return _decode_rig_matrices(rig, pose[:, :3], rotations, velocity=velocity)


def sample_rig_coordinates(rig, cursors, *, wrap=False, with_velocity=False):
    """Interpolate stored coordinates before enforcing the playback socket guard."""
    from exercise_motion_pkg.render_geometry import geometry_dependency_value
    inputs = (np.asarray(rig["coordinates"], dtype=float),
              "materialPhaseTrack" in rig, rig.get("materialPhaseTrack"), rig.get("interpolation"),
              np.asarray(cursors), wrap, with_velocity)
    return geometry_dependency_value(
        "sample_rig_coordinates", inputs,
        lambda: _sample_rig_coordinates(rig, cursors, wrap=wrap, with_velocity=with_velocity))


def _sample_rig_coordinates(rig, cursors, *, wrap=False, with_velocity=False):
    values=np.asarray(rig['coordinates'],dtype=float)
    cursors=np.asarray(cursors,dtype=float)
    if 'materialPhaseTrack' in rig:
        from exercise_motion_pkg.fitting.anatomy.phase_sampling import sample_phase_track
        joint_count = (values.shape[1]-3)//3
        sampled = sample_phase_track(rig['materialPhaseTrack'], cursors, wrap=wrap,
                                     count=len(values), width=3+4*joint_count,
                                     with_velocity=with_velocity)
        if with_velocity:
            sampled, velocity = sampled
        rotations = Rotation.from_quat(sampled[:, 3:].reshape(-1, 4)).as_rotvec()
        coordinates = np.concatenate((sampled[:, :3], rotations.reshape(len(cursors), 3*joint_count)), axis=1)
        return (coordinates, velocity) if with_velocity else coordinates
    cursors=np.mod(cursors,len(values)) if wrap else np.clip(cursors,0,len(values)-1)
    first=np.floor(cursors).astype(int);last=(first+1)%len(values) if wrap else np.minimum(first+1,len(values)-1)
    alpha=cursors-first
    # Convert each stored rotation once, rather than once per subframe endpoint.
    # Quaternion SLERP follows the same shortest rotation arc as the rotvec
    # composition; sinc keeps the identical/near-identical case differentiable.
    joint_count = (values.shape[1]-3)//3
    quaternions = Rotation.from_rotvec(values[:,3:].reshape(-1,3)).as_quat().reshape(len(values),joint_count,4)
    from exercise_motion_pkg.rig_interpolation import INTERPOLATION, LEGACY_INTERPOLATION, hermite_samples
    if rig.get('interpolation') in (INTERPOLATION, LEGACY_INTERPOLATION):
        smooth_limiter = rig.get('interpolation') == INTERPOLATION
        interpolated = hermite_samples(quaternions, first, last, alpha, wrap=wrap, quaternion=True,
                                       smooth_limiter=smooth_limiter, with_velocity=with_velocity)
        roots = hermite_samples(values[:, :3], first, last, alpha, wrap=wrap,
                                smooth_limiter=smooth_limiter, with_velocity=with_velocity)
        if with_velocity:
            from exercise_motion_pkg.fitting.anatomy.phase_sampling import _quat_spatial_velocity
            interpolated, quaternion_rates = interpolated
            roots, root_rates = roots
            angular_rates = _quat_spatial_velocity(interpolated, quaternion_rates)
    else:
        left, right = quaternions[first], quaternions[last]
        dot = np.sum(left*right, axis=-1, keepdims=True)
        right = np.where(dot < 0., -right, right)
        theta = np.arccos(np.clip(abs(dot), 0., 1.)) / np.pi
        amount = alpha[:,None,None]
        interpolated = (left*(1.-amount)*np.sinc((1.-amount)*theta)
                        + right*amount*np.sinc(amount*theta)) / np.sinc(theta)
        roots = values[first,:3]*(1.-alpha[:,None])+values[last,:3]*alpha[:,None]
        if with_velocity:
            root_rates = values[last, :3] - values[first, :3]
            angular_rates = (Rotation.from_quat(right.reshape(-1, 4))
                             * Rotation.from_quat(left.reshape(-1, 4)).inv()).as_rotvec()
    rotvecs = Rotation.from_quat(interpolated.reshape(-1, 4)).as_rotvec().reshape(len(cursors), 3*joint_count)
    coordinates = np.concatenate([roots, rotvecs], axis=1)
    if not with_velocity:
        return coordinates
    return coordinates, np.column_stack((root_rates, angular_rates.reshape(len(cursors), 3*joint_count)))


def native_material_sampling_payload(rig):
    """Legacy artifacts retain their original serialized material baseline."""
    return rig.get('_nativeMaterialPayloadForSampling')
