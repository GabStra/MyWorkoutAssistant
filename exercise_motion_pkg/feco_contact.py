"""Source-bound bilateral FECO evidence and material sole constraints."""

import numpy as np
from scipy.spatial.transform import Rotation

from .feco_review import CHECKPOINT, _digest, dense_review_evidence
from .native_material_frames import material_axes, world_rotations
from .foot_geometry import foot_scale_from_pose, shoe_vertices

SIDES = ('left', 'right')


def measure_contact(video, pose, support, execution):
    # The caller matches the clip hash before the optional visual review
    # or this mandatory bilateral measurement can consume the source.
    digest = pose['sourceVideoSha256']
    if support.get('sourceVideoSha256', digest) != digest:
        raise ValueError('feco_support_video_mismatch')
    steps = []
    dense = dense_review_evidence(video, pose, digest, steps)
    if dense is None:
        raise ValueError('bilateral_feco_unavailable: ' + (','.join(steps) or 'model_not_configured'))
    evidence = {'version': 1, 'sourceVideoSha256': digest, 'poseDigest': _digest(pose),
                'checkpoint': CHECKPOINT, 'predictionDigest': _digest(dense['feet']),
                'sides': {}, 'fullSole': {}}
    for side in SIDES:
        rows = dense['feet'][side]
        if not any(rows):
            raise ValueError(f'feco_{side}_foot_unobserved')
        states = [None if row is None else
                  [row[key] for key in ('heel', 'sole', 'toes')] for row in rows]
        full = [row is not None and all(2 * row[k] >= n for k, n in dense['regionSizes'].items())
                for row in rows]
        evidence['sides'][side] = {'regionalCounts': states, 'fullFrames': sum(full)}
        # A continuous episode, not a vote over a rep: never merge an
        # observed heel lift, pivot or flight into a stationary constraint.
        if len(rows) >= 3 and all(full):
            evidence['fullSole'][side] = 'dense_full_contact'
    observed = (support.get('bodySupportObservation') or {}).get('observation') or {}
    if len(evidence['fullSole']) == 1 and execution.get('legs') == 'mirrored':
        side = next(s for s in SIDES if s not in evidence['fullSole'])
        if (observed.get(side+'Foot') == 'stationary_full_sole'
                and observed.get(side+'FootContactContinuity') == 'continuous'
                and evidence['sides'][side]['fullFrames'] >= 3
                and all(observed.get(k) == 'stationary_support' for k in ('pelvis','upperBack'))
                and not (set((support.get('footPatchEvidence', {}).get('feet', {}).get(side)
                              or {}).get('states', [])) & {'airborne', 'heel_only'})):
            evidence['fullSole'][side] = 'inferred_mirrored_stationary_support'
    evidence['stationary'] = []
    for side in SIDES:
        ankle = side + '_ankle'
        samples = [f['joints'][ankle][:2] for f in pose.get('frames', [])
                   if f.get('jointConfidence', {}).get(ankle, 0.) > .5]
        still = (len(samples) >= max(3, .9 * len(pose['frames']))
                 and np.max(np.ptp(samples, axis=0)) < .01
                 and observed.get(side+'FootSurfaceMotion') != 'moving')
        # A partial regional mask need not mean a release. Require positive
        # evidence in every region on every frame, a declared fixed stance
        # and a separate continuous, horizontal ground observation.
        counts = evidence['sides'][side]['regionalCounts']
        if (still and side not in evidence['fullSole']
                and execution.get('stance') == 'stationary_bilateral'
                and observed.get(side+'Foot') == 'stationary_full_sole'
                and observed.get(side+'FootSurface') == 'ground'
                and observed.get(side+'FootSurfaceOrientation') == 'horizontal'
                and observed.get(side+'FootContactContinuity') == 'continuous'
                and observed.get(side+'FootSurfaceMotion') == 'stationary'
                and all(row and min(row) > 0 for row in counts)
                and evidence['sides'][side]['fullFrames'] > len(counts) / 2):
            evidence['fullSole'][side] = 'continuous_regions_and_observed_full_sole'
        if still and side in evidence['fullSole']:
            evidence['stationary'].append(side)
    return evidence


