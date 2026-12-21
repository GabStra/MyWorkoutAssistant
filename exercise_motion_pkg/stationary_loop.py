"""Producer-only proposal for a cyclic hinge with two continuously planted shoes."""
import numpy as np
from scipy.sparse import eye, diags, csr_matrix
from scipy.sparse.linalg import splu
from scipy.spatial.transform import Rotation
from time import monotonic

from .contact_sampling import _solve_knee
from .material_axes import material_axes
from .supported_contact_rig import _material_frame, _material_points, _shortest_rotations
from .loop_seam import seam_closure_acceptance_score


def refine_mirrored_grip(rig, values, payload, equipment, pinned, deadline):
    """Fit one constant bilateral arm correction, keeping the calibrated grip and clock."""
    from .equipment_constraints import _body_supported_rigid_bar_eligible
    from .pose_fidelity import materialized_camera_pose_fidelity_metrics, source_pose_reference_for_motion

    if not (equipment and equipment.get('available') and equipment.get('handRelationship') == 'rigid_pair'
            and not equipment.get('sharedObject') and _body_supported_rigid_bar_eligible(payload)
            and (payload.get('canonicalExecution') or {}).get('arms') == 'mirrored'
            and payload.get('sourcePoseReference') and payload.get('sourcePoseCameraReference')):
        return values, None
    names = rig.names
    arms = [[names.index(side + '_' + part) for part in ('shoulder', 'elbow', 'wrist', 'hand')]
            for side in ('left', 'right')]
    if any(pinned[:, j].any() for arm in arms for j in arm):
        return values, None
    grips = [names.index(k) for k in equipment['endpointPair']]
    width, tolerance = equipment['distanceMeters'], equipment['toleranceMeters']
    source = source_pose_reference_for_motion(
        payload['sourcePoseReference'], payload, include_adjacent_boundary_evidence=True)
    keys = [names[j] for arm in arms for j in arm[:2]]

    def score(points):
        frames = [{**frame, 'joints': dict(zip(names, row.tolist()))}
                  for frame, row in zip(payload['frames'], points, strict=True)]
        metrics = materialized_camera_pose_fidelity_metrics(source, {**payload, 'frames': frames})
        endpoints = metrics.get('perAngleEndpointMetrics') or {}
        rows = [endpoints.get(key, {}) for key in keys]
        if not all(row.get('available') and not row.get('comparisonUnresolved') for row in rows):
            return None
        return (max(row['maxEndpointMedianErrorDegrees'] for row in rows),
                sum(row['mismatch'] for row in rows))

    points = rig.decode(values)
    baseline = score(points)
    if baseline is None or not baseline[1]:
        return values, None
    world = rig.global_rotations(values)

    def unit(axis):
        length = np.linalg.norm(axis, axis=1, keepdims=True)
        if np.any(length < 1e-8):
            raise ValueError('indeterminate arm refinement axis')
        return axis / length

    front = unit(np.cross(points[:, names.index('neck')] - points[:, rig.root],
                          points[:, arms[1][0]] - points[:, arms[0][0]]))
    reach = np.median([np.linalg.norm(points[:, h] - points[:, s], axis=1)
                       for s, _, _, h in arms])
    # Bound angular search by the measured grip allowance, not a target pose.
    radius = np.arctan2(tolerance, reach)
    best, result, angle = baseline, values, 0.
    steps = np.arange(1, 9) / 8.
    for delta in (radius * steps[:, None] * np.array([1., -1.])).ravel():
        if monotonic() >= deadline:
            break
        trial = values.copy()
        for sign, (sh, el, wr, _) in zip((-1, 1), arms):
            normal = unit(np.cross(points[:, el] - points[:, sh], points[:, wr] - points[:, el]))
            # Opposed segment swings: relative elbow bend is twice the upper swing.
            for parent, joint, axis in ((sh, el, sign * front), (el, wr, 2 * normal)):
                local = world[parent].transpose(0, 2, 1) @ Rotation.from_rotvec(
                    delta * axis).as_matrix() @ world[joint]
                slot = rig.slots[joint]
                trial[:, slot:slot + 3] = Rotation.from_matrix(local).as_rotvec()
        pose = rig.decode(trial)
        distance = np.linalg.norm(pose[:, grips[0]] - pose[:, grips[1]], axis=1)
        if np.max(np.abs(distance - width)) > tolerance:
            continue
        quality = score(pose)
        if quality and quality[0] < best[0] and quality[1] <= best[1]:
            best, result, angle = quality, trial, delta
    return result, dict(maxArmErrorBefore=baseline[0], maxArmErrorAfter=best[0],
                        correctionRadians=float(angle))


