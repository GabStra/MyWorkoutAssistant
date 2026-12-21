"""Build and sample shoe surfaces from poses, orientation tracks and native material."""

import numpy as np
from contextvars import ContextVar
from exercise_motion_pkg.render_geometry import rendered_leg_sides, transport_sides

from exercise_motion_pkg.fitting.anatomy.shoe_surface import (
    SHOE_LENGTH_RATIO, _native_shoe_vertices, _shape_native_shoe_upper, _shape_native_shoe_v3,
    _shape_shoe_upper, foot_scale_from_pose, material_foot_points, shoe_vertices,
)

_SHOE_ORIENTATION_CONTEXT = ContextVar('shoe_orientation_context', default=None)


def _build_shoe_orientation_context(payload, evidence=None):
    from exercise_motion_pkg.support_contacts import (
        fit_frame_foot_patch_states_by_side, motion_space_support_evidence,
        observed_ground_contact_mask,
    )
    frames, names = payload.get('frames') or [], payload.get('jointNames') or []
    evidence = evidence if isinstance(evidence, dict) else motion_space_support_evidence(payload)
    states = fit_frame_foot_patch_states_by_side(evidence, len(frames))
    ground = observed_ground_contact_mask(evidence, names, len(frames))
    if ground.shape != (len(frames), len(names)):
        ground = np.zeros((len(frames), len(names)), dtype=bool)
    body_support = evidence.get('bodySupport') or payload.get('bodySupport') or {}
    support_geometry = (body_support if body_support.get('status') == 'confirmed'
                        else evidence if evidence.get('status') == 'confirmed' else {})
    mirrored_partial_sides = set()
    if (payload.get('canonicalExecution') or {}).get('legs') == 'mirrored':
        observed_partial_sides = _source_partial_foot_observation_sides(
            payload, evidence, states, len(frames))
        if len(observed_partial_sides) == 1:
            mirrored_partial_sides = observed_partial_sides
    return {'states': states, 'ground': ground,
            'planeGroups': support_geometry.get('coplanarGroups') or [],
            'evidence': evidence,
            'mirroredPartialSides': mirrored_partial_sides}


