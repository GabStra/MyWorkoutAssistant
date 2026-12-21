"""Compute material, skeletal and shoe contact residuals and enforce geometric limits."""
from __future__ import annotations

import numpy as np
from ...kinematic_policy import SUPPORT_TOLERANCE_METERS as TOLERANCE_METERS
from ...render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES as _NATIVE_SHOE_SOLE_RING_VERTICES
from ...support_masks import _mapped_contact_mask, _support_source_frame_count, _timed_support_joint_names, support_contact_masks
from ...surface_binding import evidence_is_complete, support_evidence
from .inferred_playback import (
    _inferred_playback_proof, _inferred_proof_matches,
)
from .support_readiness import (
    support_contact_readiness,
)


POLICY_VERSION = 5


def _native_fullsole_coverage(evidence, side, frame_count, frame_positions=None):
    """Return frames covered by a validated native full-sole plane episode."""
    tracks = evidence.get('_nativeFootMaterialTracks')
    track = tracks.get(side) if isinstance(tracks, dict) and tracks.get('version') == 2 else None
    if not isinstance(track, dict):
        return np.zeros(frame_count, dtype=bool)
    try:
        from ...contact_tracks import _validated_native_side_track
        active, _, _, _ = _validated_native_side_track(track, len(track['active']), side)
        positions = (np.arange(frame_count, dtype=float) if frame_positions is None
                     else np.asarray(frame_positions, dtype=float))
        if positions.shape != (frame_count,) or not np.isfinite(positions).all():
            raise ValueError('native full-sole coverage clock is invalid')
        coverage = np.zeros(frame_count, dtype=bool)
        for episode in track['episodes']:
            if (episode.get('regionRole') == 'full_sole'
                    and np.asarray(episode.get('surfaceNormal'), dtype=float).shape == (3,)
                    and np.isfinite(float(episode.get('planeOffsetMeters')))):
                in_episode = ((positions >= episode['startFrame'] - 1e-9)
                              & (positions <= episode['endFrame'] + 1e-9))
                if (int(episode['startFrame']) == 0
                        and int(episode['endFrame']) == len(active) - 1
                        and active[0] and active[-1]):
                    in_episode |= (positions >= len(active) - 1 - 1e-9) & (positions < len(active))
                coverage |= in_episode
        return coverage & np.asarray([
            0 <= value < len(active) and active[int(np.clip(np.floor(value), 0, len(active)-1))]
            for value in positions], dtype=bool)
    except (KeyError, TypeError, ValueError, IndexError, OverflowError):
        return np.zeros(frame_count, dtype=bool)


def _missing_material_sole_pitch_sides(evidence, names=None, frame_count=None,
                                       frame_positions=None, full_sole_active=None):
    """Require legacy pitch only where no validated native fullsole plane is bound."""
    pitches = (evidence.get('materialFootRestPitchRadians')
               or evidence.get('footRestPitchRadians') or {})
    if full_sole_active is None and names is not None and frame_count is not None:
        full_sole_active = full_sole_contact_masks(
            evidence, names, frame_count, frame_positions=frame_positions)
    missing = []
    for contact in evidence.get('soleContacts', []):
        joints = contact.get('joints') or []
        if len(joints) != 3:
            continue
        side = str(joints[1]).split('_', 1)[0]
        try:
            pitch = float(pitches[side])
        except (KeyError, TypeError, ValueError, OverflowError):
            pitch_missing = True
        else:
            pitch_missing = not np.isfinite(pitch)
        if pitch_missing:
            if (names is not None and full_sole_active is not None
                    and len(joints) == 3 and joints[1] in names and joints[2] in names):
                sole_active = (full_sole_active[:, names.index(joints[1])] &
                               full_sole_active[:, names.index(joints[2])])
                native_active = _native_fullsole_coverage(
                    evidence, side, len(sole_active), frame_positions)
                if not np.any(sole_active & ~native_active):
                    continue
            missing.append(side)
            continue
    return sorted(set(missing))


def chain_support_plane(chain, evidence):
    """Use observed anchors instead of letting a free endpoint lower clearance."""
    normal = np.asarray(chain['normal'], dtype=float)
    normal /= np.linalg.norm(normal)
    for group in evidence.get('coplanarGroups', []):
        group_normal = np.asarray(group['normal'], dtype=float)
        group_normal /= np.linalg.norm(group_normal)
        if (set(chain['endpoints']).intersection(group['joints'])
                and len(set(group['joints'])-set(chain['joints'])-set(chain['endpoints'])) > 0
                and abs(np.dot(normal, group_normal)) > 1.-1e-6):
            return group
    return None


def _body_surface_contact_columns(record):
    mode = record.get('contactMode')
    if mode == 'rolling':
        return 1
    points = len((record.get('patchBinding') or {}).get('points') or [])
    if points <= 0:
        return 1
    polygon_columns = 1 if (record.get('surfaceEstimate') or {}).get('polygonWorld') else 0
    # Every stationary/sliding contact also owns one whole-material
    # nonpenetration row, independent of the binding's patch point.
    return points * ((3 if mode == 'stationary' else 1) + polygon_columns) + 1


def _surface_polygon_outside_distances(points, polygon, normal):
    """Distance of 3D points outside a finite planar polygon, in meters."""
    points = np.asarray(points, dtype=float)
    polygon = np.asarray(polygon, dtype=float)
    normal = np.asarray(normal, dtype=float)
    if (points.ndim != 2 or points.shape[1] != 3 or polygon.ndim != 2
            or polygon.shape[1] != 3 or len(polygon) < 3
            or not np.isfinite(points).all() or not np.isfinite(polygon).all()
            or normal.shape != (3,) or not np.isfinite(normal).all()):
        raise ValueError('body_surface_contact_polygon_unsupported')
    axis = np.eye(3)[int(np.argmin(np.abs(normal)))]
    tangent_one = np.cross(normal, axis)
    tangent_one /= max(np.linalg.norm(tangent_one), 1e-12)
    tangent_two = np.cross(normal, tangent_one)
    projected_polygon = np.stack((polygon @ tangent_one, polygon @ tangent_two), axis=1)
    projected_points = np.stack((points @ tangent_one, points @ tangent_two), axis=1)
    edges = np.roll(projected_polygon, -1, axis=0) - projected_polygon
    lengths_squared = np.einsum('ij,ij->i', edges, edges)
    if np.any(lengths_squared <= 1e-16):
        raise ValueError('body_surface_contact_polygon_unsupported')
    relative = projected_points[:, None, :] - projected_polygon[None, :, :]
    fractions = np.clip(np.einsum('pvi,vi->pv', relative, edges) / lengths_squared, 0., 1.)
    nearest = projected_polygon[None, :, :] + fractions[:, :, None] * edges[None, :, :]
    edge_distances = np.linalg.norm(projected_points[:, None, :] - nearest, axis=2)
    outside_distance = np.min(edge_distances, axis=1)
    inside = np.zeros(len(projected_points), dtype=bool)
    x, y = projected_points.T
    for index, start in enumerate(projected_polygon):
        end = projected_polygon[(index + 1) % len(projected_polygon)]
        crosses = ((start[1] > y) != (end[1] > y)) & (
            x < (end[0] - start[0]) * (y - start[1]) /
            (end[1] - start[1] + np.finfo(float).tiny) + start[0])
        inside ^= crosses
    return np.where(inside, 0., outside_distance)


def _body_surface_contact_frame_map(record, count, frame_positions=None):
    positions = (np.arange(count, dtype=float) if frame_positions is None
                 else np.asarray(frame_positions, dtype=float))
    if positions.shape != (count,) or not np.isfinite(positions).all():
        return None, 'body_surface_contact_fit_clock_invalid'
    rows = [row for row in (record.get('sourceEvidence') or {}).get('observations') or []
            if row.get('contactState') == 'direct_contact' and row.get('visible') is True]
    if not rows:
        return None, 'body_surface_contact_has_no_direct_samples'
    active = np.zeros(count, dtype=bool)
    for row in rows:
        source_index = row.get('sourcePoseFrameIndex')
        if isinstance(source_index, bool) or not isinstance(source_index, int):
            return None, 'body_surface_contact_source_frame_index_invalid'
        matches = np.flatnonzero(np.abs(positions - source_index) <= 1e-6)
        # Contacts outside this selected fit window are not missing evidence;
        # a repeated source key may map to multiple playback rows. Fractional
        # positions never match and therefore never inherit a nearby contact.
        active[matches] = True
    return active, None


