"""Generic procedural implements. The solver and the players share one rigid track.

SMPL does not measure grip roll or physical dimensions. Freeze a hypothesis before
the solve, not the output hands; a candidate can fail attachment or clearance.
"""
from copy import deepcopy

from exercise_motion_pkg.bench_contact import bench_regions, contact_errors, infer_bench, infer_hand_pad, inferred_bracing_hand

import numpy as np
from scipy.spatial.transform import Rotation, Slerp

HANDS = ("left_hand", "right_hand")
GRIP_LIMIT = .012
TETHERS = {"PLATELOADEDCABLE", "CABLE", "RESISTANCE_BAND"}
KINDS = TETHERS | {"DUMBBELLS", "KETTLEBELLS", "DUMBBELL", "KETTLEBELL", "BARBELL", "PULL_UP_BAR"}


def equipment_kind(contract):
    context = (contract or {}).get("motionContext") or {}
    primary = context.get("primaryEquipment") or {}
    kind = str(primary.get("type") or "").strip().upper()
    if kind in KINDS:
        return kind
    required = (contract or {}).get("requiredEquipment") or []
    if isinstance(required, str):
        required = [required]
    if not isinstance(required, (list, tuple, set)):
        return None
    matches = {str(item).strip().upper() for item in required} & KINDS
    return next(iter(matches)) if len(matches) == 1 else None


def upper_back_rack(contract):
    contract = contract or {}
    hints = (contract.get("bodySupportDiscoveryHints") or {}).get("required") or []
    return (equipment_kind(contract) == "BARBELL"
            and contract.get("implementSupportMode") == "body_supported"
            and any(isinstance(h, dict) and h.get("region") == "upper_back"
                    and h.get("surface") == "fixed_bar" for h in hints))


def _part(start, end, radius, role):
    return dict(shape="sphere" if start == end else "cylinder", role=role,
                start=list(start), end=list(end), radius=radius)


def _rounded_disc(x, sign, width, radius, role, rounding):
    """Normalized lathe profile shared by both players; the cylinder bounds collision."""
    part = _part((x, 0, 0), (x + sign * width, 0, 0), radius, role)
    bevel = min(rounding, width / 2, radius)
    edge = [[round(bevel * (1 - np.cos(a)) / width, 7),
             round(1 - bevel * (1 - np.sin(a)) / radius, 7)]
            for a in np.linspace(0, np.pi / 2, 5)]
    other = edge[:-1] if bevel == width / 2 else edge
    part["profile"] = edge + [[round(1 - u, 7), r] for u, r in reversed(other)]
    return part


def _parts(kind, span):
    # Metric priors, not a reconstruction of the user's loaded weight.
    bar = kind in ("BARBELL", "PULL_UP_BAR")
    half = max(.65 if bar else .075, span / 2 + .075)
    # PagePlates / PlatesPage loaded state: shaft, sleeve and collar
    # diameters are 10%, 20% and 30% of the largest plate diameter.
    shaft = _SHAFT_RADIUS if kind == "BARBELL" else .015
    parts = [_part((-half, 0, 0), (half, 0, 0), shaft, "grip")]
    if kind == "PULL_UP_BAR" or kind in TETHERS:
        return parts
    if kind == "KETTLEBELL":
        for sign in (-1, 1):
            parts.append(_part((sign * half, 0, 0), (sign * .055, -.11, 0), .014, "frame"))
        parts.append(_part((0, -.16, 0), (0, -.16, 0), .09, "weight"))
        return parts
    for sign in (-1, 1):
        x = sign * half
        if bar:
            parts.append(_rounded_disc(x, sign, .04, 3 * shaft, "frame", .008))
            x += sign * .04
            parts.append(_part((x, 0, 0), (x + sign * .16, 0, 0), 2 * shaft, "frame"))
            parts.append(_rounded_disc(x, sign, .072, .20, "weight", .036))
        else:
            parts.append(_part((x, 0, 0), (x + sign * .085, 0, 0), .025, "frame"))
            parts.append(_rounded_disc(x + sign * .012, sign, .068, .078, "weight", .034))
    return parts


def _unit(values):
    norm = np.linalg.norm(values, axis=-1, keepdims=True)
    if not np.all(np.isfinite(norm)) or np.any(norm < 1e-7):
        raise ValueError("unresolved implement axis")
    return values / norm


def _orientation(axis):
    x = _unit(axis)
    # Parallel transport through upright singularities instead of flipping roll.
    up = np.array([0., 1., 0.])
    z = np.cross(x, up)
    for i in range(len(x)):
        if np.linalg.norm(z[i]) < .1:
            previous = z[i-1] if i else np.array([0., 0., 1.])
            z[i] = previous - x[i] * (previous @ x[i])
        if i and z[i] @ z[i-1] < 0:
            z[i] *= -1
    z = _unit(z)
    return Rotation.from_matrix(np.stack((x, np.cross(z, x), z), axis=-1))


def _poses(centers, rotation):
    return [dict(translation=p.tolist(), quaternionXYZW=q.tolist())
            for p, q in zip(centers, rotation.as_quat(), strict=True)]


def _reflect(axis, normal):
    return axis - 2 * normal * np.sum(axis * normal, axis=1, keepdims=True)


def _mirrored_grip_frame(points, names):
    def direction(start, end):
        return _unit(points[:, names.index(end)] - points[:, names.index(start)])

    # Source arms may differ slightly before canonical pose projection.
    symmetry = direction("left_shoulder", "right_shoulder")
    left = direction("left_elbow", "left_wrist")
    right = direction("right_elbow", "right_wrist")
    return symmetry, _unit(left + _reflect(right, symmetry))