def missing_bilateral_evidence(payload):
    """Legacy fits of a source-bound native rig need a fresh contact pass."""
    pose = payload.get('sourcePoseReference') or {}
    if not (pose.get('sourceVideoSha256') and pose.get('coordinateSpace') == 'normalized_image_xy'
            and (payload.get('nativeFootGeometry') or payload.get('sourceFootMarkerPrior'))):
        return False
    receipt = (payload.get('sourceFootSupportEvidence') or {}).get('fecoContact') or {}
    if (receipt.get('sourceVideoSha256') != pose['sourceVideoSha256']
            or receipt.get('checkpoint') != CHECKPOINT or receipt.get('version') != 1
            or receipt.get('poseDigest') != _digest(pose)):
        return True
    for side in SIDES:
        counts = ((receipt.get('sides') or {}).get(side) or {}).get('regionalCounts') or []
        if len(counts) != len(pose['frames']) or not any(counts):
            return True
    return False


def reconcile_ground_support(payload):
    """Resolve source-space support before scene inference, retaining the raw observations."""
    support = payload.get('sourceFootSupportEvidence') or {}
    receipt = support.get('fecoContact') or {}
    pose = payload.get('sourcePoseReference') or {}
    digest = pose.get('sourceVideoSha256')
    body = support.get('bodySupport') or {}
    observed = support.get('bodySupportObservation') or {}
    if (not (payload.get('nativeFootGeometry') or payload.get('sourceFootMarkerPrior'))
            or not isinstance(receipt.get('fullSole'), dict)
            or not digest or support.get('motionSpaceMapping') or body.get('status') != 'confirmed'
            or any(row.get('sourceVideoSha256') != digest for row in (support, body, observed, receipt))
            or pose.get('coordinateSpace') != 'normalized_image_xy' or missing_bilateral_evidence(payload)):
        return
    answer = observed.get('observation') or {}
    feet = support.get('feet') or {}
    frames = pose.get('frames') or []
    for side, other in (('left', 'right'), ('right', 'left')):
        knee, ankle, opposite = side + '_knee', side + '_ankle', other + '_ankle'
        record = feet.get(side) or {}
        # A dense sole mask plus independent, full-duration stationary ankle
        # and toe tracks establishes a plant even when one ankle sample jitters.
        if (receipt.get('fullSole', {}).get(side) == 'dense_full_contact'
                and side not in receipt.get('stationary', [])
                and answer.get(side + 'FootSurfaceMotion') == 'stationary'
                and any(row.get('contactMotion') == 'stationary'
                        and row.get('startRatio') == 0 and row.get('endRatio') == 1
                        and row.get('sampleCount') == len(frames)
                        for row in record.get('contactIntervals', []))
                and any(row.get('jointName') == side + '_foot'
                        and row.get('startRatio') == 0 and row.get('endRatio') == 1
                        and row.get('source') == 'exact_visual_contact_and_independent_stationary_toe'
                        for row in support.get('contacts', []))):
            receipt.setdefault('stationary', []).append(side)
            receipt.setdefault('stationaryBasis', {})[side] = 'dense_sole_and_stationary_ankle_and_toe'
        if (len(frames) < 6 or knee not in body.get('stationaryJoints', [])
                or answer.get(side + 'KneeContactSurface') not in ('bench', 'raised_surface')
                or record.get('contactIntervals') or record.get('continuousSupport')
                or side in receipt['fullSole'] or other not in receipt['fullSole']
                or support.get('visibleContactEvidence') or support.get('stationarySoleIntervalReview')):
            continue
        # A stationary toe pixel does not prove a ground contact. Require the
        # entire limb to be at the supported knee level, well above the other
        # ankle, and no loaded FECO region at any exposure (91 toe vertices).
        counts = receipt['sides'][side]['regionalCounts']
        if not all(row and len(row) == 3 and row[0] == row[1] == 0 and 2 * row[2] < 91
                   for row in counts):
            continue
        def raised(frame):
            joints = frame.get('joints') or {}
            if not all(frame.get('jointConfidence', {}).get(k, 0) > .5 and k in joints
                       for k in (knee, ankle, opposite)):
                return False
            y = joints[ankle][1]
            return joints[opposite][1] - y > max(.1, 2 * abs(joints[knee][1] - y))

        if not all(raised(frame) for frame in frames):
            continue
        contacts = support.get('contacts', [])
        rejected = [item for item in contacts if item.get('jointName') == side + '_foot'
                    and item.get('surfaceKind') == 'ground'
                    and item.get('source') == 'exact_visual_contact_and_independent_stationary_toe']
        if not rejected:
            continue
        record['groundContactConflict'] = dict(reason='elevated_ankle_at_supported_knee',
                                               rejectedContacts=rejected, sourceVideoSha256=digest)
        support['contacts'] = [item for item in contacts if item not in rejected]