def close_bar_hinge_required(payload):
    """Apply the close path only to an explicit standing hinge instruction."""
    import re
    from .equipment_scene import equipment_kind

    contract = payload.get('exerciseMotionContract') or {}
    policy = payload.get('canonicalExecution') or {}
    action = ' '.join(str(item) for item in [contract.get('definingAction') or '',
                                             *(contract.get('requiredPhases') or [])])
    if (equipment_kind(contract) != 'BARBELL' or contract.get('implementSupportMode') != 'hands_only'
            or policy.get('stance') != 'stationary_bilateral' or policy.get('torso') != 'sagittal'
            or policy.get('legs') != 'mirrored' or policy.get('arms') != 'mirrored'
            or not re.search(r'\bclose to (?:the |your )?(?:legs|shins|thighs)\b', action, re.I)
            or not re.search(r'\bstand(?:ing)?\b', action, re.I)
            or not re.search(r'\bhing(?:e|ing)\b', action, re.I)):
        return False
    return True


def standing_bar_reference(rig, values, payload, pinned):
    """Condition the pre-fit reference independently of the final candidate."""
    from scipy.ndimage import gaussian_filter1d
    from .equipment_scene import bar_leg_gaps, _unit, _SHAFT_RADIUS

    if not close_bar_hinge_required(payload):
        return None
    names = rig.names
    if any(pinned[:, i].any() for i, name in enumerate(names)
           if not name.endswith(('_foot', '_ankle'))):
        return None
    frames = payload['frames']
    reference = payload.get('sourcePoseReference') or {}
    mapping = (payload.get('sourcePoseCameraReference') or {}).get('sourceTimelineMapping') or {}
    if (not mapping.get('verified') or not reference.get('sourceVideoSha256')
            or mapping.get('selectedSegmentSha256') != reference.get('sourceVideoSha256')
            or len(frames) != len(values) or reference.get('coordinateSpace') != 'normalized_image_xy'):
        return None
    source = {f.get('sourceParentFrameIndex'): f for f in reference['frames']}
    if None in source or len(source) != len(reference['frames']):
        return None
    size = np.array([reference['imageWidth'], reference['imageHeight']])
    projected = []
    for frame in frames:
        row = source.get(frame.get('sourceFrameIndex'))
        if (not row or row.get('sourceVideoSha256') != reference['sourceVideoSha256']
                or row.get('sourceFrameClockSha256') != reference.get('sourceFrameClockSha256')):
            return None
        joints = row['joints']
        keys = ('left_shoulder', 'right_shoulder', 'left_hip', 'right_hip')
        if any(j not in joints or row['jointConfidence'].get(j, 0.) < .35 for j in keys):
            return None
        shoulders, hips = np.array([joints[j][:2] for j in keys]).reshape(2, 2, 2).mean(axis=1)
        projected.append((shoulders - hips) * size)
    xy = np.array(projected)
    points = rig.decode(values)
    hip = (points[:, names.index('right_hip')] + points[:, names.index('left_hip')]) * .5
    shoulder = (points[:, names.index('right_shoulder')] + points[:, names.index('left_shoulder')]) * .5
    lateral = _unit(points[:, names.index('right_hip')] - points[:, names.index('left_hip')])
    torso = shoulder - hip
    pitch = np.arctan2(np.sum(torso * np.cross([0., 1., 0.], lateral), axis=1), torso[:, 1])
    direction = np.sign(xy[:, 0] @ np.sin(pitch))
    if (not np.isfinite(xy).all() or not direction
            or np.max(direction * xy[:, 0]) < .4 * np.max(np.linalg.norm(xy, axis=1))):
        return None
    observed = np.arctan2(direction * xy[:, 0], -xy[:, 1])

    def smooth(track):
        return gaussian_filter1d(track, payload['fps'] * .08,
                                 mode='wrap' if (payload.get('loop') or {}).get('enabled') else 'nearest')

    # The oblique image bounds excess extension. Leave the forward hinge alone.
    lean = smooth(np.minimum(pitch - np.minimum(smooth(observed), 0.), 0.))
    upper = Rotation.from_rotvec(lateral * lean[:, None]).as_matrix()
    world = rig.global_rotations(values)
    base = values.copy()
    base[:, :3] = hip + (upper @ (points[:, rig.root] - hip)[..., None])[..., 0]

    def encode(out, joint, parent, rotation):
        slot = rig.slots[joint]
        local = parent.transpose(0, 2, 1) @ rotation
        out[:, slot:slot+3] = Rotation.from_matrix(local).as_rotvec()

    # Rotate about the hip line. Keep both leg chains in their planted world frames.
    slot = rig.slots[rig.root]
    base[:, slot:slot+3] = Rotation.from_matrix(upper @ world[rig.root]).as_rotvec()
    arms = []
    for side in ('left_', 'right_'):
        knee = names.index(side + 'knee')
        encode(base, knee, upper @ world[rig.parents[knee]], world[knee])
        elbow = names.index(side + 'elbow')
        arms.append((elbow, upper @ world[rig.parents[elbow]]))

    def swing(angle):
        rotation = Rotation.from_rotvec(lateral * angle[:, None]).as_matrix()
        result = base.copy()
        for elbow, parent in arms:
            encode(result, elbow, parent, rotation @ world[elbow])
        return result

    def gap(angle):
        return bar_leg_gaps(rig.decode(swing(angle)), names, palm_bar=True)

    # Close means a small positive surface clearance, not a measured video depth.
    angle = np.zeros(len(points))
    for _ in range(4):
        distance = gap(angle)
        slope = (gap(angle + .01) - distance) / .01
        if not np.isfinite(slope).all() or np.any(np.abs(slope) < .05):
            return None
        angle = smooth(angle + (_SHAFT_RADIUS - distance) / slope)
        if np.max(np.abs(angle)) > np.deg2rad(25.):
            return None
    return swing(angle), dict(shaftClearanceTargetMeters=_SHAFT_RADIUS,
                              shaftClearanceSource='inferred_from_contract_and_shaft_radius',
                              lockoutSource='projected_shoulder_hip_axis',
                              sourceVideoSha256=reference['sourceVideoSha256'],
                              maximumExtensionCorrectionDegrees=float(-np.degrees(lean.min())),
                              maximumArmCorrectionDegrees=float(np.degrees(np.abs(angle).max())))


