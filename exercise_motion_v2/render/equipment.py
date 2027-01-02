"""Serialize declared implements in the same centred frame as the exported skeleton.

The physics adapter supplies world-space pad frames and palm handles. The generic
dumbbell template is a metric visual prior, not an estimate of the loaded weight.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ..contacts import out_of_the_chest
from ..implements import (equipment_kinds, grip_rotations, held_implement, square_to_axis,
                          HANDLE_HALF_M as GRIP_HALF, HANDLE_RADIUS_M as GRIP_RADIUS,
                          DUMBBELL_HEAD_M)
from ..rack import place_rack
from ..vectors import unit_strict
from .payload import center_xz

POST_RADIUS = .022


def _cylinder(start, end, radius, role="frame"):
    return dict(shape="cylinder", role=role, start=list(start), end=list(end), radius=radius)


def _dumbbell_parts():
    """Match the player's normalized rounded-disc lathe profile and collision bounds."""
    parts = [_cylinder((-GRIP_HALF, 0, 0), (GRIP_HALF, 0, 0), GRIP_RADIUS, "grip")]
    half_width, radius = .034, .078
    angles = np.linspace(0, np.pi, 9)
    profile = np.column_stack(((1 - np.cos(angles)) / 2, 1 - half_width * (1 - np.sin(angles)) / radius))
    for sign in (-1, 1):
        start = sign * GRIP_HALF
        parts.append(_cylinder((start, 0, 0), (start + sign * .085, 0, 0), .025))
        rim = start + sign * .012
        weight = _cylinder((rim, 0, 0), (rim + sign * 2 * half_width, 0, 0), radius, "weight")
        weight["profile"] = profile.round(7).tolist()
        parts.append(weight)
    return parts


def _dumbbell(side, handle, count, shift, palms=None):
    """``palms``: (2,T,3) left and right, given where both cup one head rather than sit under a head each."""
    start, end, center = handle.start, handle.end, handle.center
    if any(v.shape != (count, 3) or not np.isfinite(v).all() for v in (start, end, center)):
        raise ValueError("invalid handle track")
    if (not np.allclose((start + end) / 2, center, atol=1e-9, rtol=0)
            or not np.allclose(np.linalg.norm(end - start, axis=1), GRIP_HALF * 2, atol=1e-9, rtol=0)
            or handle.radius != GRIP_RADIUS):
        raise ValueError("handle differs from dumbbell template")
    rotations = grip_rotations(end - start)
    poses = [dict(translation=p.tolist(), quaternionXYZW=q.tolist())
             for p, q in zip(center + shift, rotations, strict=True)]
    contacts = ({"left_hand": [-DUMBBELL_HEAD_M, 0, 0], "right_hand": [DUMBBELL_HEAD_M, 0, 0]}
                if side == "both" else {f"{side}_hand": [0, 0, 0]})
    if palms is not None:  # where the hands really are on the hanging weight: the body is simulated that far apart
        frames = Rotation.from_quat(rotations).inv()
        contacts = {f"{hand}_hand": np.median(frames.apply(palm - center), axis=0).tolist()
                    for hand, palm in zip(("left", "right"), palms, strict=True)}
    return dict(kind="DUMBBELL", contacts=contacts, parts=_dumbbell_parts(), poses=poses)


def _disc(start, width, radius, role, sign, bevel):
    """Rounded plate or collar as a lathe profile; the cylinder bounds collision."""
    part = _cylinder((start, 0, 0), (start + sign * width, 0, 0), radius, role)
    bevel = min(bevel, width / 2, radius)
    edge = [[bevel * (1 - np.cos(a)) / width, 1 - bevel * (1 - np.sin(a)) / radius]
            for a in np.linspace(0, np.pi / 2, 5)]
    rows = np.round(edge + [[1 - u, r] for u, r in reversed(edge)], 7).tolist()
    # The app requires strictly increasing positions; a bevel spanning half the width repeats the middle one.
    part["profile"] = [row for i, row in enumerate(rows) if not i or row[0] > rows[i - 1][0]]
    return part


def _barbell_parts(spacing, shaft):
    half = max(.65, spacing / 2 + .075)
    parts = [_cylinder((-half, 0, 0), (half, 0, 0), shaft, "grip")]
    for sign in (-1, 1):
        x = sign * half
        parts.append(_disc(x, .04, 3 * shaft, "frame", sign, .008))
        parts.append(_cylinder((x + sign * .04, 0, 0), (x + sign * .2, 0, 0), 2 * shaft))
        parts.append(_disc(x + sign * .04, .072, .20, "weight", sign, .036))
    return parts


def _ring_parts(radius, tube, segments=16):
    """A ring rising from the grip point the hand holds, approximated by straight tube segments."""
    angles = np.linspace(0, 2 * np.pi, segments + 1)
    loop = np.column_stack((radius * np.sin(angles), radius * (1 - np.cos(angles)), np.zeros_like(angles)))
    return [_cylinder(a.tolist(), b.tolist(), tube, "grip") for a, b in zip(loop[:-1], loop[1:])]


