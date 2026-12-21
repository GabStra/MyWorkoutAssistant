"""Independent checks of the poses produced between exported rig samples."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from .render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES
from .physical_validation import angles, body_scale, validate_physical_motion, source_hinge_direction_authority
from .kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
from .sequence_stabilization import contact_mask
from .contact_constraints import (stationary_target_track, stationary_contact_anchor_ids, interpolated_contact_mask,
                                   observed_ground_contact_mask, calibrate_shared_contact_pair,
                                   motion_support_contacts,
                                   contact_frame_bounds,
                                   fit_frame_foot_patch_states_by_side,
                                   InfeasibleContactCorrection,
                                   height_only_contact_contract,
                                   height_only_contract_heights,
                                   height_only_contract_sample_residuals)

# Mid-sample contact tolerance for hermite-interpolated samples. The fit's
# keyframe anchor standard stays at 0.5mm (a solver-precision demand the
# optimizer satisfies); the spline overshoots between keyframes, so this
# limit is calibrated to the rendering-perception scale instead — 3mm is
# sub-pixel at wear-preview resolution and ~100x below visible skating.
PLAYBACK_CONTACT_LIMIT_METERS = .003
# The shifted 127@0.5 playback holdout interpolates ~0.08mm below the nominal
# 2mm floor limit. Solver rows demand 0.2mm clearance inside that limit;
# validation limits remain unchanged.
PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS = 2e-4
RIG_NUMERICAL_CONSISTENCY_METERS = 1e-9


def playback_reference_samples(articulation, first, last, alpha, names):
    """Return time-aligned articulation and enclosing-frame anatomy references."""
    articulation = np.asarray(articulation, dtype=float)
    first = np.asarray(first, dtype=int)
    last = np.asarray(last, dtype=int)
    amount = np.asarray(alpha, dtype=float).reshape((-1, 1, 1))
    reference_samples = (articulation[first] * (1. - amount)
                         + articulation[last] * amount)
    anatomy_reference_samples = articulation[first].copy()
    index = {name: i for i, name in enumerate(names)}
    if all(name in index for name in ('left_hip', 'right_hip', 'spine1', 'neck')):
        def torso_angles(points):
            hips = .5 * (points[:, index['left_hip']] + points[:, index['right_hip']])
            return angles(hips, points[:, index['spine1']], points[:, index['neck']])

        first_torso = torso_angles(articulation[first])
        last_torso = torso_angles(articulation[last])
        use_last = last_torso < first_torso
        anatomy_reference_samples = np.where(
            use_last[:, None, None], articulation[last], anatomy_reference_samples)
    return reference_samples, anatomy_reference_samples


def _inferred_flat_sole_ankle_target(ankle, episode, foot_length):
    """Infer a stationary ankle from one fixed material point and sole plane."""
    target = np.asarray(episode.get('targetWorld'), dtype=float)
    normal = np.asarray(episode.get('surfaceNormal'), dtype=float)
    offset = np.asarray(episode.get('materialOffsetLocalMeters'), dtype=float)
    local_normal = np.asarray(episode.get('soleNormalLocalMeters'), dtype=float)
    length = float(episode.get('referenceLengthMeters', 0.))
    if (any(value.shape != (3,) or not np.isfinite(value).all()
            for value in (target, normal, offset, local_normal))
            or not np.isfinite([length, foot_length]).all() or min(length, foot_length) <= 0.
            or abs(np.linalg.norm(normal) - 1.) > 1e-6
            or abs(np.linalg.norm(local_normal) - 1.) > 1e-6):
        return None
    scale = foot_length / length
    normal_component = float(offset @ local_normal) * scale
    tangent_length = float(np.linalg.norm(offset - (offset @ local_normal) * local_normal)) * scale
    tangent = target - np.asarray(ankle, dtype=float)
    tangent -= (tangent @ normal) * normal
    tangent_norm = float(np.linalg.norm(tangent))
    if tangent_length > 1e-9 and tangent_norm <= 1e-9:
        return None
    tangent = tangent * (tangent_length / tangent_norm) if tangent_norm > 1e-9 else np.zeros(3)
    return target - normal_component * normal - tangent


def inferred_full_sole_ankle_episodes(names, pinned, tracks, *, evidence, floor,
                                      stationary_positions=None):
    """Find complete native sole episodes whose metric ankle is inferred."""
    from .contact_constraints import ankle_contact_owns_observed_world_anchor
    from .contact_interpolation import _validated_native_side_track

    if floor is None or not isinstance(tracks, dict) or tracks.get('version') != 2:
        return []
    result = []
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        _validated_native_side_track(track, len(pinned), side)
        ankle, foot = (names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
        for episode in track['episodes']:
            if episode.get('mode') != 'stationary' or episode.get('regionRole') != 'full_sole':
                continue
            target = np.asarray(episode.get('targetWorld'), dtype=float)
            normal = np.asarray(episode.get('surfaceNormal'), dtype=float)
            if (target.shape != (3,) or normal.shape != (3,)
                    or not np.isfinite(target).all()
                    or not np.allclose(normal, [0., 1., 0.], atol=1e-8)
                    or not np.isclose(target[1], floor, atol=1e-6, rtol=0.)):
                continue
            first, last = episode['startFrame'], episode['endFrame']
            rows = [i for i in range(first, last + 1)
                    if pinned[i, ankle] and not pinned[i, foot]
                    and track['anchorIds'][i] == episode['anchorId']]
            if (len(rows) != last - first + 1
                    or (first > 0 and pinned[first - 1, ankle])
                    or (last + 1 < len(pinned) and pinned[last + 1, ankle])):
                continue
            observed = f'{side}_ankle' in (stationary_positions or {}) or any(
                contact.get('jointName') == f'{side}_ankle'
                and ankle_contact_owns_observed_world_anchor(contact, evidence)
                and not (contact_frame_bounds(contact, len(pinned))[1] < first
                         or contact_frame_bounds(contact, len(pinned))[0] > last)
                for contact in motion_support_contacts(evidence))
            if not observed:
                result.append((side, track, episode, rows))
    return result


def rig_contact_targets(points, names, pinned, offsets, *, stationary_positions=None,
                        evidence=None, floor=None, rest_pitches=None,
                        native_tracks_in_fit_frame=None):
    """Immutable source stance anchors, calibrated to the fixed foot geometry."""
    evidence = evidence if isinstance(evidence, dict) else {}
    reference = points.copy()
    for name, position in (stationary_positions or {}).items():
        reference[:, names.index(name)] = position
    anchors = reference.copy()
    anchor_ids = stationary_contact_anchor_ids(evidence, names, len(points))
    for joint in range(len(names)):
        anchors[:,joint],_ = stationary_target_track(reference[:,joint],pinned[:,joint],
                                                    anchor_ids=anchor_ids[:, joint])
    from .contact_constraints import fit_frame_full_sole_masks
    full_sole_state = fit_frame_full_sole_masks(evidence, None, len(points))
    maximum_calibration = 0.
    # Only resolved/observed height rows own an absolute anchor here.  An
    # unresolved ankle-height-only row is a relative ankle contract and must
    # not be centered on its nominal foot joint.
    height_contract = height_only_contact_contract(
        reference, evidence, names, floor=floor)
    vertical_mask = height_contract['absoluteMask'] & ~pinned
    vertical_targets = height_contract['targets']
    anchors[:, :, 1][vertical_mask] = vertical_targets[:, :, 1][vertical_mask]
    ground = observed_ground_contact_mask(evidence, names, len(points)) & pinned
    if floor is not None:
        for side in ('left', 'right'):
            ankle, foot = names.index(side+'_ankle'), names.index(side+'_foot')
            active = ground[:, foot]
            shift = float(floor)-anchors[active, foot, 1]
            anchors[active, foot, 1] = float(floor)
            anchors[active, ankle, 1] += shift
    # Body-support materialization owns some full-sole foot pins, so those
    # frames are intentionally absent from observed_ground_contact_mask. Apply
    # their explicit one-point forefoot plane as a common pair translation;
    # this keeps the observed ankle-to-toe vector, heading and calibrated
    # material pitch intact while restoring the shoe's physical floor height.
    body_support = evidence.get('bodySupport')
    support_geometry = body_support if isinstance(body_support, dict) else evidence
    sole_pairs = {
        (contact['joints'][1], contact['joints'][2])
        for contact in support_geometry.get('soleContacts', [])
        if len(contact.get('joints') or []) == 3
    }
    for group in support_geometry.get('coplanarGroups', []):
        joints = group.get('joints') or []
        if len(joints) != 1 or 'planeOffsetMeters' not in group:
            continue
        toe_name = joints[0]
        if not toe_name.endswith('_foot'):
            continue
        side = toe_name.removesuffix('_foot')
        ankle_name = f'{side}_ankle'
        if ((ankle_name, toe_name) not in sole_pairs
                or ankle_name not in names or toe_name not in names):
            continue
        try:
            normal = np.array(group['normal'], dtype=float, copy=True)
            offset = float(group['planeOffsetMeters'])
        except (KeyError, TypeError, ValueError):
            continue
        normal_length = np.linalg.norm(normal)
        if normal.shape != (3,) or not np.isfinite(normal).all() or normal_length < 1e-8:
            continue
        normal /= normal_length
        ankle, toe = names.index(ankle_name), names.index(toe_name)
        # An observed full-sole foot owns the physical sole state even though
        # only its foot point is an exact XYZ pin. The explicit ankle pair
        # remains valid for contacts that really own both endpoints.
        active = ((pinned[:, ankle] & pinned[:, toe])
                  | (pinned[:, toe] & full_sole_state.get(side, np.zeros(len(points), dtype=bool))))
        if not np.any(active):
            continue
        shift = offset - anchors[:, toe] @ normal
        anchors[active, toe] += shift[active, None] * normal
        anchors[active, ankle] += shift[active, None] * normal
        maximum_calibration = max(maximum_calibration, float(np.max(np.abs(shift[active]), initial=0.)))
    for side in ('left', 'right'):
        ankle, foot = names.index(side+'_ankle'), names.index(side+'_foot')
        # A full-sole foot pin owns the physical sole state and its foot anchor
        # even though the ankle is not an exact XYZ pin. Shared observed stance
        # identities still calibrate their foot anchors as one rigid transform.
        active = ((pinned[:, ankle] & pinned[:, foot])
                  | (pinned[:, foot] & full_sole_state.get(
                      side, np.zeros(len(points), dtype=bool))))
        direction = anchors[:,ankle]-anchors[:,foot]
        direction /= np.maximum(np.linalg.norm(direction,axis=-1,keepdims=True),1e-12)
        proposed = anchors[:,foot]+direction*np.linalg.norm(offsets[foot])
        # Calibrating each toe episode separately must not split an ankle that
        # the source explicitly identifies as the same stationary anchor.
        shared_groups = {value for value in anchor_ids[active, ankle] if value is not None}
        shared_rows = [active & (anchor_ids[:, ankle] == group) for group in shared_groups]
        # Unnamed continuous pins own one anchor too, as stationary_target_track does.
        edges = np.diff(np.r_[False, pinned[:, ankle], False].astype(int))
        for first, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
            rows = np.zeros(len(points), dtype=bool)
            rows[first:stop] = True
            shared_rows.append(rows & active & np.equal(anchor_ids[:, ankle], None))
        if any(len(np.unique(anchors[rows, foot], axis=0)) > 1 for rows in shared_rows):
            pair = [ankle, foot]
            calibrated = calibrate_shared_contact_pair(
                anchors[:, pair], pinned[:, pair], anchor_ids[:, pair],
                distance=np.linalg.norm(offsets[foot]), ground_mask=ground[:, pair], floor=floor)
            maximum_calibration = max(maximum_calibration, float(np.max(
                np.linalg.norm(calibrated[:, 0] - anchors[:, ankle], axis=1))))
            anchors[:, pair] = calibrated
            continue
        maximum_calibration = max(maximum_calibration, float(np.max(
            np.linalg.norm((proposed-anchors[:,ankle])[active],axis=-1),initial=0.)))
        anchors[active,ankle] = proposed[active]

    # Independent ankle/toe medians can change their pair's pitch even when
    # each source row preserves the calibrated shoe orientation. Rebuild only
    # source-clock-mapped full-sole pins from the shared material calibration.
    patch = evidence.get('footPatchEvidence') or {}
    state_indices = evidence.get('_fitFrameStateIndices')
    fit_patch_states = fit_frame_foot_patch_states_by_side(evidence, len(points))
    if state_indices is None:
        # Clockless legacy evidence has one unambiguous mapping only when its
        # native rows and fit rows have identical length. Route that case
        # through the shared mapper; timestamped evidence stays unresolved
        # unless motion_space_support_evidence attached its exact clock map.
        from .contact_constraints import mapped_foot_patch_state_indices
        state_indices = mapped_foot_patch_state_indices(
            evidence, [None] * len(points), len(points))
    if patch.get('available') is True and state_indices is not None:
        try:
            state_indices = np.asarray(state_indices)
        except (TypeError, ValueError, OverflowError):
            state_indices = np.empty(0, dtype=int)
        if state_indices.dtype.kind not in {'i', 'u'}:
            state_indices = np.empty(0, dtype=int)
        pitches = (rest_pitches or evidence.get('materialFootRestPitchRadians')
                   or evidence.get('footRestPitchRadians') or {})
        if state_indices.shape == (len(points),):
            patch_feet = patch.get('feet') or {}
            for side in ('left', 'right'):
                foot_track = patch_feet.get(side) or {}
                states = foot_track.get('states') if isinstance(foot_track, dict) else None
                if not isinstance(states, list) or side not in pitches:
                    continue
                try:
                    pitch = float(pitches[side])
                    bone_length = float(np.linalg.norm(offsets[names.index(f'{side}_foot')]))
                except (TypeError, ValueError, OverflowError, IndexError):
                    continue
                if not np.isfinite(pitch) or not np.isfinite(bone_length) or bone_length <= 1e-8:
                    continue
                aligned_states = fit_patch_states.get(side)
                if aligned_states is not None:
                    mapped_full_sole = np.asarray([
                        state == 'full_sole' for state in aligned_states
                    ], dtype=bool)
                else:
                    mapped_full_sole = np.asarray([
                        0 <= index < len(states)
                        and str(states[index]).casefold() == 'full_sole'
                        for index in state_indices
                    ], dtype=bool)
                ankle, foot = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
                # The foot pin plus the observed full-sole state own this
                # calibration; the ankle target is derived from material pitch.
                active = (pinned[:, foot] & mapped_full_sole
                          & (state_indices >= 0) & (state_indices < len(states)))
                if not np.any(active):
                    continue
                horizontal = anchors[:, foot, :][:, (0, 2)] - anchors[:, ankle, :][:, (0, 2)]
                horizontal_length = np.linalg.norm(horizontal, axis=1)
                active &= np.isfinite(horizontal_length) & (horizontal_length > 1e-8)
                if not np.any(active):
                    continue
                target_vector = np.zeros_like(horizontal)
                target_vector[active] = (horizontal[active] / horizontal_length[active, None]
                                         * (bone_length * np.cos(pitch)))
                ankle_target = anchors[:, foot].copy()
                ankle_target[:, 0] -= target_vector[:, 0]
                ankle_target[:, 2] -= target_vector[:, 1]
                ankle_target[:, 1] -= bone_length * np.sin(pitch)
                maximum_calibration = max(maximum_calibration, float(np.max(
                    np.linalg.norm(ankle_target[active] - anchors[active, ankle], axis=1),
                    initial=0.)))
                anchors[active, ankle] = ankle_target[active]
    # A held ankle can outlast a full-sole patch (the toe may become hidden).
    # Calibrating only the paired rows would split that same observed point
    # into two heights, then a second target construction would median them.
    from .contact_constraints import is_stationary_contact
    for side in ('left', 'right'):
        ankle, foot = names.index(side + '_ankle'), names.index(side + '_foot')
        for contact in motion_support_contacts(evidence):
            if contact.get('jointName') != side + '_ankle' or not is_stationary_contact(contact):
                continue
            first, last = contact_frame_bounds(contact, len(points))
            owned = np.zeros(len(points), dtype=bool)
            owned[first:last + 1] = pinned[first:last + 1, ankle]
            edges = np.diff(np.r_[False, owned, False].astype(int))
            for start, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
                paired = pinned[start:stop, foot]
                if not np.any(paired):
                    continue
                identities = {value for value in anchor_ids[start:stop, ankle] if value is not None}
                if len(identities) > 1:
                    continue  # Distinct observed anchor epochs are not one point.
                calibrated = anchors[start:stop, ankle][paired]
                anchor = np.median(calibrated, axis=0)
                if np.max(np.linalg.norm(calibrated - anchor, axis=-1)) > RIG_NUMERICAL_CONSISTENCY_METERS:
                    raise InfeasibleContactCorrection('One stationary ankle interval has conflicting calibrated anchors')
                maximum_calibration = max(maximum_calibration, float(np.max(
                    np.linalg.norm(anchors[start:stop, ankle] - anchor, axis=-1))))
                anchors[start:stop, ankle] = anchor
    # A retained native full-sole material point owns its floor height even
    # when its foot-joint pin has been suppressed. The source ankle's 3D
    # reconstruction may use a different vertical gauge and lie below that
    # plane; derive its position from that material point rather than pinning
    # the ankle through the floor. Never use world tracks in an unplaced frame.
    from .contact_interpolation import _native_pose_material_point
    for side, track, episode, rows in inferred_full_sole_ankle_episodes(
            names, pinned, native_tracks_in_fit_frame, evidence=evidence,
            floor=floor, stationary_positions=stationary_positions):
        ankle, foot = (names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
        target = np.asarray(episode['targetWorld'], dtype=float)
        if episode.get('soleNormalLocalMeters') is not None:
            calibrated = _inferred_flat_sole_ankle_target(
                np.median(anchors[rows, ankle], axis=0), episode,
                float(np.linalg.norm(offsets[foot])))
            if calibrated is not None:
                maximum_calibration = max(maximum_calibration, float(np.max(
                    np.linalg.norm(anchors[rows, ankle] - calibrated, axis=1))))
                anchors[rows, ankle] = calibrated
                continue
        if not all(anchors[i, ankle, 1] < floor for i in rows):
            continue
        material_targets = []
        for i in rows:
            material = _native_pose_material_point(
                reference[i, ankle], reference[i, foot], track['sideAxes'][i],
                episode, np.linalg.norm(offsets[foot]))
            material_targets.append(target - (material - reference[i, ankle]))
        calibrated = np.median(material_targets, axis=0)
        if np.isfinite(calibrated).all() and calibrated[1] >= floor:
            maximum_calibration = max(maximum_calibration, float(np.max(
                np.linalg.norm(anchors[rows, ankle] - calibrated, axis=1))))
            anchors[rows, ankle] = calibrated
    return anchors, maximum_calibration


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


def sample_native_phase_joint_motion(rig, cursors, *, wrap=False):
    """Uncorrected serialized FK positions and world linear/angular rates per key.

    This is the native phase track, not the validator's socket projection or
    post-FK contact solve. Keep the corresponding correction rows independent.
    """
    if 'materialPhaseTrack' not in rig:
        raise ValueError('native phase joint motion requires a material phase track')
    pose, velocity = sample_rig_coordinates(rig, cursors, wrap=wrap, with_velocity=True)
    return _decode_rig_coordinate_motion(rig, pose, velocity)


def _decode_rig_coordinate_motion(rig, pose, velocity):
    slots = len(rig['rotationJointNames'])
    rotations = Rotation.from_rotvec(pose[:, 3:].reshape(-1, 3)).as_matrix()
    rotations = rotations.reshape(len(pose), slots, 3, 3)
    return _decode_rig_matrices(rig, pose[:, :3], rotations, velocity=velocity)


def sample_rig_coordinates(rig, cursors, *, wrap=False, with_velocity=False):
    """Interpolate stored coordinates before enforcing the playback socket guard."""
    from .render_geometry import geometry_dependency_value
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
        from .material_phase_playback import sample_phase_track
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
    from .rig_interpolation import INTERPOLATION, LEGACY_INTERPOLATION, hermite_samples
    if rig.get('interpolation') in (INTERPOLATION, LEGACY_INTERPOLATION):
        smooth_limiter = rig.get('interpolation') == INTERPOLATION
        interpolated = hermite_samples(quaternions, first, last, alpha, wrap=wrap, quaternion=True,
                                       smooth_limiter=smooth_limiter, with_velocity=with_velocity)
        roots = hermite_samples(values[:, :3], first, last, alpha, wrap=wrap,
                                smooth_limiter=smooth_limiter, with_velocity=with_velocity)
        if with_velocity:
            from .material_phase_playback import _quat_spatial_velocity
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


def sample_rig_pose_coordinates(rig, cursors, *, wrap=False):
    """The actual interpolated FK coordinates, including the socket clamp."""
    coordinates = sample_rig_coordinates(rig, cursors, wrap=wrap)
    # Keyframe socket projection does not preserve the collar plane under
    # rotation interpolation. Re-apply the same analytic clamp on samples so
    # residual, export, and playback validate one consistent neck attachment.
    from .controlled_motion import ANATOMY_FIT_MARGIN, project_neck_attachment_values
    from .physical_validation import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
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
    from .controlled_motion import align_vectors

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


def sample_contact_reach_margins(rig, cursors, *, wrap=False):
    """Signed pre-repair reach distances and coverage of native unprotected IK.

    Use the same socket-projected FK, material interpolation and contact target
    as playback. Uncovered rows (keys, release, protected chains) are not a
    reach certificate and must retain their normal production checks.
    """
    from .contact_interpolation import _sample_native_material_contact_tracks

    cursors = np.asarray(cursors, dtype=float)
    if (rig.get('contactFootTracks') or {}).get('version') != 2:
        return (np.zeros((len(cursors), 2, 2)),
                np.zeros((len(cursors), 2), dtype=bool))
    coordinates = sample_rig_pose_coordinates(rig, cursors, wrap=wrap)
    return _sample_native_material_contact_tracks(
        rig, cursors, decode_rig(rig, coordinates), wrap=wrap, preserve_keys=True,
        native_foot_geometry=rig.get('_nativeFootGeometryForSampling'),
        foot_scale=rig.get('_nativeFootScaleForSampling'),
        measure_unprotected_reach=True, signed_reach_margins=True,
        sampled_coordinates=coordinates)


def sample_rig(rig, cursors, *, wrap=False, native_foot_geometry=None, foot_scale=None,
               return_side_axes=False, _contact_reach_out=None):
    coordinates = sample_rig_pose_coordinates(rig, cursors, wrap=wrap)
    points = decode_rig(rig, coordinates)
    from .contact_interpolation import sample_contact_foot_tracks
    if native_foot_geometry is None:
        native_foot_geometry = rig.get('_nativeFootGeometryForSampling')
    if foot_scale is None:
        foot_scale = rig.get('_nativeFootScaleForSampling')
    return sample_contact_foot_tracks(
        rig, cursors, points, wrap=wrap,
        native_foot_geometry=native_foot_geometry, foot_scale=foot_scale,
        sampled_coordinates=coordinates if 'materialPhaseTrack' in rig else None,
        return_side_axes=return_side_axes, _contact_reach_out=_contact_reach_out)


def final_pose_contract_state(rig, coordinates, contract, *, cyclic=False,
                              contact_foot_tracks=None,
                              subframe_cursors=None,
                              keyframe_points=None,
                              keyframe_side_axes=None,
                              subframe_points=None,
                              subframe_side_axes=None):
    """One production final-pose evaluation state for a height contract.

    Keys and qualified quarter subframes are sampled through ``sample_rig``
    (socket projection plus contact-foot IK) and one keyframe-derived scalar
    per episode is measured on the final keyframes.  Objective, playback
    helper, capture roundtrip and the focused agreement regression must all
    consume this function so no consumer silently re-centers a sample subset.
    """
    coords = np.asarray(coordinates, dtype=float)
    count = len(coords)
    if count < 1:
        raise ValueError('final pose contract state requires at least one frame')
    sampling = {**rig, 'coordinates': coords}
    if contact_foot_tracks is not None:
        sampling['contactFootTracks'] = contact_foot_tracks
    elif sampling.get('contactFootTracks') is None:
        sampling.pop('contactFootTracks', None)
    if keyframe_points is None or keyframe_side_axes is None:
        key_points, sampled_key_axes = sample_rig(
            sampling, np.arange(count, dtype=float), wrap=cyclic,
            return_side_axes=True)
        if keyframe_points is None:
            keyframe_points = key_points
        if keyframe_side_axes is None:
            keyframe_side_axes = sampled_key_axes
    if subframe_cursors is None:
        interval_count = count if cyclic else count - 1
        subframe_cursors = (np.arange(interval_count)[:, None]
                            + np.array([.25, .5, .75])).ravel()
    subframe_cursors = np.asarray(subframe_cursors, dtype=float).reshape(-1)
    if subframe_points is None or subframe_side_axes is None:
        sampled_sub_points, sampled_sub_axes = sample_rig(
            sampling, subframe_cursors, wrap=cyclic, return_side_axes=True)
        if subframe_points is None:
            subframe_points = sampled_sub_points
        if subframe_side_axes is None:
            subframe_side_axes = sampled_sub_axes
    heights = height_only_contract_heights(keyframe_points, contract)
    relative = np.asarray(contract.get('relativeMask'), dtype=bool)
    episode_index = np.asarray(contract.get('episodeIndex'), dtype=int)
    first = np.floor(subframe_cursors).astype(int)
    last = ((first + 1) % count if cyclic
            else np.minimum(first + 1, count - 1))
    return {
        'keyframePoints': np.asarray(keyframe_points, dtype=float),
        'keyframeSideAxes': keyframe_side_axes,
        'subframePoints': np.asarray(subframe_points, dtype=float),
        'subframeSideAxes': subframe_side_axes,
        'subframeCursors': subframe_cursors,
        'heights': heights,
        'firstFrames': first,
        'lastFrames': last,
        'subframeEpisodeIds': episode_index[first],
        'subframeRelativeActive': (
            relative[first] & relative[last]
            & (episode_index[first] == episode_index[last])
            & (episode_index[first] >= 0)),
        'sampling': 'production_sample_rig',
        'keyframeScalar': 'episode_mean_of_final_pose_keys',
    }


def native_material_sampling_payload(rig):
    """Legacy artifacts retain their original serialized material baseline."""
    return rig.get('_nativeMaterialPayloadForSampling')


def _native_sampling_rig(payload):
    """Attach top-level geometry authority only to this ephemeral sampling view."""
    rig = payload['fixedRig']
    if 'materialFrames' in rig:
        from .native_material_frames import validate_material_frames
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
    from .foot_geometry import foot_scale_from_pose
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


def unanchored_floor_clearance_lift(rig, floor, pinned, *, cyclic, subdivisions=4):
    """A constant placement correction cannot change motion or break a loop seam."""
    if floor is None or np.any(pinned):
        return 0.0
    count = len(rig['coordinates'])
    cursors = np.arange(count * subdivisions if cyclic else (count - 1) * subdivisions + 1) / subdivisions
    points = sample_rig(rig, cursors, wrap=cyclic)
    return max(0.0, float(floor) - float(points[:, :, 1].min()))


def free_joint_floor_clearance_lift(rig, floor, pinned, *, cyclic, subdivisions=4):
    """Raise only the unsupported interpolated path above the floor.

    Planted contacts keep their anchors; a constant root lift is recovered by
    a later freeze-root plant projection so stance does not float away.
    """
    if floor is None:
        return 0.0
    if not np.any(pinned):
        return unanchored_floor_clearance_lift(rig, floor, pinned, cyclic=cyclic, subdivisions=subdivisions)
    count = len(rig['coordinates'])
    cursors = np.arange(count * subdivisions if cyclic else (count - 1) * subdivisions + 1) / subdivisions
    points = sample_rig(rig, cursors, wrap=cyclic)
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int) % count
    planted = pinned[first] & pinned[last]
    heights = np.asarray(points[:, :, 1], dtype=float)
    heights[planted] = np.inf
    lowest = float(np.min(heights))
    if not np.isfinite(lowest):
        return 0.0
    return max(0.0, float(floor) - lowest)


def native_active_contact_ownership(tracks, *, count, cursors=None, cyclic=False, subdivisions=4):
    """Per-foot cursor ownership from the active native material contact tracks.

    A native side track that is active at a cursor binds that shoe's material to
    a physical support target. The shoe is anchored geometry, not free flight, so
    a rig-wide floor lift must not use its vertices to justify a global
    translation. Ownership is the union of the two frames enclosing each cursor,
    matching how interpolated playback reaches the measured samples.
    """
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return {}
    if cursors is None:
        cursors = np.arange(count * subdivisions if cyclic else (count - 1) * subdivisions + 1) / subdivisions
    first = np.floor(np.asarray(cursors, dtype=float)).astype(int)
    last = np.ceil(np.asarray(cursors, dtype=float)).astype(int) % count
    ownership = {}
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            continue
        active = np.asarray(track.get('active'), dtype=bool)
        if active.shape != (count,) or not active.any():
            continue
        ownership[side] = active[first] | active[last]
    return ownership


def _free_material_sampling_rig(rig, owned, cursors):
    """Ephemeral sampling view that drops contact samples the free-foot measure discards.

    The free outsole measure only scores cursors a side does not own; those owned
    cursors are excluded from the result, so the sampler must not run their
    contact IK. A cursor is contact-corrected only when one of its enclosing
    frames is active, and those are exactly the cursors ``owned`` marks, so
    deactivating an owned side leaves every free cursor unchanged. Mirrored-leg
    playback can still use an owned side as the unilateral driver of the free
    contralateral chain, so such a driver keeps its samples.
    """
    tracks = rig.get('contactFootTracks')
    if not isinstance(tracks, dict) or tracks.get('version') != 2 or not owned:
        return rig
    execution = rig.get('_canonicalExecutionForSampling') or {}
    empty = np.zeros(len(np.asarray(cursors).reshape(-1)), dtype=bool)
    left = empty if owned.get('left') is None else np.asarray(owned['left'], dtype=bool)
    right = empty if owned.get('right') is None else np.asarray(owned['right'], dtype=bool)
    drivers = set()
    if execution.get('legs') == 'mirrored':
        if np.any(left & ~right):
            drivers.add('left')
        if np.any(right & ~left):
            drivers.add('right')
    masked = dict(tracks)
    for side in ('left', 'right'):
        track = masked.get(side)
        if track is None or side not in owned or side in drivers:
            continue
        masked[side] = {
            **track,
            'active': [False] * len(track['active']),
            'anchorIds': [None] * len(track['anchorIds']),
            'episodes': [],
        }
    return {**rig, 'contactFootTracks': masked}


def free_material_floor_clearance_lift(payload, pinned, *, cyclic, subdivisions=4):
    """Measure outsole clearance on dense playback, excluding verified plants."""
    floor = payload.get('renderFloorY')
    pitches = payload.get('footRestPitchRadians') or {}
    if floor is None:
        return 0.0

    from .foot_geometry import _sample_material_foot_geometry, foot_scale_from_pose, shoe_vertices
    from .contact_constraints import (
        contact_frame_bounds, motion_space_support_evidence, motion_support_contacts,
        observed_ground_contact_mask,
    )

    rig = _native_sampling_rig(payload)
    frames, names = payload['frames'], payload['jointNames']
    count = len(frames)
    pinned = np.asarray(pinned, dtype=bool)
    if pinned.shape != (count, len(names)):
        raise ValueError('pinned mask must match playback frame and joint counts')
    cursors = np.arange(count * subdivisions if cyclic else (count - 1) * subdivisions + 1) / subdivisions
    owned = native_active_contact_ownership(
        (payload.get('fixedRig') or {}).get('contactFootTracks'),
        count=count, cursors=cursors, cyclic=cyclic)
    points, side_axes = sample_rig(
        _free_material_sampling_rig(rig, owned, cursors), cursors, wrap=cyclic,
        return_side_axes=True)
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int) % count
    evidence = motion_space_support_evidence(payload)
    ground = observed_ground_contact_mask(evidence, names, count)
    full_sole = np.zeros_like(ground)
    for contact in motion_support_contacts(evidence):
        if contact.get('contactState') == 'full_sole' and contact.get('jointName') in names:
            start, end = contact_frame_bounds(contact, count)
            joint = str(contact['jointName'])
            joints = [joint]
            if joint.endswith(('_ankle', '_foot')):
                side = joint.split('_', 1)[0]
                joints = [f'{side}_ankle', f'{side}_foot']
            for name in joints:
                if name in names:
                    full_sole[start:end + 1, names.index(name)] = True

    axes = _sample_material_foot_geometry(
        payload, cursors, points, side_axes_override=side_axes)
    scale = foot_scale_from_pose(
        np.asarray([frames[0]['joints'][name] for name in names]), names)
    maximum_lift = 0.0
    for side in ('left', 'right'):
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or toe_name not in names:
            continue
        pitch = float(pitches[side]) if side in pitches else None
        ankle, toe = names.index(ankle_name), names.index(toe_name)
        planted = (pinned[first, toe] & pinned[last, toe]
                   & full_sole[first, toe] & full_sole[last, toe]
                   & ground[first, toe] & ground[last, toe])
        free = ~planted
        side_owned = owned.get(side)
        if side_owned is not None:
            free &= ~side_owned
        if not np.any(free):
            continue
        vertices = shoe_vertices(
            points[:, ankle], points[:, toe], axes[side]['lateral'], pitch, scale,
            orientation=axes[side].get('orientation'),
            native_geometry=axes[side].get('nativeGeometry'))
        minimum = float(vertices[free, :, 1].min())
        maximum_lift = max(maximum_lift, float(floor) - minimum)
    return max(0.0, maximum_lift)


def mirrored_arm_policy_evidence(payload, points=None):
    """Check explicit symmetry on the native path at fixed-rig numerical precision."""
    if (payload.get('canonicalExecution') or {}).get('arms') != 'mirrored':
        return {'required': False, 'passed': True}
    try:
        rig = _native_sampling_rig(payload)
        names = rig['jointNames']
        if points is None:
            count = len(rig['coordinates'])
            cyclic = bool((payload.get('loop') or {}).get('enabled'))
            cursors = np.arange(count * 4 if cyclic else (count - 1) * 4 + 1) / 4
            points = sample_rig(rig, cursors, wrap=cyclic)
        from .controlled_motion import canonical_bilateral_reference
        arm_indices = [names.index(side + '_' + part) for side in ('left', 'right')
                       for part in ('shoulder', 'elbow', 'wrist', 'hand')]
        canonical = canonical_bilateral_reference(points, names, {'arms': 'mirrored'})
        residual = float(np.max(np.linalg.norm((canonical - points)[:, arm_indices], axis=-1)))
    except (KeyError, ValueError, TypeError, IndexError):
        return {'required': True, 'passed': False, 'reason': 'native_mirrored_arm_geometry_unavailable'}
    return {'required': True, 'passed': bool(np.isfinite(residual)
                                           and residual <= RIG_NUMERICAL_CONSISTENCY_METERS),
            'maximumNativeResidualMeters': residual,
            'numericalConsistencyToleranceMeters': RIG_NUMERICAL_CONSISTENCY_METERS}


def canonical_pose_margins(points, names, execution, *, vectors_out=None):
    """Signed dense-pose margins used by canonical playback admission."""
    from .controlled_motion import KEYFRAME_CONTACT_LIMIT_METERS, canonical_bilateral_reference

    points = np.asarray(points, dtype=float)
    reference = canonical_bilateral_reference(points, names, execution)
    vectors = reference - points
    if vectors_out is not None:
        vectors_out.append(vectors)
    return KEYFRAME_CONTACT_LIMIT_METERS - np.linalg.norm(vectors, axis=-1)


def canonical_execution_policy_evidence(payload, points=None, *,
                                        sample_positions=None, side_axes=None,
                                        dense_margins_out=None, dense_vectors_out=None):
    """Verify declared canonical pose and stance targets on dense native samples."""
    if payload.get('canonicalExecutionIntentProblem'):
        return {'required': True, 'passed': False,
                'reason': payload['canonicalExecutionIntentProblem']}
    execution = payload.get('canonicalExecution')
    if execution is None:
        execution = {}
    if not isinstance(execution, dict):
        return {'required': True, 'passed': False,
                'reason': 'canonical_execution_policy_unavailable'}

    allowed = {
        'arms': {'mirrored', 'unconstrained'},
        'legs': {'mirrored', 'unconstrained'},
        'torso': {'sagittal', 'support_aligned', 'unconstrained'},
        'head': {'unconstrained'},
    }
    pose_execution = {}
    for group, valid_modes in allowed.items():
        mode = execution.get(group)
        if mode is None:
            continue
        if mode not in valid_modes:
            return {'required': True, 'passed': False,
                    'reason': 'canonical_execution_mode_invalid', 'group': group}
        pose_execution[group] = mode
    pose_required = any(mode != 'unconstrained' for mode in pose_execution.values())
    stance_mode = execution.get('stance')
    stance_required = stance_mode == 'stationary_bilateral'
    if stance_mode not in (None, 'unconstrained', 'stationary_bilateral'):
        return {'required': True, 'passed': False,
                'reason': 'canonical_stance_mode_invalid'}
    required = pose_required or stance_required
    if not required:
        return {'required': False, 'passed': True}

    pose_report = {'required': pose_required, 'passed': True}
    stance_report = {'required': stance_required, 'passed': True}
    names = list(payload.get('jointNames') or (payload.get('fixedRig') or {}).get('jointNames') or [])
    samples = None
    playback_positions = None
    playback_side_axes = side_axes
    if pose_required or stance_required:
        try:
            if points is None:
                rig = _native_sampling_rig(payload)
                count = len(rig['coordinates'])
                cyclic = bool((payload.get('loop') or {}).get('enabled'))
                playback_positions = np.arange(
                    count * 4 if cyclic else (count - 1) * 4 + 1) / 4
                if (rig.get('contactFootTracks') or {}).get('version') == 2:
                    samples, playback_side_axes = sample_rig(
                        rig, playback_positions, wrap=cyclic, return_side_axes=True)
                else:
                    samples = sample_rig(rig, playback_positions, wrap=cyclic)
            else:
                samples = np.asarray(points, dtype=float)
                if sample_positions is not None:
                    playback_positions = np.asarray(sample_positions, dtype=float).reshape(-1)
                elif len(samples) == len(payload.get('frames') or []):
                    playback_positions = np.arange(len(samples), dtype=float)
                native_tracks = (payload.get('fixedRig') or {}).get('contactFootTracks')
                if (playback_side_axes is None and playback_positions is not None
                        and isinstance(native_tracks, dict)
                        and native_tracks.get('version') == 2):
                    rig = _native_sampling_rig(payload)
                    _, playback_side_axes = sample_rig(
                        rig, playback_positions,
                        wrap=bool((payload.get('loop') or {}).get('enabled')),
                        return_side_axes=True)
            if (not names or samples.ndim != 3 or samples.shape[1:] != (len(names), 3)
                    or not np.isfinite(samples).all()):
                raise ValueError('dense canonical samples are missing or invalid')
        except (KeyError, TypeError, ValueError, IndexError):
            return {'required': True, 'passed': False,
                    'reason': 'canonical_execution_geometry_unavailable',
                    'posePolicy': {'required': pose_required, 'passed': not pose_required},
                    'stationaryBilateralStance': {'required': stance_required,
                                                  'passed': not stance_required}}

    if pose_required:
        try:
            from .controlled_motion import KEYFRAME_CONTACT_LIMIT_METERS
            margins = canonical_pose_margins(samples, names, pose_execution)
            residual = KEYFRAME_CONTACT_LIMIT_METERS - margins
            if dense_margins_out is not None:
                if not isinstance(dense_margins_out, dict):
                    raise ValueError('canonical pose margins output must be a mapping')
                for index, name in enumerate(names):
                    dense_margins_out[f'canonicalPose:{name}'] = margins[:, index]
            per_joint = {name: float(np.max(residual[:, index]))
                         for index, name in enumerate(names)}
            maximum = max(per_joint.values(), default=float('inf'))
            pose_report = {
                'required': True,
                'passed': bool(np.isfinite(maximum)
                               and maximum <= KEYFRAME_CONTACT_LIMIT_METERS),
                'modes': pose_execution,
                'checkedJoints': names,
                'perJointMaximumResidualMeters': per_joint,
                'maximumResidualMeters': maximum,
                'toleranceMeters': KEYFRAME_CONTACT_LIMIT_METERS,
            }
        except (KeyError, ValueError, TypeError, IndexError, FloatingPointError):
            pose_report = {'required': True, 'passed': False,
                           'reason': 'canonical_execution_geometry_unavailable',
                           'modes': pose_execution}

    if stance_required:
        # The compatibility classifier is owned by source-contact policy. It
        # may allow estimates when source observations are unknown, but it must
        # veto known incompatible ground/airborne evidence.
        support_evidence = None
        count = len(payload.get('frames') or [])
        try:
            from .sequence_stabilization import (
                canonical_stance_compatibility, fit_contact_mask, model_intent_planar_mask)
            from .contact_constraints import motion_space_support_evidence
            if count < 2:
                raise ValueError('stationary stance requires two native frames')
            support_evidence = motion_space_support_evidence(payload)
            compatibility = canonical_stance_compatibility(
                payload, names=names, count=count, support_evidence=support_evidence)
            fit_mask = fit_contact_mask(
                payload, names=names, count=count, support_evidence=support_evidence)
        except (ImportError, TypeError, ValueError, KeyError, AttributeError):
            compatibility, fit_mask = None, None
        compatibility_passed = (compatibility is True or
                                isinstance(compatibility, dict)
                                and compatibility.get('passed') is True)
        toe_checks = {}
        try:
            from .controlled_motion import KEYFRAME_CONTACT_LIMIT_METERS
            if len(samples) < 2:
                raise ValueError('stationary stance requires at least two samples')
            frames = payload.get('frames') or []
            fixed_rig = payload.get('fixedRig') or {}
            native_tracks = fixed_rig.get('contactFootTracks')
            planar_intent = model_intent_planar_mask(
                payload, names, count, native_tracks, support_evidence=support_evidence)
            native_track_present = (
                isinstance(native_tracks, dict) and native_tracks.get('version') == 2)
            material_forefeet = None
            native_observed_frames = {}
            native_stationary_frames = {}
            if native_track_present:
                if (playback_positions is None
                        or len(playback_positions) != len(samples)):
                    raise ValueError('native material stance sample clock is unavailable')
                from .native_foot_geometry import validated_native_foot_geometry
                if validated_native_foot_geometry(payload.get('nativeFootGeometry')) is None:
                    raise ValueError('native material stance geometry is unavailable')
                from .foot_geometry import _sample_material_foot_geometry
                material_geometry = _sample_material_foot_geometry(
                    payload, playback_positions, samples,
                    side_axes_override=playback_side_axes)
                from .foot_geometry import foot_scale_from_pose, shoe_vertices
                from .material_region_support import shoe_triangles
                from .body_surface_geometry import evaluate_contact_patch
                native_geometry = validated_native_foot_geometry(
                    payload.get('nativeFootGeometry'))
                if native_geometry is None:
                    raise ValueError('native material stance geometry is unavailable')
                frame_points = np.asarray([
                    [frame['joints'][name] for name in names] for frame in frames
                ], dtype=float)
                scale = float(foot_scale_from_pose(frame_points[0], names))
                if not np.isfinite(scale) or scale <= 0.:
                    raise ValueError('native material stance scale is unavailable')
                scale_count = len(frames)
                first = np.floor(playback_positions).astype(int)
                wrap = bool((payload.get('loop') or {}).get('enabled'))
                last = (first + 1) % scale_count if wrap else np.minimum(first + 1, scale_count - 1)
                first = np.mod(first, scale_count) if wrap else np.clip(first, 0, scale_count - 1)
                # A key belongs to its own episode. At a fractional transition
                # only a proven common material pivot can bridge the two labels.
                last = np.where(playback_positions == np.floor(playback_positions), first, last)
                from .contact_interpolation import _native_episode_by_frame, _same_native_material_geometry
                triangles = shoe_triangles()
                material_forefeet = {}
                for side in ('left', 'right'):
                    values = material_geometry.get(side)
                    if values is None:
                        raise ValueError('native material stance is missing a side')
                    ankle_i, toe_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
                    pitches = payload.get('footRestPitchRadians') or {}
                    shoes = shoe_vertices(
                        samples[:, ankle_i], samples[:, toe_i], values['lateral'],
                        float(pitches[side]) if side in pitches else None,
                        scale, orientation=values.get('orientation'),
                        native_geometry=values.get('nativeGeometry'))
                    # A free inferred foot uses the actual rendered forefoot
                    # sole patch, not the skin marker or toe-joint pivot.
                    pivots = np.mean(
                        shoes[:, NATIVE_SHOE_SOLE_RING_VERTICES[-2:]], axis=1)
                    track = native_tracks.get(side) or {}
                    active = np.asarray(track.get('active', ()), dtype=bool)
                    anchor_ids = track.get('anchorIds')
                    if active.shape != (scale_count,):
                        raise ValueError(f'{side} native stance active mask is invalid')
                    if not isinstance(anchor_ids, (list, tuple)) or len(anchor_ids) != scale_count:
                        raise ValueError(f'{side} native stance anchor ids are invalid')
                    active_sample = active[first] & active[last]
                    same_anchor = np.asarray([
                        anchor_ids[a] == anchor_ids[b]
                        for a, b in zip(first, last)
                    ], dtype=bool)
                    active_sample &= same_anchor
                    observed = np.zeros(len(samples), dtype=bool)
                    episode_covered = np.zeros(len(samples), dtype=bool)
                    owners = _native_episode_by_frame(track)
                    for episode in track.get('episodes') or []:
                        start, end = int(episode['startFrame']), int(episode['endFrame'])
                        next_frame = (end + 1) % scale_count
                        following = owners.get(next_frame)
                        same_pivot = (following is not None
                                      and _same_native_material_geometry(episode, following, ignore_role=True)
                                      and np.allclose(episode['targetWorld'], following['targetWorld'],
                                                      atol=1e-6, rtol=0.))
                        within = ((last >= start) & (last <= end)) | (same_pivot & (last == next_frame))
                        rows = (active_sample & (first >= start) & (first <= end) & within
                                & np.asarray([
                                    anchor_ids[a] == episode.get('anchorId')
                                    and anchor_ids[b] == episode.get('anchorId')
                                    for a, b in zip(first, last)
                                ], dtype=bool))
                        selected = np.flatnonzero(rows)
                        if not len(selected):
                            continue
                        mode = episode.get('mode')
                        if mode == 'verticalOnly':
                            # A vertical-only episode still supplies a valid
                            # native forefoot surface pivot. Keep its changing
                            # pitch in the sampled shoe geometry; do not treat
                            # the skin/toe joint as the floor contact.
                            episode_covered[selected] = True
                            continue
                        if mode != 'stationary':
                            raise ValueError(f'{side} native stance episode mode is invalid')
                        primitive = str(episode['primitiveId'])
                        bary_point = evaluate_contact_patch(
                            {primitive: {'vertices': shoes[selected], 'triangles': triangles}},
                            {'primitiveId': primitive, 'points': [{
                                'triangleIndex': int(episode['triangleIndex']),
                                'barycentric': list(episode['barycentric']),
                            }]})[:, 0]
                        if (bary_point.shape != (len(selected), 3)
                                or not np.isfinite(bary_point).all()):
                            raise ValueError(f'{side} native stance episode point is invalid')
                        pivots[selected] = bary_point
                        native_stationary_frames[side] = True
                        if not str(episode['anchorId']).startswith('inferred-'):
                            observed[selected] = True
                        episode_covered[selected] = True
                    if (np.any(active_sample) and not np.all(episode_covered[active_sample])):
                        raise ValueError(f'{side} native stance episode coverage is incomplete')
                    if pivots.shape != (len(samples), 3) or not np.isfinite(pivots).all():
                        raise ValueError(f'{side} native material stance pivots are invalid')
                    material_forefeet[side] = pivots
                    native_observed_frames[side] = int(np.count_nonzero(observed))
            floor = payload.get('renderFloorY')
            if floor is None:
                if material_forefeet is not None:
                    floor = float(np.median(np.stack([
                        material_forefeet[side][:, 1] for side in ('left', 'right')
                    ])))
                    floor_authority = 'estimated_median_bilateral_material_forefoot_plane'
                else:
                    toe_names = [f'{side}_foot' for side in ('left', 'right')]
                    if any(name not in names for name in toe_names):
                        raise KeyError('both toe pivots are required to estimate the floor plane')
                    toe_indices = [names.index(name) for name in toe_names]
                    floor = float(np.median(samples[:, toe_indices, 1]))
                    floor_authority = 'estimated_median_bilateral_toe_plane'
            else:
                if (isinstance(floor, bool) or not isinstance(floor, (int, float))
                        or not np.isfinite(floor)):
                    raise ValueError('explicit renderFloorY must be finite')
                floor = float(floor)
                floor_authority = 'payload_renderFloorY'
            for side in ('left', 'right'):
                name = f'{side}_foot'
                if name not in names:
                    raise KeyError(name)
                pivot = (material_forefeet[side] if material_forefeet is not None
                         else samples[:, names.index(name)])
                split = bool(planar_intent[:, names.index(name)].any())
                drift_delta = pivot - pivot[0]
                drift = np.linalg.norm(drift_delta[:, [0, 2]] if split else drift_delta,
                                       axis=-1)
                planar_toe_drift = 0.
                if split:
                    toe = samples[:, names.index(name), :][:, [0, 2]]
                    planar_toe_drift = float(np.max(np.linalg.norm(toe - toe[0], axis=-1)))
                toe_floor_error = np.abs(pivot[:, 1] - float(floor))
                if dense_margins_out is not None:
                    dense_margins_out[f'canonicalStance:{side}:drift'] = KEYFRAME_CONTACT_LIMIT_METERS - drift
                    dense_margins_out[f'canonicalStance:{side}:floor'] = KEYFRAME_CONTACT_LIMIT_METERS - toe_floor_error
                    if split:
                        dense_margins_out[f'canonicalStance:{side}:planarToe'] = (
                            KEYFRAME_CONTACT_LIMIT_METERS
                            - np.linalg.norm(toe - toe[0], axis=-1))
                if dense_vectors_out is not None:
                    drift_vector = drift_delta.copy()
                    if split:
                        drift_vector[:, 1] = 0.
                    floor_vector = np.zeros_like(drift_delta)
                    floor_vector[:, 1] = pivot[:, 1] - float(floor)
                    dense_vectors_out[f'canonicalStance:{side}:drift'] = drift_vector
                    dense_vectors_out[f'canonicalStance:{side}:floor'] = floor_vector
                    if split:
                        toe_vector = np.zeros_like(drift_delta)
                        toe_vector[:, [0, 2]] = toe - toe[0]
                        dense_vectors_out[f'canonicalStance:{side}:planarToe'] = toe_vector
                observed_frames = native_observed_frames.get(side, 0)
                toe_checks[side] = {
                    'maximumDriftMeters': float(np.max(drift)),
                    'maximumModelPlanarDriftMeters': planar_toe_drift if split else None,
                    'maximumToeFloorErrorMeters': float(np.max(toe_floor_error)),
                    'toleranceMeters': KEYFRAME_CONTACT_LIMIT_METERS,
                    'pivotKind': (
                        'qualified_episode_material_point'
                        if native_stationary_frames.get(side)
                        else 'native_forefoot_sole_patch'
                        if native_track_present else 'legacy_toe_joint'),
                    'geometryAuthority': (
                        'source_native_contact_track' if observed_frames
                        else 'canonical_inferred_native_geometry'
                    ) if native_track_present else 'legacy_payload_geometry',
                    'observedTrackFrameCount': native_observed_frames.get(side, 0),
                    'passed': bool(np.max(drift) <= KEYFRAME_CONTACT_LIMIT_METERS
                                   and planar_toe_drift <= KEYFRAME_CONTACT_LIMIT_METERS
                                   and np.max(toe_floor_error) <= KEYFRAME_CONTACT_LIMIT_METERS),
                }
            fit_mask_valid = (isinstance(fit_mask, np.ndarray)
                              and fit_mask.shape == (count, len(names)))
            fit_toes_pinned = (fit_mask_valid and all(
                bool(np.all(fit_mask[:, names.index(f'{side}_foot')]))
                for side in ('left', 'right')))
            stance_passed = (compatibility_passed and fit_mask_valid
                             and fit_toes_pinned
                             and all(row['passed'] for row in toe_checks.values()))
            stance_report = {
                'required': True,
                'passed': bool(stance_passed),
                'compatibility': compatibility,
                'floorY': floor,
                'floorAuthority': floor_authority,
                'fitContactMaskAvailable': bool(fit_mask_valid),
                'bothToePivotsPinnedByFitPolicy': bool(fit_toes_pinned),
                'toePivots': toe_checks,
            }
        except (KeyError, ValueError, TypeError, IndexError, FloatingPointError):
            stance_report = {
                'required': True, 'passed': False,
                'reason': 'canonical_bilateral_stance_geometry_unavailable',
                'compatibility': compatibility,
                'fitContactMaskAvailable': False,
                'bothToePivotsPinnedByFitPolicy': False,
                'toePivots': toe_checks,
            }

    return {
        'required': True,
        'passed': bool(pose_report.get('passed') is True
                       and stance_report.get('passed') is True),
        'posePolicy': pose_report,
        'stationaryBilateralStance': stance_report,
    }


def _playback_loop_reference_tracks(payload, names):
    """Source/articulation reference tracks for the cyclic intra-clip gate.

    Playback evaluates two consecutive copies of the cycle, so the reference
    is repeated too and closed with the wrap sample (the cyclic value at
    ``2N/fps`` is the first exported frame again). The closing sample keeps
    the reference covering the whole evaluated span at every clip rate;
    without it, the coverage guard silently disabled source-relative
    classification at 24/25/45/50 fps and reintroduced the absolute-only
    false positives. Returns ``None`` when no distinct reference is available,
    which the gate then reports explicitly via ``referenceStatus``.
    """
    frames = payload.get('frames') or []
    if not frames or not names:
        return None
    from .physical_validation import source_articulation_reference_field
    field = source_articulation_reference_field(frames)
    if field == 'joints':
        return None
    if not all(all(name in (frame.get(field) or {}) for name in names)
               for frame in frames):
        return None
    reference = np.asarray([[frame[field][name] for name in names]
                            for frame in frames], dtype=float)
    if not np.isfinite(reference).all():
        return None
    doubled = np.concatenate((reference, reference, reference[:1]), axis=0)
    return {name: doubled[:, index].tolist() for index, name in enumerate(names)}


def _unreachable_playback(error, *, probe):
    return {
        'passed': False,
        'reason': 'contact_foot_ik_unreachable',
        'physicalReasons': ['contact_foot_ik_unreachable'],
        'contactFootIKUnreachable': {**error.evidence(), 'probe': probe},
        'validationStatusByCheck': {
            'rigSampling': 'failed',
            'contactReachability': 'failed',
            **dict.fromkeys((
                'contactAnchors', 'heelContact', 'floorClearance', 'anatomy',
                'physicalMotion', 'boneLengthVariation', 'velocityContinuity',
                'loopSeam', 'equipment', 'bodySupport', 'shoeOrientation',
            ), 'unverified'),
        },
    }


def _native_height_grid_coverage(stored, sampled, *, shifted):
    """Keep the stored witness mandatory; a shifted grid owns no knot rows."""
    stored_complete = (stored['available']
                       and stored['sampleCount'] == stored['expectedSampleCount'] > 0)
    if shifted and sampled['expectedSampleCount'] == 0:
        return bool(stored_complete and sampled['sampleCount'] == 0), 'no_owned_rows'
    sampled_complete = (sampled['available']
                        and sampled['sampleCount'] == sampled['expectedSampleCount'] > 0)
    return bool(stored_complete and sampled_complete), 'complete' if sampled_complete else 'missing'


def playback_joint_contact_binding(payload, rig, materialized_support):
    """Resolve the same contact mask and anchors used by dense playback."""
    names = rig['jointNames']
    count = len(rig['coordinates'])
    tracks = rig.get('contactFootTracks')
    pinned = contact_mask(payload, names, count, support_evidence=materialized_support)
    if pinned is None:
        return None, {'passed': False, 'reason': 'unrepresented_heel_contact'}
    if isinstance(tracks, dict) and tracks.get('version') == 2:
        from .contact_interpolation import suppress_native_foot_pins
        try:
            pinned = suppress_native_foot_pins(
                pinned, names, tracks, support_evidence=materialized_support)
        except ValueError as error:
            return None, {'passed': False, 'reason': 'native_foot_contact_track_invalid',
                          'nativeFootContactError': str(error)}
    source = np.asarray([[f.get('supportContactReferenceJoints', f.get('controlledSourceJoints', f['joints']))[n]
                          for n in names] for f in payload['frames']], dtype=float)
    placement = payload.get('scenePlacement', {})
    unplaced, floor = source, payload.get('renderFloorY')
    if placement.get('version') == 1:
        rotation = Rotation.from_rotvec(placement['rotationVector'])
        origin = np.asarray(placement['originAfterRotation'])
        unplaced = rotation.inv().apply((source + origin).reshape(-1, 3)).reshape(source.shape)
        floor = None if payload.get('renderFloorY') is None or placement.get('floorInferred') else float(payload['renderFloorY']) + float(origin[1])
    try:
        anchors, _ = rig_contact_targets(
            unplaced, names, pinned, rig['offsets'], evidence=materialized_support,
            floor=floor, rest_pitches=payload.get('footRestPitchRadians'),
            native_tracks_in_fit_frame=(tracks if placement.get('version') != 1 else None))
    except InfeasibleContactCorrection as error:
        return None, {'passed': False, 'reason': 'incompatible_stationary_contact_anchors',
                      'physicalReasons': ['incompatible_stationary_contact_anchors'],
                      'contactConstraintError': str(error)}
    if placement.get('version') == 1:
        anchors = rotation.apply(anchors.reshape(-1, 3)).reshape(source.shape) - origin
    return {'pinned': pinned, 'anchors': anchors, 'unplaced': unplaced, 'floor': floor,
            'anchorIds': stationary_contact_anchor_ids(materialized_support, names, count)}, None


def validate_rig_playback(payload, *, subdivisions=4, dense_margins_out=None,
                          sample_offset=0., temporal_margins_out=None, _prepared_hinge=None,
                          _sample_playback=None):
    """Validate playback on the nominal grid or a separate subframe holdout.

    The offset is measured in sample steps. A shifted holdout does not replace
    nominal admission: stored-knot checks still use the original knot clock.
    """
    if (not isinstance(subdivisions, (int, np.integer)) or subdivisions < 1
            or not np.isfinite(sample_offset) or not 0. <= sample_offset < 1.):
        raise ValueError('invalid playback sampling grid')
    dense_margins = {}
    sample = sample_rig if _sample_playback is None else _sample_playback
    rig=_native_sampling_rig(payload);names=rig['jointNames'];count=len(rig['coordinates']);fps=float(payload['fps'])
    phase = 'materialPhaseTrack' in rig or 'materialPhaseTrack' in (
        (payload.get('equipmentConstraints') or {}).get('sharedObject') or {})
    if phase:
        from .material_phase_playback import validate_rigid_object_phase, validate_source_binding
        try:
            validate_source_binding(payload)
        except (KeyError, TypeError, ValueError) as error:
            return {'passed': False, 'reason': 'invalid_material_phase_source', 'error': str(error)}
        try:
            validate_rigid_object_phase(payload)
        except (KeyError, TypeError, ValueError) as error:
            return {'passed': False, 'reason': 'invalid_material_phase_object', 'error': str(error)}
    from .body_support_observation import materialize_stationary_sole_support
    verified_sole_review_rows = []
    materialized_support = materialize_stationary_sole_support(
        payload, _verified_dense_review_rows_out=verified_sole_review_rows)
    contact_tracks = rig.get('contactFootTracks')
    if isinstance(contact_tracks, dict) and contact_tracks.get('version') == 2:
        from .contact_interpolation import suppress_native_foot_pins
        from .foot_geometry import foot_scale_from_pose
        from .native_foot_geometry import validated_native_foot_geometry
        materialized_support['_nativeFootMaterialTracks'] = contact_tracks
        materialized_support['_nativeFootScale'] = float(foot_scale_from_pose(
            np.asarray([payload['frames'][0]['joints'][name] for name in names], dtype=float), names))
        materialized_support['nativeFootGeometry'] = validated_native_foot_geometry(
            payload.get('nativeFootGeometry'))
    from .support_geometry import support_contact_readiness
    support_readiness = support_contact_readiness(payload, evidence=materialized_support)
    cyclic=bool((payload.get("loop") or {}).get("enabled"))
    sample_count = (count if cyclic else count - 1) * subdivisions
    cursors = (np.arange(sample_count + (not cyclic and sample_offset == 0.))
               + sample_offset) / subdivisions
    from .contact_interpolation import ContactFootIKUnreachable
    try:
        points, playback_side_axes = sample(
            rig, cursors, wrap=cyclic, return_side_axes=True)
        sampled_keys = (sample(rig, np.arange(count), wrap=cyclic)
                        if sample_offset else points[::subdivisions])
    except ContactFootIKUnreachable as error:
        return _unreachable_playback(error, probe='playback_grid')
    scale=body_scale(points,names)
    originals=np.asarray([[f['joints'][n] for n in names] for f in payload['frames']],dtype=float)
    sample_error=float(np.max(abs(sampled_keys-originals)))
    binding, binding_error = playback_joint_contact_binding(payload, rig, materialized_support)
    if binding_error is not None:
        return binding_error
    pinned, anchors = binding['pinned'], binding['anchors']
    unplaced, fitting_floor = binding['unplaced'], binding['floor']
    anchor_ids = binding['anchorIds']
    placement = payload.get('scenePlacement', {})
    if placement.get('version') == 1:
        rotation = Rotation.from_rotvec(placement['rotationVector'])
        origin = np.asarray(placement['originAfterRotation'])
    first=np.floor(cursors).astype(int);last=np.ceil(cursors).astype(int)%count
    active = interpolated_contact_mask(pinned, first, last, anchor_ids)
    contact_distances = np.linalg.norm(points-anchors[first], axis=-1)
    contact_error = float(np.max(contact_distances[active], initial=0.))
    for column, name in enumerate(names):
        if np.any(active[:, column]):
            dense_margins[f'contact:{name}'] = np.where(
                active[:, column],
                PLAYBACK_CONTACT_LIMIT_METERS - contact_distances[:, column], np.nan)
    frame_contact_error=float(np.max(np.linalg.norm((originals-anchors)[pinned],axis=-1),initial=0.))
    height_contract = height_only_contact_contract(
        unplaced, materialized_support, names, floor=fitting_floor,
        native_tracks=contact_tracks)
    vertical_mask = height_contract['absoluteMask'] | height_contract['relativeMask']
    absolute_mask = height_contract['absoluteMask']
    absolute_active = absolute_mask[first] & absolute_mask[last]
    absolute_errors = np.abs(points[:, :, 1] - anchors[first, :, 1])
    vertical_error_absolute = float(np.max(absolute_errors[absolute_active], initial=0.))
    frame_vertical_error_absolute = float(np.max(np.abs(
        originals[:, :, 1][absolute_mask] - anchors[:, :, 1][absolute_mask]
    ), initial=0.))
    # One shared nuisance height per proven ankle episode.  The scalar is
    # measured on the emitted keyframes and reused unchanged for every
    # qualified subframe, so common placement cancels and per-sample
    # re-centering cannot hide bobbing.
    relative_mask = height_contract['relativeMask']
    episode_index = np.asarray(height_contract['episodeIndex'], dtype=int)
    episode_heights = height_only_contract_heights(originals, height_contract)
    relative_active = ((relative_mask[first] & relative_mask[last])
                       & (episode_index[first] == episode_index[last])
                       & (episode_index[first] >= 0))
    vertical_error_relative = 0.
    if np.any(relative_active):
        episode_at_sample = episode_index[first]
        baseline = np.zeros_like(points[:, :, 1])
        for episode_id, height in episode_heights.items():
            baseline[episode_at_sample == episode_id] = height
        relative_errors = np.abs(points[:, :, 1] - baseline)
        vertical_error_relative = float(np.max(relative_errors[relative_active], initial=0.))
    else:
        relative_errors = np.zeros_like(absolute_errors)
    for label, mask, errors in (
            ('absolute', absolute_active, absolute_errors),
            ('relative', relative_active, relative_errors)):
        for column, name in enumerate(names):
            if mask[:, column].any():
                dense_margins[f'height_only:{label}:{name}'] = np.where(
                    mask[:, column], PLAYBACK_FLOOR_LIMIT_METERS - errors[:, column], np.nan)
    frame_vertical_error_relative = 0.
    if np.any(relative_mask):
        baseline = np.empty_like(originals[:, :, 1])
        for episode_id, height in episode_heights.items():
            baseline[episode_index == episode_id] = height
        frame_vertical_error_relative = float(np.max(np.abs(
            originals[:, :, 1][relative_mask] - baseline[relative_mask]),
            initial=0.))
    vertical_error = max(vertical_error_absolute, vertical_error_relative)
    frame_vertical_error = max(
        frame_vertical_error_absolute, frame_vertical_error_relative)
    from .heel_contacts import heel_contact_tracks
    from .heel_contacts import resolved_foot_side_axes
    heel_side_axes = resolved_foot_side_axes(unplaced, names)
    key_material_axes = None
    if 'materialFrames' in rig:
        from .native_material_frames import material_axes
        key_material_axes = material_axes(
            rig, np.arange(count), wrap=cyclic if phase else False)
        reference_rig = {**rig, 'coordinates': rig['materialFrames']['referenceCoordinates']}
        reference_rig.pop('materialPhaseTrack', None)
        reference_axes = material_axes(reference_rig, np.arange(count))
        heel_side_axes = ({side: rotation.inv().apply(axes) for side, axes in reference_axes.items()}
                          if placement.get('version') == 1 else reference_axes)
    heel_contacts = heel_contact_tracks(
        unplaced, names, materialized_support, floor=fitting_floor, fps=fps,
        rest_pitches=payload.get('footRestPitchRadians'),
        native_geometry=payload.get('nativeFootGeometry'), side_axes=heel_side_axes)
    if placement.get('version') == 1 and heel_contacts.pairs:
        shape = heel_contacts.targets.shape
        heel_contacts.targets = rotation.apply(heel_contacts.targets.reshape(-1, 3)).reshape(shape) - origin
    heel_distances = np.linalg.norm(
        heel_contacts.residual(points, first, last, side_axes=(
            [playback_side_axes[names[ankle].split('_')[0]] for ankle, _ in heel_contacts.pairs]
            if key_material_axes is not None else None)), axis=-1)
    heel_error = float(np.max(heel_distances, initial=0.))
    heel_active = heel_contacts.active[first] & heel_contacts.active[last]
    for column, (ankle, _) in enumerate(heel_contacts.pairs):
        if heel_active[:, column].any():
            dense_margins[f'heel:{names[ankle]}'] = np.where(
                heel_active[:, column],
                PLAYBACK_CONTACT_LIMIT_METERS - heel_distances[:, column], np.nan)
    heel_frame_error = float(np.max(np.linalg.norm(heel_contacts.residual(originals, side_axes=(
        [key_material_axes[names[ankle].split('_')[0]] for ankle, _ in heel_contacts.pairs]
        if key_material_axes is not None else None)), axis=-1), initial=0.))
    contact_error = max(contact_error, heel_error)
    frame_contact_error = max(frame_contact_error, heel_frame_error)
    floor=payload.get('renderFloorY')
    floor_error=0. if floor is None else max(0.,float(floor)-float(points[:,:,1].min()))
    if floor is not None:
        for column, name in enumerate(names):
            dense_margins[f'floor:{name}'] = (
                PLAYBACK_FLOOR_LIMIT_METERS - (float(floor) - points[:, column, 1]))
    # Match keyframe anatomy authority: torso-bend floors follow the observed
    # articulation reference. For mid-samples, use the more flexed enclosing
    # keyframe so hermite interpolation of a legal hinge is not rejected.
    from .physical_validation import immutable_articulation_context
    try:
        articulation_context = immutable_articulation_context(payload, names)
    except ValueError:
        return {'passed': False, 'reason': 'fixed_rig_reference_unavailable',
                'physicalReasons': ['fixed_rig_reference_unavailable'], 'physicalEvents': []}
    articulation = articulation_context['reference']
    anatomy_articulation = articulation_context['anatomyReference']
    # The spatial support target is not anatomy authority. The actual stored
    # and dense candidate still face support readiness/geometry checks below.
    physical_margins = {}
    if (articulation.shape == (count, len(names), 3)
            and np.isfinite(articulation).all()):
        alpha = cursors - first
        reference_samples, _ = playback_reference_samples(articulation, first, last, alpha, names)
        _, anatomy_reference_samples = playback_reference_samples(
            anatomy_articulation, first, last, alpha, names)
        sample_pin = interpolated_contact_mask(pinned, first, last, anchor_ids)
        index = {name: i for i, name in enumerate(names)}
        foot_names = ('left_ankle', 'left_foot', 'right_ankle', 'right_foot')
        if all(name in index for name in foot_names):
            foot_idx = [index[name] for name in foot_names]
            support_mask = np.all(sample_pin[:, foot_idx], axis=1)
        else:
            support_mask = None
        physical = validate_physical_motion(
            points, names, reference=reference_samples,
            anatomy_reference=anatomy_reference_samples, fps=fps * subdivisions,
            support_mask=support_mask,
            signed_margins_out=physical_margins,
            _prepared_hinge=_prepared_hinge,
            direction_authority=articulation_context['directionAuthority'][first]
                & articulation_context['directionAuthority'][last])
    else:
        physical = validate_physical_motion(
            points, names, fps=fps * subdivisions, signed_margins_out=physical_margins)
    # Fixed-rig bone lengths are checked via maximumBoneLengthVariationMeters;
    # all source-relative articulation checks use the time-aligned reference.
    from .physical_validation import SOURCE_RELATIVE_REPAIR_REASONS
    _playback_ignore = {'repair_bone_length_distortion'} | SOURCE_RELATIVE_REPAIR_REASONS
    # Keyframe anatomy is already gated on the exported joints. Hermite can
    # overshoot torso/spine residuals between accepted knots; reject structure
    # only when it also appears on the knot samples themselves.
    _structure_mid_only = {
        'anatomy_spine_deviation',
        'anatomy_torso_bend',
        'anatomy_spine_fold',
        'anatomy_chest_attachment',
        'anatomy_neck_fold',
    }
    knot_frames = set() if sample_offset else set(range(0, len(points), subdivisions))
    knot_mask = np.zeros(len(points), dtype=bool)
    knot_mask[list(knot_frames)] = True
    for label, margin in physical_margins.items():
        if label.split(':', 1)[0] in _structure_mid_only:
            margin = np.where(knot_mask, margin, np.nan)
        dense_margins[f'physical:{label}'] = margin
    physical = dict(physical)
    physical['events'] = [
        event for event in physical.get('events') or []
        if event.get('reason') not in _playback_ignore
        and not (
            event.get('reason') in _structure_mid_only
            and int(event.get('frameIndex', -1)) not in knot_frames
        )]
    physical['reasons'] = sorted({event['reason'] for event in physical['events']})
    physical['passed'] = not physical['events']
    variation=max(float(np.ptp(np.linalg.norm(points[:,j]-points[:,parent],axis=-1)))
                  for j,parent in enumerate(rig['parents']) if parent>=0)
    from .rig_interpolation import INTERPOLATION, LEGACY_INTERPOLATION
    velocity_jump = None
    seam_velocity_jump = None
    seam_velocity_limit = None
    velocity_continuous = True
    boundary_jumps = None
    from .rig_interpolation import frame_boundary_velocity_jumps
    c1_interpolation = phase or rig.get('interpolation') in (INTERPOLATION, LEGACY_INTERPOLATION)
    knots = (np.arange(count) if cyclic else np.arange(1, count-1)) if c1_interpolation else np.array([])
    try:
        if len(knots):
            boundary_jumps = frame_boundary_velocity_jumps(
                lambda query: sample(rig, query, wrap=cyclic), knots, fps)
            velocity_jump = float(boundary_jumps.max(initial=0.))
            velocity_continuous = velocity_jump < .001 * scale
        if cyclic:
            if boundary_jumps is not None:
                seam_velocity_jump = float(boundary_jumps[0].max(initial=0.))
                seam_velocity_limit = .001 * scale
            else:
                from .loop_seam import MAX_VELOCITY_MISMATCH_BODY_RATIO
                seam_velocity_limit = MAX_VELOCITY_MISMATCH_BODY_RATIO * scale
                seam_velocity_jump = float(frame_boundary_velocity_jumps(
                    lambda query: sample(rig, query, wrap=True), [0], fps
                ).max(initial=0.))
    except ContactFootIKUnreachable as error:
        return _unreachable_playback(error, probe='boundary_velocity')
    from .loop_seam import seam_closure_acceptance_score, seam_quality_metrics
    seam_metrics = seam_quality_metrics(
        originals, fps=fps, scale=scale, rendered_velocity_jump=seam_velocity_jump,
        rendered_velocity_limit=seam_velocity_limit)
    if cyclic:
        # Gate-aligned closure authority (distal root-relative wrap step +
        # junction curvature) so seam repair owners measure the same quantity
        # the seam-event verdict below will judge.
        seam_metrics['seamClosureScore'] = seam_closure_acceptance_score(
            originals, names, scale=scale)
    from .temporal_quality import track_discontinuity_metrics
    loop_motion = {'available': False, 'severe': False, 'events': []}
    if cyclic:
        repeated = np.concatenate((points, points), axis=0)
        # Keep the leg-length reference used by the stored seam proxy and root
        # continuity. The joined-limb body extent used by the non-cyclic
        # motionDiscontinuity gate is ~2.1x larger here; applying it to this
        # gate would halve dense intra-clip and distal seam sensitivity. The
        # smooth-vs-jump discrimination is owned by track_discontinuity_metrics.
        # Evaluate on the exported knot clock: the reference carries source
        # authority exactly there, so every one-frame knot defect at any clip
        # rate is sampled directly (quantising denser playback to 30 Hz used
        # to alias away odd-frame defects at 45/60/120 fps and inter-model
        # rig-vs-reference interpolation noise). Dense points are not
        # automatically smoother than the source: the fit can retain a fast
        # source arc that the absolute floor reads as a residual spike, so
        # classify every candidate against the source/articulation reference
        # vector on the same grid; only residuals the output *adds* - in
        # magnitude or direction - are intra-clip defects. The seam remains
        # judged absolutely below.
        knot_copies = np.concatenate((originals, originals), axis=0)
        tracks = {name: knot_copies[:, index].tolist()
                  for index, name in enumerate(names)}
        loop_reference = _playback_loop_reference_tracks(payload, names)
        reference_kwargs = ({'reference_tracks': loop_reference, 'reference_fps': fps}
                            if loop_reference is not None else {})
        temporal_constraints = {} if temporal_margins_out is not None else None
        loop_motion = track_discontinuity_metrics(
            tracks, root_joint='pelvis', fps=fps, body_height=scale,
            constraint_out=temporal_constraints,
            **reference_kwargs)
        from .motion_placement import root_motion_quality
        loop_motion['rootContinuity'] = root_motion_quality(
            repeated[:, names.index('pelvis')], fps * subdivisions, scale)
        # The metric evaluates on its own grid (never coarser than 30 Hz), so
        # the payload-rate window must not shrink below 1.5 metric samples.
        # Seam owns only the wrap; the first copy is the unique intra-clip set.
        # The split is shared with the reduced-feasibility admission so both
        # owners judge exactly the same events.
        from .temporal_quality import loop_motion_window, split_loop_motion_events
        seam_events, intra_clip_events, source_explained_events = (
            split_loop_motion_events(
                loop_motion, knot_count=len(originals), fps=fps))
        loop_motion['seamEvents'] = seam_events
        loop_motion['seamEventCount'] = len(seam_events)
        loop_motion['intraClipEvents'] = intra_clip_events
        loop_motion['intraClipEventCount'] = len(intra_clip_events)
        loop_motion['sourceExplainedIntraClipEvents'] = source_explained_events
        loop_motion['sourceExplainedIntraClipEventCount'] = len(source_explained_events)
        loop_motion['seamSevere'] = bool(seam_events)
        loop_motion['intraClipSevere'] = bool(intra_clip_events)
        if temporal_constraints:
            seam_time, tolerance = loop_motion_window(
                count, fps, loop_motion['evaluationFps'])
            for name, constraint in temporal_constraints.items():
                times = constraint['times']
                for branch, mask, margins in (
                        ('seamEvents', abs(times-seam_time) <= tolerance,
                         constraint['absolute']),
                        ('intraClipEvents', times < seam_time-tolerance,
                         constraint['introduced'])):
                    temporal_margins_out.update({
                        (branch, name, int(index)): (float(times[index]), float(margins[index]))
                        for index in np.flatnonzero(mask)
                    })
        # Seam evidence owns only the wrap. Keep its report self-consistent:
        # severe/events are the seam verdict, while dense intra-clip events are
        # reported separately and reject playback below instead of being
        # misattributed to the loop transition.
        loop_motion['events'] = seam_events
        loop_motion['severe'] = bool(seam_events)
        seam_metrics['seamContinuous'] &= (
            loop_motion.get('available') is True and not loop_motion.get('severe')
            and loop_motion['rootContinuity'].get('passed') is True)
    seam_safe = seam_metrics['seamContinuous']
    from .equipment_constraints import validate_grip
    equipment = validate_grip(
        points, names, payload.get('equipmentConstraints') or {},
        cursors=cursors, wrap=cyclic, frame_count=count,
        source_binding=payload.get('sourceObjectBinding'),
        payload=payload, dense_margins_out=dense_margins,
        display_shoulder_width=float(np.linalg.norm(
            originals[0, names.index('left_shoulder')] -
            originals[0, names.index('right_shoulder')])))
    from .equipment_scene import check_scene_contract
    try:
        check_scene_contract(payload.get("exerciseMotionContract"), payload.get("equipmentConstraints") or {})
    except (ValueError, KeyError, TypeError, IndexError) as error:
        equipment.update(passed=False, sceneContractError=str(error))
    from .support_geometry import validate_support_geometry, validate_supported_shoe_orientation
    from .support_geometry import _inferred_playback_proof, validate_inferred_body_support_playback
    inferred_proof = None
    if payload.get('inferredBodySupportGeometry') is not None:
        try:
            inferred_proof, inferred_body_support = _inferred_playback_proof(
                payload, originals, points, names, cursors)
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            inferred_body_support = {'applicable': True, 'passed': False,
                                     'sourceApproval': False, 'error': str(error)}
        if inferred_proof is not None:
            support_readiness = support_contact_readiness(
                payload, evidence=materialized_support, _inferred_proof=inferred_proof)
    else:
        inferred_body_support = validate_inferred_body_support_playback(
            payload, originals, points, names, cursors)
    # Evaluate support both on exported knots and on the rendered path. Timed
    # contact evidence is mapped by cursor for dense samples; untimed observed
    # torso/hand geometry still receives its whole-clip check.
    stored_body_support = validate_support_geometry(payload, originals, names,
                                                    _inferred_proof=inferred_proof)
    dense_body_support = validate_support_geometry(
        payload, points, names, frame_positions=cursors, dense_margins_out=dense_margins,
        _inferred_proof=inferred_proof)
    stored_shoe_orientation = validate_supported_shoe_orientation(
        payload, _verified_dense_review_rows=verified_sole_review_rows[0])
    dense_shoe_orientation = validate_supported_shoe_orientation(
        payload, points=points, cursors=cursors,
        _verified_dense_review_rows=verified_sole_review_rows[0])
    body_support = {
        **stored_body_support,
        'passed': stored_body_support.get('passed') is True
                  and dense_body_support.get('passed') is True,
        'densePlayback': dense_body_support,
    }
    shoe_orientation = {
        **stored_shoe_orientation,
        'passed': stored_shoe_orientation.get('passed') is True
                  and dense_shoe_orientation.get('passed') is True,
        'densePlayback': dense_shoe_orientation,
    }
    from .foot_geometry import (
        canonical_material_shoe_evidence, canonical_shoe_calibration_evidence,
        validate_material_shoes, _sample_material_foot_geometry,
    )
    canonical_shoes = canonical_shoe_calibration_evidence(payload)
    # Both shoe checks used to rerun contact IK for the side axes on this
    # exact grid. Reuse this invocation's sampler, not solver-supplied state.
    native_side_axes = (playback_side_axes if isinstance(contact_tracks, dict)
                        and contact_tracks.get('version') == 2 else None)
    dense_material_geometry = (
        _sample_material_foot_geometry(
            payload, cursors, points, side_axes_override=native_side_axes)
        if native_side_axes is not None and payload.get('renderFloorY') is not None
        else None)
    canonical_material_shoes = canonical_material_shoe_evidence(
        payload, points, cursors, _sampled_side_axes=native_side_axes,
        **({'dense_margins_out': dense_margins} if dense_margins_out is not None else {}))
    material_shoes = validate_material_shoes(
        payload, points, cursors, floor_limit=PLAYBACK_FLOOR_LIMIT_METERS,
        contact_limit=PLAYBACK_CONTACT_LIMIT_METERS, dense_margins_out=dense_margins,
        _sampled_geometry=dense_material_geometry)
    from .contact_constraints import rig_feco_contact
    feco = rig_feco_contact(payload)
    if feco:
        from .feco_contact import validate_contact
        contact = validate_contact(payload, points, cursors, feco, PLAYBACK_CONTACT_LIMIT_METERS,
                                   native_side_axes)
        material_shoes['fecoContact'] = contact
        material_shoes['passed'] = material_shoes['passed'] and contact['passed']
    native_stationary_material = {'applicable': False, 'passed': True}
    if native_side_axes is not None:
        from .contact_interpolation import (
            native_material_key_sample_requirements, native_material_playback_residuals,
        )
        required = native_material_key_sample_requirements(contact_tracks)[
            'keyframeStationarySampleCount']
        if required:
            from .controlled_motion import KEYFRAME_CONTACT_LIMIT_METERS
            from .foot_geometry import foot_scale_from_pose
            key_cursors = np.arange(count, dtype=float)
            # The sampler preserves integer poses even when a native target
            # is wrong. Verify the actual rendered material point independently.
            stored_geometry = _sample_material_foot_geometry(
                payload, key_cursors, originals)
            _, metrics = native_material_playback_residuals(
                originals, names, rig['offsets'], contact_tracks, key_cursors,
                key_side_axes={side: values['lateral']
                               for side, values in stored_geometry.items()},
                native_geometry=payload.get('nativeFootGeometry'),
                foot_scale=foot_scale_from_pose(originals[0], names),
                return_metrics=True)
            measured = metrics['keyframeStationarySampleCount']
            error = metrics['keyframeStationaryMaximumErrorMeters']
            native_stationary_material = {
                'applicable': True,
                'passed': bool(metrics['available'] and measured == required
                               and error <= KEYFRAME_CONTACT_LIMIT_METERS),
                'expectedStoredFrameSampleCount': required,
                'storedFrameSampleCount': measured,
                'storedFrameMaximumErrorMeters': error,
                'limitMeters': KEYFRAME_CONTACT_LIMIT_METERS,
            }
    native_height_material = {
        'applicable': False, 'available': False, 'passed': True,
        'sampleCount': 0, 'storedFrameSampleCount': 0,
        'maximumErrorMeters': 0., 'storedFrameMaximumErrorMeters': 0.,
    }
    if (isinstance(contact_tracks, dict) and contact_tracks.get('version') == 2
            and any(str(episode.get('mode')) == 'verticalOnly'
                    for side in ('left', 'right')
                    for episode in (contact_tracks.get(side) or {}).get('episodes', []))):
        from .contact_interpolation import native_height_material_plane_residuals
        from .foot_geometry import foot_scale_from_pose
        native_height_material['applicable'] = True
        material_scale = float(foot_scale_from_pose(originals[0], names))
        stored_geometry = _sample_material_foot_geometry(
            payload, np.arange(count, dtype=float), originals)
        _, stored_metrics = native_height_material_plane_residuals(
            originals, names, contact_tracks, np.arange(count, dtype=float),
            side_axes={side: values['lateral']
                       for side, values in stored_geometry.items()},
            native_geometry=payload.get('nativeFootGeometry'),
            foot_scale=material_scale, return_metrics=True)
        dense_geometry = dense_material_geometry
        if dense_geometry is None:
            dense_geometry = _sample_material_foot_geometry(
                payload, cursors, points, side_axes_override=playback_side_axes)
        _, dense_metrics = native_height_material_plane_residuals(
            points, names, contact_tracks, cursors,
            side_axes={side: values['lateral']
                       for side, values in dense_geometry.items()},
            native_geometry=payload.get('nativeFootGeometry'),
            foot_scale=material_scale, wrap=cyclic, return_metrics=True)
        stored_error = float(stored_metrics.get('maximumErrorMeters') or 0.)
        dense_error = float(dense_metrics.get('maximumErrorMeters') or 0.)
        coverage_complete, dense_coverage = _native_height_grid_coverage(
            stored_metrics, dense_metrics, shifted=bool(sample_offset))
        native_height_material.update({
            'available': coverage_complete,
            'sampledGridCoverage': dense_coverage,
            'expectedSampleCount': dense_metrics['expectedSampleCount'],
            'storedFrameSampleCount': int(stored_metrics.get('sampleCount') or 0),
            'expectedStoredFrameSampleCount': stored_metrics['expectedSampleCount'],
            'sampleCount': int(dense_metrics.get('sampleCount') or 0),
            'storedFrameMaximumErrorMeters': stored_error,
            'maximumErrorMeters': dense_error,
            'bySide': dense_metrics.get('bySide') or {},
            'storedFrameBySide': stored_metrics.get('bySide') or {},
        })
        native_height_material['passed'] = bool(
            native_height_material['available']
            and stored_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and dense_error <= PLAYBACK_FLOOR_LIMIT_METERS)
        # Native height-only ownership is the shoe material plane, not the
        # nominal foot joint. Feed it through the existing height-only metrics
        # so a suppressed (empty) joint mask cannot read as success.
        vertical_error = max(vertical_error, dense_error)
        frame_vertical_error = max(frame_vertical_error, stored_error)
    from .support_alignment import validate_payload_alignment
    alignment = validate_payload_alignment(payload, points, cursors)
    mirrored_arms = mirrored_arm_policy_evidence(payload, points)
    canonical_execution = canonical_execution_policy_evidence(
        payload, points, sample_positions=cursors, side_axes=playback_side_axes,
        **({'dense_margins_out': dense_margins} if dense_margins_out is not None else {}))
    from .source_support_timeline import validate_inferred_support
    inferred_support = validate_inferred_support(
        payload, cursors, contact_limit=PLAYBACK_CONTACT_LIMIT_METERS,
        dense_margins_out=dense_margins)
    checks = {
        'storedPose': sample_error < 1e-7,
        'physical': physical['passed'],
        'supportReadiness': support_readiness['passed'],
        'contact': (contact_error <= PLAYBACK_CONTACT_LIMIT_METERS
                    and native_stationary_material['passed']),
        'heightOnlyContact': vertical_error <= PLAYBACK_FLOOR_LIMIT_METERS,
        'storedHeightOnlyContact': frame_vertical_error <= PLAYBACK_FLOOR_LIMIT_METERS,
        'floor': floor_error <= PLAYBACK_FLOOR_LIMIT_METERS,
        'boneVariation': variation < RIG_NUMERICAL_CONSISTENCY_METERS,
        'equipment': equipment['passed'],
        'bodySupport': body_support['passed'],
        'inferredSupport': inferred_support['passed'],
        'inferredBodySupport': inferred_body_support['passed'],
        'shoeOrientation': shoe_orientation['passed'],
        'materialShoes': material_shoes['passed'],
        'canonicalShoes': canonical_shoes['passed'],
        'canonicalMaterialShoes': canonical_material_shoes['passed'],
        'nativeHeightOnlyMaterial': native_height_material['passed'],
        'supportAlignment': alignment['passed'],
        'mirroredArms': mirrored_arms['passed'],
        'canonicalExecution': canonical_execution['passed'],
        'velocity': velocity_continuous,
        'intraClipMotion': loop_motion.get('intraClipSevere') is not True,
    }
    passed = all(checks.values())
    failed_rows = [
        ['physical', event['reason'], event.get('joint'),
         event.get('pair', event.get('span')),
         event.get('frameIndex')] for event in physical['events']
    ]
    boundary_margins = None if boundary_jumps is None else .001 * scale - boundary_jumps
    if boundary_margins is not None:
        # This gate is strict; a zero margin fails, unlike clearance.
        failed_rows.extend(
            ['velocityBoundary', names[column], int(knots[row])]
            for row, column in zip(*np.where(boundary_margins <= 0.)))
    failed_rows.extend(
        [branch, event.get('joint'), event.get('metricSampleIndex')]
        for branch in ('intraClipEvents', 'seamEvents')
        for event in loop_motion.get(branch, ())
    )
    row_coverage = {}
    from .physical_validation import SOURCE_RELATIVE_REPAIR_REASONS
    for label, margins in sorted(dense_margins.items()):
        qualified = ~np.isnan(margins)
        row_coverage[label] = np.packbits(qualified).tobytes().hex()
        if (label.startswith('physical:')
                and label.split(':')[1] in SOURCE_RELATIVE_REPAIR_REASONS):
            # Source-fidelity diagnostics, ignored as events above: their
            # signed margins stay visible to callers but are not admission rows.
            if dense_margins_out is not None:
                dense_margins_out[label] = margins
            continue
        failed_rows.extend(
            ['dense', label, int(sample)]
            for sample in np.flatnonzero(qualified & ((margins < 0) | ~np.isfinite(margins))))
        if dense_margins_out is not None:
            dense_margins_out[label] = margins
    return {'passed':bool(passed and not phase),'sampleCount':len(points),'subdivisions':subdivisions,
            'admissionChecks': {name: bool(value) for name, value in checks.items()},
            'failedAdmissionRows': failed_rows,
            'boundaryVelocityAdmission': (
                None if boundary_margins is None else {
                    'knotIndices': knots.tolist(), 'jointNames': names,
                    'marginsMetersPerSecond': boundary_margins.tolist(),
                }),
            'sampledAdmissionCoverage': row_coverage,
            'admissionClock': {'fps': fps, 'cyclic': cyclic, 'sampleOffset': float(sample_offset),
                               'knotTimes': [frame.get('timeSec') for frame in payload['frames']],
                               'sourceFrameIndices': [frame.get('sourceFrameIndex')
                                                      for frame in payload['frames']],
                               'sourceTimes': [frame.get('sourceTimeSec')
                                               for frame in payload['frames']]},
            **({'reason': 'material_phase_wear_playback_unsupported',
                'diagnosticPhysicalPlaybackPassed': bool(passed)} if phase else {}),
            'maximumSamplePoseMismatchMeters':sample_error,'maximumContactErrorMeters':contact_error,
            'maximumHeightOnlyContactErrorMeters':vertical_error,
            'maximumAbsoluteHeightOnlyContactErrorMeters':vertical_error_absolute,
            'maximumRelativeHeightOnlyContactErrorMeters':vertical_error_relative,
            'heightOnlyContactContract':{
                **height_contract['coverage'],
                'episodes':[{
                    key: episode.get(key) for key in (
                        'side','emittedJoint','observedJoint','startFrame','endFrame',
                        'referenceFrame','measurable','fixedHeightMeters',
                        'ankleIntervalIndex','ankleStartFrame','ankleEndFrame',
                        'ankleSourceStartTimeSec','ankleSourceEndTimeSec',
                        'ankleSourceTimeBasis','matchedBy')
                } for episode in height_contract['episodes']],
            },
            'maximumStoredFrameHeightOnlyContactErrorMeters':frame_vertical_error,
            'nativeHeightOnlyMaterialShoes': native_height_material,
            'nativeStationaryMaterialShoes': native_stationary_material,
            'maximumHeelContactErrorMeters':heel_error,
            'equipment': equipment,
            'bodySupport': body_support,
            'inferredSupport': inferred_support,
            'inferredBodySupport': inferred_body_support,
            'supportContactReadiness': support_readiness,
            'shoeOrientation': shoe_orientation,
            'materialShoes': material_shoes,
            'canonicalShoeCalibration': canonical_shoes,
            'canonicalMaterialShoes': canonical_material_shoes,
            'supportAlignment': alignment,
            'mirroredArms': mirrored_arms,
            'canonicalExecutionPolicy': canonical_execution,
            'loopMotionDiscontinuity': loop_motion,
            'interpolation': rig.get('interpolation', 'linear_slerp'),
            'maximumFrameBoundaryVelocityJumpMetersPerSecond': velocity_jump,
            'velocityContinuous': bool(velocity_continuous),
            'maximumStoredFrameContactErrorMeters':frame_contact_error,'maximumFloorPenetrationMeters':floor_error,
            'maximumBoneLengthVariationMeters':variation,'physicalReasons':physical['reasons'],
            'sourceDeviationReasons': physical.get('sourceDeviationReasons', []),
            'sourceDeviationEvents': physical.get('sourceDeviationEvents', [])[:8],
            'physicalEvents':physical['events'][:8], **seam_metrics,
            'loopTransition':'continuous' if seam_safe else 'requires_cycle_repair'}