def _grip_axis(lateral, normal, angle):
    if angle == 'neutral':
        # Stay in the sagittal plane even when the forearm tilts inward.
        return np.cross(lateral, normal)
    forward = np.cross(lateral, [0., 1., 0.])
    axis = np.cos(angle) * lateral + np.sin(angle) * forward
    return axis - normal * np.sum(axis * normal, axis=1, keepdims=True)


def infer_scene(contract, points, names, constraint, floor=None, *, rack_fraction=None, mirrored=False):
    kind = equipment_kind(contract)
    if not kind or constraint.get("sharedObject") is not None:
        return None
    def get(name):
        return points[:, names.index(name)]

    hands = [get(h) for h in HANDS]
    objects = []
    if kind in ("BARBELL", "PULL_UP_BAR") or constraint.get("handRelationship") == "rigid_pair":
        delta = hands[1] - hands[0]
        span = float(constraint.get("distanceMeters") or np.median(np.linalg.norm(delta, axis=1)))
        center = (hands[0] + hands[1]) / 2
        if upper_back_rack(contract):
            from exercise_motion_pkg.equipment_geometry import rack_line
            if rack_fraction is None:
                raise ValueError("upper-back rack requires a solved contact")
            center, delta = rack_line(points, names, _parts(kind, span)[0]["radius"], rack_fraction)
        if kind == "PULL_UP_BAR":
            center = np.median(center, axis=0, keepdims=True)
            delta = np.median(delta, axis=0, keepdims=True)
        objects.append(dict(kind=kind, parts=_parts(kind, span), poses=_poses(center, _orientation(delta)),
                            contacts={HANDS[0]: [-span/2, 0, 0], HANDS[1]: [span/2, 0, 0]}))
        if rack_fraction is not None:
            objects[-1]["rackFraction"] = rack_fraction
        elif kind == "BARBELL" and contract.get("implementSupportMode") == "hands_only":
            objects[-1]["poseFromHandPair"] = True
    else:
        lateral = get("right_shoulder") - get("left_shoulder")
        sides = [0, 1]
        independent_handles = kind in TETHERS and constraint.get("handRelationship") == "independent"
        if not kind.endswith("S") and not independent_handles:
            side = (contract.get("actingSide") or "").lower()
            if side in ("left", "right"):
                sides = [int(side == "right")]
            else:
                travel = [np.linalg.norm(np.ptp(hand - get("pelvis"), axis=0)) for hand in hands]
                if max(travel) < .02 or min(travel) > .85 * max(travel):
                    raise ValueError("ambiguous single implement: no reliable acting side")
                sides = [int(np.argmax(travel))]
        mirrored_pair = mirrored and kind == 'DUMBBELLS'
        angles = list(np.arange(8) * (np.pi / 8))
        if mirrored_pair:
            lateral, shared_normal = _mirrored_grip_frame(points, names)
            angles.append('neutral')
        options = []
        for i in sides:
            # Select one grip convention across the clip, never per-frame switches.
            arm = get(HANDS[i].replace("hand", "wrist")) - get(HANDS[i].replace("hand", "elbow"))
            proposals = []
            normal = shared_normal if mirrored_pair else _unit(arm)
            for angle in angles:
                axis = _grip_axis(lateral, normal, angle)
                if np.any(np.linalg.norm(axis, axis=1) < 1e-5):
                    continue
                if mirrored_pair and i == 1:
                    axis = _reflect(axis, lateral)
                basis = _orientation(axis)
                # A bell below an overhead grip can pass through the forearm.
                # Prefer gravity, but allow a rigid roll about the grip axis.
                rolls = (0, -45, 45, -75, 75, -100, 100) if kind.startswith("KETTLEBELL") else (0,)
                for roll in rolls:
                    rotation = basis if not roll else basis * Rotation.from_euler("x", roll, degrees=True)
                    item = dict(kind=kind.rstrip("S"), parts=_parts(kind.rstrip("S"), 0),
                                contacts={HANDS[i]: [0, 0, 0]}, poses=_poses(hands[i], rotation))
                    if mirrored_pair:
                        item["mirroredGrip"] = angle
                    solid = (item, hands[i], rotation.as_matrix())
                    if floor is not None and np.any(_floor_gap(solid, floor) < 0):
                        continue
                    clearance = _clearance(item, points, names, hands[i], solid[2])
                    turn = (rotation[:-1].inv() * rotation[1:]).magnitude()
                    score = np.minimum(clearance, .01).min() - .02 * turn.max(initial=0) - .00005 * abs(roll)
                    proposals.append((score, solid))
            if not proposals:
                raise ValueError("unresolved grip orientation")
            options.append(proposals if mirrored_pair else
                           sorted(proposals, key=lambda proposal: proposal[0], reverse=True)[:8])
        if len(options) == 2:
            objects = _select_pair(options)
        else:
            objects = [max(proposals, key=lambda pair: pair[0])[1][0]]
    if kind in TETHERS:
        for obj in objects:
            centers = np.array([pose["translation"] for pose in obj["poses"]])
            obj["tetherAnchor"] = _tether_anchor(contract, points, names, centers)
    return dict(version=1, provenance="inferred", objects=objects,
                inferenceBasis="generic_template_and_conditioned_body_grips", measuredGrip=False)


