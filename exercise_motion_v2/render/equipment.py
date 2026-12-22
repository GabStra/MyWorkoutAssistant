"""Serialize declared implements in the same centred frame as the exported skeleton.

The physics adapter supplies world-space pad frames and palm handles. The generic
dumbbell template is a metric visual prior, not an estimate of the loaded weight.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ..implements import grip_rotations, HANDLE_HALF_M as GRIP_HALF, HANDLE_RADIUS_M as GRIP_RADIUS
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
    return dict(kind="DUMBBELL", contacts={f"{side}_hand": [0, 0, 0]}, parts=_dumbbell_parts(), poses=poses)


def _bench(points, names, pads, floor_y, shift):
    if len(pads) != 2 or {p.surface for p in pads} != {"seat", "backrest"}:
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
    objects[0]["parts"].append(_cylinder(*ends, POST_RADIUS))
    return objects


def equipment_constraints(points, names, *, equipment, handles, pads, floor_y):
    """Build equipmentConstraints from explicit kinds and the corresponding physics geometry."""
    kinds = set(equipment)
    if not kinds or kinds - {"DUMBBELLS", "DUMBBELL", "BENCH"} or {"DUMBBELLS", "DUMBBELL"} <= kinds:
        raise ValueError("unsupported equipment declaration")
    count = 2 if "DUMBBELLS" in kinds else int("DUMBBELL" in kinds)
    if len(handles) != count or set(handles) - {"left", "right"} or bool(pads) != ("BENCH" in kinds):
        raise ValueError("equipment declaration and geometry disagree")
    if not np.isfinite(points).all() or not np.isfinite(floor_y):
        raise ValueError("invalid equipment coordinate frame")
    shift = center_xz(points)[0, 0] - points[0, 0]
    objects = [_dumbbell(side, handles[side], len(points), shift) for side in sorted(handles)]
    if pads:
        objects.extend(_bench(points, names, pads, floor_y, shift))
    scene = dict(version=1, provenance="inferred", objects=objects, measuredGrip=False,
                 inferenceBasis="generic_template_and_conditioned_body_grips")
    if handles:
        scene["gripFrame"] = "displayed_palm"
    return dict(handRelationship="single" if count == 1 else "independent", scene=scene)
