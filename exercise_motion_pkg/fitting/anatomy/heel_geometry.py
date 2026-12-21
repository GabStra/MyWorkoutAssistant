"""Closed-chain reach, articulation margins and rigid-rig pose encoding."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ...anatomy_constraints import ARTICULATIONS, angles
from .leg_geometry import _source_knee_poles, _transport_knee_poles


_ROOT_LIMIT_METERS = 0.12
_INTERIOR_MARGIN_DEGREES = 0.5
_EPS = 1e-9


def _unit(vector):
    vector = np.asarray(vector, dtype=float)
    return vector / np.maximum(np.linalg.norm(vector, axis=-1, keepdims=True), _EPS)


def _follow_translation(spec, key, frame, translation):
    """Root translation contribution for one joint target.

    The legacy boolean ``<key>`` entry follows the common root on every axis.
    An optional ``<key>Mask`` selects axes per frame instead, so an unresolved
    height-only ankle can follow the root horizontally while its measured
    vertical height stays anchored to the episode scalar.
    """
    mask = spec.get(key + 'Mask')
    if mask is not None:
        return np.asarray(translation, dtype=float) * np.asarray(
            mask[frame], dtype=float)
    return translation if spec[key][frame] else 0.


def _leg_specs(names, points, reference, desired_directions, pinned):
    index = {name: i for i, name in enumerate(names)}
    specs = []
    for side_index, side in enumerate(('left', 'right')):
        required = [f'{side}_{part}' for part in ('hip', 'knee', 'ankle', 'foot')]
        if any(name not in index for name in required):
            continue
        hip_i, knee_i, ankle_i, toe_i = [index[name] for name in required]
        source_knee = angles(reference[:, hip_i], reference[:, knee_i], reference[:, ankle_i])
        source_ankle = angles(reference[:, knee_i], reference[:, ankle_i], reference[:, toe_i])
        poles = _source_knee_poles(
            points[:, hip_i], points[:, knee_i], points[:, ankle_i])
        if np.any(np.linalg.norm(poles, axis=1) <= 1e-5):
            return None
        ankle_pin, toe_pin = pinned[:, ankle_i], pinned[:, toe_i]
        toe_only = toe_pin & ~ankle_pin
        ankle_only = ankle_pin & ~toe_pin
        free = ~ankle_pin & ~toe_pin
        foot_length = float(np.linalg.norm(points[0, toe_i] - points[0, ankle_i]))
        ankle_target = points[:, ankle_i].copy()
        toe_target = points[:, toe_i].copy()
        ankle_target[toe_only] = (points[toe_only, toe_i]
                                  - foot_length * desired_directions[toe_only, side_index])
        toe_target[ankle_only] = (points[ankle_only, ankle_i]
                                  + foot_length * desired_directions[ankle_only, side_index])
        # Contact authority determines only which endpoint is pinned. Between
        # observed support intervals, retain the existing world-space toe path
        # and carry the smoothed measured pitch through the ambiguous gap.
        ankle_target[free] = (points[free, toe_i]
                              - foot_length * desired_directions[free, side_index])
        specs.append({
            'side': side,
            'indices': (hip_i, knee_i, ankle_i, toe_i),
            'hip': points[:, hip_i], 'knee': points[:, knee_i],
            'ankle': points[:, ankle_i], 'toe': points[:, toe_i],
            'targetAnkle': ankle_target, 'targetToe': toe_target,
            'ankleFollowsRoot': np.zeros_like(free),
            'toeFollowsRoot': np.zeros_like(free),
            'thigh': np.linalg.norm(points[:, knee_i] - points[:, hip_i], axis=1),
            'shin': np.linalg.norm(points[:, ankle_i] - points[:, knee_i], axis=1),
            'pole': _unit(poles),
            'sourceAxis': _unit(points[:, ankle_i] - points[:, hip_i]),
            'referenceKneeAngle': source_knee,
            'referenceAnkleAngle': source_ankle,
            'kneeTolerance': np.deg2rad(next(float(row[4]) for row in ARTICULATIONS
                                             if row[0] == f'{side}_knee')),
            'ankleTolerance': np.deg2rad(next(float(row[4]) for row in ARTICULATIONS
                                              if row[0] == f'{side}_ankle')),
        })
    return specs or None


def _frame_state(specs, frame, translation):
    margins, target_knees = [], []
    unreachable = False
    for spec in specs:
        active_pose = spec.get('activePoseTarget', spec.get('activeContact'))
        if active_pose is not None and not active_pose[frame]:
            # A free/unknown frame does not own a support IK target. Carry its
            # source knee with the root track, leaving its articulation intact.
            margins.extend((np.pi, np.pi))
            target_knees.append(spec['knee'][frame] + translation)
            continue
        hip = spec['hip'][frame] + translation
        ankle = spec['targetAnkle'][frame] + _follow_translation(
            spec, 'ankleFollowsRoot', frame, translation)
        toe = spec['targetToe'][frame] + _follow_translation(
            spec, 'toeFollowsRoot', frame, translation)
        reach = ankle - hip
        distance = float(np.linalg.norm(reach))
        thigh, shin = float(spec['thigh'][frame]), float(spec['shin'][frame])
        inner_reach = abs(thigh - shin)
        outer_reach = thigh + shin
        leg_unreachable = distance < inner_reach or distance > outer_reach
        unreachable |= leg_unreachable
        reach_margin = (min(distance - inner_reach, outer_reach - distance)
                        / max(thigh, shin, _EPS) * np.pi)
        if distance > _EPS:
            axis = reach / distance
        else:
            # At a collapsed reach the norm has no useful finite-difference
            # direction. Use the source limb axis to keep the signed reach
            # margin informative to the root optimizer.
            axis = _unit(spec['sourceAxis'][frame])
        solve_distance = float(np.clip(distance, inner_reach, outer_reach))
        solve_distance = max(solve_distance, _EPS)
        along = (thigh * thigh - shin * shin + solve_distance * solve_distance) / (
            2. * solve_distance)
        height_squared = thigh * thigh - along * along
        height_squared = max(height_squared, 0.)
        carried = _transport_knee_poles(
            spec['pole'][frame:frame + 1], spec['sourceAxis'][frame:frame + 1],
            axis[None, :])[0]
        bend = _unit(carried - axis * np.dot(carried, axis))
        knee = hip + axis * along + bend * np.sqrt(height_squared)
        knee_angle = float(angles(hip, knee, ankle))
        ankle_angle = float(angles(knee, ankle, toe))
        interior = np.deg2rad(_INTERIOR_MARGIN_DEGREES)
        knee_margin = (spec['kneeTolerance'] - interior
                       - abs(knee_angle - float(spec['referenceKneeAngle'][frame])))
        if 'kneeLower' in spec and 'kneeUpper' in spec:
            lower_margin = knee_angle - float(spec['kneeLower'][frame])
            upper_margin = float(spec['kneeUpper'][frame]) - knee_angle
            knee_margin = min(knee_margin, lower_margin, upper_margin)
            # The final source envelope is exact: optimizer tolerance must not
            # make an out-of-envelope pose an encodable initializer seed.
            unreachable |= lower_margin < 0. or upper_margin < 0.
        ankle_margin = (spec['ankleTolerance'] - interior
                        - abs(ankle_angle - float(spec['referenceAnkleAngle'][frame])))
        # Keep the established two articulation constraints per leg. Outside
        # the reach annulus both stay strictly infeasible and inherit the
        # signed reach gradient, even when the nearest-pose articulation is
        # already slightly outside its angular limit. This replaces the old
        # constant -pi plateau without changing reachable-pose thresholds.
        if leg_unreachable:
            reach_deficit = -reach_margin
            knee_margin = min(knee_margin, 0.) - reach_deficit
            ankle_margin = min(ankle_margin, 0.) - reach_deficit
        margins.extend((knee_margin, ankle_margin))
        target_knees.append(knee)
    return np.asarray(margins), (None if unreachable else np.asarray(target_knees))


def _rotation_matrices(rig, coordinates, frame):
    matrices = {}
    rotations = Rotation.from_rotvec(coordinates[frame, 3:].reshape(-1, 3)).as_matrix()
    for joint in rig.order:
        parent = rig.parents[joint]
        local = rotations[(rig.slots[joint] - 3) // 3] if joint in rig.slots else np.eye(3)
        matrices[joint] = local if parent < 0 else matrices[parent] @ local
    return matrices


def _aim_rotation(current, offset, desired_world_direction):
    source = _unit(current @ offset)
    target = _unit(desired_world_direction)
    cross = np.cross(source, target)
    sine = float(np.linalg.norm(cross))
    cosine = float(np.clip(np.dot(source, target), -1., 1.))
    if sine <= 1e-10:
        if cosine >= 0.:
            return current
        axis = np.cross(source, [1., 0., 0.])
        if np.linalg.norm(axis) <= 1e-8:
            axis = np.cross(source, [0., 0., 1.])
        swing = Rotation.from_rotvec(_unit(axis) * np.pi)
    else:
        swing = Rotation.from_rotvec(cross / sine * np.arctan2(sine, cosine))
    return (swing * Rotation.from_matrix(current)).as_matrix()


def _aim_rotation_track(current, offset, desired_world_directions):
    """Apply the existing minimal swing to a track while preserving each twist."""
    source = _unit(current @ np.asarray(offset, dtype=float))
    target = _unit(desired_world_directions)
    cross = np.cross(source, target)
    sine = np.linalg.norm(cross, axis=1)
    cosine = np.clip(np.sum(source * target, axis=1), -1., 1.)
    rotvec = np.zeros_like(source)
    regular = sine > 1e-10
    rotvec[regular] = (cross[regular] / sine[regular, None]
                       * np.arctan2(sine[regular], cosine[regular])[:, None])
    opposite = ~regular & (cosine < 0.)
    if np.any(opposite):
        axes = np.cross(source[opposite], [1., 0., 0.])
        fallback = np.linalg.norm(axes, axis=1) <= 1e-8
        axes[fallback] = np.cross(source[opposite][fallback], [0., 0., 1.])
        rotvec[opposite] = _unit(axes) * np.pi
    return (Rotation.from_rotvec(rotvec) * Rotation.from_matrix(current)).as_matrix()


def _encode_targets(rig, coordinates, target_points, moving_joints):
    encoded = np.asarray(coordinates, dtype=float).copy()
    moving_joints = sorted(set(moving_joints), key=rig.order.index)
    frame_count = len(encoded)
    active_index = {joint: index for index, joint in enumerate(rig.active)}
    active_rotations = Rotation.from_rotvec(
        encoded[:, 3:].reshape(frame_count, len(rig.active), 3).reshape(-1, 3)
    ).as_matrix().reshape(frame_count, len(rig.active), 3, 3)
    world_matrices = np.empty((frame_count, len(rig.names), 3, 3), dtype=float)
    moving = set(moving_joints)
    identity = np.broadcast_to(np.eye(3), (frame_count, 3, 3))
    for joint in rig.order:
        parent = rig.parents[joint]
        if joint in active_index:
            local = active_rotations[:, active_index[joint]]
        else:
            local = identity
        if joint in moving:
            if joint not in rig.slots or parent < 0:
                return None
            desired = target_points[:, joint] - target_points[:, parent]
            if np.max(np.abs(np.linalg.norm(desired, axis=1)
                             - np.linalg.norm(rig.offsets[joint])), initial=0.) > 1e-5:
                return None
            parent_matrix = world_matrices[:, parent]
            desired_local = np.einsum('fji,fj->fi', parent_matrix, desired)
            local = _aim_rotation_track(local, rig.offsets[joint], desired_local)
            active_rotations[:, active_index[joint]] = local
        world_matrices[:, joint] = (local if parent < 0 else
                                    world_matrices[:, parent] @ local)
    for joint in moving_joints:
        active_slot = active_index[joint]
        coordinate_slot = rig.slots[joint]
        encoded[:, coordinate_slot:coordinate_slot + 3] = Rotation.from_matrix(
            active_rotations[:, active_slot]
        ).as_rotvec()
    decoded = rig.decode(encoded)
    if not np.isfinite(decoded).all():
        return None
    difference = np.abs(decoded[:, moving_joints] - target_points[:, moving_joints])
    if np.max(difference, initial=0.) > 1e-5:
        return None
    return encoded


def _encode_foot_world_orientations(rig, coordinates, world_orientations):
    """Encode desired foot world rotations against the actual ankle parents.

    Closed-chain target points constrain the ankle-to-foot bone direction but
    not its remaining twist. A full-sole material constraint owns the whole
    world foot orientation, so each desired matrix is rebased on the encoded
    ankle world rotation first. Only the foot local rotation changes; the
    fixed offset keeps the bone length and actual foot point.
    """
    encoded = np.asarray(coordinates, dtype=float).copy()
    if not isinstance(world_orientations, dict) or not world_orientations:
        return encoded
    if encoded.ndim != 2 or encoded.shape[1] != rig.width:
        return None
    world = rig.global_rotations(encoded)
    for side, values in world_orientations.items():
        try:
            frames = np.asarray(values['frames'], dtype=int)
            rotations = np.asarray(values['worldRotations'], dtype=float)
        except (KeyError, TypeError, ValueError):
            return None
        if (frames.ndim != 1 or rotations.shape != (len(frames), 3, 3)
                or not np.isfinite(rotations).all()
                or np.any(frames < 0) or np.any(frames >= len(encoded))):
            return None
        foot = rig.names.index(f'{side}_foot')
        ankle = rig.names.index(f'{side}_ankle')
        if foot not in rig.slots or ankle not in rig.parents:
            return None
        parent_world = world[ankle][frames]
        local = np.einsum('fji,fjk->fik', parent_world, rotations)
        slot = rig.slots[foot]
        encoded[frames, slot:slot + 3] = Rotation.from_matrix(local).as_rotvec()
    return encoded


def _encode_root_adjusted_pose(rig, coordinates, specs, offsets):
    """Re-solve and encode the closed chains for a trial common-root track."""
    coordinates = np.asarray(coordinates, dtype=float)
    offsets = np.asarray(offsets, dtype=float)
    shifted = coordinates.copy()
    shifted[:, :3] += offsets
    shifted_points = rig.decode(shifted)
    targets = shifted_points.copy()
    moving = sorted({joint for spec in specs
                     for joint in (spec['indices'][1], spec['indices'][2], spec['indices'][3])})
    margins_by_frame = np.empty((len(shifted_points), 2 * len(specs)), dtype=float)
    for frame in range(len(shifted_points)):
        margins, knees = _frame_state(specs, frame, offsets[frame])
        if knees is None:
            return None, None, None
        margins_by_frame[frame] = margins
        translation = offsets[frame]
        for spec, knee in zip(specs, knees):
            active_pose = spec.get('activePoseTarget', spec.get('activeContact'))
            if active_pose is not None and not active_pose[frame]:
                continue
            hip_i, knee_i, ankle_i, toe_i = spec['indices']
            targets[frame, hip_i] = spec['hip'][frame] + translation
            targets[frame, knee_i] = knee
            targets[frame, ankle_i] = (spec['targetAnkle'][frame]
                + _follow_translation(spec, 'ankleFollowsRoot', frame, translation))
            targets[frame, toe_i] = (spec['targetToe'][frame]
                + _follow_translation(spec, 'toeFollowsRoot', frame, translation))
    encoded = _encode_targets(rig, shifted, targets, moving)
    return encoded, targets, margins_by_frame