def _sample(item, cursors, count, wrap):
    keys = item["poses"]
    if len(keys) not in (1, count):
        raise ValueError("equipment clock mismatch")
    p = np.array([key["translation"] for key in keys], float)
    q = np.array([key["quaternionXYZW"] for key in keys], float)
    if (p.shape != (len(keys), 3) or q.shape != (len(keys), 4) or not np.isfinite(p).all()
            or not np.allclose(np.linalg.norm(q, axis=1), 1., atol=1e-6, rtol=0)):
        raise ValueError("invalid equipment poses")
    if len(keys) == 1:
        return np.broadcast_to(p, (len(cursors), 3)), np.broadcast_to(
            Rotation.from_quat(q).as_matrix(), (len(cursors), 3, 3))
    if wrap:
        p = np.vstack((p, p[0]))
        q = np.vstack((q, q[0]))
        cursors = cursors % count
    lo = np.floor(cursors).astype(int)
    hi = np.minimum(lo + 1, len(p)-1)
    return (p[lo] + (p[hi]-p[lo]) * (cursors-lo)[:, None],
            Slerp(np.arange(len(p)), Rotation.from_quat(q))(cursors).as_matrix())


# Interior limb and trunk probes; the hand gripping the implement is intentional.
_WRIST_RADIUS = .032
_SHAFT_RADIUS = .020
_PROBES = [("pelvis", "spine3", .105), ("neck", "head", .085)] + [
    (s + "_" + a, s + "_" + b, radius)
    for s in ("left", "right") for a, b, radius in (
        ("hip", "knee", .065), ("knee", "ankle", .043), ("shoulder", "elbow", .043),
        ("elbow", "wrist", _WRIST_RADIUS))]


def _body_probes(names):
    return [(a, b, r) for a, b, r in _PROBES if a in names and b in names]


def _probe_gaps(item, points, names, center, rotation):
    probes = _body_probes(names)
    a, b, radii = zip(*[(names.index(a), names.index(b), r) for a, b, r in probes])
    local = (points - center[:, None]) @ rotation
    steps = np.linspace(0, 1, 7)[None, None, :, None]
    xyz = local[:, a, None] * (1-steps) + local[:, b, None] * steps
    # Cull individual samples outside the enclosing sphere. Its signed
    # distance is a conservative lower bound, never a collision exemption.
    radius = max(np.linalg.norm(endpoint) + part["radius"]
                 for part in item["parts"] for endpoint in (part["start"], part["end"]))
    gaps = np.linalg.norm(xyz, axis=-1)
    near = gaps < radius + max(radii) + .015
    gaps -= radius
    xyz = xyz[near]
    gap = np.full(len(xyz), np.inf)
    for part in item["parts"]:
        start, end = np.array(part["start"]), np.array(part["end"])
        offset = xyz - (start + end)/2
        squared = np.einsum("...i,...i->...", offset, offset)
        if part["shape"] == "sphere":
            distance = np.sqrt(squared) - part["radius"]
        else:
            axial = offset @ _unit(end-start)
            radial = np.sqrt(np.maximum(0, squared - axial**2)) - part["radius"]
            cap = abs(axial) - np.linalg.norm(end-start)/2
            distance = np.hypot(np.maximum(radial, 0), np.maximum(cap, 0)) + np.minimum(np.maximum(radial, cap), 0)
        gap = np.minimum(gap, distance)
    gaps[near] = gap
    clearance = gaps.min(axis=2) - radii
    if "tetherAnchor" in item:
        clearance = np.minimum(clearance, _tether_clearance(item, points, names, center))
    return clearance


def _clearance(item, points, names, center, rotation):
    return _probe_gaps(item, points, names, center, rotation).min(axis=1)


def _palm_grips(points, names, width=None, *, bar=False):
    """Use the bulge ring of the displayed wearSegment palm, before the rounded tip."""
    from exercise_motion_pkg.equipment_geometry import displayed_equipment_joints
    if width is None:
        width = np.linalg.norm(points[0, names.index('left_shoulder')] -
                               points[0, names.index('right_shoulder')])
    displayed = displayed_equipment_joints(points, names, width)
    for side in ('left', 'right'):
        elbow, wrist, hand = [names.index(side + '_' + joint) for joint in ('elbow', 'wrist', 'hand')]
        delta = displayed[:, hand] - displayed[:, wrist]
        length = np.linalg.norm(delta, axis=1, keepdims=True)
        forearm = np.linalg.norm(displayed[:, wrist] - displayed[:, elbow], axis=1, keepdims=True)
        inset = np.minimum(np.maximum(forearm*.17*.90, length*.42)*.08, length*.15)
        distance = inset + (length - inset)*.58
        if bar:
            # Center the shaft in the usable palm between the wrist capsule
            # and the tip. Leave impossible fits to the collision check.
            proximal = np.maximum(distance, _WRIST_RADIUS + _SHAFT_RADIUS)
            distal = length - _SHAFT_RADIUS
            distance = np.maximum(distance, (proximal + distal) / 2.)
        displayed[:, hand] = displayed[:, wrist] + _unit(delta)*distance
    return displayed


def bar_leg_gaps(points, names, *, palm_bar):
    """Signed shaft clearance to the closest point on either leg capsule."""
    grips = _palm_grips(points, names, bar=True) if palm_bar else points
    left, right = (grips[:, names.index(hand)] for hand in HANDS)
    axis = _unit(right - left)

    def radial(vector):
        return vector - np.sum(vector * axis, axis=1, keepdims=True) * axis

    gaps = []
    for start, end, radius in _body_probes(names):
        if not end.endswith(('_knee', '_ankle')):
            continue
        origin = points[:, names.index(start)]
        offset = radial(origin - left)
        span = radial(points[:, names.index(end)] - origin)
        t = -np.sum(offset * span, axis=1) / np.maximum(np.sum(span**2, axis=1), 1e-12)
        closest = offset + span * np.clip(t, 0., 1.)[:, None]
        gaps.append(np.linalg.norm(closest, axis=1) - radius - _SHAFT_RADIUS)
    return np.minimum.reduce(gaps)


