"""Resolve and validate native material axes against calibrated bone sides."""

import numpy as np
from scipy.spatial.transform import Rotation


def _world_rotations_subset(rig, coordinates, target_joints):
    """Compute world rotation matrices only for target_joints and their ancestors."""
    values = np.asarray(coordinates, dtype=float).reshape(-1, len(rig['coordinates'][0]))
    names = rig['jointNames']
    parents = rig['parents']
    needed = set()
    for joint in target_joints:
        cur = int(joint)
        while cur >= 0 and cur not in needed:
            needed.add(cur)
            cur = int(parents[cur])
    slots = {names.index(name): index for index, name in enumerate(rig['rotationJointNames'])}
    active_joints = [j for j in rig['order'] if j in needed and j in slots]
    slot_indices = [slots[j] for j in active_joints]
    rotvecs = values[:, 3:].reshape(len(values), -1, 3)
    if slot_indices:
        local_mats = Rotation.from_rotvec(
            rotvecs[:, slot_indices, :].reshape(-1, 3)
        ).as_matrix().reshape(len(values), len(slot_indices), 3, 3)
        local_by_joint = {j: local_mats[:, idx] for idx, j in enumerate(active_joints)}
    else:
        local_by_joint = {}
    identity = np.broadcast_to(np.eye(3), (len(values), 3, 3))
    result = {}
    for joint in rig['order']:
        if joint not in needed:
            continue
        matrix = local_by_joint.get(joint, identity)
        parent = parents[joint]
        result[joint] = matrix if parent < 0 else result[parent] @ matrix
    return result


def world_rotations(rig, coordinates):
    values = np.asarray(coordinates, dtype=float).reshape(-1, len(rig['coordinates'][0]))
    names = rig['jointNames']
    slots = {names.index(name): index for index, name in enumerate(rig['rotationJointNames'])}
    local = Rotation.from_rotvec(values[:, 3:].reshape(-1, 3)).as_matrix().reshape(len(values), -1, 3, 3)
    identity = np.broadcast_to(np.eye(3), (len(values), 3, 3))
    result = {}
    for joint in rig['order']:
        matrix = local[:, slots[joint]] if joint in slots else identity
        parent = rig['parents'][joint]
        result[joint] = matrix if parent < 0 else result[parent] @ matrix
    return result


_VALIDATED_MATERIAL_FRAMES = {}
_CACHED_REFERENCE_LOCAL_SIDES = {}
_CACHED_CALIBRATED_REFERENCE_SIDES = {}


def calibrated_reference_bone_sides(rig, binding=None):
    """Reference side axes with stationary episode keys on their bound axis.

    A frozen binding keeps the raw source curves in ``referenceBoneSides`` and
    records the calibrated constant local axis in ``stationaryLocalBindings``.
    Using the raw source curves when an interval leaves or enters a stationary
    episode would drop that binding at the episode endpoint and create a
    discontinuous side-axis swing. Materialize the same calibrated frame into
    the episode keys before interpolation so the transition is continuous.
    """
    if binding is None:
        binding = validate_material_frames(rig)
    if binding is None:
        return None
    names = tuple(rig.get('jointNames') or ())
    offsets = rig.get('offsets')
    reference = binding.get('referenceCoordinates')
    cache_key = (id(binding), names, id(offsets), id(reference))
    cached = _CACHED_CALIBRATED_REFERENCE_SIDES.get(cache_key)
    if (cached is not None and cached[0] is binding and cached[1] == names
            and cached[2] is offsets and cached[3] is reference):
        return cached[4]
    reference_array = np.asarray(reference, dtype=float)
    episodes_by_key = binding.get('stationaryLocalBindings') or {}
    foot_by_key = {}
    for key in binding['referenceBoneSides']:
        if not episodes_by_key.get(key):
            continue
        target = key.split('->')[1]
        foot_by_key[key] = rig['jointNames'].index(target)
    world = (_world_rotations_subset(rig, reference_array, list(foot_by_key.values()))
             if foot_by_key else {})
    result = {}
    for key, source in binding['referenceBoneSides'].items():
        source_array = np.asarray(source, dtype=float)
        episodes = episodes_by_key.get(key) or ()
        if episodes:
            source_array = source_array.copy()
            foot_world = world[foot_by_key[key]]
            for episode in episodes:
                rows = np.asarray(episode['activeFrames'], dtype=int)
                local_axis = np.asarray(episode['localSideAxis'], dtype=float)
                source_array[rows] = np.einsum(
                    'fij,j->fi', foot_world[rows], local_axis)
        result[key] = source_array
    if len(_CACHED_CALIBRATED_REFERENCE_SIDES) >= 16:
        _CACHED_CALIBRATED_REFERENCE_SIDES.clear()
    _CACHED_CALIBRATED_REFERENCE_SIDES[cache_key] = (
        binding, names, offsets, reference, result)
    return result


