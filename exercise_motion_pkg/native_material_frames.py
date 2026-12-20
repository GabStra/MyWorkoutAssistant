"""Versioned immutable calibration for native full-FK material frames."""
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
    from .rig_playback import _decode_rig_coordinate_motion, sample_rig_coordinates
    from .rig_interpolation import INTERPOLATION, LEGACY_INTERPOLATION, hermite_samples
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


def freeze_material_frames(rig, tracks, source_axes):
    """Freeze existing native calibration once; never reselect using current q."""
    from .support_geometry import _native_side_axes_for_coordinates
    reference = np.asarray(rig.material_reference_coordinates, dtype=float)
    calibrated = _native_side_axes_for_coordinates(
        rig, reference, {'_nativeFootMaterialTracks': tracks}, publication=False) or {}
    rotations = rig.global_rotations(reference)
    binding = {'version': 1, 'referenceCoordinates': reference.tolist(),
               'referenceBoneSides': {}, 'stationaryLocalBindings': {}}
    from .contact_interpolation import (
        _stationary_track_basis, stationary_material_support_groups,
    )
    for side in ('left', 'right'):
        key = f'{side}_ankle->{side}_foot'
        track = tracks.get(side) or {}
        binding['referenceBoneSides'][key] = np.asarray(track.get('sideAxes', source_axes[side]), dtype=float).tolist()
        active = np.asarray(track.get('active', np.zeros(len(reference))), dtype=bool)
        if active.shape != (len(reference),):
            active = np.zeros(len(reference), dtype=bool)
        ids = np.asarray(track.get('anchorIds', [None]*len(reference)), dtype=object)
        if ids.shape != (len(reference),):
            ids = np.full(len(reference), None, dtype=object)
        foot = rig.names.index(f'{side}_foot')
        occupied = set()
        reference_points = rig.decode(reference)
        ankle = rig.names.index(f'{side}_ankle')
        group_forwards = reference_points[:, foot] - reference_points[:, ankle]
        group_lengths = np.linalg.norm(group_forwards, axis=1, keepdims=True)
        group_forwards = group_forwards / np.maximum(group_lengths, 1e-12)
        raw_side_axes = (
            np.asarray(track.get('sideAxes'), dtype=float)
            if track and track.get('sideAxes') is not None else None)
        group_laterals = (
            raw_side_axes
            if raw_side_axes is not None
            and raw_side_axes.shape == (len(reference), 3) else None)
        groups = stationary_material_support_groups(
            track, side, len(reference), forwards=group_forwards,
            laterals=group_laterals) if track else []
        # A continuous stationary support group is one rigid shoe.  Every
        # episode in that group shares the one local lateral axis derived from
        # the full-sole reference frame, instead of independently calibrating
        # against unsupported per-episode ankle roll.
        for group in groups:
            if not group.get('reconciled'):
                continue
            rows = np.asarray(group['activeFrames'], dtype=int)
            rows = rows[active[rows]]
            rows = np.unique(rows)
            if len(rows) < 2 or occupied.intersection(rows.tolist()):
                continue
            reference_frame = int(group['referenceFrame'])
            basis = _stationary_track_basis(
                track, reference_frame, forward=group_forwards[reference_frame],
                lateral=None if group_laterals is None else group_laterals[reference_frame])
            if basis is None:
                continue
            _, _, _, _, canonical = basis
            foot_rotation = rotations[foot][reference_frame]
            local_frame = foot_rotation.T @ canonical
            local_axis = -local_frame[:, 1]
            local_length = float(np.linalg.norm(local_axis))
            if (not np.isfinite(local_axis).all() or local_length <= 1e-8):
                continue
            local_axis = local_axis / local_length
            anchor_values = {
                episode.get('anchorId') for episode in group['episodes']
                if episode.get('anchorId') is not None}
            anchor = next(iter(anchor_values)) if len(anchor_values) == 1 else None
            binding['stationaryLocalBindings'].setdefault(key, []).append({
                'startFrame': int(group['startFrame']),
                'endFrame': int(group['endFrame']),
                'anchorId': anchor,
                'activeFrames': rows.tolist(),
                'localSideAxis': local_axis.tolist()})
            occupied.update(rows.tolist())
        for episode in track.get('episodes', []):
            if episode.get('mode') != 'stationary' or episode.get('regionRole') != 'full_sole':
                continue
            start, end = int(episode['startFrame']), int(episode['endFrame'])
            rows = np.flatnonzero(active & (np.arange(len(reference)) >= start) & (np.arange(len(reference)) <= end))
            anchor = episode.get('anchorId')
            if anchor is not None:
                rows = rows[ids[rows] == anchor]
            if len(rows) < 2 or occupied.intersection(rows.tolist()):
                continue
            # Episodes already owned by a reconciled rigid support group keep
            # that group's single calibrated axis.
            if any(start >= entry['startFrame'] and end <= entry['endFrame']
                   and occupied.intersection(rows.tolist())
                   for entry in binding['stationaryLocalBindings'].get(key, [])):
                continue
            from .contact_interpolation import stationary_material_reference_frames
            reference_rows = stationary_material_reference_frames(track, episode, len(reference))
            if not len(reference_rows):
                continue
            reference_frame = int(reference_rows[0])
            local = rotations[foot][reference_frame].T @ calibrated[side][reference_frame]
            binding['stationaryLocalBindings'].setdefault(key, []).append({
                'startFrame': start, 'endFrame': end, 'anchorId': anchor,
                'activeFrames': rows.tolist(), 'localSideAxis': local.tolist()})
            occupied.update(rows.tolist())
    return binding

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