def _sample_material_foot_geometry(payload, cursors, points, *, resolved_sides=None,
                                   keyframe_points=None, serialized_only=False,
                                   side_axes_override=None):
    """Resolve rendered shoe heel/toe points and side axes at rig samples."""
    if 'materialFrames' in (payload.get('fixedRig') or {}):
        from exercise_motion_pkg.material_axes import material_axes, validate_material_frames
        from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
        rig = payload['fixedRig']
        override_map = side_axes_override if isinstance(side_axes_override, dict) else {}
        if (override_map.get('left') is not None
                and override_map.get('right') is not None):
            binding = validate_material_frames(rig)
            if binding is None:
                raise ValueError('materialFrames binding missing')
            axes = {key.split('_')[0]: np.asarray(override_map[key.split('_')[0]], dtype=float).copy()
                    for key in binding['referenceBoneSides']}
        else:
            axes = material_axes(rig, cursors, wrap=bool((payload.get('loop') or {}).get('enabled')))
        native = validated_native_foot_geometry(payload.get('nativeFootGeometry'))
        if native is None:
            raise ValueError('materialFrames requires native foot geometry')
        names = payload['jointNames']
        points = np.asarray(points, dtype=float)
        result = {}
        for side, axis in axes.items():
            ankle, foot = [names.index(f'{side}_{part}') for part in ('ankle', 'foot')]
            override = (side_axes_override or {}).get(side)
            if override is not None:
                axis = np.asarray(override, dtype=float).copy()
            forward = points[:, foot] - points[:, ankle]
            forward /= np.maximum(np.linalg.norm(forward, axis=1, keepdims=True), 1e-12)
            axis = axis - forward*np.sum(axis*forward, axis=1, keepdims=True)
            length = np.linalg.norm(axis, axis=1, keepdims=True)
            if np.any(length < 1e-8) or not np.isfinite(axis).all():
                raise ValueError('materialFrames returned side is degenerate')
            axis /= length
            heel, toe = material_foot_points(points[:, ankle], points[:, foot], axis, None,
                                             native_geometry=native['sides'][side])
            result[side] = {'heel': heel, 'toe': toe, 'lateral': axis,
                            'forward': forward, 'orientation': {'forward': forward, 'side': axis},
                            'nativeGeometry': native['sides'][side]}
        return result
    frames, names = payload['frames'], payload['jointNames']
    cursors = np.asarray(cursors, dtype=float).reshape(-1)
    points = np.asarray(points, dtype=float)
    if points.shape != (len(cursors), len(names), 3):
        raise ValueError('sampled points must have shape (len(cursors), joint_count, 3)')
    if keyframe_points is None:
        keyframe_points = np.asarray([
            [frame['joints'][name] for name in names] for frame in frames
        ], dtype=float)
    else:
        keyframe_points = np.asarray(keyframe_points, dtype=float)
    if keyframe_points.shape != (len(frames), len(names), 3):
        raise ValueError('keyframe points must match frame and joint counts')
    resolved = (rendered_leg_sides(frames) if resolved_sides is None
                else resolved_sides)
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
    native = validated_native_foot_geometry(payload.get('nativeFootGeometry'))
    if side_axes_override is not None and not isinstance(side_axes_override, dict):
        raise ValueError('sampled native side axes must be a side-keyed mapping')
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int) % len(frames)
    alpha = cursors - first
    pitches = payload.get('footRestPitchRadians') or {}
    orientation_tracks = ({} if serialized_only else shoe_orientation_tracks(
        payload, keyframe_points, resolved_sides=resolved))
    stored_keyframe_points = np.asarray([
        [frame['joints'][name] for name in names] for frame in frames
    ], dtype=float)
    if (np.allclose(keyframe_points, stored_keyframe_points, rtol=0., atol=1e-9)
            and frames and all(isinstance(frame.get('shoeOrientation'), dict)
                               for frame in frames)):
        for side in ('left', 'right'):
            if all(isinstance(frame['shoeOrientation'].get(side), dict)
                   and {'forward', 'side'} <= set(frame['shoeOrientation'][side])
                   for frame in frames):
                orientation_tracks[side] = {
                    'forward': _unit_rows(np.asarray([
                        frame['shoeOrientation'][side]['forward'] for frame in frames
                    ], dtype=float)),
                    'side': _unit_rows(np.asarray([
                        frame['shoeOrientation'][side]['side'] for frame in frames
                    ], dtype=float)),
                }
    result = {}
    for side in ('left', 'right'):
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or toe_name not in names:
            continue
        ankle, toe = names.index(ankle_name), names.index(toe_name)
        key = f'{ankle_name}->{toe_name}'
        resolved_lateral = np.asarray([
            resolved[index].get(key, frame.get('boneSides', {}).get(key, [0., 0., 1.]))
            for index, frame in enumerate(frames)
        ], dtype=float)
        lateral = (resolved_lateral[first] * (1. - alpha[:, None])
                   + resolved_lateral[last] * alpha[:, None])
        exported = np.asarray([
            key in frames[a].get('boneSides', {}) and key in frames[b].get('boneSides', {})
            for a, b in zip(first, last)
        ], dtype=bool)
        exported_rows = np.flatnonzero(exported)
        if exported_rows.size:
            a, b = first[exported_rows], last[exported_rows]
            sample_vector = points[exported_rows, toe] - points[exported_rows, ankle]
            sample_axis = sample_vector / np.maximum(
                np.linalg.norm(sample_vector, axis=1, keepdims=True), 1e-12)

            def endpoint_side(endpoint):
                source_axis = np.asarray([
                    np.asarray(frames[index]['joints'][toe_name], dtype=float)
                    - np.asarray(frames[index]['joints'][ankle_name], dtype=float)
                    for index in endpoint
                ])
                source_axis /= np.maximum(
                    np.linalg.norm(source_axis, axis=1, keepdims=True), 1e-12)
                candidate_axis = keyframe_points[endpoint, toe] - keyframe_points[endpoint, ankle]
                candidate_axis /= np.maximum(
                    np.linalg.norm(candidate_axis, axis=1, keepdims=True), 1e-12)
                source_side = np.asarray([
                    frames[index]['boneSides'][key] for index in endpoint
                ], dtype=float)
                source_side -= source_axis * np.sum(
                    source_side * source_axis, axis=1, keepdims=True)
                source_side /= np.maximum(
                    np.linalg.norm(source_side, axis=1, keepdims=True), 1e-12)
                candidate_side = transport_sides(
                    source_side, source_axis, candidate_axis, source_side)
                return transport_sides(
                    candidate_side, candidate_axis, sample_axis,
                    lateral[exported_rows].copy())

            start_side, end_side = endpoint_side(a), endpoint_side(b)
            angle = np.arctan2(
                np.sum(sample_axis * np.cross(start_side, end_side), axis=1),
                np.sum(start_side * end_side, axis=1),
            ) * alpha[exported_rows]
            lateral[exported_rows] = (
                start_side * np.cos(angle)[:, None]
                + np.cross(sample_axis, start_side) * np.sin(angle)[:, None]
            )
        override = (side_axes_override or {}).get(side)
        if override is not None:
            override = np.asarray(override, dtype=float)
            if override.shape != lateral.shape:
                raise ValueError(f'{side} sampled side axes must match sampled cursors')
            valid_override = np.isfinite(override).all(axis=1)
            # Serialized frame axes own exact keys. Playback-only inferred axes
            # are used between keys where native contact sampling changed the chain.
            valid_override &= np.abs(cursors - np.round(cursors)) > 1e-12
            if np.any(valid_override):
                sample_axis = points[:, toe] - points[:, ankle]
                sample_axis /= np.maximum(np.linalg.norm(sample_axis, axis=1, keepdims=True), 1e-12)
                transported = override.copy()
                transported -= sample_axis * np.sum(
                    transported * sample_axis, axis=1, keepdims=True)
                transported /= np.maximum(np.linalg.norm(transported, axis=1, keepdims=True), 1e-12)
                lateral[valid_override] = transported[valid_override]
        orientation = _sample_orientation_track(orientation_tracks.get(side), first, last, alpha)
        material_side = orientation['side'].copy() if orientation is not None else lateral
        if override is not None and np.any(valid_override):
            material_side[valid_override] = lateral[valid_override]
            if orientation is not None:
                orientation['side'][valid_override] = lateral[valid_override]
        native_side = native['sides'][side] if native is not None else None
        heel, forefoot = material_foot_points(
            points[:, ankle], points[:, toe], material_side, (float(pitches[side]) if side in pitches else None),
            orientation=orientation, native_geometry=native_side)
        result[side] = {'heel': heel, 'toe': forefoot, 'lateral': material_side,
                        'forward': (orientation['forward'] if orientation else None),
                        'orientation': orientation, 'nativeGeometry': native_side}
    return result