def _hand_bar_pose(item, points, names, reference_quaternions):
    """Keep local anchors and the inferred roll. Only the center and swing follow the grip."""
    from exercise_motion_pkg.equipment_geometry import conditional_two_contact_poses
    return conditional_two_contact_poses(
        [item["contacts"][hand] for hand in HANDS],
        points[:, [names.index(hand) for hand in HANDS]], reference_quaternions)


class SceneRows:
    """Pre-sample immutable object poses once per solver grid, including seam."""
    def __init__(self, scene, names, cursors, count, wrap, *, solving=False, floor=None):
        self.names = names
        self.floor = floor
        self.hand_bar = None
        self.palm_grip = (scene or {}).get('gripFrame') == 'displayed_palm'
        self.palm_bar = self.palm_grip and scene['objects'][0].get('poseFromHandPair') is True
        self.targets = []
        self.pads = []
        self.free = []
        self.free_centers = []
        self.solids = []
        self.owners = []
        if scene is None:
            return
        if scene["version"] != 1 or scene["provenance"] != "inferred" or not scene["objects"]:
            raise ValueError("invalid equipment scene")
        for item in scene["objects"]:
            center, rotation = _sample(item, np.asarray(cursors), count, wrap)
            if item["kind"] == "BENCH" and item.get("supportJoints"):
                self.pads.append((item, center, rotation))
            if solving and free_dumbbell(item):
                self.free_centers.append(center)
                self.free.append((item, names.index(next(iter(item["contacts"]))), rotation))
                continue
            hand_bar = solving and item.get("poseFromHandPair") is True
            if hand_bar:
                self.hand_bar = item, Rotation.from_matrix(rotation).as_quat(), len(self.targets)
            for name, anchor in item["contacts"].items():
                self.targets.append((names.index(name), center + rotation @ np.asarray(anchor)))
                self.owners.extend([HANDS if hand_bar else (name,)] * 3)
            if item["kind"] != "BENCH":
                self.solids.append((item, center, rotation))
        # residual() emits all XYZ anchors before any clearance columns.
        # Each solid reads only the two endpoints of each individual probe;
        # one global minimum would couple every limb in the sparse Jacobian.
        for obj, _, _ in self.solids:
            hands = HANDS if self.hand_bar and obj is self.hand_bar[0] else ()
            self.owners.extend((*hands, a, b) for a, b, _ in _body_probes(names))
            if hands and floor is not None:
                self.owners.append(HANDS)

        for obj, j, _ in self.free:
            self.owners.extend((names[j], a, b) for a, b, _ in _body_probes(names))
            self.owners.extend([(names[j],)] * len(self.pads))
        if len(self.free) == 2:
            self.owners.append(tuple(names[j] for _, j, _ in self.free))
            # The rotations are fixed. Cache one separating plane per part
            # pair and sample, then only project the two moving centers.
            solids = [(obj, p, axes) for (obj, _, axes), p in zip(self.free, self.free_centers)]
            self.pair_axes, self.pair_offsets = _pair_planes(*solids)
        if self.palm_grip:
            palm_inputs = tuple(side + '_' + part for side in ('left', 'right')
                                for part in ('shoulder', 'elbow', 'wrist'))
            self.owners = [(*row, *palm_inputs) for row in self.owners]
        self.owners.extend(tuple(obj['supportJoints']) for obj, _, _ in self.pads)

    def residual(self, points):
        grips = _palm_grips(points, self.names, bar=self.palm_bar) if self.palm_grip else points
        rows = [points[:, index] - target for index, target in self.targets]
        for obj, p, r in self.solids:
            hand_bar = self.hand_bar and obj is self.hand_bar[0]
            if hand_bar:
                # The point Jacobian is local to this sample. Actual playback
                # independently interpolates the submitted keys in validate().
                _, reference, offset = self.hand_bar
                pose = _hand_bar_pose(obj, grips, self.names, reference)
                p = pose["translations"]
                r = Rotation.from_quat(pose["quaternionsXYZW"]).as_matrix()
                for index, name in enumerate(obj["contacts"]):
                    rows[offset + index] = -pose["contactResiduals"][:, HANDS.index(name)]
            rows.append(np.minimum(_probe_gaps(obj, grips, self.names, p, r), 0))
            if hand_bar and self.floor is not None:
                rows.append(np.minimum(_floor_gap((obj, p, r), self.floor), 0))
        # Translation is eliminated analytically for a centered one-hand grip.
        # The independent rotation tracks and the support planes stay fixed.
        free = [(obj, grips[:, j], rotation) for obj, j, rotation in self.free]
        for obj, center, rotation in free:
            rows.append(np.minimum(_probe_gaps(obj, grips, self.names, center, rotation), 0))
            rows.extend(np.minimum(_pad_gap((obj, center, rotation), pad), 0) for pad in self.pads)
        if len(free) == 2:
            delta = free[1][1] - free[0][1]
            distances = np.einsum('pni,ni->pn', self.pair_axes, delta) + self.pair_offsets
            # Smooth C-infinity unilateral separation barrier: removes the
            # derivative discontinuity of min(d, 0) that injects a shoulder
            # third-difference (jerk) impulse when implements approach lockout.
            # SceneRows.validate() still enforces the exact _pair_gap >= 0.
            margin = 0.002
            width = 0.003
            gap = distances.min(axis=0) - margin
            rows.append(-2.0 * width * np.logaddexp(0.0, -gap / width))
        for obj, center, axes in self.pads:
            joints = [self.names.index(j) for j in obj['supportJoints']]
            offset = points[:, joints].mean(axis=1)-center
            distance = np.sum(offset*axes[:,:,1], axis=1)-obj['supportDepthMeters']
            # Compliant padding is softer than the rigid hand constraints.
            rows.append(.02*distance)
        return np.column_stack(rows) if rows else np.empty((len(points), 0))

    def validate(self, points, margins, floor=None, *, display_shoulder_width=None, native_geometry=None):
        grips = _palm_grips(points, self.names, display_shoulder_width, bar=self.palm_bar) if self.palm_grip else points
        held = {name for obj, _, _ in self.solids for name in obj['contacts']}
        errors = [np.linalg.norm((grips if self.names[index] in held else points)[:, index] - target, axis=1)
                  for index, target in self.targets]
        gap = [_clearance(obj, grips, self.names, p, r) for obj, p, r in self.solids]
        for obj, center, rotation in self.solids:
            if "rackFraction" in obj:
                from exercise_motion_pkg.equipment_geometry import rack_line
                support, axis = rack_line(points, self.names, obj["parts"][0]["radius"], obj["rackFraction"])
                for side in (-1, 1):
                    offset = side * obj["contacts"][HANDS[1]][0]
                    errors.append(np.linalg.norm(center-support+offset*(rotation[:, :, 0]-axis), axis=1))
        if len(self.solids) == 2:
            gap.append(_pair_gap(*self.solids))
        if floor is not None:
            gap.extend(_floor_gap(solid, floor) for solid in self.solids)
        support_error = None
        if self.pads:
            support_error = np.maximum.reduce([abs(e) for e in contact_errors(points, self.names, self.pads)])
            errors.append(support_error)
            from exercise_motion_pkg.bench_contact import shoe_pad_clearance
            for pad in self.pads:
                if pad[0].get('surfaceId') == 'hand_rest' and len(pad[0]['supportJoints']) > 1:
                    gap.append(shoe_pad_clearance(points, self.names, pad, native_geometry))
            gap.extend(_pad_gap(solid, pad) for solid in self.solids for pad in self.pads)
        peak = np.maximum.reduce(errors) if errors else np.zeros(len(points))
        minimum = np.minimum.reduce(gap) if gap else np.ones(len(points))
        if margins is not None:
            margins["equipmentAttachment"] = GRIP_LIMIT - peak
            margins["equipmentClearance"] = minimum
        return dict(passed=bool(np.all(peak <= GRIP_LIMIT) and np.all(minimum >= 0)),
                    maximumAttachmentErrorMeters=float(peak.max()), minimumClearanceMeters=float(minimum.min()),
                    **({'maximumPadContactErrorMeters': float(support_error.max())} if self.pads else {}))



