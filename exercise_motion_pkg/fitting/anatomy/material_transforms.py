"""Transform material frames and project foot roll in fixed rig coordinates."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ...material_axes import validate_material_frames, world_rotations


def apply_foot_roll_targets(rig, coordinates, side, frames, desired_world,
                            local_axes):
    """Rotate only the foot about its current forward axis onto target side axes.

    This is the roll-only projection for stationary forefoot/heel sub-episodes
    that share a rigid shoe with a full-sole interval.  Ankle/toe positions and
    foot pitch remain untouched, so a legitimate toe pivot is preserved while
    the unobservable lateral roll stays on the calibrated rigid shoe frame.
    """
    result = np.asarray(coordinates, dtype=float).copy()
    frames = np.asarray(frames, dtype=int)
    desired_world = np.asarray(desired_world, dtype=float)
    local_axes = np.asarray(local_axes, dtype=float)
    if (frames.ndim != 1 or frames.size == 0
            or desired_world.shape != (len(frames), 3, 3)
            or local_axes.shape != (len(frames), 3)
            or not np.isfinite(desired_world).all()
            or not np.isfinite(local_axes).all()):
        raise ValueError('foot roll target input is malformed')
    names = list(rig.names)
    foot = names.index(f'{side}_foot')
    parent = int(rig.parents[foot])
    if parent < 0 or foot not in rig.slots:
        raise ValueError('foot roll target requires a foot joint parent')
    offset = np.asarray(rig.offsets[foot], dtype=float)
    offset_length = float(np.linalg.norm(offset))
    if offset_length <= 1e-12:
        raise ValueError('foot roll target has a degenerate bone offset')
    world = rig.global_rotations(result)
    current = world[foot][frames]
    forward = np.einsum('fij,j->fi', current, offset / offset_length)
    current_axis = np.einsum('fij,fj->fi', current, local_axes)
    target_axis = np.einsum('fij,fj->fi', desired_world, local_axes)
    current_lateral = current_axis - forward * np.sum(
        current_axis * forward, axis=1, keepdims=True)
    target_lateral = target_axis - forward * np.sum(
        target_axis * forward, axis=1, keepdims=True)
    current_length = np.linalg.norm(current_lateral, axis=1)
    target_length = np.linalg.norm(target_lateral, axis=1)
    if np.any(current_length <= 1e-9) or np.any(target_length <= 1e-9):
        raise ValueError('foot roll target produced a degenerate side axis')
    current_lateral /= current_length[:, None]
    target_lateral /= target_length[:, None]
    sine = np.sum(forward * np.cross(current_lateral, target_lateral), axis=1)
    cosine = np.clip(np.sum(current_lateral * target_lateral, axis=1), -1., 1.)
    angle = np.arctan2(sine, cosine)
    corrected_world = (
        Rotation.from_rotvec(forward * angle[:, None]) * Rotation.from_matrix(current)
    ).as_matrix()
    parent_world = world[parent][frames]
    local = np.einsum('fji,fjk->fik', parent_world, corrected_world)
    slot = rig.slots[foot]
    result[frames, slot:slot + 3] = Rotation.from_matrix(local).as_rotvec()
    return result


def _reference_points(rig, coordinates):
    rotations = world_rotations(rig, coordinates)
    names = rig['jointNames']
    offsets = np.asarray(rig['offsets'], dtype=float)
    points = np.zeros((len(coordinates), len(names), 3))
    for joint in rig['order']:
        parent = rig['parents'][joint]
        points[:, joint] = (np.asarray(coordinates)[:, :3] if parent < 0 else
                            points[:, parent]
                            + np.einsum('fij,j->fi', rotations[joint], offsets[joint]))
    return points


def _legs_are_exact_mirror(points, names, tolerance=5e-4):
    required = [f'{side}_{part}' for side in ('left', 'right')
                for part in ('hip', 'knee', 'ankle', 'foot')]
    if any(name not in names for name in required):
        return False
    lateral = (points[:, names.index('right_hip')]
               - points[:, names.index('left_hip')])
    lengths = np.linalg.norm(lateral, axis=1, keepdims=True)
    if not np.isfinite(lateral).all() or np.any(lengths <= 1e-9):
        return False
    lateral = lateral / lengths
    midpoint = .5 * (points[:, names.index('left_hip')]
                     + points[:, names.index('right_hip')])
    for part in ('knee', 'ankle', 'foot'):
        right = points[:, names.index(f'right_{part}')]
        reflected = right - 2 * np.sum(
            (right - midpoint) * lateral, axis=1, keepdims=True) * lateral
        if np.max(np.linalg.norm(
                points[:, names.index(f'left_{part}')] - reflected, axis=1)) > tolerance:
            return False
    return True


def place_material_frames(rig, rotation, origin):
    """Transform world reference gauge together with the current rig gauge."""
    from copy import deepcopy
    binding = validate_material_frames(rig)
    if binding is None:
        return
    binding = deepcopy(binding)
    values = np.asarray(binding['referenceCoordinates'], dtype=float)
    values[:, :3] = rotation.apply(values[:, :3]) - origin
    root = rig['jointNames'][rig['parents'].index(-1)]
    slot = 3 + 3*rig['rotationJointNames'].index(root)
    values[:, slot:slot+3] = (rotation*Rotation.from_rotvec(values[:, slot:slot+3])).as_rotvec()
    binding['referenceCoordinates'] = values.tolist()
    binding['referenceBoneSides'] = {key: rotation.apply(axis).tolist()
                                      for key, axis in binding['referenceBoneSides'].items()}
    rig['materialFrames'] = binding