def _body_surface_penetration(primitive, normal, offset, polygon):
    """Whole-native penetration below a support; positive gap is allowed."""
    from ...body_surface_geometry import native_min_signed_distance
    minimum_distance = native_min_signed_distance(
        primitive['vertices'], primitive['triangles'], normal, offset, polygon)
    return np.where(
        np.isfinite(minimum_distance), np.minimum(minimum_distance, 0.), 0.)


def _body_surface_contact_residuals(points, names, evidence, *, frame_positions=None):
    """Material-patch surface residuals on directly observed source samples only."""
    records = evidence.get('bodySurfaceContacts') or []
    count = len(points)
    if not records and not evidence.get('_bodySurfaceContactErrors'):
        return np.empty((count, 0)), []
    columns = []
    declared_errors = list(evidence.get('_bodySurfaceContactErrors') or [])
    errors = list(declared_errors)
    if frame_positions is None:
        selected_mapping = evidence.get('_fitFrameStateIndices')
        if isinstance(selected_mapping, list) and len(selected_mapping) == count:
            frame_positions = selected_mapping
    meshes = None
    for record in records:
        mode = record.get('contactMode')
        width = _body_surface_contact_columns(record)
        active, mapping_error = _body_surface_contact_frame_map(
            record, count, frame_positions)
        if active is None:
            errors.append(mapping_error or 'body_surface_contact_mapping_unresolved')
            columns.append(np.full((count, width), 2. * TOLERANCE_METERS))
            continue
        try:
            if meshes is None:
                from ...body_surface_geometry import body_surface_primitive_meshes
                binding = {}
                native_foot_geometry = evidence.get('nativeFootGeometry')
                if native_foot_geometry is not None:
                    binding['nativeFootGeometry'] = native_foot_geometry
                meshes = body_surface_primitive_meshes(
                    points, names, binding=binding)
            from ...body_surface_geometry import evaluate_contact_patch
            patch_points = evaluate_contact_patch(meshes, record['patchBinding'])
            estimate = record['surfaceEstimate']
            normal = np.asarray(estimate['normal'], dtype=float)
            offset = float(estimate['offsetMeters'])
            primitive = meshes[record['patchBinding']['primitiveId']]
            if mode == 'rolling':
                polygon_world = estimate.get('polygonWorld')
                if polygon_world is not None:
                    # A finite support footprint confines the admissible
                    # contact to material over the bench. Clipping each native
                    # triangle to the polygon ignores legitimate overhang past
                    # the edge, and an active frame whose material misses the
                    # footprint yields +inf (a hard, non-finite failure).
                    from ...body_surface_geometry import native_min_signed_distance
                    minimum_distance = native_min_signed_distance(
                        primitive['vertices'], primitive['triangles'],
                        normal, offset, np.asarray(polygon_world, dtype=float))
                else:
                    vertex_distances = np.einsum(
                        'fvc,c->fv', primitive['vertices'], normal) - offset
                    # Signed minimum over the complete bound mesh gives both the
                    # contact gap (>0) and deepest penetration (<0), while
                    # allowing the supporting material point to migrate during
                    # rolling.
                    minimum_distance = np.min(vertex_distances, axis=1)
                residual = np.where(active[:, None], minimum_distance[:, None], 0.)
            elif mode == 'sliding':
                penetration = _body_surface_penetration(
                    primitive, normal, offset, estimate.get('polygonWorld'))
                signed_distance = np.einsum('fpc,c->fp', patch_points, normal) - offset
                residual_parts = [signed_distance]
                if estimate.get('polygonWorld'):
                    outside = _surface_polygon_outside_distances(
                        patch_points.reshape(-1, 3), estimate['polygonWorld'], normal
                    ).reshape(count, -1)
                    residual_parts.append(outside)
                residual = np.concatenate(
                    residual_parts + [penetration[:, None]], axis=1)
                residual = np.where(active[:, None], residual, 0.)
            elif mode == 'stationary':
                penetration = _body_surface_penetration(
                    primitive, normal, offset, estimate.get('polygonWorld'))
                signed_distance = np.einsum('fpc,c->fp', patch_points, normal) - offset
                active_rows = np.flatnonzero(active)
                reference = patch_points[active_rows[0]]
                axis = np.eye(3)[int(np.argmin(np.abs(normal)))]
                tangent_one = np.cross(normal, axis)
                tangent_one /= max(np.linalg.norm(tangent_one), 1e-12)
                tangent_two = np.cross(normal, tangent_one)
                displacement = patch_points - reference[None, :, :]
                tangent_one_delta = np.einsum('fpc,c->fp', displacement, tangent_one)
                tangent_two_delta = np.einsum('fpc,c->fp', displacement, tangent_two)
                residual_parts = [signed_distance, tangent_one_delta, tangent_two_delta]
                if estimate.get('polygonWorld'):
                    outside = _surface_polygon_outside_distances(
                        patch_points.reshape(-1, 3), estimate['polygonWorld'], normal
                    ).reshape(count, -1)
                    residual_parts.append(outside)
                residual = np.concatenate([
                    np.stack(residual_parts, axis=-1).reshape(count, -1),
                    penetration[:, None],
                ], axis=1)
                residual = np.where(active[:, None], residual, 0.)
            else:
                raise ValueError('body_surface_contact_mode_unsupported')
            if residual.shape != (count, width) or not np.isfinite(residual).all():
                raise ValueError('body_surface_contact_residual_shape_invalid')
            columns.append(residual)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            errors.append(f"body_surface_contact_{record.get('contactId')}_geometry_unavailable:{exc}")
            columns.append(np.full((count, width), 2. * TOLERANCE_METERS))
    if declared_errors:
        columns.append(np.full((count, len(declared_errors)), 2. * TOLERANCE_METERS))
    return np.concatenate(columns, axis=1) if columns else np.empty((count, 0)), errors


def _body_surface_contact_validation(points, names, evidence, *, frame_positions=None):
    residuals, errors = _body_surface_contact_residuals(
        points, names, evidence, frame_positions=frame_positions)
    if not evidence.get('bodySurfaceContacts') and not evidence.get('_bodySurfaceContactErrors'):
        return {'required': False, 'passed': True}
    maximum = float(np.max(np.abs(residuals), initial=0.))
    reasons = ['body_surface_contact_evidence_unresolved'] if errors else []
    if maximum > TOLERANCE_METERS:
        reasons.append('body_surface_contact_geometry_mismatch')
    return {'required': True, 'passed': not reasons,
            'maximumSurfaceErrorMeters': maximum,
            'toleranceMeters': TOLERANCE_METERS,
            'rejectionReasons': reasons, 'evidenceErrors': errors}