def free_dumbbell(item):
    return (item['kind'] == 'DUMBBELL' and len(item['contacts']) == 1
            and next(iter(item['contacts'].values())) == [0, 0, 0])


def solved_equipment(equipment, points, names):
    """Materialize the same reduced coordinates used by the solver before validation."""
    scene = equipment.get('scene')
    if not scene or not any(free_dumbbell(obj) or 'rackFraction' in obj or obj.get("poseFromHandPair")
                            for obj in scene['objects']):
        return equipment
    result = deepcopy(equipment)
    if scene.get('gripFrame') == 'displayed_palm':
        points = _palm_grips(points, names, bar=scene["objects"][0].get("poseFromHandPair") is True)
    for obj in result['scene']['objects']:
        if 'rackFraction' in obj:
            # Final root and torso repairs move the shelf. Keep the solved
            # fraction and grip fixed; the hands remain independently checked.
            from exercise_motion_pkg.equipment_geometry import rack_line
            center, axis = rack_line(points, names, obj['parts'][0]['radius'], obj['rackFraction'])
            obj['poses'] = _poses(center, _orientation(axis))
        elif obj.get("poseFromHandPair") is True:
            pose = _hand_bar_pose(obj, points, names, [key["quaternionXYZW"] for key in obj["poses"]])
            obj["poses"] = _poses(pose["translations"], Rotation.from_quat(pose["quaternionsXYZW"]))
        elif free_dumbbell(obj):
            hand = next(iter(obj['contacts']))
            index = names.index(hand)
            if 'mirroredGrip' in obj:
                # Keep the selected grip convention attached to the solved
                # forearms. These poses still go through full scene validation.
                lateral, normal = _mirrored_grip_frame(points, names)
                axis = _grip_axis(lateral, normal, obj['mirroredGrip'])
                if hand == HANDS[1]:
                    axis = _reflect(axis, lateral)
                obj['poses'] = _poses(points[:, index], _orientation(axis))
                continue
            for key, point in zip(obj['poses'], points[:, index], strict=True):
                key['translation'] = point.tolist()
    return result


def _pad_gap(solid, pad):
    obj, center, axes = pad
    half = np.array(obj['parts'][0]['end'])
    half[1] = -obj['parts'][0]['start'][1]/2
    middle = center-axes[:,:,1]*half[1]
    # Conservative bounding sphere per rigid part against the oriented pad.
    distances = []
    for pos, vector, radius in _part_axes(*solid):
        offset = np.einsum('ni,nij->nj', pos-middle, axes)
        outside = np.maximum(abs(offset)-half, 0.)
        distances.append(np.linalg.norm(outside, axis=1)-np.hypot(np.linalg.norm(vector, axis=1), radius))
    return np.minimum.reduce(distances)