def preserve_bar_shoulder_range(rig, values, tracks):
    """Swivel the elbows around the reach axes without moving the hand endpoints."""
    from .fit_observations import SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO
    from .anatomy_constraints import angles
    from .equipment_scene import _unit

    shoulders = [(cols, np.ptp(track)) for label, cols, track in tracks
                 if label in ('left_shoulder', 'right_shoulder')]
    if len(shoulders) != 2:
        return values

    def coverage(pose):
        return min(np.ptp(angles(*(pose[:, j] for j in cols))) / excursion
                   for cols, excursion in shoulders)

    points = rig.decode(values)
    if coverage(points) >= SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO:
        return values
    names = rig.names
    def mid(joint):
        return (points[:, names.index('left_' + joint)] + points[:, names.index('right_' + joint)]) * .5
    # Weight by hinge depth to preserve the extended stance at the seam.
    weight = 1. - _unit(mid('shoulder') - mid('hip'))[:, 1]**2
    world = rig.global_rotations(values)
    axes = {}
    for side, sign in (('left_', 1.), ('right_', -1.)):
        shoulder, elbow, hand = (names.index(side + j) for j in ('shoulder', 'elbow', 'hand'))
        axes[elbow] = sign * weight[:, None] * _unit(points[:, hand] - points[:, shoulder])
    for step in range(1, 13):
        for direction in (1., -1.):
            trial = values.copy()
            for elbow, axis in axes.items():
                rotation = Rotation.from_rotvec(axis * np.deg2rad(5 * step * direction)).as_matrix()
                local = world[rig.parents[elbow]].transpose(0, 2, 1) @ rotation @ world[elbow]
                slot = rig.slots[elbow]
                trial[:, slot:slot+3] = Rotation.from_matrix(local).as_rotvec()
            if coverage(rig.decode(trial)) >= SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO:
                return trial
    return values