def _mirrored_model_side(tracks, support_evidence=None):
    """Return the model-only/observed side pair for a canonical mirror, or None.

    When one side owns native material contact authority and the other does not,
    derive the unobserved side from the observed side. When neither side owns
    ground material tracks (e.g. non-foot support such as Nordic Curl), use
    observed camera ray authority asymmetry (if only one side has rays, mirror
    it onto the occluded side; if neither has rays or ground tracks, default to
    mirroring left onto right).
    """
    owned = {'left': False, 'right': False}
    material_authority = {'left': False, 'right': False}
    if isinstance(tracks, dict) and tracks.get('version') == 2:
        for side in ('left', 'right'):
            track = tracks.get(side)
            if not isinstance(track, dict):
                return None
            active = np.asarray(track.get('active', ()), dtype=bool)
            if active.ndim != 1:
                return None
            episodes = track.get('episodes') or ()
            material_episodes = [
                episode for episode in episodes
                if isinstance(episode, dict)
                and str(episode.get('mode')) != 'verticalOnly'
                and str(episode.get('regionRole')) in ('full_sole', 'forefoot', 'heel')]
            material_authority[side] = bool(material_episodes)
            # Height-only rows alone still count as activity for legacy
            # asymmetry detection; if both sides are active, only a side with
            # full material authority can block canonical model mirroring.
            owned[side] = bool(material_episodes or active.any()
                               or bool(episodes))
        if owned['left'] != owned['right']:
            observed = 'left' if owned['left'] else 'right'
            model = 'right' if observed == 'left' else 'left'
            observed_track = tracks[observed]
            observed_count = int(np.count_nonzero(
                np.asarray(observed_track.get('active', ()), dtype=bool)))
            if observed_count < 3 or not observed_track.get('episodes'):
                return None
            return model, observed
        if material_authority['left'] and material_authority['right']:
            return None
    if not isinstance(support_evidence, dict):
        return None
    feet = (support_evidence.get('footPatchEvidence') or {}).get('feet') or {}
    ray_counts = {
        side: len((feet.get(side) or {}).get('rayObservations') or ())
        for side in ('left', 'right')
    }
    # An ankle-to-toe image ray constrains heading, not roll around that
    # axis. For an uncalibrated side with no contact ownership, infer only
    # the material basis from the opposite observed patch. Keep both sets
    # of rays and all inferred/observed contact facts for final validation.
    for model, observed in (('left', 'right'), ('right', 'left')):
        unknown = feet.get(model) or {}
        opposite = feet.get(observed) or {}
        if (unknown.get('reason') == 'no_observed_stance_calibration'
                and unknown.get('states') and set(unknown['states']) == {'unknown'}
                and not unknown.get('observedSolePlane')
                and opposite.get('observedSolePlane')
                and ray_counts[observed] and ray_counts[model]
                and not any(row.get('jointName') in (model + '_ankle', model + '_foot')
                            for key in ('contacts', 'supportContacts')
                            for row in support_evidence.get(key) or ())):
            return model, observed
    if ray_counts['left'] > 0 and ray_counts['right'] == 0:
        return 'right', 'left'
    if ray_counts['right'] > 0 and ray_counts['left'] == 0:
        return 'left', 'right'
    if ray_counts['left'] == 0 and ray_counts['right'] == 0:
        return 'right', 'left'
    return None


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