def _held(family, key, handle, count, shift):
    start, end, center = handle.start, handle.end, handle.center
    if (any(v.shape != (count, 3) or not np.isfinite(v).all() for v in (start, end, center))
            or not np.allclose((start + end) / 2, center, atol=1e-9, rtol=0)):
        raise ValueError("invalid held implement track")
    spacing = float(np.median(np.linalg.norm(end - start, axis=1)))
    if family == "BARBELL":
        kind, parts = "BARBELL", _barbell_parts(spacing, handle.radius)
    elif family == "RINGS":
        kind, parts = "RINGS", _ring_parts(.09, handle.radius)
    else:
        kind = "CABLE"
        parts = [_cylinder((-spacing / 2, 0, 0), (spacing / 2, 0, 0), handle.radius, "grip")]
    poses = [dict(translation=p.tolist(), quaternionXYZW=q.tolist())
             for p, q in zip(center + shift, grip_rotations(end - start), strict=True)]
    grips = ({"left_hand": [-spacing / 2, 0, 0], "right_hand": [spacing / 2, 0, 0]} if key == "bar"
             else {f"{key}_hand": [0, 0, 0]})
    item = dict(kind=kind, contacts=grips, parts=parts, poses=poses)
    anchor = getattr(handle, "anchor", None)
    if anchor is not None:
        item["tetherAnchor"] = (anchor + shift).tolist()
    return item


def _rack(bar, points, names, floor_y, shift, bench):
    """Face standing lifters toward the posts. On a bench the posts go at the head."""
    up = np.array([0., 1., 0.])
    at = lambda name: points[:, names.index(name)]
    trunk = np.median(at("neck") - at("pelvis"), axis=0)
    span = np.median(sum(at("right_" + n) - at("left_" + n) for n in ("hip", "shoulder")), axis=0)
    direction = trunk if bench else out_of_the_chest(span, up)
    direction = direction * [1., 0., 1.]
    if np.linalg.norm(direction) < 1e-6:
        raise ValueError("cannot determine rack direction from the body")
    rear = square_to_axis(direction) @ direction / np.linalg.norm(direction)
    across = np.cross(up, rear)
    centers = np.array([pose["translation"] for pose in bar["poses"]])
    center = centers[np.argmax(centers[:, 1]) if bench else 0]
    origin = center.copy()
    lip_depth, base_depth = .155, .29
    origin[1] = floor_y
    cup = max(center[1] - floor_y - .08, .30)
    top = cup + (.15 if bench else .30)
    parts = []

    def beam(x, width, low, high, front, back, role="frame"):
        parts.append(dict(shape="box", role=role, start=[x - width / 2, low, front],
                          end=[x + width / 2, high, back], radius=0.))

    for x in (-.55, .55):
        beam(x, .065, .065, top, -.0325, .0325)
        beam(x, .075, .012, .075, -base_depth, .38)
        for z in (-.26, .35):
            beam(x, .095, 0., .035, z - .04, z + .04, "pad")
        parts.append(_cylinder((x, .06, .30), (x, .33, 0.), POST_RADIUS))
        # Adjustable sleeve, rubber-lined J-cup and lip to retain the shaft.
        beam(x, .085, cup - .09, cup + .10, -.045, .045, "pad")
        beam(x, .08, cup - .035, cup, -lip_depth, -.04, "pad")
        beam(x, .08, cup, cup + .05, -lip_depth, -.13, "pad")
    beam(0., 1.10, .015, .075, .26, .32)
    still = dict(translation=origin.tolist(),
                 quaternionXYZW=Rotation.from_matrix(np.column_stack((across, up, rear))).as_quat().tolist())
    rack = dict(kind="RACK", barbellRack=True, contacts={}, parts=parts, poses=[still])
    place_rack(rack, bar, points + shift)
    return rack