def _native_foot_material_contact_residuals(points, names, evidence, *, frame_positions=None,
                                           side_axes_override=None):
    """Evaluate bound native shoe points without fabricating body-surface source rows."""
    declared_errors = list(evidence.get('_nativeFootMaterialErrors') or [])
    tracks = evidence.get('_nativeFootMaterialTracks')
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        if declared_errors:
            return np.full((len(points), len(declared_errors)), 2. * TOLERANCE_METERS), declared_errors
        return np.empty((len(points), 0)), []
    from ...native_foot_geometry import validated_native_foot_geometry
    from ...shoe_geometry import foot_scale_from_pose, shoe_vertices
    from ...shoe_regions import shoe_triangles
    native = validated_native_foot_geometry(evidence.get('nativeFootGeometry'))
    if native is None:
        errors = declared_errors or ['native_foot_material_geometry_unavailable']
        return np.full((len(points), len(errors)), 2. * TOLERANCE_METERS), errors
    positions = (np.arange(len(points), dtype=float) if frame_positions is None
                 else np.asarray(frame_positions, dtype=float))
    if positions.shape != (len(points),) or not np.isfinite(positions).all():
        return np.full((len(points), 1), 2. * TOLERANCE_METERS), [
            'native_foot_material_fit_clock_invalid']
    if '_nativeFootScale' in evidence:
        scale = float(evidence['_nativeFootScale'])
    else:
        scale = float(foot_scale_from_pose(points[0], names))
    if not np.isfinite(scale) or scale <= 0.:
        return np.full((len(points), 1), 2. * TOLERANCE_METERS), [
            'native_foot_material_foot_scale_invalid']
    triangles = shoe_triangles()
    errors, columns = list(declared_errors), []
    axes_at_positions = {}
    if declared_errors:
        columns.append(np.full((len(points), len(declared_errors)), 2. * TOLERANCE_METERS))
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            continue
        try:
            ankle_i, foot_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
            directions = np.asarray(track['directions'], dtype=float)
            override = (side_axes_override or {}).get(side)
            side_axes = np.asarray(track['sideAxes'] if override is None else override,
                                   dtype=float)
            if (directions.shape != (len(tracks[side]['active']), 3)
                    or side_axes.ndim != 2 or side_axes.shape[1] != 3
                    or not np.isfinite(side_axes).all()
                    or (override is None and side_axes.shape != directions.shape)
                    or (override is not None and len(side_axes) != len(points))):
                raise ValueError('native material track basis is malformed')
            count = len(directions)
            if len(points) != count and np.max(positions, initial=0.) >= count:
                raise ValueError('native material track frame map is unavailable')
        except (KeyError, ValueError, IndexError) as exc:
            errors.append(f'native_foot_material_{side}_track_unavailable:{exc}')
            columns.append(np.full((len(points), 1), 2. * TOLERANCE_METERS))
            continue
        if override is None:
            first = np.clip(np.floor(positions).astype(int), 0, count - 1)
            last = np.clip(first + 1, 0, count - 1)
            alpha = (positions - np.floor(positions))[:, None]
            axis_rows = side_axes[first] * (1. - alpha) + side_axes[last] * alpha
        else:
            axis_rows = side_axes
        axes_at_positions[side] = axis_rows
        from ...contact_sampling import (
            _native_episode_by_frame, _native_lowest_admissible_sole_points,
            is_native_rolling_interval_episode, native_rolling_interval_continues,
        )
        episode_by_frame = _native_episode_by_frame(track)
        for episode in track.get('episodes') or []:
            try:
                normal = np.asarray(episode['surfaceNormal'], dtype=float)
                plane_offset = float(episode['planeOffsetMeters'])
                triangle_index = int(episode['triangleIndex'])
                bary = np.asarray(episode['barycentric'], dtype=float)
                if (normal.shape != (3,) or abs(np.linalg.norm(normal) - 1.) > 1e-6
                        or not 0 <= triangle_index < len(triangles) or bary.shape != (3,)
                        or not np.isfinite(bary).all() or np.any(bary < 0.)
                        or not np.isclose(bary.sum(), 1., atol=1e-6, rtol=0.)):
                    raise ValueError('native material binding is malformed')
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                errors.append(f'native_foot_material_{side}_binding_unavailable:{exc}')
                columns.append(np.full((len(points), 1), 2. * TOLERANCE_METERS))
                continue
            rolling = is_native_rolling_interval_episode(episode)
            if rolling:
                next_episode = episode_by_frame.get(int(episode['endFrame']) + 1)
                if native_rolling_interval_continues(episode, next_episode):
                    # Fractional samples belong to this rolling interval until
                    # the next qualified key; the next key owns itself.
                    active = ((positions >= int(episode['startFrame']) - 1e-9)
                              & (positions < int(next_episode['startFrame']) - 1e-9))
                else:
                    active = ((positions >= int(episode['startFrame']) - 1e-9)
                              & (positions <= int(episode['endFrame']) + 1e-9))
            else:
                active = (positions >= int(episode['startFrame']) - 1e-9) & (
                    positions <= int(episode['endFrame']) + 1e-9)
                track_active = track.get('active')
                if (int(episode['startFrame']) == 0 and int(episode['endFrame']) == count - 1
                        and isinstance(track_active, (list, tuple, np.ndarray))
                        and len(track_active) == count
                        and bool(track_active[0]) and bool(track_active[-1])):
                    active |= (positions >= count - 1 - 1e-9) & (positions < count)
            ankle, foot = points[:, ankle_i], points[:, foot_i]
            vector = foot - ankle
            lengths = np.linalg.norm(vector, axis=1)
            if np.any(lengths <= 1e-9):
                errors.append(f'native_foot_material_{side}_zero_bone')
                columns.append(np.full((len(points), 1), 2. * TOLERANCE_METERS))
                continue
            forward = vector / lengths[:, None]
            lateral = axis_rows - forward * np.sum(axis_rows * forward, axis=1, keepdims=True)
            lateral_length = np.linalg.norm(lateral, axis=1)
            if np.any(lateral_length <= 1e-9):
                errors.append(f'native_foot_material_{side}_side_axis_collinear')
                columns.append(np.full((len(points), 1), 2. * TOLERANCE_METERS))
                continue
            lateral /= lateral_length[:, None]
            shoes = shoe_vertices(
                ankle, foot, lateral, None, scale,
                native_geometry=native['sides'][side])
            if rolling:
                # Evaluate the moving lowest admissible sole point only at the
                # samples this interval owns; the fixed barycentric point stays
                # as the episode's own stored identity. Reuse the shoe vertices
                # already built for this side instead of rebuilding one shoe per
                # active sample, while keeping the same region clipping,
                # triangle/corner order and first-tie selection.
                lowest = np.zeros((len(points), 3), dtype=float)
                active_indices = np.flatnonzero(active)
                if active_indices.size:
                    role = str(episode.get('regionRole') or 'full_sole')
                    lowest[active_indices], _ = _native_lowest_admissible_sole_points(
                        ankle[active_indices], foot[active_indices],
                        lateral[active_indices],
                        np.broadcast_to(normal, (active_indices.size, 3)),
                        [role] * active_indices.size,
                        native['sides'][side], scale,
                        mesh=shoes[active_indices])
                contact_error = np.where(
                    active[:, None], (lowest @ normal - plane_offset)[:, None], 0.)
            else:
                from ...body_surface_geometry import evaluate_contact_patch
                primitive_id = episode['primitiveId']
                material = evaluate_contact_patch(
                    {primitive_id: {'vertices': shoes, 'triangles': triangles}},
                    {'primitiveId': primitive_id,
                     'points': [{'triangleIndex': triangle_index,
                                 'barycentric': bary.tolist()}]})[:, 0]
                if episode.get('mode') == 'verticalOnly':
                    contact_error = (material @ normal - plane_offset)[:, None]
                else:
                    target = np.asarray(episode['targetWorld'], dtype=float)
                    contact_error = material - target
            penetration = np.minimum(np.min(shoes @ normal - plane_offset, axis=1), 0.)[:, None]
            residual_parts = [contact_error, penetration]
            if episode.get('regionRole') == 'full_sole':
                # The native rendered shoe uses three 8-vertex rings. Vertices
                # 5/6 in each ring are the heel, midfoot, and forefoot sole edge
                # samples; constrain those actual mesh points to the observed
                # plane so a fixed barycentric anchor cannot hide a lifted heel.
                # A rolling interval must not flatten its changing sole, but the
                # column shape is kept stable with an inactive zero block.
                if rolling:
                    residual_parts.append(np.zeros(
                        (len(points), len(_NATIVE_SHOE_SOLE_RING_VERTICES))))
                else:
                    sole_vertices = shoes[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
                    residual_parts.append(
                        np.einsum('fvc,c->fv', sole_vertices, normal) - plane_offset)
            residual = np.concatenate(residual_parts, axis=1)
            columns.append(np.where(active[:, None], residual, 0.))
    if evidence.get('_nativeFootMirrorRequired') is True and all(
            f'{side}_{joint}' in names for side in ('left', 'right')
            for joint in ('hip', 'ankle', 'foot')):
        try:
            hip_axis = (points[:, names.index('right_hip')]
                        - points[:, names.index('left_hip')])
            # Canonical stance reflection is a vertical sagittal plane. Hip
            # height asymmetry must not tilt that plane and reflect foot
            # material through the ground; the world-up direction is shared.
            hip_axis[:, 1] = 0.
            hip_length = np.linalg.norm(hip_axis, axis=1, keepdims=True)
            if np.any(hip_length <= 1e-9):
                raise ValueError('bilateral hip reflection axis is degenerate')
            hip_axis /= hip_length
            left_forward = points[:, names.index('left_foot')] - points[:, names.index('left_ankle')]
            right_forward = points[:, names.index('right_foot')] - points[:, names.index('right_ankle')]
            left_forward /= np.maximum(np.linalg.norm(left_forward, axis=1, keepdims=True), 1e-9)
            right_forward /= np.maximum(np.linalg.norm(right_forward, axis=1, keepdims=True), 1e-9)
            left_axis = np.asarray((side_axes_override or {}).get(
                'left', tracks['left']['sideAxes']), dtype=float)
            right_axis = np.asarray((side_axes_override or {}).get(
                'right', tracks['right']['sideAxes']), dtype=float)
            left_axis -= left_forward * np.sum(left_axis * left_forward, axis=1, keepdims=True)
            right_axis -= right_forward * np.sum(right_axis * right_forward, axis=1, keepdims=True)
            left_axis /= np.maximum(np.linalg.norm(left_axis, axis=1, keepdims=True), 1e-9)
            right_axis /= np.maximum(np.linalg.norm(right_axis, axis=1, keepdims=True), 1e-9)
            reflected_forward = right_forward - 2. * hip_axis * np.sum(
                right_forward * hip_axis, axis=1, keepdims=True)
            reflected_axis = right_axis - 2. * hip_axis * np.sum(
                right_axis * hip_axis, axis=1, keepdims=True)
            # The side axis is cross(forward, up), an axial vector under
            # reflection; unlike forward it picks up the determinant sign.
            left_ankle = points[:, names.index('left_ankle')]
            right_ankle = points[:, names.index('right_ankle')]
            left_mesh = shoe_vertices(
                left_ankle, points[:, names.index('left_foot')], left_axis,
                None, scale, native_geometry=native['sides']['left'])
            right_mesh = shoe_vertices(
                right_ankle, points[:, names.index('right_foot')], right_axis,
                None, scale, native_geometry=native['sides']['right'])
            left_relative, right_relative = (left_mesh - left_ankle[:, None, :],
                                             right_mesh - right_ankle[:, None, :])
            forward_reach = np.maximum(
                np.max(np.abs(np.sum(left_relative * left_forward[:, None, :], axis=2)), axis=1),
                np.max(np.abs(np.sum(right_relative * right_forward[:, None, :], axis=2)), axis=1))
            lateral_reach = np.maximum(
                np.max(np.abs(np.sum(left_relative * left_axis[:, None, :], axis=2)), axis=1),
                np.max(np.abs(np.sum(right_relative * right_axis[:, None, :], axis=2)), axis=1))
            # Convert orientation-vector disagreement into the displacement it
            # creates at the actual rendered shoe's longitudinal and lateral
            # extents. These residuals are therefore meters, like the geometry
            # tolerance, rather than unitless direction deltas.
            columns.append(np.concatenate((
                (left_forward - reflected_forward) * forward_reach[:, None],
                (left_axis + reflected_axis) * lateral_reach[:, None]), axis=1))
        except (KeyError, ValueError, TypeError, IndexError) as exc:
            errors.append(f'native_foot_material_bilateral_orientation_unavailable:{exc}')
            columns.append(np.full((len(points), 6), 2. * TOLERANCE_METERS))
    fit_constraints = evidence.get('_nativeFullsoleFitConstraints')
    if isinstance(fit_constraints, dict):
        first = np.clip(np.floor(positions).astype(int), 0, count - 1)
        last = np.clip(np.ceil(positions).astype(int), 0, count - 1)
        alpha = (positions - np.floor(positions))[:, None]
        for side, values in (fit_constraints.get('orientationTargets') or {}).items():
            try:
                active = np.asarray(values['active'], dtype=bool)
                target_axes = np.asarray(values['sideAxes'], dtype=float)
                current_axes = np.asarray(axes_at_positions[side], dtype=float)
                if (active.shape != (len(tracks[side]['active']),)
                        or target_axes.shape != (len(active), 3)
                        or current_axes.shape != (len(points), 3)
                        or len(points) != len(active)):
                    raise ValueError('native full-sole fit orientation binding is malformed')
                rows = active[first] & active[last]
                target = target_axes[first] * (1. - alpha) + target_axes[last] * alpha
                # A stationary full-sole material episode fixes its carried
                # lateral axis as well as its anchor and plane. Keep this fit
                # target separate from source observations and source pins.
                columns.append(np.where(rows[:, None], scale * (current_axes - target), 0.))
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                errors.append(f'native_foot_material_{side}_fit_orientation_unavailable:{exc}')
                columns.append(np.full((len(points), 3), 2. * TOLERANCE_METERS))
    if not columns:
        return np.empty((len(points), 0)), errors
    return np.concatenate(columns, axis=1), errors


def geometry_errors(points, names, evidence, *, frame_positions=None, bounded=False,
                    native_side_axes=None):
    """Plane equality and one-sided chain clearance in observed contact time."""
    errors = []
    active, _ = support_contact_masks(
        evidence, names, len(points), frame_positions=frame_positions)
    full_sole_active = full_sole_contact_masks(
        evidence, names, len(points), frame_positions=frame_positions)
    missing_pitch_sides = set(_missing_material_sole_pitch_sides(
        evidence, names, len(points), frame_positions, full_sole_active))
    native_fullsole = {
        side: _native_fullsole_coverage(evidence, side, len(points), frame_positions)
        for side in ('left', 'right')}
    for contact in evidence.get('soleContacts', []):
        _, ankle, toe = (points[:, names.index(n)] for n in contact['joints'])
        side = str(contact['joints'][1]).split('_', 1)[0]
        sole_active = (full_sole_active[:, names.index(contact['joints'][1])] &
                       full_sole_active[:, names.index(contact['joints'][2])])
        native_active = native_fullsole.get(side, np.zeros(len(points), dtype=bool))
        legacy_active = sole_active & ~native_active
        if side in missing_pitch_sides:
            # Keep optimizer residuals finite while making absent geometry
            # authority impossible to satisfy where the legacy proxy remains
            # authoritative. A toe-only episode cannot replace heel geometry.
            errors.append(np.where(legacy_active, 2. * TOLERANCE_METERS, 0.)[:, None])
            continue
        normal = np.asarray(contact['normal'], dtype=float)
        normal /= np.linalg.norm(normal)
        pitches = evidence.get('materialFootRestPitchRadians') or evidence.get('footRestPitchRadians') or {}
        try:
            rest_pitch = float(pitches.get(side, 0.))
        except (AttributeError, TypeError, ValueError, OverflowError):
            rest_pitch = 0.
        error = _material_sole_plane_error(ankle, toe, normal, rest_pitch)
        errors.append(np.where(legacy_active, error, 0.)[:, None])
    for group in evidence.get('coplanarGroups', []):
        indices = [names.index(n) for n in group['joints']]
        normal = np.asarray(group['normal'], dtype=float)
        normal /= np.linalg.norm(normal)
        heights = points[:, indices] @ normal
        group_active = np.logical_and.reduce([active[:, index] for index in indices])
        errors.append(np.where(group_active[:, None], heights[:, 1:] - heights[:, :1], 0.))
        if 'planeOffsetMeters' in group:
            errors.append(np.where(group_active[:, None],
                                   heights[:, :1]-float(group['planeOffsetMeters']), 0.))
    for chain in evidence.get('nonPenetrationChains', []):
        normal = np.asarray(chain['normal'], dtype=float)
        normal /= np.linalg.norm(normal)
        plane = chain_support_plane(chain, evidence)
        if plane is not None:
            # Endpoints are also subject to the observed support: otherwise a
            # lowered neck can redefine a sloping chord that legitimizes sag.
            anchor_index = names.index(plane['joints'][0])
            anchor = points[:, anchor_index]
            chain_active = active[:, anchor_index]
            for name in dict.fromkeys(chain['joints']+chain['endpoints']):
                error = np.minimum((points[:, names.index(name)]-anchor) @ normal, 0.)
                errors.append(np.where(chain_active, error, 0.)[:, None])
            continue
        start, end = (points[:, names.index(n)] for n in chain['endpoints'])
        chain_active = active[:, names.index(chain['endpoints'][0])] & active[:, names.index(chain['endpoints'][1])]
        direction = end - start
        denominator = np.maximum(np.sum(direction * direction, axis=-1), 1e-12)
        for name in chain['joints']:
            point = points[:, names.index(name)]
            ratio = np.clip(np.sum((point-start)*direction, axis=-1)/denominator, 0., 1.)
            chord = start + ratio[:, None]*direction
            error = np.minimum(np.sum((point-chord)*normal, axis=-1), 0.)
            errors.append(np.where(chain_active, error, 0.)[:, None])
    for joint in evidence.get('_floorMaterialContacts', []):
        region = _floor_material_region(points, names, evidence, joint, frame_positions)
        minimum = region[:, :, 1].min(axis=1)-evidence['_renderFloorY']
        if bounded:
            minimum = np.minimum(minimum, 0.) + np.maximum(minimum - TOLERANCE_METERS, 0.)
        errors.append(np.where(active[:, names.index(joint)], minimum, np.minimum(minimum, 0.))[:, None])
    body_surface_errors, _ = _body_surface_contact_residuals(
        points, names, evidence, frame_positions=frame_positions)
    if body_surface_errors.shape[1]:
        errors.append(body_surface_errors)
    native_errors, _ = _native_foot_material_contact_residuals(
        points, names, evidence, frame_positions=frame_positions,
        side_axes_override=native_side_axes)
    if native_errors.shape[1]:
        errors.append(native_errors)
    return np.concatenate(errors, axis=1) if errors else np.empty((len(points), 0))


def candidate_material_evidence(points, names, evidence):
    """Predict the same material frames native playback builds from stored joints."""
    if not evidence.get('_floorMaterialContacts'):
        return evidence
    from ...render_geometry import material_body_axes, material_leg_sides
    frames = [{'joints': dict(zip(names, row.tolist()))} for row in points]
    return {**evidence, '_materialReferencePoints': points,
            '_materialBodyAxes': material_body_axes(points, names),
            '_materialLegSides': material_leg_sides(frames, loopable=bool(evidence.get('_materialLoopable')))}


def _floor_material_region(points, names, evidence, joint, positions):
    from ...render_geometry import knee_support_region
    side = joint.split('_')[0]
    tracks = evidence.get('_materialLegSides') or []
    # A one-pose calibration uses the representative source material frame;
    # trajectory/dense callers supply their actual source frame positions.
    positions = (np.full(len(points),evidence['_materialCalibrationPosition'])
                 if positions is None and '_materialCalibrationPosition' in evidence else
                 np.linspace(0, max(0,len(tracks)-1),len(points))
                 if positions is None else np.asarray(positions))
    key = side+'_knee->'+side+'_ankle'
    axes = np.asarray([row.get(key, [1.,0.,0.]) for row in tracks])
    first = np.floor(positions).astype(int)
    first = np.clip(first, 0, len(axes)-1)
    last = ((first+1) % len(axes) if evidence.get('_materialLoopable') else
            np.minimum(first+1,len(axes)-1))
    alpha = (positions-np.floor(positions))[:,None]
    sampled = axes[first]*(1-alpha)+axes[last]*alpha
    body = evidence.get('_materialBodyAxes')
    # The native renderer holds its stabilized body axes at playbackIndex;
    # only limb-side tracks interpolate toward playbackNextIndex.
    body_sampled = None if body is None else body[first].copy()
    reference = evidence.get('_materialReferencePoints')
    if reference is not None and not evidence.get('_materialFinalValidation'):
        source = np.stack([np.column_stack([
            np.interp(positions,np.arange(len(reference)),reference[:,joint_index,i])
            for i in range(3)]) for joint_index in range(len(names))],axis=1)
        def frame(values):
            unit = lambda a: a / np.maximum(np.linalg.norm(a,axis=1,keepdims=True),1e-12)
            lateral = unit(values[:,names.index('right_hip')]-values[:,names.index('left_hip')])
            up = values[:,names.index('neck')]-values[:,names.index('pelvis')]
            up = unit(up-lateral*np.sum(up*lateral,axis=1)[:,None])
            return np.stack([lateral,up,unit(np.cross(lateral,up))],axis=1)
        source_frame, candidate_frame = frame(source), frame(points)
        if body_sampled is not None:
            local = np.einsum('fai,fbi->fab',body_sampled,source_frame)
            body_sampled = np.einsum('fab,fbi->fai',local,candidate_frame)
        from ...render_geometry import transport_sides
        unit = lambda a: a / np.maximum(np.linalg.norm(a,axis=1,keepdims=True),1e-12)
        a,b = names.index(side+'_knee'),names.index(side+'_ankle')
        sampled = transport_sides(sampled,unit(source[:,b]-source[:,a]),
                                  unit(points[:,b]-points[:,a]),candidate_frame[:,0])
    return knee_support_region(points,names,joint,
        lengths=evidence['_materialSegmentLengths'][side],side_axes=sampled,body_axes=body_sampled)


def full_sole_contact_masks(evidence, names, count, *, frame_positions=None):
    """Identify only timed full-sole frames for shoe-plane constraints."""
    from ...contact_exposures import contact_frame_bounds, is_stationary_contact
    from ...support_contacts import motion_support_contacts

    support = evidence if isinstance(evidence, dict) else {}
    masks = np.zeros((count, len(names)), dtype=bool)
    contacts = motion_support_contacts(support)
    timed_names = _timed_support_joint_names(support)
    for contact in contacts:
        if (contact.get('contactState') != 'full_sole'
                or contact.get('verticalOnly') is True
                or not is_stationary_contact(contact)):
            continue
        try:
            positions = (np.arange(count, dtype=float) if frame_positions is None
                         else np.asarray(frame_positions, dtype=float))
            source_count = (count if frame_positions is None
                            else _support_source_frame_count(support, count, positions))
            active = _mapped_contact_mask(contact, positions, source_count)
        except (TypeError, ValueError):
            continue
        if not np.any(active):
            continue
        name = str(contact.get('jointName') or '')
        joints = [name]
        if name.endswith(('_ankle', '_foot')):
            side = name.split('_', 1)[0]
            joints = [f'{side}_ankle', f'{side}_foot']
        for joint in joints:
            if joint in names:
                masks[active, names.index(joint)] = True
    # Legacy sole geometry has whole-clip scope only for sides with no
    # authoritative contact clock. One side's clock must not erase the other's
    # direct evidence or make an unknown timed state look full-sole.
    for contact in support.get('soleContacts') or []:
        joints = contact.get('joints', [])[1:]
        if not joints:
            continue
        if any(joint in timed_names for joint in joints):
            continue
        for joint in joints:
            if joint in names:
                masks[:, names.index(joint)] = True
    return masks


def _stationary_geometry_contact_masks(
    evidence, names, active, anchor_ids, frame_times, frame_positions=None,
):
    """Add derived ankle stationarity only when a pinned toe has timed full-sole support.

    The resulting mask is used only for physical geometry validation. It does
    not add XYZ pins or change the source contact anchor mask.
    """
    stationary = np.asarray(active, dtype=bool).copy()
    identities = np.asarray(anchor_ids, dtype=object).copy()
    source_count = len(frame_times) if frame_times is not None else 0
    if source_count <= 0:
        return stationary, identities
    from ...contact_constraints import fit_frame_full_sole_masks
    full_sole_by_side = fit_frame_full_sole_masks(
        evidence, frame_times, source_count)
    if frame_positions is None:
        if len(stationary) != source_count:
            return stationary, identities
        positions = np.arange(source_count, dtype=float)
    else:
        positions = np.asarray(frame_positions, dtype=float)
        if positions.shape != (len(stationary),) or not np.isfinite(positions).all():
            return stationary, identities
        if (evidence.get('_materialLoopable') is True and source_count > 0):
            positions = np.mod(positions, source_count)
        else:
            positions = np.clip(positions, 0., max(0, source_count - 1))
    first = np.floor(positions).astype(int)
    last = np.ceil(positions).astype(int)
    if evidence.get('_materialLoopable') is True:
        last %= source_count
    else:
        last = np.clip(last, 0, source_count - 1)
    for side in ('left', 'right'):
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or toe_name not in names:
            continue
        full_sole = np.asarray(full_sole_by_side.get(side), dtype=bool)
        if full_sole.shape != (source_count,):
            continue
        toe = names.index(toe_name)
        ankle = names.index(ankle_name)
        physical_sole = full_sole[first] & full_sole[last]
        derived = physical_sole & stationary[:, toe] & ~stationary[:, ankle]
        stationary[derived, ankle] = True
        identities[derived, ankle] = identities[derived, toe]
    return stationary, identities


def _material_sole_plane_error(ankle, toe, normal, rest_pitch):
    """Signed heel-to-forefoot height using the renderer's calibrated shoe pitch."""
    from ...shoe_geometry import SHOE_LENGTH_RATIO

    ankle = np.asarray(ankle, dtype=float)
    toe = np.asarray(toe, dtype=float)
    normal = np.asarray(normal, dtype=float)
    normal = normal / max(np.linalg.norm(normal), 1e-12)
    vector = toe - ankle
    length = np.linalg.norm(vector, axis=-1)
    forward = vector / np.maximum(length[..., None], 1e-12)
    up = normal - np.sum(normal * forward, axis=-1, keepdims=True) * forward
    up_length = np.linalg.norm(up, axis=-1)
    up = up / np.maximum(up_length[..., None], 1e-12)
    material_forward = (forward * np.cos(rest_pitch)
                        - up * np.sin(rest_pitch))
    # When the ankle-to-toe bone is nearly parallel to the plane normal,
    # sagittal pitch is undefined; retain a strong finite error rather than
    # manufacturing a flat sole orientation from an unstable axis.
    signed_height = -SHOE_LENGTH_RATIO * length * np.sum(material_forward * normal, axis=-1)
    return np.where(up_length > 1e-8, signed_height, SHOE_LENGTH_RATIO * length)


def validate_support_geometry(payload, points=None, names=None, *, frame_positions=None,
                              evidence_override=None, native_side_axes=None,
                              dense_margins_out=None, _inferred_proof=None):
    from ...material_region_support import native_region_geometry
    material = native_region_geometry(payload, points=points, cursors=frame_positions,
                                      dense_margins_out=dense_margins_out)
    skeletal = _validate_skeletal_support_geometry(
        payload, points, names, frame_positions=frame_positions,
        evidence_override=evidence_override, native_side_axes=native_side_axes,
        _inferred_proof=_inferred_proof)
    if not material['required']:
        return skeletal
    return {**skeletal, 'required': True,
            'passed': bool(skeletal['passed'] and material['passed']),
            'materialRegionGeometry': material,
            'rejectionReasons': list(skeletal.get('rejectionReasons', [])) + material['rejectionReasons']}


def validate_final_support_geometry(payload):
    """Recheck unresolved body support with the native candidate-bound proof."""
    observed = validate_support_geometry(payload)
    if (observed.get('passed') is True
            or payload.get('inferredBodySupportGeometry') is None
            or observed.get('evidenceErrors') != ['body_surface_contact_source_review_unresolved']):
        return observed

    from ...rig_sampling import _native_sampling_rig, sample_rig

    try:
        names = payload['jointNames']
        originals = np.asarray([[frame['joints'][name] for name in names]
                                for frame in payload['frames']], dtype=float)
        cyclic = bool((payload.get('loop') or {}).get('enabled'))
        count = len(originals)
        cursors = np.arange((count if cyclic else count - 1) * 4 + (not cyclic)) / 4.
        points = sample_rig(_native_sampling_rig(payload), cursors, wrap=cyclic)
        proof, _ = _inferred_playback_proof(payload, originals, points, names, cursors)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError):
        return observed
    if proof is None:
        return observed
    return validate_support_geometry(payload, _inferred_proof=proof)