def _set_shoe_axes(rig, coordinates, axes, targets):
    """Apply roll in pose coordinates, preserving both immutable material bindings."""
    from .supported_contact_rig import _shortest_rotations

    world = rig.global_rotations(coordinates)
    for side, desired in targets.items():
        foot = rig.names.index(side + '_foot')
        slot = rig.slots[foot]
        delta = _shortest_rotations(desired, axes[side])
        local = np.swapaxes(world[rig.parents[foot]], 1, 2) @ delta @ world[foot]
        coordinates[:, slot:slot + 3] = Rotation.from_matrix(local).as_rotvec()


def partial_forefoot_stance(problem, sampling, tracks):
    """Fit the mirror plane through the actual shoe contacts on a partially observed pair."""
    from .canonical_rig_projection import exact_canonical_coordinates, _minimal_rotation
    from .contact_interpolation import _native_episode_by_frame, _native_material_points_at_poses

    rig, count = problem.rig, problem.count
    frames = np.arange(count)
    targets, material = {}, {}
    sides = ('left', 'right')
    coverage = [s for s in sides if np.all((tracks.get(s) or {}).get('active', [False]))]
    if len(coverage) != 1 or problem.pins.any():
        return None
    driver = coverage[0]
    for side in sides:
        track = tracks.get(side) or {}
        episodes = track.get('episodes') or []
        if not episodes or len(track.get('active', ())) != count:
            return None
        if any(e.get('regionRole') != 'forefoot' or e.get('mode') != 'stationary'
               or e.get('worldXyzObserved') is not False
               or not np.array_equal(e.get('surfaceNormal'), [0., 1., 0.])
               or e.get('triangleIndex') != episodes[0]['triangleIndex']
               or e.get('barycentric') != episodes[0]['barycentric'] for e in episodes):
            return None
        owners = _native_episode_by_frame(track)
        keys = np.flatnonzero(track['active'])
        if not len(keys) or set(owners) != set(keys):
            return None
        # Only the mirror plane is interpolated through gaps. Contact retraction
        # and hard readback continue to use the original sparse tracks.
        anchors = np.asarray([owners[i]['targetWorld'] for i in keys])
        targets[side] = np.column_stack([
            np.interp(frames, keys, axis, period=count if problem.cyclic else None)
            for axis in anchors.T])

    up = np.array([0., 1., 0.])
    def level_roll(values):
        points = rig.decode(values)
        axes = material_axes(sampling, frames, coordinates=values)
        lateral = {s: np.cross(points[:, rig.names.index(s + '_foot')]
                               - points[:, rig.names.index(s + '_ankle')], up) for s in sides}
        if any(np.any(np.sum(lateral[s] * axes[s], axis=1) <= 0.) for s in sides):
            return False
        _set_shoe_axes(rig, values, axes, lateral)
        return True

    q = exact_canonical_coordinates(sampling, sampling['_canonicalExecutionForSampling'])
    if not level_roll(q):
        return None
    points = rig.decode(q)
    axes = material_axes(sampling, frames, coordinates=q)
    for side in sides:
        material[side] = _native_material_points_at_poses(
            points[:, rig.names.index(side + '_ankle')], points[:, rig.names.index(side + '_foot')],
            axes[side], [tracks[side]['episodes'][0]] * count, problem.geometry['sides'][side], problem.scale)
    # Opposite contacts can lie on different corners of the same shoe. Their
    # separation along the forward axis survives reflection; only the lateral
    # component may be adjusted by the two independent leg chains.
    lateral = points[:, rig.names.index('right_hip')] - points[:, rig.names.index('left_hip')]
    lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
    span = targets['right'] - targets['left']
    length = np.linalg.norm(span, axis=1, keepdims=True)
    forward = np.sum((material['right'] - material['left']) * np.cross(up, lateral), axis=1, keepdims=True)
    if (np.any(np.abs(span[:, 1]) > 1e-8) or np.any(length <= np.abs(forward))
            or np.any(np.sum(span * lateral, axis=1) <= 0.)):
        return None
    angle = np.arcsin(forward / length)
    heading = (span * np.cos(angle) - np.cross(up, span) * np.sin(angle)) / length
    delta = _minimal_rotation(lateral, heading)
    slot = rig.slots[rig.root]
    q[:, slot:slot+3] = Rotation.from_matrix(delta @ rig.global_rotations(q)[rig.root]).as_rotvec()
    midpoint = (material['left'] + material['right']) / 2
    rotated = q[:, :3] + np.einsum('fij,fj->fi', delta, midpoint - q[:, :3])
    shift = (targets['left'] + targets['right']) / 2 - rotated
    q[:, :3] += np.sum(shift * heading, axis=1, keepdims=True) * heading
    q = problem.retract_contacts(q, tracks)
    projected = exact_canonical_coordinates(
        dict(sampling, coordinates=q), {'legs': 'mirrored'}, authoritative_sides={'legs': driver})
    if not level_roll(projected):
        return None
    gap = ~np.asarray(tracks['right' if driver == 'left' else 'left']['active'], bool)
    q[gap] = projected[gap]
    # A single stationary point leaves yaw free. Recover the closest solved
    # root on that orbit instead of pinning the body to an interpolated toe.
    # A rigid pivot also preserves the entire supporting chain and shoe roll.
    from scipy.ndimage import distance_transform_edt

    pivot = targets[driver][gap]
    radius = q[gap, :3] - pivot
    desired = np.asarray(sampling['coordinates'])[gap, :3] - pivot
    dot = np.sum(radius[:, [0, 2]] * desired[:, [0, 2]], axis=1)
    yaw = np.arctan2(np.cross(radius, desired)[:, 1], dot)
    # Ease into double support over half a second, including across the seam.
    distance = (distance_transform_edt(np.tile(gap, 3))[count:2*count]
                if problem.cyclic else distance_transform_edt(gap))
    t = np.minimum(distance[gap] / (.5 * problem.fps), 1.)
    turn = Rotation.from_rotvec((yaw * t**2 * (3 - 2*t))[:, None] * up)
    q[gap, :3] = pivot + turn.apply(radius)
    root = Rotation.from_rotvec(q[gap, slot:slot+3])
    q[gap, slot:slot+3] = (turn * root).as_rotvec()
    return q


