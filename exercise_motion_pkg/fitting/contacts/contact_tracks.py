"""Validate native contact tracks and determine which foot pins they replace."""
from __future__ import annotations

import numpy as np


def _validated_native_side_track(track, count, side):
    required = {'active', 'directions', 'sideAxes', 'anchorIds', 'episodes'}
    if not isinstance(track, dict) or set(track) != required:
        raise ValueError(f'{side} native contact foot track is malformed')
    active = np.asarray(track['active'])
    directions = np.asarray(track['directions'], dtype=float)
    side_axes = np.asarray(track['sideAxes'], dtype=float)
    anchor_ids = track['anchorIds']
    if (active.dtype != np.dtype(bool) or active.shape != (count,)
            or directions.shape != (count, 3) or side_axes.shape != (count, 3)
            or not np.isfinite(directions).all() or not np.isfinite(side_axes).all()
            or not isinstance(anchor_ids, (list, tuple)) or len(anchor_ids) != count
            or any(value is not None and not isinstance(value, str) for value in anchor_ids)
            or not isinstance(track['episodes'], list)):
        raise ValueError(f'{side} native contact foot track arrays are malformed')
    norms = np.linalg.norm(directions, axis=1)
    if np.any(norms <= 1e-9) or not np.allclose(norms, 1., atol=1e-4, rtol=1e-4):
        raise ValueError(f'{side} native contact directions must be normalized')
    norms = np.linalg.norm(side_axes, axis=1)
    if np.any(norms <= 1e-9) or not np.allclose(norms, 1., atol=1e-4, rtol=1e-4):
        raise ValueError(f'{side} native contact side axes must be normalized')
    episodes = np.zeros(count, dtype=np.int8)
    previous_end = -1
    for episode in track['episodes']:
        if not isinstance(episode, dict):
            raise ValueError(f'{side} native contact episode is malformed')
        allowed = {'startFrame', 'endFrame', 'anchorId', 'regionRole', 'mode',
                   'primitiveId', 'triangleIndex', 'barycentric',
                   'materialOffsetLocalMeters', 'referenceLengthMeters',
                   'targetWorld', 'surfaceNormal', 'planeOffsetMeters',
                   'soleNormalLocalMeters', 'supportIntervalId', 'worldXyzObserved'}
        if set(episode) - allowed:
            raise ValueError(f'{side} native contact episode has unsupported fields')
        if ('worldXyzObserved' in episode
                and type(episode['worldXyzObserved']) is not bool):
            raise ValueError(f'{side} native contact world observation flag is invalid')
        try:
            start, end = episode['startFrame'], episode['endFrame']
            triangle = episode['triangleIndex']
            bary = np.asarray(episode['barycentric'], dtype=float)
            offset = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
            ref_length = float(episode['referenceLengthMeters'])
            anchor = episode['anchorId']
            role, mode = episode['regionRole'], episode['mode']
            primitive = episode['primitiveId']
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f'{side} native contact episode fields are malformed') from exc
        if (isinstance(start, bool) or not isinstance(start, int)
                or isinstance(end, bool) or not isinstance(end, int)
                or not 0 <= start <= end < count or anchor is None
                or not isinstance(anchor, str) or role not in {'forefoot', 'heel', 'full_sole'}
                or mode not in {'stationary', 'verticalOnly'}
                or primitive != f'wearShoe:{side}_ankle->{side}_foot'
                or isinstance(triangle, bool) or not isinstance(triangle, int) or triangle < 0
                or bary.shape != (3,) or not np.isfinite(bary).all()
                or np.any(bary < 0.) or not np.isclose(bary.sum(), 1., atol=1e-6, rtol=0.)
                or offset.shape != (3,) or not np.isfinite(offset).all()
                or not np.isfinite(ref_length) or ref_length <= 0.):
            raise ValueError(f'{side} native contact episode values are invalid')
        # The serialized playback contract walks episodes in array order and
        # rejects any episode that starts at or before its predecessor's end.
        # Enforce that exact ordering here so an artifact cannot pass Python
        # validation and then fail in the production renderer.
        if start <= previous_end:
            raise ValueError(
                f'{side} native contact episodes are not in ascending frame order')
        previous_end = end
        sole_normal = episode.get('soleNormalLocalMeters')
        if sole_normal is not None:
            sole_normal = np.asarray(sole_normal, dtype=float)
            if (sole_normal.shape != (3,) or not np.isfinite(sole_normal).all()
                    or abs(float(np.linalg.norm(sole_normal)) - 1.) > 1e-6
                    or role != 'full_sole'):
                raise ValueError(f'{side} native contact sole normal is invalid')
        interval_id = episode.get('supportIntervalId')
        if interval_id is not None and (mode != 'verticalOnly'
                                        or not isinstance(interval_id, str)
                                        or not interval_id):
            raise ValueError(
                f'{side} native contact support interval identity is invalid')
        if mode == 'stationary':
            target = np.asarray(episode.get('targetWorld'), dtype=float)
            normal = np.asarray(episode.get('surfaceNormal'), dtype=float)
            plane_offset = episode.get('planeOffsetMeters')
            if (target.shape != (3,) or not np.isfinite(target).all()
                    or normal.shape != (3,) or not np.isfinite(normal).all()
                    or abs(np.linalg.norm(normal) - 1.) > 1e-6
                    or isinstance(plane_offset, bool)
                    or not isinstance(plane_offset, (int, float))
                    or not np.isfinite(float(plane_offset))):
                raise ValueError(f'{side} stationary native contact target is invalid')
        else:
            normal = np.asarray(episode.get('surfaceNormal'), dtype=float)
            offset_plane = episode.get('planeOffsetMeters')
            if (normal.shape != (3,) or not np.isfinite(normal).all()
                    or abs(np.linalg.norm(normal) - 1.) > 1e-6
                    or isinstance(offset_plane, bool)
                    or not isinstance(offset_plane, (int, float))
                    or not np.isfinite(float(offset_plane)) or 'targetWorld' in episode):
                raise ValueError(f'{side} vertical-only native contact plane is invalid')
        if np.any(episodes[start:end + 1]):
            raise ValueError(f'{side} native contact episodes overlap')
        if not np.all(active[start:end + 1]):
            raise ValueError(f'{side} native contact episode includes inactive frames')
        for frame_index in range(start, end + 1):
            stored_identity = anchor_ids[frame_index]
            if stored_identity is None:
                # A height-only contact owns a material point and plane, not a
                # tangent XYZ anchor. Its episode span supplies continuity.
                if mode != 'verticalOnly':
                    raise ValueError(
                        f'{side} native contact episode identity does not match track')
            elif stored_identity != anchor:
                raise ValueError(
                    f'{side} native contact episode identity does not match track')
        episodes[start:end + 1] = 1
    if np.any(active != (episodes == 1)):
        raise ValueError(f'{side} active native contact frames need exactly one episode')
    return active, directions / norms[:, None], side_axes / np.linalg.norm(side_axes, axis=1)[:, None], anchor_ids


