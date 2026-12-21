"""Infer stationary pads from support roles and the registered pose."""
import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.render_geometry import native_torso_shell_geometry


def bench_regions(contract):
    return {row.get('region') for key in ('bodySupportRequirements', 'bodySupportDiscoveryHints')
            for row in ((contract or {}).get(key) or {}).get('required') or ()
            if isinstance(row, dict) and row.get('surface') == 'bench'}


def _unit(axis):
    length = np.linalg.norm(axis)
    if not np.isfinite(length) or length < 1e-6:
        raise ValueError('indeterminate bench orientation')
    return axis / length


def _pad(role, origin, axes, length, width, joints, depth):
    half = np.array([length/2, 0., width/2])
    pad = dict(shape='box', role='pad', start=(-half-[0., .055, 0.]).tolist(),
               end=half.tolist(), radius=.0275)
    pose = dict(translation=origin.tolist(), quaternionXYZW=Rotation.from_matrix(axes).as_quat().tolist())
    return dict(kind='BENCH', surfaceId=role, contacts={}, poses=[pose], parts=[pad],
                supportJoints=joints, supportDepthMeters=float(depth))


def inferred_bracing_hand(payload, held_hand):
    """Infer a role from the selected exposures, never rewrite the source observation."""
    from exercise_motion_pkg.fitting.contacts.support_claims import observed_body_support_contact_claims
    from exercise_motion_pkg.support_stationarity import source_track_stationarity
    from exercise_motion_pkg.support_answers import validated_body_support_answer, validated_body_support_contact_timeline
    from exercise_motion_pkg.contact_exposures import (
        _source_timeline_mapping_for_payload, _validated_selected_frame_lineage,
    )

    contract = payload.get('exerciseMotionContract') or {}
    required = (contract.get('bodySupportRequirements') or {}).get('required') or []
    if any(row.get('surface') == 'bench' and row.get('region') in ('torso', 'back', 'upper_back')
           for row in required):
        return None
    evidence = payload.get('sourceFootSupportEvidence') or {}
    observed = evidence.get('bodySupportObservation') or {}
    answer = validated_body_support_answer(observed) or {}
    if not any(answer.get(side + 'Hand') == 'stationary_support'
               and answer.get(side + 'HandContactSurface') == 'bench' for side in ('left', 'right')):
        return None
    pose = payload.get('sourcePoseReference') or {}
    digest = observed.get('sourceVideoSha256')
    mapping = _source_timeline_mapping_for_payload(payload) or {}
    lineage = _validated_selected_frame_lineage(mapping)
    if (not lineage or not digest or any(value != digest for value in (
            mapping.get('selectedSegmentSha256'), pose.get('sourceVideoSha256'),
            evidence.get('sourceVideoSha256')))):
        raise ValueError('unverified bench support clock')
    selected = {frame['sourceFrameIndex']: frame['sourceTimeSec'] for frame in payload['frames']}
    frames = pose['frames']
    active = [frames[i] for i, t, parent, time in lineage if parent in selected
              and abs(selected[parent] - time) <= 1e-6
              and i < len(frames) and abs(frames[i]['sourceTimeSec'] - t) <= 1e-6]
    if not active or len(active) != len(selected):
        raise ValueError('incomplete bench support clock')
    track = dict(pose, frames=active)
    free_hand = 'left_hand' if held_hand == 'right_hand' else 'right_hand'
    camera = (payload.get('sourcePoseCameraReference') or {}).get('camera') or {}
    free = (held_hand if camera.get('bilateralAssignment') == 'swapped' else free_hand).split('_')[0]
    wrist = free + '_wrist'
    held_wrist = 'right_wrist' if free == 'left' else 'left_wrist'
    claims = observed_body_support_contact_claims(observed, pose)
    if (held_wrist in claims or any(j in claims for j in ('pelvis', 'left_shoulder', 'right_shoulder'))
            or answer.get(free + 'Hand') == 'unsupported'
            or any(row.get('jointName') == wrist and (row['contactState'] == 'no_contact'
                   or (row['contactState'] == 'direct_contact' and row.get('surface') != 'bench'))
                   for row in validated_body_support_contact_timeline(observed) or ())
            or source_track_stationarity(track, wrist) is not True
            or source_track_stationarity(track, held_wrist) is not False):
        raise ValueError('conflicting bench support roles')
    return free_hand


def _support_vertices(points, names, joints):
    from exercise_motion_pkg.body_surface_geometry import body_surface_primitive_meshes
    meshes = body_surface_primitive_meshes(points, names)
    hand = joints[0]
    wrist = hand.replace('_hand', '_wrist')
    yield meshes[f'wearSegment:{wrist}->{hand}']['vertices']
    if len(joints) > 1:
        _, knee, ankle = joints
        shin = meshes[f'wearSegment:{knee}->{ankle}']['vertices']
        # The end rings are followed by the calf bulge. Account for the
        # entire shin when checking penetration, including the bulge.
        yield np.concatenate((meshes[f'wearSphere:{knee}']['vertices'],
                              shin[:, :8], shin[:, 16:]), axis=1)
        yield np.concatenate((meshes[f'wearSphere:{ankle}']['vertices'], shin[:, 8:16]), axis=1)