def check_scene_contract(contract, constraint):
    kind = equipment_kind(contract)
    scene = constraint.get("scene")
    if constraint.get("sharedObject") is not None:
        if scene is not None or kind in ("DUMBBELLS", "KETTLEBELLS"):
            raise ValueError("conflicting equipment ownership")
        return
    regions = bench_regions(contract)
    if regions & {'torso', 'back', 'upper_back', 'hand'} and kind in ("DUMBBELLS", "DUMBBELL"):
        pads = [o for o in (scene or {}).get('objects', []) if o['kind'] == 'BENCH']
        if not pads or any(len(o['poses']) != 1 for o in pads):
            raise ValueError("missing stationary bench")
        if any(o.get('surfaceId') in ('backrest', 'seat') for o in pads):
            if {o.get('surfaceId') for o in pads if o.get('supportJoints')} != {'seat','backrest'}:
                raise ValueError("incomplete posterior bench")
    if not kind and scene is None:
        return
    if not scene or scene["version"] != 1 or scene["provenance"] != "inferred" or not scene["objects"]:
        raise ValueError("required equipment scene missing")
    objects = [obj for obj in scene["objects"] if obj["kind"] != "BENCH"]
    if not kind:
        if objects:
            raise ValueError("undeclared implement")
        return
    paired = kind in ("DUMBBELLS", "KETTLEBELLS") or (
        kind in TETHERS and constraint.get("handRelationship") == "independent")
    shared = kind in ("BARBELL", "PULL_UP_BAR") or constraint.get("handRelationship") == "rigid_pair"
    if len(objects) != (2 if paired else 1):
        raise ValueError("incorrect implement count")
    for pad in scene['objects']:
        if pad.get('surfaceId') != 'hand_rest':
            continue
        depth = pad.get('supportDepthMeters')
        hand = next((h for h in HANDS if h in pad['contacts']), None)
        side = (hand or '').split('_')[0]
        joints = pad.get('supportJoints')
        anchors = np.asarray(list(pad['contacts'].values()), dtype=float)
        if (kind != 'DUMBBELL' or shared or pad['kind'] != 'BENCH' or len(pad['poses']) != 1
                or hand not in HANDS or hand in objects[0]['contacts']
                or joints not in ([hand], [hand, side + '_knee', side + '_ankle'])
                or set(pad['contacts']) != set(joints) or anchors.shape != (len(joints), 3)
                or not np.isfinite(anchors).all() or np.any(anchors[:, 1] <= 0)
                or not np.isclose(anchors[:, 1].mean(), depth)):
            raise ValueError('invalid bracing hand')
    palm_bar = (scene.get('gripFrame') == 'displayed_palm' and kind == 'BARBELL'
                and objects[0].get('poseFromHandPair') is True
                and constraint.get('distanceSource') == 'robust_reconstruction_estimate')
    if 'gripFrame' in scene and not palm_bar and (scene['gripFrame'] != 'displayed_palm'
                                                or shared or kind not in ('DUMBBELL', 'DUMBBELLS')):
        raise ValueError('invalid grip frame')
    if paired and shared:
        raise ValueError("two implements cannot have one rigid grip")
    for i, obj in enumerate(objects):
        if "poseFromHandPair" in obj and (obj["poseFromHandPair"] is not True
                or kind != "BARBELL" or contract.get("implementSupportMode") != "hands_only"):
            raise ValueError("two-hand pose requires a handheld barbell")
        if upper_back_rack(contract) != ("rackFraction" in obj):
            raise ValueError("rack contact does not match support contract")
        if "rackFraction" in obj and not .15 <= obj["rackFraction"] <= .75:
            raise ValueError("invalid upper-back rack level")
        anchors = obj["contacts"]
        if shared:
            span = float(scene['palmSpanMeters'] if palm_bar else
                         constraint.get("distanceMeters") or 2 * anchors[HANDS[1]][0])
            if not np.isfinite(span) or span <= 0.:
                raise ValueError("invalid grip span")
            expected = {HANDS[0]: [-span/2, 0, 0], HANDS[1]: [span/2, 0, 0]}
        else:
            span = 0.
            name = HANDS[i] if paired else next(iter(anchors), None)
            side = (contract.get("actingSide") or "").lower()
            if name not in HANDS or (not paired and side in ("left", "right") and name != side + "_hand"):
                raise ValueError("invalid acting hand")
            expected = {name: [0, 0, 0]}
        if (("tetherAnchor" in obj) != (kind in TETHERS)
                or obj["kind"] != kind.rstrip("S") or anchors != expected
                or obj["parts"] != _parts(obj["kind"], span)
                or (kind == "PULL_UP_BAR" and len(obj["poses"]) != 1)):
            raise ValueError("implement differs from generic template")


def requires_torso_bench(contract, constraint):
    return (equipment_kind(contract) in ('DUMBBELL', 'DUMBBELLS')
            and not constraint.get('sharedObject')
            and constraint.get('handRelationship') != 'single'
            and bool(bench_regions(contract) & {'torso', 'upper_back', 'back'}))


