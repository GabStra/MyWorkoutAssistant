"""Bilateral reference geometry, bone transport and neck socket projection."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from .frame_basis import unit


def canonical_bilateral_reference(points, names, execution, authoritative_sides=None,
                                  world_fixed_groups=(), *, preserve_source_head=False):
    """Construct a technique target without changing observed source evidence."""
    points = np.asarray(points, dtype=float)
    result = points.copy()
    from .mirror_policy import BILATERAL_EXECUTION_CHAINS
    chains = BILATERAL_EXECUTION_CHAINS
    authoritative_sides = authoritative_sides or {}
    if execution.get('torso') == 'sagittal':
        index = names.index
        hips = (points[:, index('left_hip')] + points[:, index('right_hip')]) * .5
        shoulders = (points[:, index('left_shoulder')] + points[:, index('right_shoulder')]) * .5
        longitudinal = shoulders - hips
        lengths = np.linalg.norm(longitudinal, axis=-1, keepdims=True)
        if not np.isfinite(lengths).all() or np.any(lengths <= 1e-9):
            raise ValueError('Sagittal torso requires a distinct hip and shoulder center')
        longitudinal = longitudinal / lengths
        lateral = points[:, index('right_hip')] - points[:, index('left_hip')]
        lateral -= np.sum(lateral * longitudinal, axis=-1, keepdims=True) * longitudinal
        lengths = np.linalg.norm(lateral, axis=-1, keepdims=True)
        if not np.isfinite(lengths).all() or np.any(lengths <= 1e-9):
            raise ValueError('Sagittal torso requires an observable lateral axis')
        lateral = lateral / lengths
        for part in ('pelvis', 'spine1', 'spine2', 'spine3', 'neck'):
            joint = index(part)
            result[:, joint] -= np.sum((points[:, joint] - hips) * lateral,
                                       axis=-1, keepdims=True) * lateral
        from .canonical_rig_projection import canonical_head_offset
        if preserve_source_head:
            result[:, index('head')] += result[:, index('neck')] - points[:, index('neck')]
        else:
            head_offset = points[:, index('head')] - points[:, index('neck')]
            result[:, index('head')] = result[:, index('neck')] + canonical_head_offset(
                head_offset, lateral, execution)
        for part in ('hip', 'collar', 'shoulder'):
            left, right = (index(side + '_' + part) for side in ('left', 'right'))
            midpoint = (points[:, left] + points[:, right]) * .5
            midpoint -= np.sum((midpoint - hips) * lateral, axis=-1, keepdims=True) * lateral
            half_width = np.linalg.norm(points[:, right] - points[:, left], axis=-1, keepdims=True) * .5
            result[:, left] = midpoint - half_width * lateral
            result[:, right] = midpoint + half_width * lateral
        for side in ('left', 'right'):
            for chain in chains.values():
                anchor = index(side + '_' + chain[0])
                correction = result[:, anchor] - points[:, anchor]
                for part in chain[1:]:
                    result[:, index(side + '_' + part)] += correction
        # Level the observed anatomical lateral with the minimum rigid rotation.
        # Heading must not be inferred from vanishing near-upright torso lean.
        desired = lateral.copy()
        desired[:, 1] = 0.
        display_lengths = np.linalg.norm(desired, axis=-1)
        fallback = display_lengths <= 1e-9
        if np.any(fallback):
            desired[fallback] = np.cross(longitudinal[fallback], [0., 1., 0.])
            display_lengths[fallback] = np.linalg.norm(desired[fallback], axis=-1)
        identifiable = display_lengths > 1e-9
        if np.any(identifiable):
            desired = desired[identifiable] / display_lengths[identifiable, None]
            rotation = Rotation.from_rotvec(align_vectors(lateral[identifiable], desired)).as_matrix()
            result[identifiable] = (np.einsum(
                'fij,fnj->fni', rotation, result[identifiable] - hips[identifiable, None])
                + hips[identifiable, None])
        # Torso correction cannot move distal support points when a leg policy
        # will subsequently derive its own target from these preserved limbs.
        # An unconstrained leg chain has no later policy owner, so it must stay
        # rigidly transported with its hip anchor instead of being partly reset.
        if execution.get('legs') not in (None, 'unconstrained'):
            for side in ('left', 'right'):
                for part in chains['legs'][1:]:
                    joint = index(side + '_' + part)
                    result[:, joint] = points[:, joint]
        # Each limb policy owns its target after torso correction, including its anchors.
        points = result.copy()
    support_axis = None
    if execution.get('torso') == 'support_aligned':
        left_hip, right_hip, left_shoulder, right_shoulder = [
            names.index(name) for name in ('left_hip', 'right_hip', 'left_shoulder', 'right_shoulder')
        ]
        hip_axis = points[:, right_hip] - points[:, left_hip]
        spine = (points[:, left_shoulder] + points[:, right_shoulder]
                 - points[:, left_hip] - points[:, right_hip]) * .5
        support_axis = np.cross(spine, [0., 1., 0.])
        lengths = np.linalg.norm(support_axis, axis=-1, keepdims=True)
        orientation = np.sum(support_axis * hip_axis, axis=-1, keepdims=True)
        if np.any(lengths <= 1e-9) or np.any(np.abs(orientation) <= 1e-9):
            raise ValueError('Supported torso requires an observable lateral axis')
        support_axis *= np.sign(orientation) / lengths
        for part in ('hip', 'collar', 'shoulder'):
            left, right = [names.index(side + '_' + part) for side in ('left', 'right')]
            midpoint = (points[:, left] + points[:, right]) * .5
            half_width = np.linalg.norm(points[:, right] - points[:, left], axis=-1, keepdims=True) * .5
            result[:, left] = midpoint - half_width * support_axis
            result[:, right] = midpoint + half_width * support_axis
    for group, mode in execution.items():
        if group == 'head' and mode == 'unconstrained':
            continue
        if group == 'stance' and mode in {'stationary_bilateral', 'unconstrained'}:
            continue
        if group == 'torso' and mode in {'sagittal', 'support_aligned', 'unconstrained'}:
            continue
        if group not in chains or mode not in {'mirrored', 'unconstrained'}:
            raise ValueError('Invalid bilateral execution target')
        if mode == 'unconstrained':
            continue
        chain = chains[group]
        authority = authoritative_sides.get(group)
        if authority not in (None, 'left', 'right'):
            raise ValueError('Invalid authoritative mirrored side')
        indexes = [(names.index('left_' + part), names.index('right_' + part))
                   for part in chain]
        left_anchor, right_anchor = indexes[0]
        axis = result[:, right_anchor] - result[:, left_anchor]
        lengths = np.linalg.norm(axis, axis=-1, keepdims=True)
        if np.any(lengths <= 1e-9):
            raise ValueError('Bilateral target requires distinct chain anchors')
        axis = axis / lengths
        for (left_parent, right_parent), (left, right) in zip(indexes, indexes[1:]):
            left_bone = points[:, left] - points[:, left_parent]
            right_bone = points[:, right] - points[:, right_parent]
            mirrored_right = right_bone - 2 * np.sum(right_bone * axis, axis=-1, keepdims=True) * axis
            if authority == 'right':
                shared = mirrored_right
                bone_length = np.linalg.norm(right_bone, axis=-1, keepdims=True)
            elif authority == 'left':
                shared = left_bone
                bone_length = np.linalg.norm(left_bone, axis=-1, keepdims=True)
            else:
                shared = (left_bone + mirrored_right) * .5
                bone_length = (np.linalg.norm(left_bone, axis=-1, keepdims=True)
                               + np.linalg.norm(right_bone, axis=-1, keepdims=True)) * .5
            shared_length = np.linalg.norm(shared, axis=-1, keepdims=True)
            if np.any(shared_length <= 1e-9):
                raise ValueError('Bilateral target has contradictory chain directions')
            shared = shared / shared_length * bone_length
            result[:, left] = result[:, left_parent] + shared
            result[:, right] = (result[:, right_parent] + shared
                                - 2 * np.sum(shared * axis, axis=-1, keepdims=True) * axis)
        if group in world_fixed_groups and authority in ('left', 'right'):
            # The authoritative chain is anchored in the world, so its partner
            # is that chain reflected in absolute coordinates across one fixed
            # body plane. Per-frame hip positions and axis only carry source
            # drift and yaw; building the partner from them would move a
            # stationary mirrored limb.
            left_anchor, right_anchor = indexes[0]
            plane_axis = np.median(points[:, right_anchor]-points[:, left_anchor], axis=0)
            plane_axis /= np.linalg.norm(plane_axis)
            plane_offset = float(np.median(
                (points[:, left_anchor]+points[:, right_anchor]) * .5 @ plane_axis))
            source_side, target_side = (0, 1) if authority == 'left' else (1, 0)
            for pair in indexes[1:]:
                source_joint, target_joint = pair[source_side], pair[target_side]
                position = result[:, source_joint]
                distance = position @ plane_axis - plane_offset
                result[:, target_joint] = position - 2 * distance[:, None] * plane_axis
    return result


def align_vectors(first, last):
    first, last = unit(first), unit(last)
    cross = np.cross(first, last)
    sine = np.linalg.norm(cross, axis=-1)
    cosine = np.clip(np.sum(first*last, axis=-1), -1., 1.)
    axis = cross / np.maximum(sine[:, None], 1e-12)
    opposite = (sine < 1e-8) & (cosine < 0.)
    if opposite.any():
        basis = np.eye(3)[np.argmin(abs(first[opposite]), axis=-1)]
        axis[opposite] = unit(np.cross(first[opposite], basis))
    return axis*np.arctan2(sine, cosine)[:, None]


def transported_bone_rotations(directions):
    """Infer a continuous minimum-twist frame for position-only observations.

    Independently aligning body-up on every frame is singular for downward
    bones: minute changes can invent half-turns of unobserved axial rotation.
    Transport the previous frame by the observed change in direction instead.
    """
    directions = unit(directions)
    matrices = np.empty((len(directions), 3, 3))
    matrices[0] = Rotation.from_rotvec(align_vectors(np.array([[0., 1., 0.]]), directions[:1])).as_matrix()[0]
    changes = Rotation.from_rotvec(align_vectors(directions[:-1], directions[1:])).as_matrix()
    for frame in range(1, len(directions)):
        matrices[frame] = changes[frame-1]@matrices[frame-1]
    return Rotation.from_matrix(matrices)


def project_neck_attachment_values(coordinates, offsets, names, active, maximum_lateral_ratio):
    """Clamp neck lateral socket on rig coordinates; keep bone lengths and head direction."""
    values = np.array(coordinates, dtype=float, copy=True)
    required = ('neck', 'head', 'left_collar', 'right_collar')
    if any(name not in names for name in required):
        return values
    slots = {j: 3 + 3 * i for i, j in enumerate(active)}
    neck, head = names.index('neck'), names.index('head')
    if neck not in slots or head not in slots:
        return values
    left, right = offsets[names.index('left_collar')], offsets[names.index('right_collar')]
    span = right - left
    width = np.linalg.norm(span)
    if width < 1e-12:
        return values
    lateral = unit(span)
    center = np.dot((left + right) * .5, lateral)
    neck_slot, head_slot = slots[neck], slots[head]
    old_neck = Rotation.from_rotvec(values[:, neck_slot:neck_slot + 3])
    vectors = old_neck.apply(np.tile(offsets[neck], (len(values), 1)))
    component = vectors @ lateral
    limit = maximum_lateral_ratio * width
    length = np.linalg.norm(offsets[neck])
    corrected = np.clip(center + np.clip(component - center, -limit, limit), -length, length)
    orthogonal = vectors - component[:, None] * lateral
    magnitude = np.linalg.norm(orthogonal, axis=1, keepdims=True)
    fallback = unit(np.cross(lateral, np.eye(3)[np.argmin(abs(lateral))]))
    direction = np.where(magnitude > 1e-12, orthogonal / np.maximum(magnitude, 1e-12), fallback)
    target = direction * np.sqrt(np.maximum(length ** 2 - corrected ** 2, 0.))[:, None] + corrected[:, None] * lateral
    new_neck = Rotation.from_rotvec(align_vectors(vectors, target)) * old_neck
    old_head = Rotation.from_rotvec(values[:, head_slot:head_slot + 3])
    values[:, neck_slot:neck_slot + 3] = new_neck.as_rotvec()
    values[:, head_slot:head_slot + 3] = (new_neck.inv() * old_neck * old_head).as_rotvec()
    return values