def mirrored_forefoot_stance(problem, sampling, tracks):
    """Close mirrored leg chains on two stationary toes without editing either binding."""
    from .canonical_rig_projection import exact_canonical_coordinates
    from .joint_plant_initialization import _canonical_stance_heading_seed

    rig = problem.rig
    q = sampling['coordinates']
    targets = rig.decode(q)
    for side in ('left', 'right'):
        track = tracks.get(side) or {}
        episodes = track.get('episodes') or []
        if len(episodes) != 1 or len(track.get('active', ())) != len(q) or not all(track['active']):
            return None
        episode = episodes[0]
        if (episode.get('regionRole') != 'forefoot' or episode.get('mode') != 'stationary'
                or episode.get('worldXyzObserved') is not False
                or not np.array_equal(episode.get('surfaceNormal'), [0., 1., 0.])):
            return None
        targets[:, rig.names.index(side + '_foot')] = episode['targetWorld']
    execution = sampling['_canonicalExecutionForSampling']
    aligned, _ = _canonical_stance_heading_seed(rig, q, targets, execution)
    if aligned is None:
        return None
    aligned = exact_canonical_coordinates({**sampling, 'coordinates': aligned}, execution)
    # Leg projection preserves independent axial twists. Share roll by averaging
    # the two axial vectors in one half-space, then rotate the pose, not the
    # source material reference. A reflected axial vector changes sign.
    axes = material_axes(sampling, np.arange(len(q)), coordinates=aligned)
    points = rig.decode(aligned)
    lateral = points[:, rig.names.index('right_hip')] - points[:, rig.names.index('left_hip')]
    lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)

    def reflect_axis(axis):
        return 2 * np.sum(axis * lateral, axis=1, keepdims=True) * lateral - axis

    shared = axes['left'] + reflect_axis(axes['right'])
    if np.any(np.linalg.norm(shared, axis=1) < 1e-8):
        return None
    _set_shoe_axes(rig, aligned, axes, {'left': shared, 'right': reflect_axis(shared)})
    return problem.retract_contacts(aligned, tracks)


