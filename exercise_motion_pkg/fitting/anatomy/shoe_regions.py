"""Map observed shoe regions to mesh triangles and finite support patches."""
from __future__ import annotations

import numpy as np


# Top edges of the heel and midfoot rings in shoe_vertices / wearShoe.
SHOE_DORSUM_VERTICES = (1, 2, 9, 10, 17, 18)
SHOE_DORSUM_TRIANGLES = ((1, 9, 10), (1, 10, 2), (9, 17, 18), (9, 18, 10))


def observed_region_sides(payload):
    """A calibrated pose never supplies its own contact authority."""
    from exercise_motion_pkg.support_answers import validated_body_support_answer
    source = payload.get('sourceFootSupportEvidence') or {}
    observation = source.get('bodySupportObservation') or {}
    answer = validated_body_support_answer(observation) or {}
    retained = payload.get('sourcePoseCameraReference') or {}
    mapping = retained.get('sourceTimelineMapping') or {}
    digest = str(observation.get('sourceVideoSha256') or '').casefold()
    pose_digest = str((retained.get('sourcePose') or {}).get('sourceVideoSha256') or '').casefold()
    assignment = (retained.get('camera') or {}).get('bilateralAssignment')
    if (not digest or digest != pose_digest
            or digest != str(mapping.get('selectedSegmentSha256') or '').casefold()
            or not mapping.get('selectedFrameClockReceiptSha256')
            or not mapping.get('sourcePosePayloadSha256')
            or assignment not in {'identity', 'swapped'}):
        return []
    return [('right' if side == 'left' else 'left') if assignment == 'swapped' else side
            for side in ('left', 'right') if answer.get(side + 'Foot') == 'supported_dorsum'
            and answer.get(side + 'FootSurface') == 'raised_surface'
            and answer.get(side + 'FootSurfaceMotion') == 'stationary'
            and answer.get(side + 'FootSurfaceOrientation') == 'horizontal'
            and answer.get(side + 'FootContactContinuity') == 'continuous']


def calibrated_region_contacts(payload):
    sides = observed_region_sides(payload)
    evidence = payload.get('sourceFootSupportEvidence') or {}
    support = evidence.get('bodySupport') or {}
    digest = str((evidence.get('bodySupportObservation') or {}).get('sourceVideoSha256') or '').casefold()
    camera = (payload.get('sourcePoseCameraReference') or {}).get('camera') or {}
    contacts = [contact for contact in support.get('materialRegionContacts', [])
            if contact.get('side') in sides and contact.get('region') == 'foot_dorsum'
            and str(contact.get('sourceVideoSha256') or '').casefold() == digest
            and contact.get('calibrationSourceTimelineMappingIdentity') ==
            {key: (payload['sourcePoseCameraReference']['sourceTimelineMapping']).get(key)
             for key in ('selectedSegmentSha256', 'selectedFrameClockReceiptSha256',
                         'sourcePosePayloadSha256')}
            and contact.get('calibrationCamera') == {key: camera.get(key) for key in (
                'cameraRotation', 'cameraImageTransform', 'bilateralAssignment')}
            and contact.get('sourceImageRegion') is not None
            and contact.get('sourceImageRegion') == source_surface_image_region(payload, contact['side'])]
    valid = []
    for contact in contacts:
        try:
            bounds = np.asarray(contact.get('boundsXZ'), dtype=float)
            height = float(contact.get('planeOffsetMeters'))
        except (TypeError, ValueError, OverflowError):
            continue
        if (bounds.shape == (4,) and np.isfinite(bounds).all() and np.isfinite(height)
                and bounds[1] > bounds[0] and bounds[3] > bounds[2]):
            valid.append(contact)
    return valid


def dorsal_material_payload(payload, points, resolved, names):
    """Rebase candidate FK context without changing material-roll authority."""
    sides = observed_region_sides(payload)
    if not sides:
        return payload
    frames = []
    for index, (source, row) in enumerate(zip(payload['frames'], points)):
        frame = {**source, 'joints': dict(source['joints']),
                 'boneSides': dict(source.get('boneSides') or {})}
        for side in sides:
            for part in ('ankle', 'foot'):
                frame['joints'][side+'_'+part] = row[names.index(side+'_'+part)].tolist()
            key = side+'_ankle->'+side+'_foot'
            frame['boneSides'][key] = resolved[index][key]
        frames.append(frame)
    return {**payload, 'frames': frames}


def source_surface_image_region(payload, side):
    from exercise_motion_pkg.support_answers import validated_body_support_answer
    source = payload.get('sourceFootSupportEvidence') or {}
    answer = validated_body_support_answer(source.get('bodySupportObservation')) or {}
    if ((payload.get('sourcePoseCameraReference') or {}).get('camera') or {}).get('bilateralAssignment') == 'swapped':
        side = 'right' if side == 'left' else 'left'
    return answer.get(side+'FootSurfaceImageRegion')


def shoe_triangles():
    """The same strip/fan triangulation as wearStrip and wearFan."""
    faces = []
    for lower in (0, 8):
        for corner in range(8):
            following = (corner + 1) % 8
            a, b, c, d = lower + corner, lower + 8 + corner, lower + 8 + following, lower + following
            faces.extend(((a, b, c), (a, c, d)))
    for corner in range(8):
        following = (corner + 1) % 8
        faces.append((24, corner, following))
        faces.append((25, 16 + following, 16 + corner))
    return np.asarray(faces, dtype=int)


SHOE_REGION_FIT_ROW_COUNT = 1 + len(shoe_triangles())