def clear_handheld_bar(rig, values, payload, equipment, pinned, deadline):
    """Swing both arms about the shoulder line, preserving grip width and elbow bend."""
    from .equipment_constraints import validate_grip_keyframes
    from .equipment_scene import bar_leg_gaps, solved_equipment
    from scipy.ndimage import gaussian_filter1d

    objects = ((equipment or {}).get('scene') or {}).get('objects') or []
    if (len(objects) != 1 or not objects[0].get('poseFromHandPair')
            or (payload.get('canonicalExecution') or {}).get('arms') != 'mirrored'):
        return values
    names = rig.names
    arms = [[names.index(side + '_' + part) for part in ('shoulder', 'elbow', 'wrist', 'hand')]
            for side in ('left', 'right')]
    if any(pinned[:, joint].any() for arm in arms for joint in arm):
        return values

    def metrics(pose):
        bound = solved_equipment(equipment, pose, names)
        return validate_grip_keyframes(payload, pose, names, bound)

    points = rig.decode(values)
    axis = points[:, arms[1][0]] - points[:, arms[0][0]]
    axis /= np.linalg.norm(axis, axis=1, keepdims=True)
    world = rig.global_rotations(values)

    def swing(angle):
        delta = Rotation.from_rotvec(axis * angle[:, None]).as_matrix()
        trial = values.copy()
        for shoulder, elbow, _, _ in arms:
            slot = rig.slots[elbow]
            local = world[shoulder].transpose(0, 2, 1) @ delta @ world[elbow]
            trial[:, slot:slot+3] = Rotation.from_matrix(local).as_rotvec()
        return trial

    # A single worst-case swing displaces the entire bar path, including
    # already-clear portions of the lift. Follow the source separation in
    # each phase, subject to independent equipment and playback checks.
    palm_bar = equipment['scene'].get('gripFrame') == 'displayed_palm'
    gap = bar_leg_gaps(points, names, palm_bar=palm_bar)
    if gap.min() >= 0. or monotonic() >= deadline:
        return values
    reference = gap
    frames = payload['frames']
    if len(frames) == len(points) and all(
            isinstance(f.get('sourceJoints'), dict) and set(names) <= f['sourceJoints'].keys()
            for f in frames):
        source = np.asarray([[f['sourceJoints'][name] for name in names] for f in frames])
        reference = bar_leg_gaps(source, names, palm_bar=palm_bar)
    step = .01
    shifted = rig.decode(swing(np.full(len(values), step)))
    slope = (bar_leg_gaps(shifted, names, palm_bar=palm_bar) - gap) / step
    if (np.any(np.abs(slope) < .05) or not np.isfinite(slope).all()
            or not np.isfinite(reference).all()):
        return values
    for clearance in (.004, .008):
        if monotonic() >= deadline:
            break
        angle = (np.maximum(clearance, reference) - gap) / slope
        angle = gaussian_filter1d(angle, payload['fps'] * .1, mode='wrap')
        if np.max(np.abs(angle)) > np.deg2rad(10.):
            continue
        trial = swing(angle)
        pose = rig.decode(trial)
        if bar_leg_gaps(pose, names, palm_bar=palm_bar).min() >= 0. and metrics(pose)['passed']:
            return trial
    return values


def smooth_stance_candidate(rig, values, tracks, policy, pinned, fps, reference, jerk_limit, articulation):
    """Filter in a shared local chart before solving the two planted chains."""
    from scipy.ndimage import gaussian_filter1d
    from .canonical_rig_projection import exact_canonical_coordinates
    from .fit_identity import _sampling_payload

    count = len(values)
    rotations = Rotation.from_rotvec(values[:, 3:].reshape(-1, 3)).as_matrix().reshape(count, -1, 3, 3)
    origin = rotations[0]
    chart = values.copy()
    relative = origin.transpose(0, 2, 1) @ rotations
    chart[:, 3:] = Rotation.from_matrix(relative.reshape(-1, 3, 3)).as_rotvec().reshape(count, -1)
    if np.max(np.abs(np.diff(chart[:, 3:], axis=0))) > np.pi / 2:
        return None
    from .anatomy_constraints import anatomical_structure_residuals, body_scale
    from .temporal_quality import loop_intra_clip_events
    doubled = np.concatenate((articulation, articulation, articulation[:1]))
    reference_tracks = {name: doubled[:, i] for i, name in enumerate(rig.names)}
    for sigma in (0.5, 0.75, 1.):
        trial = gaussian_filter1d(chart, sigma * fps / 30., axis=0, mode='wrap')
        local = Rotation.from_rotvec(trial[:, 3:].reshape(-1, 3)).as_matrix().reshape(rotations.shape)
        trial[:, 3:] = Rotation.from_matrix(
            (origin @ local).reshape(-1, 3, 3)).as_rotvec().reshape(count, -1)
        projected = exact_canonical_coordinates(_sampling_payload(rig, trial), policy)
        result = project_mirrored_stance(rig, values, projected, tracks, policy, pinned)
        if result is None:
            continue
        pose = rig.decode(result)
        residuals, _ = anatomical_structure_residuals(pose, rig.names, reference=reference)
        if (np.max(residuals, initial=0.) <= 1e-6
                and np.mean(np.diff(pose, n=3, axis=0)**2) <= jerk_limit**2):
            repeated = np.concatenate((pose, pose))
            events, _ = loop_intra_clip_events(
                {name: repeated[:, i] for i, name in enumerate(rig.names)},
                fps=fps, body_height=body_scale(pose, rig.names), knot_count=count,
                reference_tracks=reference_tracks)
            if not events:
                return result, {'source': 'stationary_material_pivots', 'sigmaFrames': sigma * fps / 30.}
    return None