def infer_hand_pad(points, names, hand):
    shoulders = points[:, names.index('right_shoulder')] - points[:, names.index('left_shoulder')]
    width = np.median(np.linalg.norm(shoulders, axis=1))
    side = _unit(np.median(shoulders, axis=0)*[1., 0., 1.])
    up = np.array([0., 1., 0.])
    limb = hand.split('_')[0]
    knee, ankle = limb + '_knee', limb + '_ankle'
    other = 'right_ankle' if limb == 'left' else 'left_ankle'
    at = lambda j: points[:, names.index(j)]
    shin = at(knee) - at(ankle)
    span = np.median(np.linalg.norm(shin, axis=1))
    # A raised horizontal shin aligned with the bracing hand shares its
    # surface. A standing lunge with both feet down still uses a hand pad.
    kneeling = (np.min(at(ankle)[:, 1] - at(other)[:, 1]) > width / 2
                and np.max(np.abs(shin[:, 1])) < span / 2
                and np.max(np.abs((at(ankle) - at(hand)) @ side)) < width)
    joints = [hand, knee, ankle] if kneeling else [hand]
    targets = np.median(points[:, [names.index(j) for j in joints]], axis=0)
    regions = list(_support_vertices(points, names, joints))
    depths = np.array([np.median(at(j)[:, 1] - v[:, :, 1].min(axis=1))
                       for j, v in zip(joints, regions, strict=True)])
    if kneeling:
        # Project each calf vertex onto the shin. The bulge moves with both
        # ends when the ankle comes down, so a knee-only depth clips the pad.
        rel = regions[1] - at(ankle)[:, None]
        fraction = np.sum(rel * shin[:, None], axis=2) / np.sum(shin**2, axis=1)[:, None]
        drop = fraction * shin[:, None, 1] - rel[:, :, 1]
        depths[1] = np.median((depths[2] + (drop-depths[2]) / fraction).max(axis=1))
        if abs(depths[1] - depths[2]) >= span:
            raise ValueError('incompatible bench support depths')
    if not np.isfinite(depths).all() or np.any(depths <= 0):
        raise ValueError('unresolved bench contact depth')
    height = np.median(targets[:, 1] - depths)
    targets[:, 1] = height + depths
    center = targets[0] - depths[0]*up
    length = width
    if kneeling:
        direction = _unit((targets[1] - targets[2]) * [1., 0., 1.])
        targets[2] = targets[1] - direction * np.sqrt(span**2 - (depths[1]-depths[2])**2)
        targets[2, 1] = height + depths[2]
        axis = _unit((targets[0]-targets[2]) * [1., 0., 1.])
        side = np.cross(axis, up)
        # Leave the toes beyond the rear edge while supporting the ankle cap.
        rear = targets[2] - depths[2]*up + axis*depths[2]*.4
        length = (center-rear) @ axis + width/2
        center = rear + axis*length/2
    axes = np.column_stack((np.cross(up, side), up, side))
    pad = _pad('hand_rest', center, axes, length, width*.85, joints, depths.mean())
    pad['contacts'] = dict(zip(joints, ((targets-center) @ axes).tolist()))
    return pad


def infer_bench(points, names):
    """Fit one plane per pad for the entire clip, never a moving seat."""
    at = lambda key: points[:, names.index(key)]
    up = np.array([0., 1., 0.])
    shoulders = at('right_shoulder') - at('left_shoulder')
    width = np.median(np.linalg.norm(shoulders, axis=1))
    side = _unit(np.median(shoulders, axis=0)*[1., 0., 1.])
    forward = np.cross(up, side)
    hip = (at('left_hip')+at('right_hip'))/2
    spine = np.median(at('neck')-hip, axis=0)
    normal = _unit(np.cross(spine, side))
    if normal[1] < .05 or abs(normal @ forward) > .999:
        raise ValueError('posterior bench orientation not supported by pose')
    tangent = np.cross(normal, side)
    shell = native_torso_shell_geometry(points, names)['vertices']
    back = (shell @ normal).min(axis=1)
    seat = shell[:, :, 1].min(axis=1)
    # Choose the junction below the pelvis, then extend the backrest past
    # the head. Flat benches have no plane intersection.
    height = np.median(seat)
    level = np.median(back)
    hinge = np.median(hip, axis=0)
    hinge += up*(height-hinge[1])
    slope = normal @ forward
    if abs(slope) > .1:
        hinge += forward*np.clip((level-hinge@normal)/slope, -width*.6, width*.4)
    elif 'pelvis' in names and 'spine1' in names:
        # A near-flat bench has no observable hinge. Split under the lumbar
        # transition, not at the femoral heads beyond the seated shell.
        lumbar = np.median((at('pelvis') + at('spine1')) / 2, axis=0)
        hinge += forward * ((lumbar - hinge) @ forward)
    rear = hinge + normal*(level-hinge@normal)
    length = np.max((rear-at('head')) @ tangent)+width*.45
    seat_length = np.median(((at('left_knee')+at('right_knee'))/2-hinge) @ forward)*.56
    if length <= width or seat_length <= 0.:
        raise ValueError('unresolved bench footprint')
    pads = [
        _pad('backrest', rear-tangent*length/2, np.column_stack((tangent, normal, side)),
             length, width*.85, ['spine3'], np.median(at('spine3')@normal-back)),
        _pad('seat', hinge+forward*seat_length/2, np.column_stack((forward, up, side)),
             seat_length, width*.85, ['left_hip','right_hip'], np.median(hip[:,1]-seat)),
    ]
    # Each stationary pad must support the shell inside its own footprint.
    # A global torso minimum can be on the other pad, leaving the seat in air.
    for obj in pads:
        pose = obj['poses'][0]
        axes = Rotation.from_quat(pose['quaternionXYZW']).as_matrix()
        center = np.asarray(pose['translation'])
        gaps = _shell_gaps(shell, obj, center[None, :], axes[None, :, :])
        if not np.isfinite(gaps).all():
            raise ValueError('bench footprint misses torso shell')
        displacement = float((gaps.min() + gaps.max()) / 2)
        pose['translation'] = (center + displacement * axes[:, 1]).tolist()
        obj['supportDepthMeters'] -= displacement
        if obj['supportDepthMeters'] <= 0:
            raise ValueError('bench lies above support joints')
    return pads