def _clip_triangle_to_patch(triangle, bounds):
    polygon = list(np.asarray(triangle, dtype=float))
    for axis, boundary, sign in ((0, bounds[0], 1), (0, bounds[1], -1),
                                  (2, bounds[2], 1), (2, bounds[3], -1)):
        clipped = []
        if not polygon:
            break
        previous = polygon[-1]
        previous_distance = sign * (previous[axis] - boundary)
        for current in polygon:
            distance = sign * (current[axis] - boundary)
            if (distance >= 0.) != (previous_distance >= 0.):
                alpha = previous_distance / (previous_distance - distance)
                clipped.append(previous + alpha * (current - previous))
            if distance >= 0.:
                clipped.append(current)
            previous, previous_distance = current, distance
        polygon = clipped
    return np.asarray(polygon)


def _point_triangle_distances(points, triangles):
    from exercise_motion_pkg.anatomy_constraints import segment_distance
    points, triangles = np.asarray(points), np.asarray(triangles)
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    u, v = b-a, c-a
    normal = np.cross(u, v)
    squared = np.sum(normal*normal, axis=1)
    relative = points[:, None, :]-a[None, :, :]
    signed = np.sum(relative*normal[None, :, :], axis=2)
    projected = relative-normal[None, :, :]*(signed/np.maximum(squared, 1e-15))[:, :, None]
    uu, uv, vv = np.sum(u*u, axis=1), np.sum(u*v, axis=1), np.sum(v*v, axis=1)
    pu, pv = np.sum(projected*u[None, :, :], axis=2), np.sum(projected*v[None, :, :], axis=2)
    determinant = uu*vv-uv*uv
    first = (vv*pu-uv*pv)/np.maximum(determinant, 1e-15)
    second = (uu*pv-uv*pu)/np.maximum(determinant, 1e-15)
    inside = (determinant > 1e-15) & (first >= 0.) & (second >= 0.) & (first+second <= 1.)
    edge = np.minimum.reduce([segment_distance(points[:, None], points[:, None], x[None], y[None])
                              for x, y in ((a, b), (b, c), (c, a))])
    return np.where(inside, np.abs(signed)/np.sqrt(np.maximum(squared, 1e-15)), edge)


def _region_top_distance(frame, bounds, height, clipped_region):
    """Continuous finite-surface distance, including projected edge crossings."""
    from exercise_motion_pkg.anatomy_constraints import segment_distance
    for polygon in clipped_region:
        if float(polygon[:, 1].min()) <= height <= float(polygon[:, 1].max()):
            return 0.
    region = frame[list(SHOE_DORSUM_VERTICES)]
    triangles = frame[np.asarray(SHOE_DORSUM_TRIANGLES)]
    x0, x1, z0, z1 = bounds
    top = np.asarray([[x0, height, z0], [x1, height, z0],
                      [x1, height, z1], [x0, height, z1]])
    top_triangles = top[np.asarray([[0, 1, 2], [0, 2, 3]])]
    distances = [_point_triangle_distances(region, top_triangles).min(),
                 _point_triangle_distances(top, triangles).min()]
    starts, ends = triangles[:, [0, 1, 2]].reshape(-1, 3), triangles[:, [1, 2, 0]].reshape(-1, 3)
    distances.append(segment_distance(starts[:, None], ends[:, None],
                                       top[None], np.roll(top, -1, axis=0)[None]).min())
    return float(min(distances))


def triangle_slab_signed_separation(triangles, contact):
    """Triangle/AABB SAT: negative minimum escape translation, zero on touch."""
    triangles = np.asarray(triangles, dtype=float)
    x0, x1, z0, z1 = contact['boundsXZ']
    height, thickness = float(contact['planeOffsetMeters']), float(contact['thicknessMeters'])
    center = np.asarray([(x0+x1)/2., height-thickness/2., (z0+z1)/2.])
    half = np.asarray([(x1-x0)/2., thickness/2., (z1-z0)/2.])
    edges = np.roll(triangles, -1, axis=1)-triangles
    normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
    cross = np.cross(edges[:, :, None], np.eye(3)[None, None]).reshape(len(triangles), 9, 3)
    axes = np.concatenate([np.broadcast_to(np.eye(3), (len(triangles), 3, 3)),
                           normals[:, None], cross], axis=1)
    lengths = np.linalg.norm(axes, axis=-1)
    axes = axes/np.maximum(lengths[:, :, None], 1e-15)
    projection = np.einsum('tvi,tai->tav', triangles-center, axes)
    radius = np.einsum('tai,i->ta', np.abs(axes), half)
    gap = np.maximum(projection.min(axis=-1)-radius, -radius-projection.max(axis=-1))
    gap[lengths <= 1e-12] = -np.inf
    return gap.max(axis=1)


def finite_patch_shoe_fit_rows(vertices, contact):
    """Keep every intersecting native face's escape gradient, without a hull."""
    vertices = np.asarray(vertices)
    bounds, height = np.asarray(contact['boundsXZ']), float(contact['planeOffsetMeters'])
    rows = []
    for frame in vertices.reshape(-1, 26, 3):
        clipped = [_clip_triangle_to_patch(frame[list(face)], bounds) for face in SHOE_DORSUM_TRIANGLES]
        gap = _region_top_distance(frame, bounds, height, [polygon for polygon in clipped if len(polygon)])
        separation = triangle_slab_signed_separation(frame[shoe_triangles()], contact)
        rows.append(np.r_[gap, np.minimum(separation, 0.)])
    return np.asarray(rows).reshape(*vertices.shape[:-2], SHOE_REGION_FIT_ROW_COUNT)
