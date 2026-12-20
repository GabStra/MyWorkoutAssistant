"""Bilateral rack contact on the rendered posterior torso, in fixed-rig space."""
import numpy as np
from scipy.spatial.transform import Rotation

from .render_geometry import upper_back_material_quads
from .supported_contact_rig import _shortest_rotations


def _dot(a, b):
    return np.sum(a*b, axis=-1, keepdims=True)


def _length(a):
    return np.linalg.norm(a, axis=-1, keepdims=True)


def _unit(a):
    length = _length(a)
    if np.any(length < 1e-8):
        raise ValueError("degenerate rack axis")
    return a / length


def _axes(points, names):
    at = lambda name: points[:, names.index(name)]
    lateral = _unit(at('right_shoulder') - at('left_shoulder'))
    spine = at('neck') - at('spine3')
    up = _unit(spine - lateral*_dot(spine, lateral))
    return lateral, up, np.cross(lateral, up)


def rack_line(points, names, radius, fraction):
    """Outermost tangent of the shaft to the projected posterior quad edges."""
    lateral, up, back = _axes(points, names)
    neck = points[:, names.index('neck')]
    height = fraction * _length(neck - points[:, names.index('spine3')])
    edges = upper_back_material_quads(points, names) - neck[:, None, None]
    x = _dot(edges, back[:, None, None])[..., 0]
    y = -_dot(edges, up[:, None, None])[..., 0]
    dx = np.roll(x, -1, axis=2) - x
    dy = np.roll(y, -1, axis=2) - y
    rel = height[:, None] - y
    # Maximize depth + circular cross-section along each finite edge.
    offset = radius*dx*np.sign(dy)/np.maximum(np.hypot(dx, dy), 1e-12)
    t = np.clip((rel+offset)/np.where(dy != 0, dy, 1.), 0., 1.)
    def surface(u):
        square = radius**2 - (rel - dy*u)**2
        return np.where(square >= 0, x+dx*u+np.sqrt(np.maximum(square, 0)), -np.inf)
    depth = np.maximum(surface(t), surface(0)).max(axis=(1, 2))
    if not np.all(np.isfinite(depth)):
        raise ValueError("rack outside upper back")
    return neck + back*depth[:, None] - up*height, lateral