def _unit_rows(values, fallback=None):
    values = np.asarray(values, dtype=float)
    lengths = np.linalg.norm(values, axis=-1, keepdims=True)
    if fallback is None:
        fallback = np.zeros_like(values)
        fallback[..., 0] = 1.
    fallback = np.asarray(fallback, dtype=float)
    return np.where(lengths > 1e-10, values / np.maximum(lengths, 1e-10), fallback)


def _sample_orientation_track(track, first, last, alpha):
    if track is None:
        return None
    forward = track['forward'][first] * (1. - alpha[:, None]) + track['forward'][last] * alpha[:, None]
    side = track['side'][first] * (1. - alpha[:, None]) + track['side'][last] * alpha[:, None]
    forward = _unit_rows(forward)
    side -= forward * np.sum(side * forward, axis=1, keepdims=True)
    side = _unit_rows(side)
    # Keep an orthonormal right-handed frame after cursor interpolation.
    side = _unit_rows(np.cross(forward, np.cross(side, forward)))
    return {'forward': forward, 'side': side}


def _source_partial_foot_observation_sides(payload, evidence, states, frame_count):
    """Return sides with a current, pose-bound source foot-patch observation."""
    patch = (evidence or {}).get('footPatchEvidence') or {}
    source_sha = str((evidence or {}).get('sourceVideoSha256') or '').casefold()
    if (patch.get('available') is not True
            or patch.get('source') != 'mediapipe_full_heel_forefoot'
            or not source_sha
            or str(patch.get('sourceVideoSha256') or '').casefold() != source_sha
            or patch.get('sourceTimeBasis') != 'absolute_source_video'):
        return set()
    source_pose = (payload.get('sourcePoseCameraReference') or {}).get('sourcePose')
    if not isinstance(source_pose, dict):
        return set()
    from exercise_motion_pkg.contracts.foot_pose_binding import foot_patch_pose_binding_failure
    if foot_patch_pose_binding_failure(patch, source_pose):
        return set()
    patch_feet = patch.get('feet') or {}
    result = set()
    for side in ('left', 'right'):
        missing = 'right' if side == 'left' else 'left'
        patch_states = (patch_feet.get(side) or {}).get('states') or []
        aligned_states = states.get(side) or ()
        missing_patch_states = (patch_feet.get(missing) or {}).get('states') or []
        missing_aligned_states = states.get(missing) or ()
        if (len(patch_states) != patch.get('sourceFrameCount')
                or len(aligned_states) != frame_count
                or len(missing_patch_states) != patch.get('sourceFrameCount')
                or len(missing_aligned_states) != frame_count):
            continue
        source_states = [str(state).casefold() for state in patch_states]
        fit_states = [str(state).casefold() for state in aligned_states]
        absent_source_states = [str(state).casefold() for state in missing_patch_states]
        absent_fit_states = [str(state).casefold() for state in missing_aligned_states]
        source_partial_count = sum(
            state in {'toe_only', 'heel_only'} for state in source_states)
        aligned_partial_count = sum(
            state in {'toe_only', 'heel_only'} for state in fit_states)
        if (source_partial_count >= 3 and aligned_partial_count >= 3
                and 'full_sole' not in source_states and 'full_sole' not in fit_states
                and all(state in {'', 'unknown'} for state in absent_source_states)
                and all(state in {'', 'unknown'} for state in absent_fit_states)):
            result.add(side)
    return result