def project_mirrored_stance(rig, values, projected, tracks, execution, pinned):
    """Center the pelvis in the stance plane and close both legs on the original shoes."""
    from .fit_projection import _leg_plant_chain
    from .rig_playback import canonical_pose_margins
    from .contact_interpolation import _same_native_material_geometry
    from .fit_identity import _sampling_payload
    from .contact_heel_repair import _encode_targets, _encode_foot_world_orientations

    if (execution.get('stance') != 'stationary_bilateral'
            or execution.get('torso') != 'sagittal' or execution.get('legs') != 'mirrored'
            or not tracks or tracks.get('version') != 2 or np.any(pinned)
            or getattr(rig, 'material_frames', None) is None):
        return None
    chains = {}
    count = len(values)
    for side in ('left', 'right'):
        track = tracks.get(side) or {}
        episodes = track.get('episodes') or []
        chain = _leg_plant_chain(rig, side)
        if not chain or not episodes or not np.all(track.get('active', False)):
            return None
        flat = next((e for e in episodes if e.get('regionRole') == 'full_sole'), None)
        if flat is None or not flat.get('anchorId') or 'targetWorld' not in flat:
            return None
        point = np.zeros(count, bool)
        for e in episodes:
            if (e.get('mode') != 'stationary' or e.get('anchorId') != flat['anchorId']
                    or e.get('regionRole') not in ('full_sole', 'forefoot', 'heel')
                    or e.get('worldXyzObserved') is not False or 'targetWorld' not in e
                    or not _same_native_material_geometry(e, flat, ignore_role=True)
                    or not np.allclose(e['targetWorld'], flat['targetWorld'], atol=1e-8, rtol=0.)):
                return None
            if e['regionRole'] != 'full_sole':
                point[e['startFrame']:e['endFrame']+1] = True
        chains[side] = chain, flat, point

    before = rig.decode(values)
    axes = material_axes(_sampling_payload(rig, values), np.arange(count), coordinates=values)
    for side, ((_, _, ankle, foot), flat, _) in chains.items():
        # Continuous playback preserves keys exactly. Close the pivot to
        # numerical precision or its correction becomes a velocity jump.
        pivot = _material_points(before[:, ankle], before[:, foot], axes[side], flat)
        before[:, ankle] += np.asarray(flat['targetWorld']) - pivot
    world = rig.global_rotations(values)
    canonical = rig.decode(projected)
    hips = canonical[:, [chain[0] for chain, _, _ in chains.values()]]
    lateral = hips[:, 1] - hips[:, 0]
    lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
    mid = before[:, [chain[2] for chain, _, _ in chains.values()]].mean(axis=1)
    shift = np.sum((mid - hips.mean(axis=1)) * lateral, axis=1, keepdims=True) * lateral
    centered = projected.copy()
    centered[:, :3] += shift
    canonical += shift[:, None]
    # At a point contact the pivot is fixed but the reconstructed pitch is
    # inferred. Keep the largest tested rotation compatible with both knees.
    for fraction in (1., .5, .25, .125, .0625):
        target = canonical.copy()
        moving, rotations = [], {}
        for side, ((hip, knee, ankle, foot), flat, point) in chains.items():
            goal = before[:, ankle].copy()
            orientation = world[foot].copy()
            if fraction < 1. and point.any():
                reference = orientation[flat['startFrame']]
                delta = Rotation.from_matrix(orientation[point] @ reference.T)
                correction = Rotation.from_rotvec((fraction - 1.) * delta.as_rotvec())
                pivot = np.asarray(flat['targetWorld'])
                goal[point] = pivot + correction.apply(goal[point] - pivot)
                orientation[point] = correction.as_matrix() @ orientation[point]
            target[:, knee] = _solve_knee(
                target[:, hip], target[:, knee], target[:, ankle], goal,
                np.linalg.norm(rig.offsets[knee]), np.linalg.norm(rig.offsets[ankle]), side)
            target[:, ankle] = goal
            moving.extend((knee, ankle))
            rotations[side] = dict(frames=np.arange(count), worldRotations=orientation)
        encoded = _encode_targets(rig, centered, target, moving)
        if encoded is None:
            return None
        result = _encode_foot_world_orientations(rig, encoded, rotations)
        if result is not None and np.min(canonical_pose_margins(
                rig.decode(result), rig.names, execution)) >= 0.:
            return result
    return None