def _validate_skeletal_support_geometry(payload, points=None, names=None, *, frame_positions=None,
                                        evidence_override=None, native_side_axes=None,
                                        _inferred_proof=None):
    from .sole_support import materialize_stationary_sole_support
    materialized = materialize_stationary_sole_support(payload)
    evidence = {
        **support_evidence(payload, materialized=materialized),
        **(evidence_override if isinstance(evidence_override, dict) else {}),
        '_materialFinalValidation': True,
    }
    names = names or payload.get('jointNames', [])
    body_surface = {'required': False, 'passed': True}
    if evidence.get('bodySurfaceContacts') or evidence.get('_bodySurfaceContactErrors'):
        if points is None:
            try:
                points = np.array([[frame['joints'][name] for name in names]
                                   for frame in payload['frames']], dtype=float)
            except (KeyError, TypeError, ValueError):
                return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                        'rejectionReasons': ['body_surface_contact_geometry_unavailable']}
        points = np.asarray(points, dtype=float)
        if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
                or not np.isfinite(points).all()):
            return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                    'rejectionReasons': ['body_surface_contact_geometry_unavailable']}
        body_surface = _body_surface_contact_validation(
            points, names, evidence, frame_positions=frame_positions)
        if not body_surface['passed']:
            reasons = set(body_surface.get('rejectionReasons') or ())
            errors = body_surface.get('evidenceErrors') or []
            if (errors == ['body_surface_contact_source_review_unresolved']
                    and reasons <= {'body_surface_contact_evidence_unresolved',
                                    'body_surface_contact_geometry_mismatch'}
                    and _inferred_proof_matches(payload, _inferred_proof)):
                body_surface = {'required': True, 'passed': True,
                                'provenance': 'candidate_bound_inferred_surface',
                                'sourceApproval': False,
                                'observedSurfaceEvidence': body_surface}
                # The inferred proof resolves only the missing surface. Keep
                # separately observed skeletal support under its own status.
                observed_support = materialized.get('bodySupport') or {}
                override_status = (evidence_override or {}).get('status')
                if (observed_support.get('status') == 'confirmed'
                        and override_status in (None, 'confirmed')):
                    evidence['status'] = 'confirmed'
                evidence['_bodySurfaceGenericRequired'] = False
                evidence.pop('_bodySurfaceContactErrors', None)
                evidence.pop('_bodySurfaceGeometryPending', None)
            else:
                return {**body_surface, 'policyVersion': POLICY_VERSION}
    readiness = support_contact_readiness(payload, evidence=materialized,
                                          _inferred_proof=_inferred_proof)
    if not readiness['passed']:
        return {**readiness, 'policyVersion': POLICY_VERSION}
    if evidence.get('_bodySurfaceOnlyRequired'):
        return {**body_surface, 'policyVersion': POLICY_VERSION,
                'sourceContactReadiness': readiness}
    if not evidence.get('required'):
        if body_surface.get('required'):
            return {**body_surface, 'policyVersion': POLICY_VERSION}
        return {'required': False, 'passed': True, 'policyVersion': POLICY_VERSION,
                'sourceContactReadiness': readiness}
    if evidence.get('status') != 'confirmed':
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'rejectionReasons': ['supported_body_evidence_unresolved']}
    if not evidence_is_complete(evidence, names) or (points is None and not payload.get('frames')):
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'rejectionReasons': ['supported_body_evidence_unresolved']}
    if points is None:
        try:
            points = np.array([[f['joints'][n] for n in names] for f in payload['frames']], dtype=float)
        except (KeyError, TypeError, ValueError):
            return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                    'rejectionReasons': ['supported_body_geometry_unavailable']}
    if not np.isfinite(points).all():
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'rejectionReasons': ['supported_body_geometry_unavailable']}
    if (len(points) == len(payload.get('frames', []))
            and (frame_positions is None or np.array_equal(frame_positions, np.arange(len(points))))):
        evidence = candidate_material_evidence(points, names, evidence)
    active, anchor_ids = support_contact_masks(
        evidence, names, len(points), frame_positions=frame_positions)
    source_frames = payload.get('frames') or []
    source_times = [
        frame.get('sourceTimeSec') if isinstance(frame, dict) else None
        for frame in source_frames
    ]
    stationary_active, stationary_anchor_ids = (
        _stationary_geometry_contact_masks(
            evidence, names, active, anchor_ids, source_times,
            frame_positions=frame_positions,
        )
    )
    full_sole_active = full_sole_contact_masks(
        evidence, names, len(points), frame_positions=frame_positions)
    active_sole_sides = {
        str(contact['joints'][1]).split('_', 1)[0]
        for contact in evidence.get('soleContacts', [])
        if len(contact.get('joints') or []) == 3
        and contact['joints'][1] in names and contact['joints'][2] in names
        and np.any(full_sole_active[:, names.index(contact['joints'][1])] &
                   full_sole_active[:, names.index(contact['joints'][2])])
    }
    missing_pitch_sides = sorted(active_sole_sides.intersection(
        _missing_material_sole_pitch_sides(
            evidence, names, len(points), frame_positions, full_sole_active)))
    if missing_pitch_sides:
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'unresolvedSides': missing_pitch_sides,
                'rejectionReasons': ['supported_material_sole_pitch_unavailable']}
    stationary = [name for name in evidence.get('stationaryJoints', []) if name in names]
    unresolved = [name for name in stationary
                  if not np.any(stationary_active[:, names.index(name)])]
    if unresolved:
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'rejectionReasons': ['support_contact_timing_unresolved'],
                'unresolvedJoints': unresolved}
    drift = 0.
    for name in stationary:
        joint = names.index(name)
        indexes = np.flatnonzero(stationary_active[:, joint])
        if not len(indexes):
            continue
        # Never compare across a release/unknown frame or between distinct
        # observed anchors. Each active episode owns one stationary position.
        run_start = 0
        groups = []
        for offset in range(1, len(indexes) + 1):
            split = offset == len(indexes)
            if not split:
                previous, current = indexes[offset - 1], indexes[offset]
                split = (current != previous + 1 or
                         (stationary_anchor_ids[previous, joint] is not None and
                          stationary_anchor_ids[current, joint] !=
                          stationary_anchor_ids[previous, joint]))
            if split:
                groups.append(indexes[run_start:offset])
                run_start = offset
        for episode in groups:
            drift = max(drift, float(np.linalg.norm(
                np.ptp(points[episode, joint], axis=0))))
    if native_side_axes is None and 'materialFrames' in (payload.get('fixedRig') or {}):
        from ...shoe_geometry import _sample_material_foot_geometry
        cursors = np.arange(len(points)) if frame_positions is None else frame_positions
        native_side_axes = {side: frame['lateral'] for side, frame in
                            _sample_material_foot_geometry(payload, cursors, points).items()}
    geometry = float(np.max(np.abs(geometry_errors(
        points, names, evidence, frame_positions=frame_positions,
        native_side_axes=native_side_axes)), initial=0.))
    reasons = []
    if drift > TOLERANCE_METERS:
        reasons.append('supported_body_moves')
    if geometry > TOLERANCE_METERS:
        reasons.append('support_surface_geometry_mismatch')
    active_counts = {name: int(stationary_active[:, names.index(name)].sum())
                     for name in stationary}
    return {'required': True, 'passed': not reasons and body_surface.get('passed', True), 'policyVersion': POLICY_VERSION,
            'maximumStationaryJointRangeMeters': drift,
            'maximumSurfaceErrorMeters': geometry,
            'toleranceMeters': TOLERANCE_METERS, 'rejectionReasons': reasons,
            'activeContactFrameCountByJoint': active_counts,
            'bodySurfaceContactGeometry': body_surface}