def frame_bench(scene, floor):
    """Complete the frame once the native sole solver has established the floor."""
    if floor is None:
        return
    posts = []
    for obj in (scene or {}).get('objects', []):
        if not obj.get('supportJoints'):
            continue
        pose = obj['poses'][0]
        origin = np.asarray(pose['translation'])
        axes = Rotation.from_quat(pose['quaternionXYZW']).as_matrix()
        half = np.array(obj['parts'][0]['end'])
        signs = (-1, 1) if len(obj['contacts']) == 3 else (-1 if obj['surfaceId'] == 'backrest' else 1,)
        for sign in signs:
            top = np.array([sign*half[0]*.45, -.055, 0.])
            bottom = top + axes.T @ np.array([0., floor+.022-(origin+axes@top)[1], 0.])
            foot = np.array([0., 0., half[2]*1.3])
            posts.append((obj, origin, axes, origin + axes @ bottom))
            for a, b in [(top, bottom), (bottom-foot, bottom+foot)]:
                obj['parts'].append(dict(shape='cylinder', role='frame', start=a.tolist(),
                                         end=b.tolist(), radius=.022))
    if len(posts) == 2:
        obj, origin, axes, first = posts[0]
        lift = np.array([0., .09, 0.])
        start = axes.T @ (first + lift - origin)
        end = axes.T @ (posts[1][3] + lift - origin)
        obj['parts'].append(dict(shape='cylinder', role='frame', start=start.tolist(),
                                 end=end.tolist(), radius=.022))


def shoe_pad_clearance(points, names, pad, native_geometry):
    """Clip the overhanging shoe edges against the finite pad, including its rear face."""
    from exercise_motion_pkg.body_surface_geometry import body_surface_primitive_meshes
    obj, center, axes = pad
    ankle = obj['supportJoints'][-1]
    foot = ankle.replace('_ankle', '_foot')
    meshes = body_surface_primitive_meshes(points, names, binding={'nativeFootGeometry': native_geometry})
    shoe = meshes[f'wearShoe:{ankle}->{foot}']
    local = (shoe['vertices'] - center[:, None]) @ axes
    faces = np.asarray(shoe['triangles'])
    edges = np.unique(np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1), axis=0)
    start, end = local[:, edges[:, 0]], local[:, edges[:, 1]]
    delta = end - start
    box = obj['parts'][0]
    low, high = np.asarray(box['start']), np.asarray(box['end'])
    # Midpoint of the clipped segment witnesses penetration even when both
    # vertices are outside. Parallel edges keep their constant coordinate.
    safe = np.where(delta == 0., 1., delta)
    a, b = (low-start)/safe, (high-start)/safe
    enter = np.where(delta == 0., 0., np.minimum(a, b)).max(axis=2).clip(0., 1.)
    leave = np.where(delta == 0., 1., np.maximum(a, b)).min(axis=2).clip(0., 1.)
    middle = start + delta * ((enter+leave)/2)[:, :, None]
    return np.maximum(low-middle, middle-high).max(axis=2).min(axis=1)


def contact_errors(points, names, pads):
    shell = None
    for obj, center, axes in pads:
        if obj.get('surfaceId') == 'hand_rest':
            for vertices in _support_vertices(points, names, obj['supportJoints']):
                yield _shell_gaps(vertices, obj, center, axes)
            continue
        else:
            if shell is None:
                shell = native_torso_shell_geometry(points, names)['vertices']
            vertices = shell
        yield _shell_gaps(vertices, obj, center, axes)


def _shell_gaps(shell, obj, center, axes):
    local = (shell-center[:,None]) @ axes
    half = np.asarray(obj['parts'][0]['end'])
    within = (np.abs(local[:,:,0]) <= half[0]) & (np.abs(local[:,:,2]) <= half[2])
    return np.min(np.where(within, local[:,:,1], np.inf), axis=1)