def condition_reference(points, names, native, sides):
    """Keep the original shin, foot length and yaw; infer only load-bearing pitch."""
    result = points.copy()
    for side in sides:
        geometry = native['sides'][side]
        delta = np.subtract(geometry['toeFromAnkleLocalMeters'], geometry['heelFromAnkleLocalMeters'])
        pitch = np.arctan2(-delta[2], delta[0])
        ankle, foot = (names.index(side+'_'+j) for j in ('ankle', 'foot'))
        axis = points[:, foot] - points[:, ankle]
        length = np.linalg.norm(axis, axis=1, keepdims=True)
        axis[:, 1] = 0.
        norm = np.linalg.norm(axis, axis=1, keepdims=True)
        if np.min(norm) < 1e-6:
            raise ValueError('feco_unresolved_heading')
        direction = axis / norm * np.cos(pitch)
        direction[:, 1] = np.sin(pitch)
        result[:, foot] = points[:, ankle] + length * direction
    return result


def level_soles(rig, points, native, sides, stationary=()):
    """Rotate the foot offset in ankle space without displacing the ankle."""
    from .joint_plant_initialization import _flat_sole_foot_pitch
    from .native_foot_geometry import native_foot_bone_frame
    names = rig['jointNames']
    q = np.array(rig['coordinates'], dtype=float)
    axes = material_axes(rig, np.arange(len(q)), coordinates=q)
    world = world_rotations(rig, q)
    scale = foot_scale_from_pose(points[0], names)
    for side in sides:
        ankle, foot = (names.index(side+'_'+j) for j in ('ankle', 'foot'))
        forward, lateral, up, length = native_foot_bone_frame(
            points[:, ankle], points[:, foot], axes[side])
        horizontal = forward.copy()
        horizontal[:, 1] = 0.
        norm = np.linalg.norm(horizontal, axis=1, keepdims=True)
        if np.min(norm) < 1e-6:
            raise ValueError('feco_unresolved_heading')
        horizontal /= norm
        if side in stationary:
            heading = np.median(horizontal, axis=0)
            if np.linalg.norm(heading) < 1e-6:
                raise ValueError('feco_unresolved_stationary_heading')
            horizontal[:] = heading / np.linalg.norm(heading)
        target_side = np.cross(horizontal, [0., 1., 0.])
        pitch = _flat_sole_foot_pitch(np.arctan2(horizontal[0, 0], horizontal[0, 2]),
                                      float(length[0, 0]), target_side[0], scale, native['sides'][side])
        if pitch is None:
            raise ValueError('feco_nonplanar_sole')
        target = horizontal * np.cos(pitch)
        target[:, 1] = np.sin(pitch)
        basis = np.stack((forward, up, lateral), axis=-1)
        desired = np.stack((target, np.cross(target_side, target), target_side), axis=-1)
        rotation = desired @ basis.transpose(0, 2, 1)
        parent = world[ankle]
        local = parent.transpose(0, 2, 1) @ rotation @ world[foot]
        slot = 3 + 3 * rig['rotationJointNames'].index(names[foot])
        q[:, slot:slot+3] = Rotation.from_matrix(local).as_rotvec()
    return q


def sole_vertices(points, names, axes, native, side):
    from .support_geometry import _NATIVE_SHOE_SOLE_RING_VERTICES
    vertices = shoe_vertices(points[:, names.index(side+'_ankle')],
                             points[:, names.index(side+'_foot')], axes[side],
                             None, foot_scale_from_pose(points[0], names),
                             native_geometry=native['sides'][side])
    return vertices[:, _NATIVE_SHOE_SOLE_RING_VERTICES, :]


def infer_contact_floor(payload, points, sides):
    rig = payload['fixedRig']
    axes = material_axes(rig, np.arange(len(points)), coordinates=np.asarray(rig['coordinates']))
    heights = np.array([sole_vertices(points, payload['jointNames'], axes,
                                     payload['nativeFootGeometry'], side)[:, :, 1] for side in sides])
    return float((heights.min() + heights.max()) / 2.)