def apply_canonical_material_reference_mirror(rig, tracks, canonical_execution, *,
                                            support_evidence=None):
    """Derive the model-only foot side from the observed side's material axis.

    Under the canonical mirrored-leg policy a pair with one source-observed
    material basis has a single correct basis for the unobservable side: the
    reflection of the observed side's current axis. The correction is written
    through each foot's reference rotation, so the serialized reference and
    every current sample agree. Observed rows, contact episodes, and any
    genuinely asymmetric pair are left untouched. Returns ``True`` if the
    binding changed.
    """
    if (canonical_execution or {}).get('legs') != 'mirrored':
        return False
    binding = rig.get('materialFrames')
    if not isinstance(binding, dict):
        return False
    sides = _mirrored_model_side(tracks, support_evidence=support_evidence)
    if sides is None:
        return False
    model, observed = sides
    names = list(rig['jointNames'])
    current = np.asarray(rig['coordinates'], dtype=float)
    reference = np.asarray(binding['referenceCoordinates'], dtype=float)
    if current.shape != reference.shape:
        return False
    current_points = _reference_points(rig, current)
    if not _legs_are_exact_mirror(current_points, names):
        return False
    model_key = f'{model}_ankle->{model}_foot'
    observed_key = f'{observed}_ankle->{observed}_foot'
    if (model_key not in binding['referenceBoneSides']
            or observed_key not in binding['referenceBoneSides']):
        return False
    axes = material_axes(rig, np.arange(len(current)), coordinates=current)
    observed_axis = axes.get(observed) if axes else None
    if (observed_axis is None or observed_axis.shape != current.shape[:1] + (3,)
            or not np.isfinite(observed_axis).all()):
        return False
    lateral = (current_points[:, names.index('right_hip')]
               - current_points[:, names.index('left_hip')])
    lateral = lateral / np.linalg.norm(lateral, axis=1, keepdims=True)
    reflected = observed_axis - 2 * np.sum(
        observed_axis * lateral, axis=1, keepdims=True) * lateral
    # The material side is axial: negate the reflected vector so the
    # right-handed sole frame survives the bilateral reflection.
    target = -reflected
    targets = (np.linalg.norm(target, axis=1, keepdims=True) > 1e-9)
    if not np.all(targets):
        raise ValueError('canonical material mirror produced a degenerate side axis')
    target /= np.linalg.norm(target, axis=1, keepdims=True)
    current_rotations = world_rotations(rig, current)
    reference_rotations = world_rotations(rig, reference)
    model_foot = names.index(f'{model}_foot')
    local = np.einsum('fji,fj->fi', current_rotations[model_foot], target)
    stored = np.einsum('fij,fj->fi', reference_rotations[model_foot], local)
    binding['referenceBoneSides'][model_key] = stored.tolist()
    for cache_key in [k for k in _CACHED_REFERENCE_LOCAL_SIDES if k[0] == id(binding)]:
        _CACHED_REFERENCE_LOCAL_SIDES.pop(cache_key, None)
    for cache_key in [k for k in _CACHED_CALIBRATED_REFERENCE_SIDES if k[0] == id(binding)]:
        _CACHED_CALIBRATED_REFERENCE_SIDES.pop(cache_key, None)
    return True


def publish_material_frames(payload, *, canonicalize_reference=True):
    """Write the physical native frame without point-only orientation overrides.

    ``canonicalize_reference`` lets callers that only measure an immutable
    artifact publish frame sides from the submitted binding without authoring a
    new reference into its fixed rig. Generation and explicit repair retain the
    canonical mirror.
    """
    rig = payload['fixedRig']
    if canonicalize_reference:
        apply_canonical_material_reference_mirror(
            rig, rig.get('contactFootTracks') or {}, payload.get('canonicalExecution'),
            support_evidence=payload.get('sourceFootSupportEvidence'))
    # Publishing discrete keys does not interpolate a phase. In particular,
    # a cyclic phase cannot be queried with the key writer's non-cyclic clock.
    coordinates = np.asarray(rig['coordinates'], dtype=float)
    axes = material_axes(rig, np.arange(len(coordinates)), coordinates=coordinates)
    if axes is None:
        return
    for index, frame in enumerate(payload['frames']):
        for side, values in axes.items():
            key = f'{side}_ankle->{side}_foot'
            frame.setdefault('boneSides', {})[key] = values[index].tolist()
            forward = np.asarray(frame['joints'][f'{side}_foot']) - frame['joints'][f'{side}_ankle']
            forward /= np.linalg.norm(forward)
            frame.setdefault('shoeOrientation', {})[side] = {
                'forward': forward.tolist(), 'side': values[index].tolist()}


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