def _plant(rig, values, axes, chains, source, source_world):
    """Match the original barycentric anchors with exact two-bone IK."""
    world = rig.global_rotations(values)
    points = rig.decode(values)
    result = values.copy()
    for side, (chain, episode) in chains.items():
        hip, knee, ankle, foot = chain
        basis, lengths = _material_frame(source[:, ankle], source[:, foot], axes[side])
        # Choose an actual representative orientation, not an averaged matrix.
        sample = np.argmin(np.linalg.norm(basis - np.median(basis, axis=0), axis=(1, 2)))
        normal = basis[sample] @ episode['soleNormalLocalMeters']
        level = _shortest_rotations(np.asarray([episode['surfaceNormal']]), normal[None])[0]
        offset = level @ basis[sample] @ episode['materialOffsetLocalMeters']
        target = episode['targetWorld'] - offset * (lengths[sample] / episode['referenceLengthMeters'])
        goal = np.broadcast_to(target, points[:, ankle].shape)
        hinge = _solve_knee(points[:, hip], points[:, knee], points[:, ankle], goal,
                            np.linalg.norm(rig.offsets[knee]), np.linalg.norm(rig.offsets[ankle]), side)
        thigh = _shortest_rotations(hinge - points[:, hip], points[:, knee] - points[:, hip])
        shin = _shortest_rotations(goal - hinge, points[:, ankle] - points[:, knee])
        parent = world[rig.parents[knee]]
        for joint, rotation in ((knee, thigh @ world[knee]), (ankle, shin @ world[ankle]),
                                (foot, np.broadcast_to(level @ source_world[foot][sample], world[foot].shape))):
            start = rig.slots[joint]
            result[:, start:start+3] = Rotation.from_matrix(
                parent.transpose(0, 2, 1) @ rotation).as_rotvec()
            parent = rotation
    return result


def _full_sole_chains(rig, values, tracks, sides=("left", "right")):
    from .fit_projection import _leg_plant_chain

    count = len(values)
    if (count < 5 or not isinstance(tracks, dict) or tracks.get('version') != 2
            or getattr(rig, 'material_frames', None) is None):
        return None
    chains = {}
    for side in sides:
        chain = _leg_plant_chain(rig, side)
        track = tracks.get(side) or {}
        episodes = track.get('episodes') or []
        if not chain or len(episodes) != 1 or not np.all(track.get('active', False)):
            return None
        episode = episodes[0]
        if (episode.get('startFrame') != 0 or episode.get('endFrame') != count-1
                or episode.get('mode') != 'stationary' or episode.get('regionRole') != 'full_sole'
                or episode.get('worldXyzObserved') is not False
                or any(episode.get(k) is None for k in ('targetWorld', 'soleNormalLocalMeters',
                                                         'referenceLengthMeters', 'materialOffsetLocalMeters'))):
            return None
        chains[side] = chain, episode

    return chains


def supported_plant_proposal(rig, values, tracks, sides, protected, jerk_limit):
    """Lock the entire stationary shoe, not just its barycentric anchor.

    Only adjust a free leg chain. The original upper-body/bench constraints
    and all playback and anatomy checks remain binding.
    """
    from .fit_identity import _sampling_payload
    from .fit_projection import ROOT_CONTACT_REPAIR_MAX_CORRECTION_METERS
    chains = _full_sole_chains(rig, values, tracks, sides)
    if not chains or len(chains) != 1:
        return None
    chain, _ = next(iter(chains.values()))
    if any(rig.names[j] in protected for j in chain):
        return None
    source = rig.decode(values)
    axes = material_axes(_sampling_payload(rig, values), np.arange(len(values)), coordinates=values)
    try:
        trial = _plant(rig, values, axes, chains, source, rig.global_rotations(values))
    except ValueError:
        return None
    # Contact restoration can leave excess high-frequency motion in a free
    # branch. Regularize only the dominant contributor, never a support ancestor.
    points = rig.decode(trial)
    energy = np.mean(np.diff(points, n=3, axis=0)**2, axis=(0, 2))
    joint = int(np.argmax(energy))
    descendants = {joint}
    for child in rig.order:
        if rig.parents[child] in descendants:
            descendants.add(child)
    if (energy.mean() > jerk_limit**2 and joint in rig.slots
            and not descendants.intersection(chain)
            and not any(rig.names[j] in protected for j in descendants)):
        from scipy.ndimage import gaussian_filter1d
        columns = [rig.slots[j] + axis for j in descendants if j in rig.slots for axis in range(3)]
        block = trial[:, columns]
        if np.max(np.abs(np.diff(block, axis=0))) < np.pi/2:
            for sigma in (.5, .75):
                alternative = trial.copy()
                alternative[:, columns] = gaussian_filter1d(block, sigma, axis=0)
                if np.mean(np.diff(rig.decode(alternative), n=3, axis=0)**2) <= jerk_limit**2:
                    trial = alternative
                    break
    change = float(np.max(np.linalg.norm(rig.decode(trial) - source, axis=2)))
    if np.isfinite(change) and change <= ROOT_CONTACT_REPAIR_MAX_CORRECTION_METERS:
        return trial, change
    return None