def bind_scene(payload, reference, names, constraint, validation_candidate=None, *,
               rack_fraction=None, stationary_bench=None):
    contract = payload.get("exerciseMotionContract") or {}
    if validation_candidate is not None:
        submitted = validation_candidate.get("equipmentConstraints") or {}
        scene = submitted.get("scene")
        if scene is not None:
            if submitted.get("handRelationship") != constraint.get("handRelationship"):
                raise ValueError("candidate changes hand relationship")
            if (constraint.get("distanceSource") == "explicit"
                    and submitted.get("distanceMeters") != constraint["distanceMeters"]):
                raise ValueError("candidate changes explicit grip width")
            constraint = deepcopy(submitted)
            placement = validation_candidate.get("scenePlacement") or {}
            if placement.get("version") == 1:
                rotation = Rotation.from_rotvec(placement["rotationVector"]).inv()
                origin = -rotation.apply(placement["originAfterRotation"])
                transform_scene(constraint["scene"], rotation, origin)
    else:
        use_palms = (equipment_kind(contract) in ('DUMBBELL', 'DUMBBELLS')
                     and constraint.get('handRelationship') != 'rigid_pair'
                     and constraint.get('sharedObject') is None)
        palm_bar = (equipment_kind(contract) == 'BARBELL'
                    and contract.get('implementSupportMode') == 'hands_only'
                    and constraint.get('distanceSource') == 'robust_reconstruction_estimate'
                    and constraint.get('sharedObject') is None
                    and all(side + '_' + part in names for side in ('left', 'right')
                            for part in ('shoulder', 'elbow', 'wrist', 'hand')))
        grips = _palm_grips(reference, names, bar=palm_bar) if use_palms or palm_bar else reference
        # The rig spacing check still owns the original hand joints. The
        # rendered grips have a different, fixed span on the same shaft.
        template = dict(constraint, distanceMeters=None) if palm_bar else constraint
        scene = infer_scene(contract, grips, names, template, payload.get("renderFloorY"),
                            rack_fraction=rack_fraction,
                            mirrored=(payload.get("canonicalExecution") or {}).get("arms") == "mirrored")
        if scene is not None:
            if use_palms or palm_bar:
                scene['gripFrame'] = 'displayed_palm'
            if palm_bar:
                scene['palmSpanMeters'] = 2. * scene['objects'][0]['contacts'][HANDS[1]][0]
            regions = bench_regions(contract)
            kind = equipment_kind(contract)
            hand = None
            if (kind == 'DUMBBELL' and constraint.get('handRelationship') == 'single'
                    and regions & {'hand', 'torso', 'back', 'upper_back'}):
                held = next(iter(scene['objects'][0]['contacts']))
                hand = inferred_bracing_hand(payload, held)
            if hand:
                scene['objects'].append(infer_hand_pad(reference, names, hand))
            elif kind in ('DUMBBELL', 'DUMBBELLS') and regions & {'torso', 'upper_back', 'back'}:
                scene['objects'].extend(deepcopy(stationary_bench) if stationary_bench
                                        else infer_bench(reference, names))
            constraint = {**constraint, "scene": scene}
    check_scene_contract(contract, constraint)
    if validation_candidate is not None and scene:
        for pad in scene['objects']:
            if pad.get('surfaceId') == 'hand_rest':
                held = next(hand for hand in HANDS if hand not in pad['contacts'])
                hand = inferred_bracing_hand(payload, held)
                if hand not in pad['contacts']:
                    raise ValueError('bracing hand differs from source')
                if infer_hand_pad(reference, names, hand)['supportJoints'] != pad['supportJoints']:
                    raise ValueError('bench support joints differ from reference')
    return constraint



def transform_scene(scene, rotation, origin):
    for item in scene["objects"]:
        if "tetherAnchor" in item:
            item["tetherAnchor"] = (rotation.apply(item["tetherAnchor"]) - origin).tolist()
        for pose in item["poses"]:
            pose["translation"] = (rotation.apply(pose["translation"]) - origin).tolist()
            local = Rotation.from_quat(pose["quaternionXYZW"])
            pose["quaternionXYZW"] = (rotation * local).as_quat().tolist()


def preserve_scene(candidate, replay):
    # A rigid gauge round trip may change floating point bits, never the pose.
    restored = deepcopy(replay)
    for expected, actual in zip(candidate["objects"], restored["objects"], strict=True):
        if "tetherAnchor" in expected and np.allclose(
                expected["tetherAnchor"], actual["tetherAnchor"], atol=1e-10, rtol=0):
            actual["tetherAnchor"] = expected["tetherAnchor"]
        for a, b in zip(expected["poses"], actual["poses"], strict=True):
            for key in ("translation", "quaternionXYZW"):
                if not np.allclose(a[key], b[key], atol=1e-10, rtol=0):
                    raise ValueError("validated equipment pose changed")
                b[key] = a[key]
    if restored != candidate:
        raise ValueError("validated equipment geometry changed")
    return deepcopy(candidate)

def _part_axes(item, center, rotation):
    for part in item["parts"]:
        a = center + rotation @ np.asarray(part["start"])
        b = center + rotation @ np.asarray(part["end"])
        yield (a+b)/2, (b-a)/2, part["radius"]


def _extent(half, radius, axis):
    # Cylinder support function along a unit separating direction.
    projection = np.abs(np.sum(half * axis, axis=-1))
    norm = np.linalg.norm(half, axis=-1)
    cosine = projection / np.maximum(norm, 1e-12)
    return projection + radius * np.sqrt(np.maximum(0., 1. - cosine**2))


def _pair_planes(first, second):
    normals, offsets = [], []
    delta = second[1] - first[1]
    for a, u, r in _part_axes(*first):
        for b, v, s in _part_axes(*second):
            diff = b - a
            axes = np.stack((diff, u, v, np.cross(u, v)))
            axes /= np.maximum(np.linalg.norm(axes, axis=2, keepdims=True), 1e-12)
            projection = np.sum(axes*diff, axis=2)
            axes *= np.where(projection < 0, -1., 1.)[:, :, None]
            gap = abs(projection)-_extent(u, r, axes)-_extent(v, s, axes)
            best = (gap.argmax(axis=0), np.arange(len(delta)))
            normals.append(axes[best])
            offsets.append(gap[best]-np.sum(axes[best]*delta, axis=1))
    return np.stack(normals), np.stack(offsets)


def _pair_gap(first, second):
    """Conservative separating-axis certificate for two different implements."""
    gap = np.full(len(first[1]), np.inf)
    for a, u, r in _part_axes(*first):
        for b, v, s in _part_axes(*second):
            diff = b - a
            bound = np.linalg.norm(diff, axis=1) - np.hypot(np.linalg.norm(u, axis=1), r) - np.hypot(np.linalg.norm(v, axis=1), s)
            if np.all(bound > 0):
                gap = np.minimum(gap, bound)
                continue
            for raw in (diff, u, v, np.cross(u, v)):
                lengths = np.linalg.norm(raw, axis=1)
                axis = raw / np.maximum(lengths[:, None], 1e-12)
                distance = np.abs(np.sum(diff * axis, axis=1)) - _extent(u, r, axis) - _extent(v, s, axis)
                bound = np.maximum(bound, np.where(lengths > 1e-8, distance, -np.inf))
            gap = np.minimum(gap, bound)
    return gap


