"""Serialize declared implements in the same centred frame as the exported skeleton.

The physics adapter supplies world-space pad frames and palm handles. The generic
dumbbell template is a metric visual prior, not an estimate of the loaded weight.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ..implements import (equipment_kinds, grip_rotations, held_implement,
                          HANDLE_HALF_M as GRIP_HALF, HANDLE_RADIUS_M as GRIP_RADIUS,
                          DUMBBELL_HEAD_M)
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


def _dumbbell(side, handle, count, shift):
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


def _rack(bar, floor_y, shift):
    """Two uprights just behind the bar's first position. Scenery only; physics never loads it."""
    center, axis = bar.center[0], bar.end[0] - bar.start[0]
    across = axis * [1., 0., 1.]
    across /= np.linalg.norm(across)
    behind = np.cross([0., 1., 0.], across) * .25
    parts = []
    for sign in (-1, 1):
        foot = center + across * .55 * sign + behind
        foot[1] = floor_y + POST_RADIUS
        top = foot.copy()
        top[1] = center[1] + .1
        parts.append(_cylinder(foot + shift, top + shift, POST_RADIUS))
    still = dict(translation=[0., 0., 0.], quaternionXYZW=[0., 0., 0., 1.])
    return dict(kind="RACK", contacts={}, parts=parts, poses=[still])


def _bench(points, names, pads, floor_y, shift):
    # A trunk bench is a seat and a backrest; a bench under other body parts is one flat block.
    if sorted(p.surface for p in pads) not in (["backrest", "seat"], ["block"]):
        raise ValueError("incomplete posterior bench")
    objects, posts = [], []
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
        sign = -1 if pad.surface == "backrest" else 1
        top = np.array([sign * pad.half_x * .45, -pad.thickness, 0.])
        post = center + axes @ top
        post[1] = floor_y + POST_RADIUS
        posts.append(post)
        bottom = axes.T @ (post - center)
        foot = np.array([0., 0., pad.half_z * 1.3])
        parts = [box, _cylinder(top, bottom, POST_RADIUS), _cylinder(bottom - foot, bottom + foot, POST_RADIUS)]
        objects.append(dict(kind="BENCH", surfaceId=pad.surface, contacts={}, poses=[pose], parts=parts,
                            supportJoints=list(pad.support_joints), supportDepthMeters=depth))
    ends = [(post + [0., .09, 0.] - pads[0].center) @ pads[0].axes for post in posts]
    if len(ends) == 2:
        objects[0]["parts"].append(_cylinder(*ends, POST_RADIUS))
    return objects


def _vest(points, names, shift):
    """A weight vest as two plates and shoulder straps fitted to this body: chest and back, moving with the trunk."""
    at = lambda name: points[:, names.index(name)] + shift
    across = at("left_shoulder") - at("right_shoulder")
    width = float(np.median(np.linalg.norm(across, axis=1)))
    up = at("neck") - at("spine2")
    height = float(np.median(np.linalg.norm(up, axis=1)))
    y = up / np.linalg.norm(up, axis=1, keepdims=True)
    x = across - y * np.sum(across * y, axis=1, keepdims=True)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    turns = Rotation.from_matrix(np.stack((x, y, np.cross(x, y)), axis=-1)).as_quat()
    centre = at("spine2") + up * .3
    half, rise, plate = .34 * width, .55 * height, .015
    back, front = -.07, .1  # the spine joints run nearer the back than the chest
    box = lambda a, b: dict(shape="box", role="weight", start=a, end=b, radius=0.0)
    parts = [box([-half, -rise, z - plate], [half, rise, z + plate]) for z in (back, front)]
    parts += [box([s * half * .75 - .02, rise, back - plate], [s * half * .75 + .02, rise + .025, front + plate])
              for s in (-1, 1)]
    poses = [dict(translation=c.tolist(), quaternionXYZW=q.tolist()) for c, q in zip(centre, turns)]
    return dict(kind="RACK", worn=True, contacts={}, poses=poses, parts=parts)


def equipment_constraints(points, names, *, equipment, handles, pads, floor_y):
    """Build equipmentConstraints from explicit kinds and the corresponding physics geometry."""
    kinds = equipment_kinds(equipment)
    if not kinds:
        raise ValueError("unsupported equipment declaration")
    family = held_implement(kinds)
    count = 2 if "DUMBBELLS" in kinds else int("DUMBBELL" in kinds)
    if family:
        expected = ({"bar"},) if family == "BARBELL" else (
            ({"left", "right"},) if family == "RINGS" else ({"bar"}, {"left", "right"}))
        matched = set(handles) in expected
    else:
        matched = len(handles) == count and not set(handles) - ({"left", "right", "both"} if count == 1 else {"left", "right"})
    if not matched or bool(pads) != ("BENCH" in kinds):
        raise ValueError("equipment declaration and geometry disagree")
    if not np.isfinite(points).all() or not np.isfinite(floor_y):
        raise ValueError("invalid equipment coordinate frame")
    shift = center_xz(points)[0, 0] - points[0, 0]
    build = (lambda side: _held(family, side, handles[side], len(points), shift)) if family else (
        lambda side: _dumbbell(side, handles[side], len(points), shift))
    objects = [build(side) for side in sorted(handles)]
    if "RACK" in kinds:
        objects.append(_rack(handles["bar"], floor_y, shift))
    if "WEIGHTVEST" in kinds:
        objects.append(_vest(points, list(names), shift))
    if pads:
        objects.extend(_bench(points, names, pads, floor_y, shift))
    scene = dict(version=1, provenance="inferred", objects=objects, measuredGrip=False,
                 inferenceBasis="generic_template_and_conditioned_body_grips")
    if handles:
        scene["gripFrame"] = "displayed_palm"
    relationship = "rigid_pair" if {"bar", "both"} & set(handles) else "single" if len(handles) == 1 else "independent"
    return dict(handRelationship=relationship if handles else "independent", scene=scene)