def validate_material_frames(rig):
    """Return the immutable binding, validating each calibration once.

    Validation is a pure function of the versioned binding, the rig structure
    and the current clock length, but every material sample re-derived the full
    reference world rotations. During a sparse Jacobian that redundant work ran
    thousands of times. The cache holds strong references to the exact objects
    it validated, so an identity match cannot be a recycled ``id``.
    """
    if 'materialFrames' not in rig:
        return None
    binding = rig['materialFrames']
    if not isinstance(binding, dict) or type(binding.get('version')) is not int or binding.get('version') != 1:
        raise ValueError('unsupported native materialFrames version')
    current = np.asarray(rig['coordinates'], dtype=float)
    names = rig.get('jointNames')
    offsets = rig.get('offsets')
    reference = binding.get('referenceCoordinates')
    key = (id(binding), current.shape)
    cached = _VALIDATED_MATERIAL_FRAMES.get(key)
    names_tuple = tuple(names) if names is not None else None
    if (cached is not None and cached[0] is binding and cached[1] == names_tuple
            and cached[2] is offsets and cached[3] is reference):
        return binding
    reference = np.asarray(binding.get('referenceCoordinates'), dtype=float)
    if reference.shape != current.shape or reference.ndim != 2 or not np.isfinite(reference).all():
        raise ValueError('materialFrames referenceCoordinates must match the complete rig clock')
    sides = binding.get('referenceBoneSides')
    if not isinstance(sides, dict) or not sides:
        raise ValueError('materialFrames referenceBoneSides missing')
    allowed = {f'{side}_ankle->{side}_foot' for side in ('left', 'right')}
    if set(sides) != allowed:
        raise ValueError('materialFrames requires both native foot reference sides')
    count = len(reference)
    rotations = world_rotations(rig, reference)
    for key, vectors in sides.items():
        ankle, foot = key.split('->')
        if ankle not in rig['jointNames'] or foot not in rig['jointNames']:
            raise ValueError('materialFrames foot chain missing')
        axis = np.asarray(vectors, dtype=float)
        if axis.shape != (count, 3) or not np.isfinite(axis).all():
            raise ValueError('materialFrames reference side shape invalid')
        joint = rig['jointNames'].index(foot)
        direction = np.einsum('fij,j->fi', rotations[joint], rig['offsets'][joint])
        direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-12)
        if np.any(np.linalg.norm(axis - direction * np.sum(axis*direction, axis=1, keepdims=True), axis=1) < 1e-8):
            raise ValueError('materialFrames reference side is degenerate')
    stationary = binding.get('stationaryLocalBindings', {})
    if not isinstance(stationary, dict) or not set(stationary) <= allowed:
        raise ValueError('materialFrames stationaryLocalBindings invalid')
    for key, episodes in stationary.items():
        if not isinstance(episodes, list):
            raise ValueError('materialFrames stationary bindings must be a list')
        occupied = set()
        for episode in episodes:
            if not isinstance(episode, dict):
                raise ValueError('materialFrames stationary binding must be an object')
            start, end = episode.get('startFrame'), episode.get('endFrame')
            frames = episode.get('activeFrames')
            axis = np.asarray(episode.get('localSideAxis'), dtype=float)
            if (type(start) is not int or type(end) is not int or not 0 <= start <= end < count
                    or not isinstance(frames, list) or len(frames) < 2
                    or any(type(i) is not int or not start <= i <= end for i in frames)
                    or frames != sorted(set(frames)) or occupied.intersection(frames)
                    or axis.shape != (3,) or not np.isfinite(axis).all() or np.linalg.norm(axis) < 1e-8):
                raise ValueError('materialFrames stationary local binding invalid')
            offset = np.asarray(rig['offsets'][rig['jointNames'].index(key.split('->')[1])])
            direction = offset / max(np.linalg.norm(offset), 1e-12)
            if np.linalg.norm(axis-direction*np.dot(axis,direction)) < 1e-8:
                raise ValueError('materialFrames stationary local side is degenerate')
            occupied.update(frames)
    if len(_VALIDATED_MATERIAL_FRAMES) >= 8:
        _VALIDATED_MATERIAL_FRAMES.clear()
    _VALIDATED_MATERIAL_FRAMES[key] = (binding, names_tuple, offsets, reference)
    return binding