def _floor_gap(solid, floor):
    up = np.array([0., 1., 0.])
    return np.minimum.reduce([center[:, 1] - _extent(half, radius, up) - floor
                              for center, half, radius in _part_axes(*solid)])


def _select_pair(options):
    # Search in preference order, with a single consistent convention per hand.
    from itertools import product
    pairs = sorted(product(*options), key=lambda pair: pair[0][0] + pair[1][0], reverse=True)
    best_pair = None
    best_min_gap = -np.inf
    for (_, left), (_, right) in pairs:
        if left[0].get('mirroredGrip') != right[0].get('mirroredGrip'):
            continue
        min_gap = float(_pair_gap(left, right).min())
        if min_gap >= 0:
            return [left[0], right[0]]
        if min_gap > best_min_gap:
            best_min_gap = min_gap
            best_pair = (left[0], right[0])
    # Allow a tiny (<= 2 cm) initial bounding-cylinder overlap on the unfitted
    # pose so SceneRows(..., solving=True) can separate the implements via
    # _pair_planes; SceneRows.validate() still requires _pair_gap >= 0 at exit.
    if best_pair is not None and best_min_gap >= -0.02:
        return [best_pair[0], best_pair[1]]
    raise ValueError("no non-intersecting pair of implement orientations")

def _tether_anchor(contract, points, names, centers):
    """Infer a fixed resistance origin, not a reconstruction of a machine."""
    context = contract.get("motionContext") or {}
    shoulders = np.mean(points[:, [names.index(s + "_shoulder") for s in ("left", "right")]], axis=1)
    lateral = _unit(np.median(points[:, names.index("right_shoulder")] -
                              points[:, names.index("left_shoulder")], axis=0))
    reach = np.median(centers - shoulders, axis=0)
    reach[1] = 0.
    forward = _unit(reach) if np.linalg.norm(reach) > .05 else _unit(np.cross(lateral, [0., 1., 0.]))
    level = context.get("anchorLevel")
    direction = context.get("anchorSide")
    offsets = [forward * .65, -forward * .65, lateral, -lateral]
    if direction in ("left", "right"):
        offsets = [lateral * (1. if direction == "right" else -1.)]
    if not level and np.ptp(centers[:, 1]) > .15:
        level = "high" if np.median(centers[:, 1] - shoulders[:, 1]) < 0 else "low"
    options = []
    for offset in offsets:
        anchor = np.median(centers, axis=0) + offset
        if level == "high":
            anchor[1] = max(centers[:, 1].max(), shoulders[:, 1].max()) + .55
        elif level == "low":
            anchor[1] = np.min(points[:, names.index("left_ankle"), 1])
        margin = _tether_clearance({"tetherAnchor": anchor}, points, names, centers)
        options.append((min(.01, float(margin.min())), anchor))
    return max(options, key=lambda pair: pair[0])[1].tolist()


def _tether_clearance(item, points, names, center):
    from exercise_motion_pkg.anatomy_constraints import segment_distance
    anchor = np.asarray(item["tetherAnchor"], float)
    if anchor.shape != (3,) or not np.isfinite(anchor).all():
        raise ValueError("invalid resistance anchor")
    gaps = [np.linalg.norm(center - anchor, axis=1) - .07]
    for a, b, radius in _PROBES:
        if a in names and b in names:
            gaps.append(segment_distance(center, anchor, points[:, names.index(a)],
                                         points[:, names.index(b)]) - radius - .006)
    return np.minimum(np.column_stack(gaps[1:]), gaps[0][:, None])


def with_support_geometry(constraint, hypothesis, floor):
    """The coupled support solver owns the contact plane, normal and footprint."""
    pads = []
    for surface in (hypothesis or {}).get("surfaces", []):
        if surface.get("sourceSurface") not in ("bench", "seat"):
            continue
        polygon = np.asarray(surface["polygonMeters"], float)
        up = _unit(np.array(surface["normal"], float))
        x = _unit(polygon[1] - polygon[0])
        z = _unit(np.cross(x, up))
        rotation = Rotation.from_matrix(np.stack((x, up, z), axis=1))
        local = rotation.inv().apply(polygon)
        half = np.ptp(local, axis=0) / 2
        origin = rotation.apply((local.min(axis=0) + local.max(axis=0)) / 2)
        parts = [dict(shape="box", role="pad", start=[-half[0], -.055, -half[2]],
                      end=[half[0], 0., half[2]], radius=.0275)]
        if floor is not None:
            for sign in (-1, 1):
                top = np.array([sign * half[0] * .72, -.055, 0.])
                foot = rotation.apply(top) + origin
                if foot[1] > floor + .05:
                    foot[1] = floor
                    parts.append(_part(top.tolist(), rotation.inv().apply(foot-origin).tolist(), .021, "frame"))
        pads.append(dict(kind="BENCH", parts=parts, contacts={}, surfaceId=surface["surfaceId"],
                         poses=[dict(translation=origin.tolist(), quaternionXYZW=rotation.as_quat().tolist())]))
    if not pads or constraint.get("sharedObject") is not None:
        return constraint
    scene = constraint.get("scene") or dict(version=1, provenance="inferred", objects=[],
                                              inferenceBasis="coupled_support_geometry")
    held = [item for item in scene["objects"] if item["kind"] != "BENCH"]
    return {**constraint, "scene": {**scene, "objects": held + pads}}