def _bench(points, names, pads, floor_y, shift):
    # A trunk bench is a seat and a backrest; a bench under other body parts is one flat block.
    if sorted(p.surface for p in pads) not in (["backrest", "seat"], ["block"]):
        raise ValueError("incomplete posterior bench")
    objects, bases = [], []
    for pad in pads:
        axes, center = pad.axes, pad.center
        if (not np.allclose(axes.T @ axes, np.eye(3), atol=1e-8, rtol=0) or np.linalg.det(axes) <= 0
                or not np.isfinite(center).all() or min(pad.half_x, pad.half_z, pad.thickness) <= 0):
            raise ValueError("invalid bench pad frame")
        anchors = points[:, [names.index(j) for j in pad.support_joints]].mean(axis=1)
        depth = float(np.median((anchors - center) @ axes[:, 1]))
        if not np.isfinite(depth) or depth <= 0:
            raise ValueError("bench lies above support joints")
        pose = dict(translation=(center + shift).tolist(), quaternionXYZW=Rotation.from_matrix(axes).as_quat().tolist())
        box = dict(shape="box", role="pad", start=[-pad.half_x, -pad.thickness, -pad.half_z],
                   end=[pad.half_x, 0., pad.half_z], radius=pad.thickness / 2)
        # Two trestles per bench, even when a single cushion spans the entire frame.
        # Centre the seat legs under the load, leaving the front overhang clear for heels.
        parts = [box]
        for end in {"block": (-1, 1), "backrest": (-1,), "seat": (0,)}[pad.surface]:
            top = np.array([end * pad.half_x * .72, -pad.thickness, 0.])
            base = center + axes @ top
            base[1] = floor_y + POST_RADIUS
            bases.append(base)
            bottom = axes.T @ (base - center)
            # Project the crossbar onto the floor even if the fitted cushion rolls.
            across = axes[:, 2] * [1., 0., 1.]
            foot = axes.T @ unit_strict(across) * (pad.half_z * 1.45)
            for side in (-1, 1):
                mount = top + [0., 0., side * pad.half_z * .62]
                parts.append(_cylinder(mount, bottom + side * .85 * foot, POST_RADIUS))
            parts.append(_cylinder(bottom - foot, bottom + foot, POST_RADIUS))
        objects.append(dict(kind="BENCH", surfaceId=pad.surface, contacts={}, poses=[pose], parts=parts,
                            supportJoints=list(pad.support_joints), supportDepthMeters=depth))
    # Connect the two floor bars in a single pad's local frame.
    ends = [pads[0].axes.T @ (base - pads[0].center) for base in bases]
    objects[0]["parts"].append(_cylinder(*ends, POST_RADIUS))
    # On a two-pad bench (incline or flat), join the backrest's lower edge to the seat's rear edge so
    # the two cushions never appear detached from the side view.
    if len(pads) == 2:
        by_surface = {p.surface: p for p in pads}
        back, seat = by_surface["backrest"], by_surface["seat"]
        # Pick the closest pair of longitudinal underside endpoints between backrest and seat.
        b_pts = [back.center + back.axes @ np.array([s * back.half_x * .85, -back.thickness, 0.]) for s in (-1, 1)]
        s_pts = [seat.center + seat.axes @ np.array([s * seat.half_x * .85, -seat.thickness, 0.]) for s in (-1, 1)]
        best_b, best_s = min(((bp, sp) for bp in b_pts for sp in s_pts), key=lambda pair: np.linalg.norm(pair[0] - pair[1]))
        local_b = pads[0].axes.T @ (best_b - pads[0].center)
        local_s = pads[0].axes.T @ (best_s - pads[0].center)
        objects[0]["parts"].append({**_cylinder(local_b, local_s, POST_RADIUS), "role": "hinge"})
    return objects


def equipment_constraints(points, names, *, equipment, handles, pads, floor_y, vest=None, palms=None):
    """Build equipmentConstraints from explicit kinds and the corresponding physics geometry."""
    kinds = equipment_kinds(equipment)
    if not kinds:
        raise ValueError("unsupported equipment declaration")
    family = held_implement(kinds)
    count = 2 if "DUMBBELLS" in kinds else int("DUMBBELL" in kinds)
    if family:
        expected = ({"bar"},) if family == "BARBELL" else (
            ({"left", "right"},) if family == "RINGS" else ({"bar"}, {"left", "right"}, {"left"}, {"right"}))
        matched = set(handles) in expected
    else:
        matched = len(handles) == count and not set(handles) - ({"left", "right", "both"} if count == 1 else {"left", "right"})
    if not matched or bool(pads) != ("BENCH" in kinds):
        raise ValueError("equipment declaration and geometry disagree")
    if not np.isfinite(points).all() or not np.isfinite(floor_y):
        raise ValueError("invalid equipment coordinate frame")
    shift = center_xz(points)[0, 0] - points[0, 0]
    build = (lambda side: _held(family, side, handles[side], len(points), shift)) if family else (
        lambda side: _dumbbell(side, handles[side], len(points), shift, palms))
    objects = [build(side) for side in sorted(handles)]
    if "RACK" in kinds and objects:
        objects.append(_rack(objects[0], points, names, floor_y, shift, "BENCH" in kinds))
    if "WEIGHTVEST" in kinds:
        if vest is None:  # its shape follows the torso, which the caller owns
            raise ValueError("a weight vest needs the torso's shape")
        objects.extend(vest(points, list(names), shift))
    if pads:
        objects.extend(_bench(points, names, pads, floor_y, shift))
    scene = dict(version=1, provenance="inferred", objects=objects, measuredGrip=False,
                 inferenceBasis="generic_template_and_conditioned_body_grips")
    if handles:
        scene["gripFrame"] = "displayed_palm"
    relationship = "rigid_pair" if {"bar", "both"} & set(handles) else "single" if len(handles) == 1 else "independent"
    return dict(handRelationship=relationship if handles else "independent", scene=scene)
