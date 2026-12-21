"""Calibrate native ankle targets and bind playback pins to stationary anchors."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ...contact_constraints import (
    InfeasibleContactCorrection, calibrate_shared_contact_pair, height_only_contact_contract,
)
from ...contact_exposures import contact_frame_bounds
from ...support_contacts import (
    stationary_target_track, stationary_contact_anchor_ids, observed_ground_contact_mask,
    motion_support_contacts, fit_frame_foot_patch_states_by_side,
)
from ..anatomy.playback_references import RIG_NUMERICAL_CONSISTENCY_METERS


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
    from ...support_contacts import ankle_contact_owns_observed_world_anchor
    from ...contact_tracks import _validated_native_side_track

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
    from ...contact_constraints import fit_frame_full_sole_masks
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
        from ...support_contacts import mapped_foot_patch_state_indices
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
    from ...contact_exposures import is_stationary_contact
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
    from ...contact_interpolation import _native_pose_material_point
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


def bind_playback_pins(payload, rig, materialized_support, pinned):
    """Resolve the same contact mask and anchors used by dense playback."""
    names = rig['jointNames']
    count = len(rig['coordinates'])
    tracks = rig.get('contactFootTracks')
    if pinned is None:
        return None, {'passed': False, 'reason': 'unrepresented_heel_contact'}
    if isinstance(tracks, dict) and tracks.get('version') == 2:
        from ...contact_tracks import suppress_native_foot_pins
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