def solve_rack(rig, values, payload, equipment, pinned, deadline, reference=None):
    """Rank rigid, collision-free hypotheses by camera and source articulation error."""
    from time import monotonic
    from .equipment_scene import _parts, bind_scene, SceneRows
    from .pose_fidelity import materialized_camera_pose_fidelity_metrics, source_pose_reference_for_motion

    from .physical_validation import ARTICULATIONS, angles

    if (not equipment.get('available') or equipment.get('handRelationship') != 'rigid_pair'
            or list(equipment.get('endpointPair') or ()) != ['left_hand', 'right_hand']):
        raise ValueError("upper-back rack requires bilateral hand calibration")
    if monotonic() >= deadline:
        raise TimeoutError('rack search deadline exceeded')
    names = rig.names
    points = rig.decode(values)
    at = lambda name: points[:, names.index(name)]
    lateral, up, back = _axes(points, names)
    neck = at('neck')
    arms = [[names.index(side+'_'+part) for part in ('collar','shoulder','elbow','wrist','hand')]
            for side in ('left','right')]
    if any(pinned[:, j].any() for arm in arms for j in arm[1:]):
        raise ValueError('pinned rack chain')
    width = equipment['distanceMeters']
    radius = _parts('BARBELL', width)[0]['radius']
    target = points.copy()
    # Keep clavicle length and elevation, retract to a common depth.
    for sign, (c, s, e, w, h) in zip((-1, 1), arms):
        bone = points[:, s]-points[:, c]
        depth = .75*radius - _dot(points[:, c]-neck, back)
        rise = _dot(bone, up)
        reach = _length(bone)**2-depth**2-rise**2
        if np.any(reach <= 0):
            raise ValueError('rack exceeds clavicle reach')
        target[:, s] = points[:, c]+depth*back+rise*up+sign*lateral*np.sqrt(reach)

    source = source_pose_reference_for_motion(
        payload['sourcePoseReference'], payload, include_adjacent_boundary_evidence=True
    ) if payload.get('sourcePoseReference') and payload.get('sourcePoseCameraReference') else None
    estimate = (equipment.get('distanceSource') == 'robust_reconstruction_estimate'
                and not (payload.get('equipmentConstraints') or {}).get('available'))
    arm_limits = [row for row in ARTICULATIONS if row[0].endswith(('_shoulder', '_elbow'))]
    tolerances = np.array([row[-1] for row in arm_limits])[:, None]
    chains = [[names.index(j) for j in (a, b, c)] for label, a, b, c, _ in arm_limits]
    def arm_angles(pose):
        return np.stack([angles(*(pose[:, j] for j in chain)) for chain in chains])

    original = arm_angles(points if reference is None else reference)
    # Sample high and low shelves in normalized spine coordinates. Only an
    # unbound reconstruction estimate can move to a narrower grip.
    ratios = (1., .94, .97, .91) if estimate else (1.,)
    best = None
    # A downward pole can rotate the humerus far outside the source range
    # even with perfect bar contact. Also search in the source arm plane.
    for fraction, bias, drop, bend in (
            (.55, -.5, 0., 20), (.30, 0., .75, 16), (.55, -.15, .75, 20),
            (.50, -.15, .75, 16), (.45, 0., .75, 20)):
        center, axis = rack_line(target, names, radius, fraction)
        for ratio in ratios:
            if monotonic() >= deadline:
                if best is None:
                    raise TimeoutError('rack search deadline exceeded')
                break
            span = width*ratio
            for sign, (c, s, e, w, h) in zip((-1, 1), arms):
                shoulder = target[:, s]
                hand = center + sign*axis*span/2
                direction = _unit(hand-shoulder)
                distance = _length(hand-shoulder)
                upper = points[:, e]-points[:, s]
                a = _length(upper)
                b = _length(points[:, w]-points[:, e])
                palm = _length(points[:, h]-points[:, w])
                fore = np.sqrt(b*b+palm*palm+2*b*palm*np.cos(np.deg2rad(bend)))
                along = (a*a+distance**2-fore**2)/(2*distance)
                if np.any(abs(along) >= a):
                    break
                pole = upper+a*(bias*back-drop*up)
                elbow = shoulder+direction*along+_unit(pole-direction*_dot(pole,direction))*np.sqrt(a*a-along**2)
                inward = _unit(elbow-hand)
                across = (palm*palm+fore*fore-b*b)/(2*fore)
                away = sign*_unit(axis-inward*_dot(axis,inward))
                wrist = hand+inward*across+away*np.sqrt(palm*palm-across**2)
                target[:, e], target[:, w], target[:, h] = elbow, wrist, hand
            else:
                trial = dict(equipment)
                if ratio != 1.:
                    trial.update(distanceMeters=span, distanceSource='inferred_rack_contact',
                                 reconstructionDistanceMeters=width, toleranceMeters=max(.005,.02*span))
                trial = bind_scene(payload, target, names, trial, rack_fraction=fraction)
                rows = SceneRows(trial['scene'], names, np.arange(len(points)), len(points), False)
                if not rows.validate(target, None)['passed']:
                    continue
                error = 0.
                if source:
                    frames = [{**frame, 'joints': dict(zip(names, row.tolist()))}
                              for frame, row in zip(payload['frames'], target, strict=True)]
                    metrics = materialized_camera_pose_fidelity_metrics(source, {**payload,'frames':frames})
                    endpoints = metrics.get('perAngleEndpointMetrics') or {}
                    error = max((endpoints.get(names[j], {}).get('maxEndpointMedianErrorDegrees', 180.)
                                 for arm in arms for j in arm[1:3]))
                deviation = np.rad2deg(abs(original - arm_angles(target)))
                change = float(deviation.max())
                # Prefer clearing both limits, without trading a hard camera
                # failure for a smaller advisory reconstruction deviation.
                rank = (error > 30., max(error / 30., float(np.max(deviation / tolerances))))
                if best is None or rank < best[0]:
                    best = rank, target.copy(), trial, error, change
                if rank[1] < 1.:
                    break
        if best and best[0][1] < 1.:
            break
    if best is None:
        raise ValueError('no reachable clear rack')
    _, target, trial, error, change = best
    world = rig.global_rotations(values)
    result = values.copy()
    for arm in arms:
        parent = world[arm[0]]
        for i, j in zip(arm, arm[1:]):
            child = _shortest_rotations(target[:, j]-target[:, i], points[:, j]-points[:, i]) @ world[j]
            slot = rig.slots[j]
            result[:, slot:slot+3] = Rotation.from_matrix(parent.transpose(0,2,1) @ child).as_rotvec()
            parent = child
    return result, trial, dict(maxArmErrorAfter=error if source else None,
                               armChangeDegrees=change, gripMeters=trial['distanceMeters'])