def cyclic_stance_seed(rig, values, tracks, *, execution, pinned, targets,
                       fps, scale, jerk_limit, deadline):
    """Fit a continuous bilateral stance in a local rotation chart, before LS.

    This is only a proposal. Do not transport an asymmetric or mobile stance,
    change time, move material anchors, or infer pins from the solution.
    """
    from .fit_projection import KEYFRAME_CONTACT_LIMIT_METERS
    from .fit_identity import _sampling_payload
    from .fit_geometry import canonical_bilateral_reference
    if (not isinstance(execution, dict) or execution.get('stance') != 'stationary_bilateral'
            or execution.get('legs') != 'mirrored' or execution.get('torso') != 'sagittal'):
        return None
    chains = _full_sole_chains(rig, values, tracks)
    if not chains:
        return None
    anchors = []
    for chain, episode in chains.values():
        if not np.all(pinned[:, chain[2]]) or not np.allclose(
                episode['surfaceNormal'], [0., 1., 0.], atol=1e-10, rtol=0.):
            return None
        anchors.append(np.asarray(episode['targetWorld'], dtype=float))
    left, right = anchors
    axis = right - left
    if not np.isfinite(axis).all() or abs(axis[1]) > 1e-10 or np.linalg.norm(axis) < 1e-8:
        return None
    axis /= np.linalg.norm(axis)
    midpoint = (left + right) / 2
    source = rig.decode(values)
    hip_l, hip_r = (chains[side][0][0] for side in ('left', 'right'))
    lateral = source[:, hip_r] - source[:, hip_l]
    width = np.linalg.norm(lateral, axis=1)
    if not np.isfinite(width).all() or np.min(width) < 1e-8:
        return None
    lateral /= width[:, None]
    # Require a stationary body plane already consistent with stance.
    if np.min(lateral @ axis) < np.cos(np.deg2rad(2.)):
        return None
    restore_axis = _shortest_rotations(np.broadcast_to(axis, lateral.shape), lateral)
    count = len(values)
    rotations = Rotation.from_rotvec(values[:, 3:].reshape(-1, 3)).as_matrix().reshape(count, -1, 3, 3)
    origin = rotations[0]
    chart = values.copy()
    chart[:, 3:] = Rotation.from_matrix(
        (origin.transpose(0, 2, 1) @ rotations).reshape(-1, 3, 3)).as_rotvec().reshape(count, -1)
    if np.max(np.abs(np.diff(chart[:, 3:], axis=0))) > np.pi / 2:
        return None
    sampling = _sampling_payload(rig, values)
    axes = material_axes(sampling, np.arange(count), coordinates=values)
    world = rig.global_rotations(values)
    shoes = source.copy()
    def reflect(v):
        return v - 2 * (v @ axis) * axis

    headings = []
    for (_, _, ankle, foot), _ in chains.values():
        heading = np.mean(source[:, foot] - source[:, ankle], axis=0)
        heading[1] = 0.
        headings.append(heading)
    common = (headings[0] + reflect(headings[1])) / 2
    if np.linalg.norm(common) < 1e-8:
        return None
    for (side, ((_, _, ankle, foot), _)), before, after in zip(
            chains.items(), headings, (common, reflect(common))):
        yaw = _shortest_rotations(after[None], before[None])[0]
        world[foot] = yaw @ world[foot]
        axes[side] = axes[side] @ yaw.T
        shoes[:, foot] = source[:, ankle] + (source[:, foot] - source[:, ankle]) @ yaw.T

    # Periodic third differences include both sides of the wrap. Factor
    # once per smoothing scale for all root and local angular channels.
    identity = eye(count, format='csc')
    d3 = (identity - identity[np.roll(np.arange(count), 1)]) ** 3
    normal = (d3.T @ d3).tocsc()
    root = rig.slots[rig.root]
    for strength in (1., 4., 16., 64., 256., 1024.):
        if monotonic() >= deadline:
            return None
        weight = strength * (fps / 30.) ** 6
        trial = splu((identity + weight * normal).tocsc()).solve(chart)
        local = Rotation.from_rotvec(trial[:, 3:].reshape(-1, 3)).as_matrix().reshape(rotations.shape)
        trial[:, 3:] = Rotation.from_matrix(
            (origin @ local).reshape(-1, 3, 3)).as_rotvec().reshape(count, -1)
        trial[:, root:root+3] = Rotation.from_matrix(
            restore_axis @ Rotation.from_rotvec(trial[:, root:root+3]).as_matrix()).as_rotvec()
        trial[:, :3] -= ((trial[:, :3] - midpoint) @ axis)[:, None] * axis
        try:
            trial = _plant(rig, trial, axes, chains, shoes, world)
        except ValueError:
            continue
        pose = rig.decode(trial)
        if not np.isfinite(pose).all():
            continue
        if np.mean(np.diff(pose, n=3, axis=0)**2) > jerk_limit**2:
            continue
        if seam_closure_acceptance_score(pose, rig.names, scale=scale) > 1.:
            continue
        pin_error = float(np.max(np.linalg.norm((pose - targets)[pinned], axis=1)))
        symmetry = canonical_bilateral_reference(pose, rig.names, execution)
        if (pin_error > KEYFRAME_CONTACT_LIMIT_METERS or
                np.max(np.linalg.norm(pose - symmetry, axis=2)) > KEYFRAME_CONTACT_LIMIT_METERS):
            continue
        return trial, {'strength': weight, 'maxPinErrorMeters': pin_error,
                       'maxJointShiftMeters': float(np.max(np.linalg.norm(pose - source, axis=2)))}
    return None