def suppress_native_foot_pins(pinned, names, tracks, *, support_evidence=None):
    """Drop native-owned foot pins and only their implicit full-sole ankle pins."""
    result = np.asarray(pinned, dtype=bool).copy()
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return result
    if set(tracks) - {'version', 'left', 'right', 'projectionMode'}:
        raise ValueError('contactFootTracks has unsupported fields')
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            continue
        _validated_native_side_track(track, len(result), side)
        name = f'{side}_foot'
        if name in names:
            active = np.asarray(track['active'], dtype=bool)
            result[:, names.index(name)] &= ~active
            ankle_name = f'{side}_ankle'
            if ankle_name not in names or support_evidence is None:
                continue
            from exercise_motion_pkg.support_contacts import (
                ankle_contact_owns_observed_world_anchor, motion_support_contacts,
            )
            from exercise_motion_pkg.contact_exposures import contact_frame_bounds, is_stationary_contact
            explicit = np.zeros(len(result), dtype=bool)
            implicit = np.zeros(len(result), dtype=bool)
            evidence = support_evidence if isinstance(support_evidence, dict) else {}
            support = evidence.get('bodySupport') or {}
            confirmed_support = (
                isinstance(support, dict)
                and support.get('required') is True
                and support.get('status') == 'confirmed')
            contacts = motion_support_contacts(evidence)
            if confirmed_support and ankle_name in (support.get('stationaryJoints') or []):
                from exercise_motion_pkg.fitting.contacts.support_claims import _body_support_has_complete_ground_sole

                # Generated ground soles name the ankle to express stationarity.
                # Their material constraints already reconstruct both joint pins.
                # A separate ankle anchor or restraint retains its own authority.
                generated_sole = (
                    support.get('source') == 'observed_full_cycle_ground_sole_contacts'
                    and _body_support_has_complete_ground_sole(support, side)
                    and not any(row.get('jointName') == ankle_name
                                and row.get('supportKind') == 'observed_stationary_ankle_restraint'
                                for row in contacts))
                if not generated_sole:
                    explicit[:] = True
            for contact in contacts:
                joint = str(contact.get('jointName') or '')
                if (joint not in {ankle_name, name}
                        or contact.get('verticalOnly') is True
                        or (contact.get('contactState') == 'toe_only'
                            and contact.get('verticalOnly') is not False)
                        or not is_stationary_contact(contact)):
                    continue
                try:
                    start, end = contact_frame_bounds(contact, len(result))
                except (TypeError, ValueError):
                    continue
                if end < start:
                    continue
                if joint == name and contact.get('contactState') == 'full_sole':
                    implicit[start:end + 1] = True
                elif joint == ankle_name:
                    # A reconstructed source-pose ankle position is a prior, not
                    # an observed world pin: it must not suppress the verified
                    # native full-sole material rows that own the same frames.
                    if ankle_contact_owns_observed_world_anchor(contact, evidence):
                        explicit[start:end + 1] = True
                    else:
                        implicit[start:end + 1] = True
            result[:, names.index(ankle_name)] &= ~(active & implicit & ~explicit)
    return result