def shoe_orientation_tracks(payload, points, *, resolved_sides=None):
    """Build material shoe axes from verified full-sole states and preserve free pitch.

    Only timed full-sole observations with a verified ground plane constrain the
    sole normal. Between those anchors, the original/calibrated foot pitch is
    retained and the material side is minimally transported with the foot axis.
    """
    points = np.asarray(points, dtype=float)
    frames, names = payload.get('frames') or [], payload.get('jointNames') or []
    if points.shape != (len(frames), len(names), 3):
        raise ValueError('shoe orientation points must match payload frame/joint shape')
    context = _SHOE_ORIENTATION_CONTEXT.get()
    if context is None or context['ground'].shape != (len(frames), len(names)):
        context = _build_shoe_orientation_context(payload)
    states, ground = context['states'], context['ground']
    mode = str(payload.get('groundContactMode') or '').casefold()
    plane_groups = context['planeGroups']
    mirrored_partial_sides = set(context.get('mirroredPartialSides') or ())
    resolved = rendered_leg_sides(frames) if resolved_sides is None else resolved_sides
    pitches = payload.get('footRestPitchRadians') or {}
    result = {}
    for side in ('left', 'right'):
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or toe_name not in names:
            continue
        ankle, toe = names.index(ankle_name), names.index(toe_name)
        bone_forward = _unit_rows(points[:, toe] - points[:, ankle])
        key = f'{ankle_name}->{toe_name}'
        fallback_side = np.asarray([
            resolved[i].get(key, frame.get('boneSides', {}).get(key, [0., 0., 1.]))
            for i, frame in enumerate(frames)
        ], dtype=float)
        fallback_side -= bone_forward * np.sum(fallback_side * bone_forward, axis=1, keepdims=True)
        fallback_side = _unit_rows(fallback_side)
        up = _unit_rows(np.cross(fallback_side, bone_forward))
        pitch = float(pitches.get(side, 0.))
        free_forward = _unit_rows(bone_forward * np.cos(pitch) - up * np.sin(pitch))
        side_axis = fallback_side.copy()
        forward = free_forward.copy()
        side_states = states.get(side, ())
        full = np.asarray([str(state).casefold() == 'full_sole' for state in side_states], dtype=bool)
        if full.shape != (len(frames),):
            full = np.zeros(len(frames), dtype=bool)
        normal = None
        side_names = {ankle_name, toe_name}
        for group in plane_groups:
            if (set(group.get('joints') or ()) & side_names
                    and 'normal' in group and 'planeOffsetMeters' in group):
                candidate_normal = np.asarray(group.get('normal'), dtype=float)
                if (candidate_normal.shape == (3,) and np.isfinite(candidate_normal).all()
                        and np.linalg.norm(candidate_normal) > 1e-8):
                    normal = candidate_normal / np.linalg.norm(candidate_normal)
                    break
        # Only an observed continuous/intermittent ground mask owns the
        # horizontal sole plane; the render-floor height is not an orientation
        # input, so its absence must not disable the observed-ground producer.
        if normal is None and mode in {'continuous', 'intermittent'}:
            grounded = (ground[:, toe] if ground.shape == (len(frames), len(names))
                        else np.zeros(len(frames), dtype=bool))
            if not np.any(grounded):
                if side in mirrored_partial_sides:
                    result[side] = {'forward': free_forward.copy(), 'side': fallback_side.copy(),
                                    'contactMask': np.zeros(len(frames), dtype=bool)}
                continue
            normal = np.array([0., 1., 0.])
        elif normal is not None:
            grounded = np.ones(len(frames), dtype=bool)
        else:
            if side in mirrored_partial_sides:
                result[side] = {'forward': free_forward.copy(), 'side': fallback_side.copy(),
                                'contactMask': np.zeros(len(frames), dtype=bool)}
            continue
        contact = full & grounded
        anchors = np.flatnonzero(contact)
        if not anchors.size:
            if side in mirrored_partial_sides:
                result[side] = {'forward': free_forward.copy(), 'side': fallback_side.copy(),
                                'contactMask': np.zeros(len(frames), dtype=bool)}
            continue
        for index in anchors:
            projected = bone_forward[index] - normal * np.dot(bone_forward[index], normal)
            if np.linalg.norm(projected) <= 1e-8:
                continue
            forward[index] = projected / np.linalg.norm(projected)
            side_axis[index] = np.cross(forward[index], normal)
            side_axis[index] /= max(np.linalg.norm(side_axis[index]), 1e-12)
        valid_anchors = np.flatnonzero(contact & np.isfinite(forward).all(axis=1))
        for index in np.flatnonzero(~contact):
            before = valid_anchors[valid_anchors < index]
            after = valid_anchors[valid_anchors > index]
            left = int(before[-1]) if before.size else None
            right = int(after[0]) if after.size else None
            if left is not None and right is not None:
                start = transport_sides(
                    side_axis[left:left + 1], forward[left:left + 1],
                    free_forward[index:index + 1], fallback_side[index:index + 1])[0]
                end = transport_sides(
                    side_axis[right:right + 1], forward[right:right + 1],
                    free_forward[index:index + 1], fallback_side[index:index + 1])[0]
                amount = (index - left) / max(right - left, 1)
                angle = np.arctan2(
                    np.dot(free_forward[index], np.cross(start, end)),
                    np.dot(start, end))
                side_axis[index] = start * np.cos(amount * angle) + np.cross(
                    free_forward[index], start) * np.sin(amount * angle)
            else:
                anchor = left if left is not None else right
                side_axis[index] = transport_sides(
                    side_axis[anchor:anchor + 1], forward[anchor:anchor + 1],
                    free_forward[index:index + 1], fallback_side[index:index + 1])[0]
        # Contact rows are exact plane frames; free rows preserve the measured
        # pitch and event timing, while transporting only the material side.
        forward[~contact] = free_forward[~contact]
        side_axis -= forward * np.sum(side_axis * forward, axis=1, keepdims=True)
        side_axis = _unit_rows(side_axis)
        result[side] = {'forward': forward, 'side': side_axis,
                        'contactMask': contact}
    if ((payload.get('canonicalExecution') or {}).get('legs') == 'mirrored'
            and len(result) == 1):
        # A single observed shoe is shared technique intent only when the
        # absent side has no contrary native state. This models the missing
        # material basis without inventing a contact or copying observed facts.
        source = next(iter(result))
        missing = 'right' if source == 'left' else 'left'
        allowed_states = {'', 'unknown', 'full_sole'}
        if (all(str(state).casefold() in allowed_states
                for state in states.get(missing, ()))
                and 'left_hip' in names and 'right_hip' in names):
            lateral = (points[:, names.index('right_hip')]
                       - points[:, names.index('left_hip')])
            lengths = np.linalg.norm(lateral, axis=1, keepdims=True)
            if np.isfinite(lateral).all() and np.all(lengths > 1e-9):
                lateral = lateral / lengths
                observed = result[source]
                # Forward is polar and reflects directly. The material side is
                # axial, so negate its reflected vector to keep
                # up = cross(side, forward) reflection-correct.
                forward = observed['forward'] - 2 * np.sum(
                    observed['forward'] * lateral, axis=1, keepdims=True) * lateral
                side_axis = -(observed['side'] - 2 * np.sum(
                    observed['side'] * lateral, axis=1, keepdims=True) * lateral)
                forward, side_axis = _unit_rows(forward), _unit_rows(side_axis)
                if np.isfinite(forward).all() and np.isfinite(side_axis).all():
                    result[missing] = {
                        'forward': forward,
                        'side': side_axis,
                        'contactMask': np.zeros(len(frames), dtype=bool),
                        'modelMirroredFrom': source,
                    }
    if ((payload.get('canonicalExecution') or {}).get('legs') == 'mirrored'
            and len(result) == 2 and {'left_hip', 'right_hip'} <= set(names)):
        # Heel-unobserved sides have no measured pitch authority. Where the
        # opposite side has genuine calibrated full-sole anchors, its reflected
        # orientation is the only canonical basis for the unobservable shoe.
        # Replace only uncertain, non-owned rows; keep the target's own anchors,
        # contact mask and any contrary observed state untouched.
        evidence = context.get('evidence') or {}
        patch = evidence.get('footPatchEvidence') or {}
        feet = (patch.get('feet') or {}) if patch.get('available') is True else {}
        pitch_sources = {
            side: str((feet.get(side) or {}).get('pitchReferenceSource') or 'unknown')
            for side in ('left', 'right')
        }
        unobserved = [side for side in result
                      if pitch_sources.get(side, '').casefold() == 'heel_unobserved']
        if len(unobserved) == 1:
            target = unobserved[0]
            source = 'right' if target == 'left' else 'left'
            source_states = [str(state).casefold() for state in states.get(source, ())]
            target_states = [str(state).casefold() for state in states.get(target, ())]
            source_heel_rows = (
                (feet.get(source) or {}).get('heelImageObservations') or [])
            source_calibrated = sum(
                str(row.get('state') or '').casefold() == 'full_sole'
                and row.get('stationaryAnchorGroupId') is not None
                for row in source_heel_rows
            )
            if (source in result
                    and len(source_states) == len(frames)
                    and len(target_states) == len(frames)
                    and source_states.count('full_sole') >= 3
                    and source_calibrated >= 3
                    and pitch_sources.get(source, '').casefold() in {'relative_stance', 'observed_ground_plane'}):
                lateral = (points[:, names.index('right_hip')]
                           - points[:, names.index('left_hip')])
                lengths = np.linalg.norm(lateral, axis=1, keepdims=True)
                if np.isfinite(lateral).all() and np.all(lengths > 1e-9):
                    lateral = lateral / lengths
                    observed = result[source]
                    forward = observed['forward'] - 2 * np.sum(
                        observed['forward'] * lateral, axis=1, keepdims=True) * lateral
                    side_axis = -(observed['side'] - 2 * np.sum(
                        observed['side'] * lateral, axis=1, keepdims=True) * lateral)
                    forward, side_axis = _unit_rows(forward), _unit_rows(side_axis)
                    target_track = result[target]
                    uncertain = np.asarray([
                        state in {'', 'unknown', 'toe_only'} for state in target_states
                    ], dtype=bool)
                    replace = uncertain & ~target_track['contactMask']
                    if np.any(replace) and np.isfinite(forward).all() and np.isfinite(side_axis).all():
                        target_track['forward'] = np.where(
                            replace[:, None], forward, target_track['forward'])
                        target_track['side'] = np.where(
                            replace[:, None], side_axis, target_track['side'])
                        target_track['modelMirroredFrom'] = source
                        target_track['modelAuthority'] = True
    return result