def material_axes(rig, cursors, *, wrap=False, coordinates=None, coordinate_rates=None):
    """Full current foot rotation transports immutable reference material axes."""
    from exercise_motion_pkg.rig_coordinates import _decode_rig_coordinate_motion, sample_rig_coordinates
    from exercise_motion_pkg.rig_interpolation import INTERPOLATION, LEGACY_INTERPOLATION, hermite_samples
    binding = validate_material_frames(rig)
    if binding is None:
        return None
    reference = np.asarray(binding['referenceCoordinates'], dtype=float)
    positions = np.asarray(cursors, dtype=float).reshape(-1)
    positions = np.mod(positions, len(reference)) if wrap else np.clip(positions, 0., len(reference)-1.)
    first = np.floor(positions).astype(int)
    last = (first+1) % len(reference) if wrap else np.minimum(first+1, len(reference)-1)
    alpha = positions-first
    current = sample_rig_coordinates(rig, positions, wrap=wrap) if coordinates is None else np.asarray(coordinates)
    if current.shape != (len(positions), reference.shape[1]):
        raise ValueError('materialFrames sampled coordinates do not match cursor count')
    with_velocity = coordinate_rates is not None
    foot_joints = [rig['jointNames'].index(f"{key.split('_')[0]}_foot")
                   for key in binding['referenceBoneSides']]
    if with_velocity:
        _, _, current_omega = _decode_rig_coordinate_motion(rig, current, coordinate_rates)
    current_world = _world_rotations_subset(rig, current, foot_joints)

    # Immutable reference local side axes depend only on the validated binding,
    # rig structure, interpolation mode, cursors, wrap, and velocity flag.
    interp_mode = rig.get('interpolation')
    cache_key = (id(binding), positions.tobytes(), bool(wrap), bool(with_velocity), interp_mode)
    cached_ref = _CACHED_REFERENCE_LOCAL_SIDES.get(cache_key)
    names_tuple = tuple(rig.get('jointNames')) if rig.get('jointNames') is not None else None
    if (cached_ref is not None and cached_ref[0] is binding
            and cached_ref[1] == names_tuple
            and cached_ref[2] is rig.get('offsets')
            and cached_ref[3] is binding.get('referenceCoordinates')):
        local_by_key, local_rate_by_key = cached_ref[4], cached_ref[5]
    else:
        reference_rig = {**rig, 'coordinates': reference}
        reference_rig.pop('materialPhaseTrack', None)
        ref = sample_rig_coordinates(reference_rig, positions, wrap=wrap, with_velocity=with_velocity)
        if with_velocity:
            ref, ref_rates = ref
            _, _, reference_omega = _decode_rig_coordinate_motion(rig, ref, ref_rates)
        reference_world = _world_rotations_subset(rig, ref, foot_joints)
        local_by_key = {}
        local_rate_by_key = {}
        calibrated_sides = calibrated_reference_bone_sides(rig, binding)
        for key, source in calibrated_sides.items():
            side = key.split('_')[0]
            foot = rig['jointNames'].index(f'{side}_foot')
            source_arr = np.asarray(source, dtype=float)
            sampled = (hermite_samples(source_arr, first, last, alpha, wrap=wrap,
                        smooth_limiter=interp_mode == INTERPOLATION,
                        with_velocity=with_velocity)
                       if interp_mode in (INTERPOLATION, LEGACY_INTERPOLATION)
                       else source_arr[first]*(1.-alpha[:,None])+source_arr[last]*alpha[:,None])
            if with_velocity:
                if isinstance(sampled, tuple):
                    sampled, source_rate = sampled
                else:
                    source_rate = source_arr[last] - source_arr[first]
                local_rate = np.einsum('fji,fj->fi', reference_world[foot],
                                       source_rate - np.cross(reference_omega[:, foot], sampled))
            local = np.einsum('fji,fj->fi', reference_world[foot], sampled)
            for episode in binding.get('stationaryLocalBindings', {}).get(key, []):
                active = np.zeros(len(reference), dtype=bool)
                active[episode['activeFrames']] = True
                in_episode = (positions >= episode['startFrame']) & (positions <= episode['endFrame'])
                if wrap and episode['startFrame'] == 0 and episode['endFrame'] == len(reference) - 1:
                    in_episode |= (positions >= episode['endFrame']) & (positions < len(reference))
                eligible = in_episode & active[first] & (active[last] | (alpha == 0.))
                local[eligible] = episode['localSideAxis']
                if with_velocity:
                    local_rate[eligible] = 0.
            local_by_key[key] = local
            if with_velocity:
                local_rate_by_key[key] = local_rate
        if len(_CACHED_REFERENCE_LOCAL_SIDES) >= 32:
            _CACHED_REFERENCE_LOCAL_SIDES.clear()
        _CACHED_REFERENCE_LOCAL_SIDES[cache_key] = (
            binding, names_tuple, rig.get('offsets'),
            binding.get('referenceCoordinates'), local_by_key, local_rate_by_key,
        )

    result = {}
    rates = {}
    for key in binding['referenceBoneSides']:
        side = key.split('_')[0]
        foot = rig['jointNames'].index(f'{side}_foot')
        local = local_by_key[key]
        axis = np.einsum('fij,fj->fi', current_world[foot], local)
        forward = np.einsum('fij,j->fi', current_world[foot], rig['offsets'][foot])
        forward /= np.maximum(np.linalg.norm(forward, axis=1, keepdims=True), 1e-12)
        if with_velocity:
            local_rate = local_rate_by_key[key]
            # Projection and normalization in the spinning foot frame only
            # differentiate the local gauge; add rigid rotation afterwards.
            gauge_rate = np.einsum('fij,fj->fi', current_world[foot], local_rate)
            gauge_rate -= forward*np.sum(gauge_rate*forward, axis=1, keepdims=True)
        axis -= forward*np.sum(axis*forward, axis=1, keepdims=True)
        length = np.linalg.norm(axis, axis=1, keepdims=True)
        if np.any(length < 1e-8):
            raise ValueError('materialFrames sampled side is degenerate')
        result[side] = axis/length
        if with_velocity:
            unit = result[side]
            rates[side] = (np.cross(current_omega[:, foot], unit)
                           + (gauge_rate - unit*np.sum(unit*gauge_rate, axis=1, keepdims=True))/length)
    return (result, rates) if with_velocity else result