def validate_native_contact_track_geometry(points, names, side_axes, tracks,
                                           native_geometry, foot_scale):
    """Verify cached local offsets equal their bound point on the native shoe mesh."""
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame, validated_native_foot_geometry
    points = np.asarray(points, dtype=float)
    names = list(names)
    geometry = validated_native_foot_geometry(native_geometry)
    if geometry is None or not np.isfinite(float(foot_scale)) or float(foot_scale) <= 0.:
        raise ValueError('native contact geometry authority is unavailable')
    if points.ndim != 3 or points.shape[1:] != (len(names), 3) or not np.isfinite(points).all():
        raise ValueError('native contact geometry points are malformed')
    triangles = shoe_triangles()
    for side in ('left', 'right'):
        track = tracks.get(side) if isinstance(tracks, dict) else None
        if track is None:
            continue
        _validated_native_side_track(track, len(points), side)
        axes = np.asarray(side_axes[side], dtype=float)
        ankle_i, foot_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        if axes.shape != (len(points), 3) or not np.isfinite(axes).all():
            raise ValueError(f'{side} native contact pose-side axes are unavailable')
        side_geometry = geometry['sides'][side]
        # The native shoe builder accepts a frame batch. Evaluate exactly
        # the same mesh at every key, including inactive keys, once per side.
        ankles, feet = points[:, ankle_i], points[:, foot_i]
        shoes = shoe_vertices(ankles, feet, axes, None, float(foot_scale),
                              native_geometry=side_geometry)
        forward, lateral, up, lengths = native_foot_bone_frame(ankles, feet, axes)
        reference_length = float(side_geometry['ankleToFootJointLengthMeters'])
        for episode in track['episodes']:
            triangle_index = episode['triangleIndex']
            if triangle_index >= len(triangles):
                raise ValueError(f'{side} native contact triangle index is outside shoe topology')
            bary = np.asarray(episode['barycentric'], dtype=float)
            local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
            frames = slice(episode['startFrame'], episode['endFrame'] + 1)
            actual = np.einsum('v,fvc->fc', bary, shoes[frames][:, triangles[triangle_index]])
            offset = ((forward[frames] * local[0] + lateral[frames] * local[1] + up[frames] * local[2])
                      * (lengths[frames] / reference_length))
            expected = ankles[frames] + offset
            if not np.allclose(actual, expected, atol=1e-8, rtol=0.):
                raise ValueError(f'{side} native contact cache differs from its mesh binding')
    return True
