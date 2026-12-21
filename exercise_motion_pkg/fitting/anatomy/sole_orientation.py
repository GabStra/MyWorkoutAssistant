"""Foot heading, sole pitch and paired material orientation for stance initialization."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation
from exercise_motion_pkg.fitting.anatomy.heel_geometry import _EPS, _unit


def _angle_delta(a, b):
    return np.arctan2(np.sin(a - b), np.cos(a - b))


def _foot_pose_report(source, target):
    source = np.asarray(source, dtype=float)
    target = np.asarray(target, dtype=float)
    def heading_pitch(vector):
        return (np.arctan2(vector[..., 0], vector[..., 2]),
                np.arctan2(vector[..., 1], np.linalg.norm(vector[..., [0, 2]], axis=-1)))
    source_heading, source_pitch = heading_pitch(source)
    target_heading, target_pitch = heading_pitch(target)
    return {
        'sourceHeadingDegrees': np.rad2deg(source_heading),
        'targetHeadingDegrees': np.rad2deg(target_heading),
        'sourcePitchDegrees': np.rad2deg(source_pitch),
        'targetPitchDegrees': np.rad2deg(target_pitch),
        'headingDeltaDegrees': np.rad2deg(_angle_delta(target_heading, source_heading)),
        'pitchDeltaDegrees': np.rad2deg(target_pitch - source_pitch),
    }


def _native_fullsole_material_rotation(source_normal, source_heading,
                                       target_normal, target_heading):
    """Closest proper rotation mapping the sole plane while keeping heading."""
    source_normal = _unit(source_normal)
    target_normal = _unit(target_normal)
    if np.linalg.norm(source_normal) <= _EPS or np.linalg.norm(target_normal) <= _EPS:
        return None
    source_heading = source_heading - source_normal * np.dot(source_heading, source_normal)
    target_heading = target_heading - target_normal * np.dot(target_heading, target_normal)
    if np.linalg.norm(source_heading) <= 1e-8 or np.linalg.norm(target_heading) <= 1e-8:
        return Rotation.align_vectors(
            target_normal[None, :], source_normal[None, :])[0].as_matrix()
    source_heading = _unit(source_heading)
    target_heading = _unit(target_heading)
    return Rotation.align_vectors(
        np.stack((target_normal, target_heading)),
        np.stack((source_normal, source_heading)))[0].as_matrix()


def _paired_material_seed(problem, initial, bounds):
    """Propose a common placement for a stationary toe split by a tracking gap.

    Only the initial tangential offsets change. The two measured intervals stay
    independent solver variables, and no contact is added between them.
    """
    from exercise_motion_pkg.kinematic_policy import SUPPORT_TOLERANCE_METERS as TOLERANCE_METERS

    if (not (problem.observations or {}).get('mirroredLegs')
            or not problem.bench_pads or problem.pins.any()
            or problem.observations.get('inferredGeometryIntent')):
        return initial
    sides = ('left', 'right')
    if any(len(problem.tracks.get(s, {}).get('active', ())) != problem.count for s in sides):
        return initial
    full = [s for s in sides if np.all(problem.tracks[s]['active'])]
    if len(full) != 1:
        return initial
    other = full[0]
    side = next(s for s in sides if s != other)
    episodes = problem.tracks[side]['episodes']
    if len(episodes) < 2 or not problem.admission_context:
        return initial
    first = episodes[0]
    if any(e.get('worldXyzObserved') is not False or e.get('mode') != 'stationary'
           or e.get('regionRole') != 'forefoot'
           or not str(e.get('anchorId', '')).startswith('inferred-')
           or any(e.get(key) != first.get(key) for key in (
               'primitiveId', 'triangleIndex', 'barycentric', 'surfaceNormal', 'planeOffsetMeters'))
           or not np.allclose(e['materialOffsetLocalMeters'], first['materialOffsetLocalMeters'],
                              atol=1e-8, rtol=0.) for e in episodes):
        return initial
    # A stable reconstructed pose alone cannot prove the same placement.
    # The independent scene-registered toe observations bracketing each gap
    # must agree within their measured image uncertainty.
    samples = {}
    for region in problem.observations.get('regions') or ():
        if (region.get('side') != side or region.get('regionRole') != 'forefoot'
                or region.get('reference') != 'registered_scene'):
            continue
        for frame, point, radius in zip(region['cursors'], region['positionsPixels'],
                                        region['uncertaintyRadiusPixels'], strict=True):
            samples.setdefault(frame, []).append((np.asarray(point), radius))
    reference = problem.admission_context['reference']
    for prior, following in zip(episodes, episodes[1:]):
        gap = slice(prior['endFrame'], following['startFrame'] + 1)
        before, after = samples.get(gap.start), samples.get(gap.stop - 1)
        if (gap.stop <= gap.start + 1 or not before or not after
                or any(not np.linalg.norm(a - b) <= ra + rb
                       for a, ra in before for b, rb in after)):
            return initial
        for joint in ('ankle', 'foot'):
            a, b = [problem.rig.names.index(s + '_' + joint) for s in (side, other)]
            separation = reference[gap, a] - reference[gap, b]
            if not np.linalg.norm(np.ptp(separation, axis=0)) <= TOLERANCE_METERS:
                return initial
    positions = np.asarray([e['targetWorld'] for e in episodes], dtype=float)
    center = positions.mean(axis=0)
    proposal = initial.copy()
    changes = proposal[problem.pose_size:problem.anchor_end].reshape(-1, 2)
    for index, ((owner, _), rows) in enumerate(problem.anchor_groups):
        if owner == side:
            changes[index] = problem.anchor_bases[index].T @ (center - positions[rows[0]])
    return proposal if np.all(np.abs(proposal) <= bounds) else initial


_RIGID_FOOT_FLAT_SOLE_SPREAD_METERS = 2e-3


def _flat_sole_foot_pitch(heading, length, side_axis, foot_scale, native_geometry):
    """Ankle-to-toe pitch at which the calibrated native sole ring is flat.

    Returns ``None`` when no pitch flattens the sole within tolerance, so a shoe
    that cannot lie flat is never forced to.
    """
    from exercise_motion_pkg.fitting.anatomy.shoe_surface import shoe_vertices
    from exercise_motion_pkg.render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES as _NATIVE_SHOE_SOLE_RING_VERTICES

    def spread(pitches):
        count = len(pitches)
        toe = length * np.stack([np.cos(pitches) * np.sin(heading), np.sin(pitches),
                                 np.cos(pitches) * np.cos(heading)], axis=1)
        ring = shoe_vertices(np.zeros((count, 3)), toe, np.tile(side_axis, (count, 1)),
                             None, foot_scale, native_geometry=native_geometry
                             )[:, _NATIVE_SHOE_SOLE_RING_VERTICES, 1]
        return ring.max(axis=1) - ring.min(axis=1)

    coarse = np.radians(np.linspace(-60., 30., 361))
    center = coarse[int(np.argmin(spread(coarse)))]
    fine = center + np.radians(np.linspace(-.5, .5, 101))
    values = spread(fine)
    best = int(np.argmin(values))
    return float(fine[best]) if values[best] <= _RIGID_FOOT_FLAT_SOLE_SPREAD_METERS else None


def _canonical_stance_heading_seed(rig, coordinates, contact_targets, execution, *,
                                   articulation_reference_out=None):
    """Encode canonical stance heading as a rigid root rotation and translation."""
    from exercise_motion_pkg.fitting.anatomy.hinge_geometry import canonical_stance_heading_target

    seed = np.asarray(coordinates, dtype=float)
    points = rig.decode(seed)
    target, report = canonical_stance_heading_target(
        points, rig.names, execution, contact_targets)
    if not report.get('required') or not report.get('applied'):
        return None, report
    pelvis = rig.names.index('pelvis')
    if rig.root != pelvis or rig.root not in rig.slots:
        return None, {**report, 'applied': False,
                      'reason': 'canonical_stance_rig_root_unavailable'}
    try:
        from exercise_motion_pkg.fitting.anatomy.frame_basis import frame_basis
        source_lateral = (points[:, rig.names.index('right_hip')]
                          - points[:, rig.names.index('left_hip')])
        target_lateral = (target[:, rig.names.index('right_hip')]
                          - target[:, rig.names.index('left_hip')])
        source_lateral[:, 1] = 0.
        target_lateral[:, 1] = 0.
        up = np.broadcast_to([0., 1., 0.], source_lateral.shape)
        source_basis = frame_basis(up, source_lateral)
        target_basis = frame_basis(up, target_lateral)
        rotation = np.einsum('fij,fkj->fik', target_basis, source_basis)
        source_root = points[:, pelvis]
        target_root = target[:, pelvis]
        translation = target_root - np.einsum('fij,fj->fi', rotation, source_root)
        rigid_target = (np.einsum('fij,fnj->fni', rotation, points)
                        + translation[:, None, :])
        rigid_error = float(np.max(np.abs(rigid_target - target), initial=0.))
        if not np.isfinite(rigid_error) or rigid_error > 1e-8:
            return None, {**report, 'applied': False,
                          'reason': 'canonical_stance_heading_not_rigid',
                          'maximumRigidTargetErrorMeters': rigid_error}
        root_world = rig.global_rotations(seed)[rig.root]
        corrected_world = np.einsum('fij,fjk->fik', rotation, root_world)
        encoded = seed.copy()
        encoded[:, :3] = target_root
        slot = rig.slots[rig.root]
        encoded[:, slot:slot + 3] = Rotation.from_matrix(
            corrected_world).as_rotvec()
        decoded = rig.decode(encoded)
        encode_error = float(np.max(np.abs(decoded - target), initial=0.))
    except (KeyError, TypeError, ValueError, IndexError):
        return None, {**report, 'applied': False,
                      'reason': 'canonical_stance_heading_seed_encoding_unavailable'}
    if not np.isfinite(encode_error) or encode_error > 1e-8:
        return None, {**report, 'applied': False,
                      'reason': 'canonical_stance_heading_seed_encoding_mismatch',
                      'maximumSeedEncodingErrorMeters': encode_error}
    # Preflight compares both vectors in the seeded body basis. Carry the
    # source articulation through the very same world-frame change, leaving
    # observed world pins, support normals and camera rays untouched.
    if articulation_reference_out is not None:
        articulation_reference_out[:] = (
            np.einsum('fij,fnj->fni', rotation, articulation_reference_out)
            + translation[:, None, :])
    return encoded, {
        **report,
        'seedEncodingApplied': True,
        'maximumSeedEncodingErrorMeters': encode_error,
        'seedEncoding': 'common_rigid_root_heading_and_translation',
    }


def _resolve_ankle_height_episodes(episodes, points):
    """Attach the one shared episode height measured on these keyframe points."""
    resolved = []
    values = np.asarray(points, dtype=float)
    for episode in episodes or []:
        record = dict(episode)
        joint = int(record['jointIndex'])
        start, end = int(record['startFrame']), int(record['endFrame'])
        if not (0 <= start <= end < len(values)):
            continue
        fixed = record.get('fixedHeightMeters')
        record['heightMeters'] = (float(fixed) if fixed is not None
                                  else float(np.mean(values[start:end + 1, joint, 1])))
        resolved.append(record)
    return resolved