def _resolved_sole_contact_side(contact, names):
    """Return the side only for a complete side-qualified sole chain."""
    joints = contact.get('joints') or []
    if len(joints) != 3 or any(joint not in names for joint in joints):
        return None
    side = str(joints[1]).split('_', 1)[0]
    if (side not in {'left', 'right'} or str(joints[0]) != f'{side}_knee'
            or str(joints[1]) != f'{side}_ankle'
            or str(joints[2]) != f'{side}_foot'):
        return None
    return side


def _independent_reviewed_sole_evidence(payload, evidence, names, *, _verified_rows=None):
    """Verify foot stance without treating an unresolved bench as a foot failure."""
    errors = evidence.get('_bodySurfaceContactErrors') or []
    if (evidence.get('status') != 'unknown'
            or not isinstance(errors, list) or not errors
            or any(error != 'body_surface_contact_source_review_unresolved' for error in errors)
            or evidence.get('_nativeFootMaterialErrors')
            or not isinstance(evidence.get('_nativeFootMaterialTracks'), dict)):
        return False
    contacts = evidence.get('soleContacts') or []
    if not isinstance(contacts, list) or any(not isinstance(contact, dict) for contact in contacts):
        return False
    sides = {_resolved_sole_contact_side(contact, names) for contact in contacts}
    if not contacts or None in sides:
        return False
    tracks = evidence['_nativeFootMaterialTracks']
    native_sides = {side for side in ('left', 'right')
                    if any(episode.get('regionRole') == 'full_sole'
                           and episode.get('mode') == 'stationary'
                           for episode in (tracks.get(side) or {}).get('episodes', []))}
    if sides != native_sides:
        return False
    scoped = {'stationaryJoints': [name for name in evidence.get('stationaryJoints', [])
                                   if isinstance(name, str)
                                   and name.endswith(('_ankle', '_foot'))],
              'soleContacts': contacts}
    if not evidence_is_complete(scoped, names):
        return False
    from ...support_answers import _CONTACT_TIMELINE_FOOT_BATCH_SIZE
    from .sole_support import (
        _dense_sole_review_timeline_rows, _stance_has_conflicting_observations,
    )
    from ...support_contacts import motion_space_support_evidence
    try:
        source = motion_space_support_evidence(payload)
        review = source.get('stationarySoleIntervalReview') or {}
        pose_frames = (payload.get('sourcePoseReference') or {}).get('frames') or []
        rows = (_dense_sole_review_timeline_rows(source, payload, review)
                if _verified_rows is None else _verified_rows)
    except (OSError, KeyError, TypeError, ValueError, IndexError, AttributeError):
        return False
    if not isinstance(pose_frames, list) or not pose_frames or not isinstance(review, dict):
        return False
    feet = review.get('feet') or {}
    count = review.get('sourceFrameCount')
    chunk = review.get('framesPerChunk')
    if (not isinstance(feet, dict) or type(count) is not int or count <= 0
            or chunk != _CONTACT_TIMELINE_FOOT_BATCH_SIZE):
        return False
    for side in sides:
        finding = feet.get(side) or {}
        if not isinstance(finding, dict):
            return False
        decisions = finding.get('decisions') or []
        try:
            contradictory = _stance_has_conflicting_observations(source, side)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            return False
        if (finding.get('confirmed') is not True or not isinstance(decisions, list)
                or finding.get('reviewedFrameCount') != count
                or len(decisions) != (count + chunk - 1) // chunk
                or any(value != 'stationary_full_sole_ground' for value in decisions)
                or contradictory):
            return False
        covered = {row.get('sourcePoseFrameIndex') for row in rows
                   if row.get('side') == side and row.get('contactState') == 'full_sole'
                   and row.get('surface') == 'ground' and row.get('visible') is True}
        if covered != set(range(len(pose_frames))):
            return False
    return True


