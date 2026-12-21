"""Rig sampling payloads and local mirrored arm coordinates and derivatives."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ...rig_interpolation import INTERPOLATION


def exact_mirrored_arm_coordinates(fixed_rig, execution):
    """Construct mirrored local trajectories without changing the rig or body."""
    coordinates = np.asarray(fixed_rig['coordinates'], dtype=float).copy()
    if execution.get('arms') != 'mirrored':
        return coordinates
    names = fixed_rig['jointNames']
    slots = {name: index for index, name in enumerate(fixed_rig['rotationJointNames'])}
    offsets = np.asarray(fixed_rig['offsets'], dtype=float)
    parents = fixed_rig['parents']
    left_collar, right_collar = (names.index(side + '_collar') for side in ('left', 'right'))
    if (parents[left_collar] != parents[right_collar]
            or any(side + '_collar' in slots for side in ('left', 'right'))):
        raise ValueError('Mirrored arms require a shared fixed collar parent')
    normal = offsets[right_collar] - offsets[left_collar]
    width = np.linalg.norm(normal)
    if not np.isfinite(width) or width <= 1e-9:
        raise ValueError('Mirrored arms require distinct collar anchors')
    normal /= width
    collar_reflection = np.eye(3) - 2. * np.outer(normal, normal)
    local_reflection = np.diag([-1., 1., 1.])
    for part, parent_part in (('shoulder', 'collar'), ('elbow', 'shoulder'),
                              ('wrist', 'elbow'), ('hand', 'wrist')):
        left, right = (names.index(side + '_' + part) for side in ('left', 'right'))
        if (any(parents[joint] != names.index(side + '_' + parent_part)
                for joint, side in ((left, 'left'), (right, 'right')))
                or not np.array_equal(offsets[left], offsets[right])
                or not np.array_equal(offsets[left, [0, 2]], [0., 0.])):
            raise ValueError('Mirrored arm rotations require equal local-Y chain offsets')
        left_slot, right_slot = slots['left_' + part], slots['right_' + part]
        left_slice = slice(3 + 3 * left_slot, 6 + 3 * left_slot)
        right_slice = slice(3 + 3 * right_slot, 6 + 3 * right_slot)
        left_rotation = Rotation.from_rotvec(coordinates[:, left_slice])
        right_matrix = Rotation.from_rotvec(coordinates[:, right_slice]).as_matrix()
        reflection = collar_reflection if part == 'shoulder' else local_reflection
        right_in_left = Rotation.from_matrix(reflection @ right_matrix @ local_reflection)
        # One SO(3) midpoint retains coherent axial twist and commutes with playback.
        midpoint = left_rotation * Rotation.from_rotvec(
            .5 * (left_rotation.inv() * right_in_left).as_rotvec())
        coordinates[:, left_slice] = midpoint.as_rotvec()
        coordinates[:, right_slice] = Rotation.from_matrix(
            reflection @ midpoint.as_matrix() @ local_reflection).as_rotvec()
    return coordinates


def exact_mirrored_arm_coordinate_jacobian(fixed_rig, execution):
    """Sparse derivative of the same frame-local SO(3) arm constructor."""
    from scipy.sparse import coo_matrix, eye
    values = np.asarray(fixed_rig['coordinates'], dtype=float)
    if execution.get('arms') != 'mirrored':
        return eye(values.size, format='csr')
    slots = {name: index for index, name in enumerate(fixed_rig['rotationJointNames'])}
    blocks = [np.concatenate([np.arange(3+3*slots[side+'_'+part], 6+3*slots[side+'_'+part])
                              for side in ('left', 'right')])
              for part in ('shoulder', 'elbow', 'wrist', 'hand')]
    columns = np.stack(blocks)
    # These six colors are independent across frames and arm parts. The
    # central-difference step follows SciPy's three-point precision policy.
    steps = np.cbrt(np.finfo(float).eps) * np.maximum(1., np.abs(values[:, columns]))
    derivatives = np.empty((len(values), len(blocks), 6, 6))
    for color in range(6):
        plus, minus = values.copy(), values.copy()
        plus[:, columns[:, color]] += steps[:, :, color]
        minus[:, columns[:, color]] -= steps[:, :, color]
        positive = exact_mirrored_arm_coordinates({**fixed_rig, 'coordinates': plus}, execution)
        negative = exact_mirrored_arm_coordinates({**fixed_rig, 'coordinates': minus}, execution)
        derivatives[:, :, :, color] = ((positive[:, columns]-negative[:, columns])
                                       / (2.*steps[:, :, color, None]))
    indices = np.arange(values.size).reshape(values.shape)
    owned = columns.ravel()
    passthrough = np.delete(indices, owned, axis=1).ravel()
    rows, cols, data = [passthrough], [passthrough], [np.ones(len(passthrough))]
    for part, block in enumerate(blocks):
        selected = indices[:, block]
        rows.append(np.broadcast_to(selected[:, :, None], (len(values), 6, 6)).ravel())
        cols.append(np.broadcast_to(selected[:, None, :], (len(values), 6, 6)).ravel())
        data.append(derivatives[:, part].ravel())
    return coo_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                      shape=(values.size, values.size)).tocsr()


def _sampling_payload(rig, coordinates):
    result = {
        'jointNames': list(rig.names),
        'parents': rig.parents,
        'order': rig.order,
        'offsets': rig.offsets,
        'rotationJointNames': [rig.names[j] for j in rig.active],
        'interpolation': INTERPOLATION,
        'coordinates': np.asarray(coordinates, dtype=float),
    }
    if getattr(rig, 'native_foot_geometry_for_sampling', None) is not None:
        result['_nativeFootGeometryForSampling'] = rig.native_foot_geometry_for_sampling
        result['_nativeFootScaleForSampling'] = rig.native_foot_scale_for_sampling
    material_frames = getattr(rig, 'material_frames', None)
    if material_frames is not None:
        # Material frames describe the complete rig clock. Local failing-interval
        # probes sample a 2-frame slice and cannot carry that clock; attaching it
        # would raise inside material_axes instead of returning the joint probe.
        reference = (material_frames.get('referenceCoordinates')
                     if isinstance(material_frames, dict) else None)
        if reference is not None and len(reference) == len(np.asarray(coordinates)):
            result['materialFrames'] = material_frames
    return result


def joint_dependencies(rig, names):
    return np.max(rig.dependencies[[rig.names.index(name)*3 for name in names]],axis=0)