def stationary_loop_proposal(rig, values, tracks, *, fps, scale, jerk_limit, deadline):
    """Generate a bounded alternative only for a failing, fully planted wrap."""
    from .fit_identity import _sampling_payload
    from .fit_projection import (
        _dense_cyclic_root_samples, _worst_dense_root_sample, ROOT_CONTACT_REPAIR_MAX_CORRECTION_METERS,
    )
    from .rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS, sample_rig_coordinates

    count = len(values)
    chains = _full_sole_chains(rig, values, tracks)
    if not chains:
        return None

    def root_excess(q):
        return _worst_dense_root_sample(_dense_cyclic_root_samples(
            q[:, :3], count=count, fps=fps, scale=scale)[2])['excess']

    source = rig.decode(values)
    if np.mean(np.diff(source, n=3, axis=0)**2) <= jerk_limit**2 or root_excess(values) <= 0:
        return None
    baseline = seam_closure_acceptance_score(source, rig.names, scale=scale)
    # Interior jerk and two wrap-curvature stencils have separate units.
    # Preserve discontinuous rotation charts rather than averaging across pi.
    identity = eye(count, format='csc')
    d = diags([-1., 3., -3., 1.], [0, 1, 2, 3], shape=(count-3, count))
    seam = csr_matrix(([1., -2., 1., 1., -2., 1.],
                       ([0, 0, 0, 1, 1, 1], [count-2, count-1, 0, count-1, 0, 1])), shape=(2, count))
    wrap = seam.T @ seam
    skipped = np.max(np.abs(np.diff(values[:, 3:], axis=0)), axis=0) > np.pi/2
    sampling = _sampling_payload(rig, values)
    source_world = rig.global_rotations(values)
    key_axes = material_axes(sampling, np.arange(count), coordinates=values)
    best = None
    for strength in (8., 16., 32., 64.):
        system = identity + strength * (d.T @ d)
        roots = splu((system + .2 * wrap).tocsc()).solve(values[:, :3])
        for bend in (.125, .25, .5, 1.):
            if monotonic() >= deadline:
                return best
            trial = values.copy()
            trial[:, :3] = roots
            trial[:, 3:] = splu((system + bend * wrap).tocsc()).solve(values[:, 3:])
            trial[:, 3:][:, skipped] = values[:, 3:][:, skipped]
            # Smoothing a rotation vector component-wise can yaw a sagittal
            # hip axis. Preserve the original lateral direction exactly.
            left, right = (chains[side][0][0] for side in ('left', 'right'))
            hips = rig.decode(trial)
            align = _shortest_rotations(source[:, right] - source[:, left],
                                        hips[:, right] - hips[:, left])
            root = rig.slots[rig.root]
            trial[:, root:root+3] = Rotation.from_matrix(
                align @ Rotation.from_rotvec(trial[:, root:root+3]).as_matrix()).as_rotvec()
            try:
                trial = _plant(rig, trial, key_axes, chains, source, source_world)
            except ValueError:
                continue
            points = rig.decode(trial)
            change = float(np.max(np.linalg.norm(points - source, axis=2)))
            if (not np.isfinite(change) or change > ROOT_CONTACT_REPAIR_MAX_CORRECTION_METERS
                    or (best is not None and change >= best[1])
                    or np.mean(np.diff(points, n=3, axis=0)**2) > jerk_limit**2
                    or seam_closure_acceptance_score(points, rig.names, scale=scale) > min(1., baseline)
                    or root_excess(trial) > 0):
                continue
            # The raw FK gate is independent of the contact-aware sampler.
            cursors = np.arange(0., count, .25)
            dense = sample_rig_coordinates(dict(sampling, coordinates=trial), cursors, wrap=True)
            xyz = rig.decode(dense)
            axes = material_axes(sampling, cursors, wrap=True, coordinates=dense)
            if all(np.max(np.linalg.norm(_material_points(
                    xyz[:, chain[2]], xyz[:, chain[3]], axes[side], episode)
                    - episode['targetWorld'], axis=1)) < PLAYBACK_CONTACT_LIMIT_METERS
                   for side, (chain, episode) in chains.items()):
                best = trial, change
    return best