def validate_supported_shoe_orientation(payload, *, points=None, cursors=None,
                                        signed_margins_out=None,
                                        _verified_dense_review_rows=None):
    """Check rendered shoe-up during full-sole contact at stored or dense times."""
    from .sole_support import materialize_stationary_sole_support
    verified_rows = []
    materialized = materialize_stationary_sole_support(
        payload,
        _verified_dense_review_rows=_verified_dense_review_rows,
        _verified_dense_review_rows_out=(None if _verified_dense_review_rows is not None else verified_rows))
    resolved_verified_rows = (
        _verified_dense_review_rows if _verified_dense_review_rows is not None else verified_rows[0]
    )
    evidence = support_evidence(payload, materialized=materialized)
    contacts = evidence.get('soleContacts', [])
    if not contacts:
        return {'required': False, 'passed': True}
    names = payload.get('jointNames', [])
    if ((evidence.get('status') != 'confirmed' or not evidence_is_complete(evidence, names))
            and not _independent_reviewed_sole_evidence(
                payload, evidence, names, _verified_rows=resolved_verified_rows)):
        return {'required': True, 'passed': False, 'reason': 'sole_orientation_evidence_unresolved'}
    frames = payload.get('frames') or []
    dense_input = points is not None
    if not dense_input:
        points = np.asarray([[frame['joints'][name] for name in names]
                             for frame in frames], dtype=float)
        sample_positions = np.arange(len(frames), dtype=float)
    else:
        points = np.asarray(points, dtype=float)
        if cursors is None:
            raise ValueError('Dense shoe-orientation samples require cursors')
        sample_positions = np.asarray(cursors, dtype=float)
        if points.shape != (len(sample_positions), len(names), 3):
            raise ValueError('shoe-orientation points must match the cursor clock')
    full_sole_active = full_sole_contact_masks(
        evidence, names, len(points), frame_positions=sample_positions)
    timed_names = _timed_support_joint_names(evidence)
    from ...support_contacts import motion_support_contacts
    unresolved_timed_sides = set()
    known_states = {'full_sole', 'toe_only', 'heel_only', 'airborne'}
    for contact in motion_support_contacts(evidence):
        name = str(contact.get('jointName') or '')
        # Stationary ankle entries synthesized from confirmed bodySupport are
        # geometric anchors whose timing can be inherited from the matching
        # observed foot patch. A timed foot record itself still needs an
        # explicit state, even when it came through a legacy contact schema.
        synthesized_ankle_anchor = (
            name.endswith('_ankle')
            and contact.get('supportKind') != 'observed_foot_patch'
            and not contact.get('contactState')
        )
        if (synthesized_ankle_anchor or name not in timed_names
                or not name.endswith(('_ankle', '_foot'))):
            continue
        state = str(contact.get('contactState') or '').casefold()
        if state not in known_states:
            unresolved_timed_sides.add(name.split('_', 1)[0])
    resolved_contacts = []
    for contact in contacts:
        side = _resolved_sole_contact_side(contact, names)
        if side is None:
            continue
        ankle, toe = contact['joints'][1], contact['joints'][2]
        if np.any(full_sole_active[:, names.index(ankle)]
                  & full_sole_active[:, names.index(toe)]):
            resolved_contacts.append((contact, side))
    relevant_sides = {side for _, side in resolved_contacts}
    sole_sides = {str(contact['joints'][1]).split('_', 1)[0] for contact in contacts}
    unresolved_sides = sorted(unresolved_timed_sides.intersection(sole_sides))
    if unresolved_sides:
        return {'required': True, 'passed': False,
                'reason': 'sole_contact_timing_unresolved',
                'unresolvedSides': unresolved_sides}
    if not relevant_sides:
        # Timed toe-only, heel-only, airborne, or unknown intervals do not
        # authorize a whole-foot material orientation constraint.
        # A full-sole clock or legacy whole-clip sole plane without a complete
        # side-qualified foot chain is unresolved geometry, not a pass.
        timed_full_sole = any(
            str(contact.get('contactState') or '').casefold() == 'full_sole'
            for contact in motion_support_contacts(evidence))
        if np.any(full_sole_active) or timed_full_sole:
            return {'required': True, 'passed': False,
                    'reason': 'sole_orientation_unavailable'}
        return {'required': False, 'passed': True, 'reason': 'no_active_full_sole_contact'}
    if relevant_sides.intersection(_missing_material_sole_pitch_sides(
            evidence, names, len(points), sample_positions, full_sole_active)):
        return {'required': True, 'passed': False, 'reason': 'sole_orientation_unavailable'}
    maximum = 0.
    orientation_margins = []
    pitches = (evidence.get('materialFootRestPitchRadians')
               or payload.get('footRestPitchRadians') or {})
    try:
        if not payload.get('frames'):
            raise ValueError('Missing frames')
        from ...shoe_geometry import _sample_material_foot_geometry
        try:
            geometry = _sample_material_foot_geometry(payload, sample_positions, points)
        except KeyError:
            # Small retained fixtures may contain foot-side evidence without
            # the renderer's complete leg chain. Production payloads use the
            # renderer helper above; this fallback transports the stored side
            # onto the sampled ankle-to-toe axis for those partial fixtures.
                geometry = {}
                from ..anatomy.motion_geometry import transport_side
                first = np.floor(sample_positions).astype(int)
                last = np.minimum(first + 1, len(frames) - 1)
                alpha = sample_positions - first
                for side_name in relevant_sides:
                    candidates = [contact['joints'] for contact in contacts
                                  if str(contact['joints'][1]).split('_', 1)[0] == side_name]
                    if not candidates:
                        continue
                    _, ankle, toe = candidates[0]
                    key = f'{ankle}->{toe}'
                    axes = []
                    for row, (a, b, amount) in enumerate(zip(first, last, alpha)):
                        vector = points[row, names.index(toe)] - points[row, names.index(ankle)]
                        axis = vector / max(np.linalg.norm(vector), 1e-12)
                        endpoints = []
                        for frame_index in (a, b):
                            frame = frames[frame_index]
                            old = np.asarray(frame['joints'][toe]) - np.asarray(frame['joints'][ankle])
                            old /= max(np.linalg.norm(old), 1e-12)
                            endpoints.append(transport_side(
                                np.asarray(frame['boneSides'][key], dtype=float), old, axis))
                        lateral = endpoints[0] * (1. - amount) + endpoints[1] * amount
                        lateral -= axis * np.dot(lateral, axis)
                        axes.append(lateral / max(np.linalg.norm(lateral), 1e-12))
                geometry[side_name] = {'lateral': np.asarray(axes), 'orientation': None}
        evaluated_sides = set()
        for contact, side_name in resolved_contacts:
            _, ankle, toe = contact['joints']
            if side_name not in geometry:
                continue
            evaluated_sides.add(side_name)
            try:
                rest_pitch = float(pitches[side_name])
            except (KeyError, TypeError, ValueError, OverflowError):
                rest_pitch = None
            normal = np.asarray(contact['normal'], dtype=float)
            normal /= np.linalg.norm(normal)
            ankle_index = names.index(ankle)
            toe_index = names.index(toe)
            material = geometry[side_name]
            native_fullsole_coverage = _native_fullsole_coverage(
                evidence, side_name, len(points), sample_positions)
            for frame_index in range(len(points)):
                if not (full_sole_active[frame_index, ankle_index]
                        and full_sole_active[frame_index, toe_index]):
                    continue
                if native_fullsole_coverage[frame_index]:
                    continue
                if rest_pitch is None:
                    raise ValueError('Legacy full-sole contact has no calibrated pitch')
                ankle_point = points[frame_index, ankle_index]
                toe_point = points[frame_index, toe_index]
                vector = toe_point - ankle_point
                length = np.linalg.norm(vector)
                if length < 1e-8:
                    raise ValueError('Degenerate foot')
                forward = vector / length
                side = np.asarray(material['lateral'][frame_index], dtype=float)
                side -= forward*np.dot(side, forward)
                side_length = np.linalg.norm(side)
                if side_length < 1e-8:
                    raise ValueError('Degenerate shoe side')
                side /= side_length
                from ...shoe_geometry import material_foot_points
                orientation = material.get('orientation')
                if orientation is not None:
                    material_forward = orientation['forward'][frame_index]
                    side = orientation['side'][frame_index]
                else:
                    heel, material_toe = material_foot_points(
                        ankle_point, toe_point, side, rest_pitch)
                    material_forward = material_toe - heel
                    material_forward /= np.linalg.norm(material_forward)
                up = np.cross(side, material_forward)
                up /= max(np.linalg.norm(up), 1e-12)
                error = np.linalg.norm(up-normal)*length
                if not np.isfinite(error):
                    raise ValueError('Nonfinite shoe orientation')
                maximum = max(maximum, float(error))
                orientation_margins.append(1. - float(error) / TOLERANCE_METERS)
        unresolved_geometry_sides = sorted(relevant_sides - evaluated_sides)
        if unresolved_geometry_sides:
            return {'required': True, 'passed': False,
                    'reason': 'sole_orientation_unavailable',
                    'unresolvedSides': unresolved_geometry_sides}
        native_errors, native_errors_detail = _native_foot_material_contact_residuals(
            points, names, evidence, frame_positions=sample_positions)
        if native_errors_detail:
            raise ValueError('Native sole plane is unavailable')
        if native_errors.shape[1]:
            maximum = max(maximum, float(np.max(np.abs(native_errors), initial=0.)))
            orientation_margins.extend((1. - np.abs(native_errors.ravel()) / TOLERANCE_METERS).tolist())
    except (KeyError, TypeError, ValueError):
        return {'required': True, 'passed': False, 'reason': 'sole_orientation_unavailable'}
    if signed_margins_out is not None:
        signed_margins_out.extend(orientation_margins)
    return {'required': True, 'passed': maximum <= TOLERANCE_METERS,
            'maximumOrientationErrorMeters': maximum}