def validate_contact(payload, points, cursors, evidence, limit, axes=None):
    sides = evidence['fullSole']
    if not sides:
        return {'passed': True, 'required': False, 'reason': 'no_continuous_full_sole'}
    floor = payload.get('renderFloorY')
    if floor is None or 'materialFrames' not in payload['fixedRig']:
        return {'passed': False, 'required': True, 'reason': 'feco_unresolved_contact_plane'}
    if axes is None:
        axes = material_axes(payload['fixedRig'], cursors,
                             wrap=bool((payload.get('loop') or {}).get('enabled')))
    errors, slip = {}, {}
    for side in sides:
        vertices = sole_vertices(points, payload['jointNames'], axes, payload['nativeFootGeometry'], side)
        errors[side] = float(np.max(np.abs(vertices[:, :, 1] - floor)))
        if side in evidence.get('stationary', ()):
            planar = vertices[:, :, (0, 2)]
            slip[side] = float(np.max(np.linalg.norm(planar - np.median(planar, axis=0), axis=-1)))
    return {'required': True, 'passed': all(error <= limit for error in (*errors.values(), *slip.values())),
            'maximumSlipMeters': slip,
            'maximumSoleErrorMeters': errors, 'sampleCount': len(points), 'authority': sides}


def mirrored_source_gauge(frames):
    """Express source toe-out in a common sagittal frame before camera calibration."""
    rows = []
    for frame in frames:
        joints = frame.get('sourceJoints') or frame['joints']
        hips = np.subtract(joints['right_hip'], joints['left_hip'])
        yaw = -np.arctan2(hips[0], hips[2])
        vectors = [np.subtract(joints[s+'_foot'], joints[s+'_ankle']) for s in SIDES]
        a, b = [np.arctan2(v[2], v[0]) for v in vectors]
        toe_out = .5 * np.arctan2(np.sin(b-a), np.cos(b-a))
        if np.cos(a-yaw) + np.cos(b-yaw) < 0:
            yaw += np.pi
        corrected = dict(joints)
        for side, angle, vector in zip(SIDES, (yaw-toe_out, yaw+toe_out), vectors):
            bone = np.array([np.cos(angle), 0., np.sin(angle)]) * np.linalg.norm(vector)
            corrected[side+'_foot'] = np.add(joints[side+'_ankle'], bone)
        rows.append({**frame, 'sourceJoints': corrected})
    return rows


def plant_ankles(rig, points, stationary, mirrored):
    """Transport knee poles to stationary ankle targets, retaining leg lengths."""
    from .contact_interpolation import _solve_knee
    from .controlled_motion import align_vectors
    names = rig['jointNames']
    q = np.array(rig['coordinates'], dtype=float)
    points = points.copy()
    targets = {}
    if mirrored and set(stationary) == set(SIDES):
        lateral = points[:, names.index('right_hip')] - points[:, names.index('left_hip')]
        lateral[:, 1] = 0.
        lateral = np.median(lateral, axis=0)
        if np.linalg.norm(lateral) < 1e-6:
            raise ValueError('feco_unresolved_lateral_axis')
        lateral /= np.linalg.norm(lateral)
        mid = (points[:, names.index('right_hip')] + points[:, names.index('left_hip')]) / 2
        center = np.median(mid @ lateral)
        shift = (center - mid @ lateral)[:, None] * lateral
        q[:, :3] += shift
        points += shift[:, None]
        left, right = (points[:, names.index(s+'_ankle')] for s in SIDES)
        midpoint = np.median((left + right) / 2, axis=0)
        midpoint += (center - midpoint @ lateral) * lateral
        width = np.median((right - left) @ lateral)
        targets = {'left': midpoint - width * .5 * lateral,
                   'right': midpoint + width * .5 * lateral}
    world = world_rotations(rig, q)
    for side in stationary:
        hip, knee, ankle, foot = (names.index(side+'_'+j) for j in ('hip','knee','ankle','foot'))
        h, k, a = points[:, hip], points[:, knee], points[:, ankle]
        target = np.broadcast_to(targets.get(side, np.median(a, axis=0)), a.shape)
        bent = _solve_knee(h, k, a, target, np.linalg.norm(k-h, axis=1),
                           np.linalg.norm(a-k, axis=1), side)
        parent = world[hip]
        for joint, old, new in ((knee, k-h, bent-h), (ankle, a-k, target-bent),
                                (foot, None, None)):
            desired = world[joint]
            if old is not None:
                desired = Rotation.from_rotvec(align_vectors(old, new)).as_matrix() @ desired
            slot = 3 + 3 * rig['rotationJointNames'].index(names[joint])
            q[:, slot:slot+3] = Rotation.from_matrix(parent.transpose(0, 2, 1) @ desired).as_rotvec()
            parent = desired
    return q
