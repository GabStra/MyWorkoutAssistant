"""The volume the watch really draws, for floor and pad clearance.

A port of the low-poly mannequin in motion-renderer ``SkeletonMotionPreview.kt``
(``buildSingleLowPolyMesh`` and its helpers) and of the fists in ``SharedObjectPlayback.kt``.
Every ratio below is a literal from that code; change them together. The torso and hips come from
``torso.torso_shell``. Vertices are exact, so the lowest point of a part is its lowest vertex; pad
penetration samples the triangles too (7.5 mm apart), because a face can cross a pad with no vertex inside it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation

from .geometry import joint_index, require_finite
from ..mannequin import (ANKLE_CAP, CAPS, FINGER_M, FIST_HALF_M, FIST_REACH_M, HEAD_RINGS, LIMB_PART, LIMBS,
                        NEUTRAL_HEAD_PITCH, SHOE_SECTION, SHOE_STATIONS, SHOULDER_WIDENING, SIDES)
from .shoe import sole_pairs
from .torso import _skeleton, body_dimensions, torso_shell

UP = np.array([0., 1., 0.])
# Surface samples are this close together when a pad is tested, so a face crossing a pad with no vertex in it counts.
SAMPLE_SPACING_M = .0075
# Ranges of rings in the 14-ring torso shell that make up each named part.
SHELL_PARTS = (("hips", 0, 3), ("torso", 3, 10), ("neck", 10, 13))


# --- vector and mesh primitives -----------------------------------------------------------------

def _norm(v) -> float:
    return float(np.sqrt(v @ v))


def _unit(v, fallback) -> np.ndarray:
    n = _norm(v)
    return v / n if n > 1e-6 else np.asarray(fallback, float)


def _flat(v, normal) -> np.ndarray:
    return v - normal * (v @ normal)


def _cross(a, b) -> np.ndarray:
    return np.array([a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]])


class _Mesh:
    def __init__(self):
        self.points: list[np.ndarray] = []
        self.faces: list[tuple[int, int, int]] = []

    def ring(self, points) -> list[int]:
        start = len(self.points)
        self.points.extend(points)
        return list(range(start, len(self.points)))

    def strip(self, lower, upper):
        n = len(lower)
        for i in range(n):
            j = (i + 1) % n
            self.faces += [(lower[i], upper[i], upper[j]), (lower[i], upper[j], lower[j])]

    def cap(self, ring):
        self.faces += [(ring[0], ring[i], ring[i + 1]) for i in range(1, len(ring) - 1)]

    def fan(self, tip, ring):
        t = self.ring([tip])[0]
        self.faces += [(t, ring[i], ring[(i + 1) % len(ring)]) for i in range(len(ring))]

    def tube(self, rings, caps=True):
        for lower, upper in zip(rings, rings[1:]):
            self.strip(lower, upper)
        if caps:
            self.cap(rings[0])
            self.cap(rings[-1][::-1])

    def arrays(self):
        return np.asarray(self.points, float), np.asarray(self.faces, int)


def _box_ring(center, side, depth, half_width, half_depth, bevel=.30):
    """addMeshDirectionalRing: a box cross-section with bevelled corners."""
    c = [center + side * x * half_width + depth * z * half_depth
         for x, z in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
    return [c[i // 2] * (1 - bevel) + c[(i // 2 + (3 if i % 2 == 0 else 1)) % 4] * bevel for i in range(8)]


def _round_ring(center, side, depth, radius, sides):
    a = 2 * np.pi * np.arange(sides) / sides
    return list(center + np.outer(np.cos(a) * radius, side) + np.outer(np.sin(a) * radius, depth))


def _ball(mesh, center, up, side, forward, radius, sides, latitudes):
    rings = [mesh.ring(_round_ring(center + up * radius * h, side, forward, radius * s, sides))
             for h, s in latitudes]
    mesh.tube(rings, caps=False)
    mesh.fan(center - up * radius, rings[0])
    mesh.fan(center + up * radius, rings[-1][::-1])


SPHERE = dict(sides=8, latitudes=((-.5, .866), (.5, .866)))
ANKLE_BALL = dict(sides=10, latitudes=((-.70710678, .70710678), (0., 1.), (.70710678, .70710678)))


# --- frames and limb roll -----------------------------------------------------------------------

def _body_axes(row, ix):
    side = _unit(row[ix["right_hip"]] - row[ix["left_hip"]], (1., 0., 0.))
    up = _unit(row[ix["neck"]] - row[ix["pelvis"]], UP)
    return side, up, _unit(_cross(side, up), (0., 0., 1.))


def _stable_side(direction, axes):
    side, up, forward = axes
    for candidate in (side, forward):
        projected = _flat(candidate, direction)
        if _norm(projected) > .18:
            return _unit(projected, candidate)
    return _unit(_flat(up, direction), forward)


def _leg_sides(joint, previous) -> dict:
    """coordinateLegSides: one transverse axis for thigh, shin and foot of each leg."""
    out = {}
    for leg in SIDES:
        keys = ((f"{leg}_hip", f"{leg}_knee"), (f"{leg}_knee", f"{leg}_ankle"), (f"{leg}_ankle", f"{leg}_foot"))
        vectors = [joint(b) - joint(a) for a, b in keys]
        if min(map(_norm, vectors)) < 1e-4:
            continue
        thigh, shin, foot = (v / _norm(v) for v in vectors)
        ankle_side, knee_side = _cross(foot, -shin), _cross(thigh, shin)
        ankle_ref = ankle_side / _norm(ankle_side) if _norm(ankle_side) > 1e-4 else None
        prior = previous.get(keys[1])
        reference = ankle_ref
        if prior is not None and _norm(_flat(prior, shin)) > 1e-4:
            reference = _flat(prior, shin) / _norm(_flat(prior, shin))
        bend = _norm(knee_side)
        side = knee_side / bend if bend > .342 else reference
        if side is None:
            continue
        if reference is not None and side @ reference < 0:
            side = -side
        if reference is not None and prior is not None:
            weight = .2 * min(max((bend - .342) / .3, 0.), 1.)
            side = _unit(reference * (1 - weight) + side * weight, reference)
        out[keys[0]] = out[keys[1]] = side
        foot_side = previous.get(keys[2])
        foot_side = _flat(foot_side, foot) if foot_side is not None else ankle_ref
        out[keys[2]] = _unit(foot_side if foot_side is not None else side,
                             ankle_ref if ankle_ref is not None else side)
    return out


def _limb_sides(points, ix, bone_sides, loop) -> list[dict]:
    """buildStableLimbSides: transported cross-section roll, closed over the loop."""
    result, previous = [], {}
    for t, row in enumerate(points):
        axes, joint = _body_axes(row, ix), lambda n: row[ix[n]]
        exported, current = bone_sides[t], {}
        for start, end, *_ in LIMBS:
            direction = joint(end) - joint(start)
            if _norm(direction) <= 1e-4:
                continue
            direction, key = direction / _norm(direction), (start, end)
            prior, side = previous.get(key), None
            twist = exported.get(key) if start.endswith("_elbow") else None
            for candidate in (twist, prior):
                if side is None and candidate is not None and _norm(_flat(candidate, direction)) > 1e-4:
                    side = _unit(_flat(candidate, direction), axes[0])
            side = _stable_side(direction, axes) if side is None else side
            current[key] = -side if prior is not None and side @ prior < 0 else side
        soles = {key: exported[key] for leg in SIDES
                 if (key := (f"{leg}_ankle", f"{leg}_foot")) in exported}
        previous = {**current, **_leg_sides(joint, previous), **soles}
        result.append(previous)
    if not loop or len(points) < 2:
        return result
    closed = [dict(row) for row in result]
    for key, first in result[0].items():
        if key[0].endswith("_elbow") and any(key in row for row in bone_sides):
            continue
        axes_t = [_unit(row[ix[key[1]]] - row[ix[key[0]]], UP) for row in points]
        last = result[-1].get(key)
        if last is None or axes_t[-1] @ axes_t[0] < -.9999:
            continue
        cross, cosine = _cross(axes_t[-1], axes_t[0]), min(max(axes_t[-1] @ axes_t[0], -1.), 1.)
        moved = last + _cross(cross, last) + _cross(cross, _cross(cross, last)) / (1 + cosine)
        residual = np.arctan2(axes_t[0] @ _cross(moved, first), moved @ first)
        for t, row in enumerate(closed):
            if key in row:
                axis, side, angle = axes_t[t], row[key], residual * t / len(points)
                row[key] = (side * np.cos(angle) + _cross(axis, side) * np.sin(angle)
                            + axis * (axis @ side) * (1 - np.cos(angle)))
    return closed


def _neutral_head(neck, head, upper_spine, side):
    torso, delta = neck - upper_spine, head - neck
    if _norm(torso) < 1e-4 or _norm(delta) < 1e-4:
        return head
    axis = _flat(side, torso / _norm(torso))
    if _norm(axis) < 1e-6:
        return head
    axis, angle = axis / _norm(axis), -NEUTRAL_HEAD_PITCH
    return neck + delta * np.cos(angle) + _cross(axis, delta) * np.sin(angle) + axis * (axis @ delta) * (1 - np.cos(angle))


# --- body pieces --------------------------------------------------------------------------------

def _segment(mesh, start, end, axes, start_width, end_width, depth_scale, start_inset, end_inset,
             side, bulge, bulge_at, round_end=False):
    """addMeshSegment: two (or three) bevelled box rings along a bone."""
    span = end - start
    direction = _unit(span, axes[1])
    length = max(_norm(span), .001)
    a = start + direction * min(start_inset, length * .15)
    b = start + direction * (length - min(end_inset, length * .15))
    along = _unit(b - a, direction)
    projected = None if side is None else _flat(side, along)
    side = projected / _norm(projected) if projected is not None and _norm(projected) > 1e-4 \
        else _stable_side(along, axes)
    depth = _unit(_cross(side, along), axes[2])
    ring = lambda c, w: mesh.ring(_box_ring(c, side, depth, w * .5, w * depth_scale))
    first, last = ring(a, start_width), ring(b, end_width)
    rings = [first, last]
    if bulge > 1:
        at = min(max(bulge_at, .2), .8)
        width = max(start_width, end_width, start_width + (end_width - start_width) * at) * bulge
        rings.insert(1, ring(a + (b - a) * at, width))
    mesh.tube(rings, caps=False)
    mesh.cap(first)
    if round_end:
        mesh.fan(b + direction * end_width * .25, last[::-1])
    else:
        mesh.cap(last[::-1])


def _shoe(mesh, ankle, toe_joint, side_axis, fallback_side, foot, foot_scale, ankle_radius):
    """nativeFootShoeVertices (v3 cage) followed by the v4 nativeFootShellVertices shell."""
    bone = toe_joint - ankle
    bone_length = _norm(bone)
    forward = bone / bone_length
    lateral = _unit(side_axis - forward * (side_axis @ forward), _unit(_flat(fallback_side, forward), fallback_side))
    up = _unit(_cross(lateral, forward), UP)
    factor = bone_length / foot["ankleToFootJointLengthMeters"]
    heel = np.asarray(foot["heelFromAnkleLocalMeters"], float) * factor
    toe = np.asarray(foot["toeFromAnkleLocalMeters"], float) * factor
    half = factor * .5 * foot["footProfile"]["widthMeters"]
    left, right = sole_pairs(ankle, forward, lateral, up, bone_length, heel, toe, half,
                             max(bone_length * .28, foot_scale * .15))
    centers = [(l + r) * .5 for l, r in zip(left, right)]
    sole_forward = _unit(centers[2] - centers[0], forward)
    sole_side = _unit(lateral - sole_forward * (sole_forward @ lateral), lateral)
    sole_up = _unit(_cross(sole_side, sole_forward), up)
    if sole_up @ up < 0:
        sole_up = -sole_up
    ankle_height = max(.001, (ankle - centers[0]) @ sole_up)
    ankle_lateral = (ankle - centers[0]) @ sole_side
    radius = ankle_radius if ankle_radius > 0 else half * .72
    sole_length = _norm(centers[2] - centers[0])
    ankle_at = (ankle - centers[0]) @ sole_forward / sole_length
    crown = lambda f: max(.08, 1 - .75 * ((f - .60) / (.95 if f < .60 else .64)) ** 2)
    crown_height = min(max(sole_length * .30, half * 1.65), (ankle_height + radius * .15) / crown(ankle_at))
    stations = list(SHOE_STATIONS)
    for sample in (ankle_at, .60):
        if 0 < sample < 1 and all(abs(f - sample) > 1e-6 for f, _ in stations):
            stations = sorted(stations + [(sample, float(np.interp(sample, *zip(*stations))))])
    knot = lambda v, f: v[0] + (v[1] - v[0]) * f / .6 if f <= .6 else v[1] + (v[2] - v[1]) * (f - .6) / .4
    floor = min(p[1] for p in left + right)
    rings = []
    for fraction, width_scale in stations:
        top = max(.008, crown_height * crown(fraction))
        center = knot(centers, fraction) + sole_side * ankle_lateral
        l, r = knot(left, fraction), knot(right, fraction)
        extent = max(abs((l - center) @ sole_side), abs((r - center) @ sole_side))
        width = max(half * width_scale, extent / .9)
        ring = []
        for lat, vertical in SHOE_SECTION:
            point = center + sole_side * lat * width + sole_up * max(0., vertical * top)
            if sole_up[1] > 1e-6:
                point = point + UP * max(0., floor + .05 * radius - point[1])
            ring.append(point)
        ring[5], ring[6] = l, r
        rings.append(mesh.ring(ring))
    mesh.tube(rings)


# --- public API ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class BoxPad:
    """A drawn box: pose per frame (T,3) and (T,3,3), corners in pose coordinates; +y is the top face."""
    center: np.ndarray
    axes: np.ndarray
    low: np.ndarray
    high: np.ndarray
    support_joints: tuple[str, ...] = ()


@dataclass(frozen=True)
class Fist:
    """The closed hand the renderer adds around a held handle; end points per frame (T,3)."""
    name: str
    start: np.ndarray
    end: np.ndarray
    radius: float


@dataclass(frozen=True)
class DrawnBody:
    """Per-frame drawn meshes for fitted keys.

    ``bone_sides`` and ``shoe_sides`` are per-frame dicts as exported ({(start, end): v} and
    {"left": v}); without them roll falls back to what the renderer derives from the joints.
    ``feet`` is the payload's ``nativeFootGeometry["sides"]`` mapping.
    """
    points: np.ndarray
    names: tuple[str, ...]
    feet: Mapping
    bone_sides: Sequence[Mapping] | None = None
    shoe_sides: Sequence[Mapping] | None = None
    loop: bool = True
    fists: tuple[Fist, ...] = ()
    _cache: dict = field(default_factory=dict, repr=False, compare=False)

    def __len__(self):
        return len(self.points)

    def _prepared(self):
        if not self._cache:
            points = require_finite(self.points, self.names)
            for side in SIDES:
                profile = self.feet[side].get("footProfile") or {}
                if profile.get("version", 0) < 3 or not profile.get("widthMeters"):
                    raise ValueError("drawn body needs a version 3+ foot profile")
            ix = joint_index(self.names)
            dims = body_dimensions(points, self.names)
            axes = [_body_axes(row, ix) for row in points]
            first = next(row for row in points
                         if np.linalg.norm(row[ix["right_hip"]] - row[ix["left_hip"]]) > 1e-4
                         and np.linalg.norm(row[ix["right_shoulder"]] - row[ix["left_shoulder"]]) > 1e-4)
            length = {(a, b): _norm(first[ix[b]] - first[ix[a]]) for a, b in
                      [(l[0], l[1]) for l in LIMBS] + [("neck", "head")]
                      + [(f"{s}_wrist", f"{s}_hand") for s in SIDES]}
            sides = self.bone_sides or [{}] * len(points)
            stacked = np.array(axes)
            self._cache.update(
                points=points, ix=ix, dims=dims, axes=axes, length=length,
                shell=torso_shell(points, self.names, dims=dims, axes=stacked),
                skeleton=_skeleton(points, self.names, dims, stacked),
                limb_sides=_limb_sides(points, ix, sides, self.loop))
        return self._cache

    def frame(self, t: int) -> dict[str, tuple[np.ndarray, np.ndarray]]:
        """Named drawn parts of one frame: {part: (vertices (V,3), triangles (F,3))}."""
        c = self._prepared()
        ix, row, axes, length = c["ix"], c["points"][t], c["axes"][t], c["length"]
        s = c["skeleton"]
        hip_w, shoulder_w = c["dims"]["hip"], c["dims"]["sw"]
        meshes: dict[str, _Mesh] = {}
        part = lambda name: meshes.setdefault(name, _Mesh())

        # Torso shell: 14 rings of 8 plus the underside apex.
        shell = c["shell"][t]
        for name, lo, hi in SHELL_PARTS:
            mesh = part(name)
            rings = [mesh.ring(shell[i * 8:i * 8 + 8]) for i in range(lo, hi + 1)]
            mesh.tube(rings, caps=False)
            if name == "hips":
                mesh.fan(shell[-1], rings[0])

        # The display rig widens the shoulders and carries the arms with them.
        source_span = row[ix["left_shoulder"]] - row[ix["right_shoulder"]]
        offset = _unit(source_span, -axes[0]) * shoulder_w * SHOULDER_WIDENING
        joints = {name: row[i] for name, i in ix.items()}
        for side, sign in (("left", 1.), ("right", -1.)):
            for name in ("shoulder", "elbow", "wrist", "hand"):
                joints[f"{side}_{name}"] = joints[f"{side}_{name}"] + offset * sign
        joint = joints.__getitem__

        # Head, joined to the last neck ring of the shell.
        neck, raw_head = joint("neck"), joint("head")
        upper = row[ix.get("spine3", ix.get("spine2", ix["neck"]))]
        head = _neutral_head(neck, raw_head, upper, source_span)
        sh_side = s["sh_axes"][0][t]
        head_up = _unit(head - neck, s["sh_up"][t])
        head_side = _unit(_flat(sh_side, head_up), sh_side)
        head_forward = _unit(_cross(head_side, head_up), axes[2])
        height = max(length["neck", "head"], shoulder_w * .12)
        head_height = max(height * 1.65, shoulder_w * .45)
        width = max(height * 1.08, shoulder_w * .37)
        base = neck + head_up * head_height * .02
        mesh = part("head")
        rings = [mesh.ring(shell[13 * 8:14 * 8])]
        for at, half_width, half_depth in HEAD_RINGS:
            rings.append(mesh.ring(_box_ring(base + head_up * head_height * at, head_side, head_forward,
                                             width * half_width, width * .82 * half_depth)))
        mesh.tube(rings, caps=False)
        mesh.cap(rings[-1][::-1])

        stable = c["limb_sides"][t]
        limb_sides = {**_leg_sides(joint, {}), **stable}
        ankle_radius = {side: length[f"{side}_knee", f"{side}_ankle"] * ANKLE_CAP for side in SIDES}
        for start_name, end_name, start_scale, end_scale, depth_scale, bulge, bulge_at in LIMBS:
            start, end = joint(start_name), joint(end_name)
            segment = max(length[start_name, end_name], hip_w * .08)
            start_width, end_width = segment * start_scale, segment * end_scale
            side_name, start_joint = start_name.split("_", 1)
            start_inset = start_width * (.12 if start_joint in ("hip", "shoulder") else .08)
            end_inset = ankle_radius[side_name] * .70 if end_name.endswith("_ankle") else end_width * .08
            _segment(part(f"{side_name}_{LIMB_PART[start_joint]}"), start, end, axes, start_width, end_width,
                     depth_scale, start_inset, end_inset, limb_sides.get((start_name, end_name)), bulge, bulge_at)

        pelvis_side, pelvis_up, pelvis_forward = (a[t] for a in s["pelvis_axes"])
        chest_side = s["sh_axes"][0][t]
        cap_axes = {"hip": (pelvis_up, pelvis_side, pelvis_forward),
                    "shoulder": (s["sh_up"][t], chest_side, s["sh_axes"][2][t])}
        body_cap = (axes[1], axes[0], axes[2])
        foot_scale = max(hip_w * .98, shoulder_w * .58)
        for side in SIDES:
            for joint_name, (label, bones) in CAPS.items():
                radius = max(length[f"{side}_{a}", f"{side}_{b}"] * k for a, b, k in bones)
                _ball(part(f"{side}_{label}"), joint(f"{side}_{joint_name}"), *cap_axes.get(joint_name, body_cap),
                      radius, **SPHERE)
            _ball(part(f"{side}_ankle"), joint(f"{side}_ankle"), *body_cap, ankle_radius[side], **ANKLE_BALL)

            wrist, hand = joint(f"{side}_wrist"), joint(f"{side}_hand")
            hand_length = max(length[f"{side}_wrist", f"{side}_hand"], shoulder_w * .08)
            wrist_width = max(length[f"{side}_elbow", f"{side}_wrist"] * .17 * .90, hand_length * .42)
            palm_width = max(wrist_width * 1.10, hand_length * .50)
            _segment(part(f"{side}_hand"), wrist, hand, axes, wrist_width, palm_width * .65, .36,
                     wrist_width * .08, 0., self.bone_sides[t].get((f"{side}_wrist", f"{side}_hand"))
                     if self.bone_sides else None, 1.12, .58, round_end=True)

            ankle, toe = joint(f"{side}_ankle"), joint(f"{side}_foot")
            if _norm(toe - ankle) > 1e-4:
                key = (f"{side}_ankle", f"{side}_foot")
                sole = self.shoe_sides[t].get(side) if self.shoe_sides else None
                if sole is None:
                    sole = self.bone_sides[t].get(key) if self.bone_sides else None
                if sole is None:
                    sole = limb_sides.get(key, axes[0])
                _shoe(part(f"{side}_foot"), ankle, toe, sole, axes[0], self.feet[side], foot_scale,
                      ankle_radius[side])

        for fist in self.fists:
            a, b = fist.start[t], fist.end[t]
            along = _unit(b - a, UP)
            side = _unit(_cross(along, UP if abs(along[1]) < .9 else np.array([0., 0., 1.])), (1., 0., 0.))
            mesh = part(fist.name)
            mesh.tube([mesh.ring(_round_ring(p, side, _cross(side, along), fist.radius, 12)) for p in (a, b)])
        return {name: mesh.arrays() for name, mesh in meshes.items()}


def floor_heights(body: DrawnBody, floor_y: float) -> dict[str, np.ndarray]:
    """{part: (T,)} height of the part's lowest drawn point above the floor; negative is under it."""
    out: dict[str, np.ndarray] = {}
    for t in range(len(body)):
        for name, (vertices, _) in body.frame(t).items():
            out.setdefault(name, np.full(len(body), np.inf))[t] = vertices[:, 1].min() - floor_y
    return out


def lowest_points(heights: Mapping[str, np.ndarray]) -> tuple[np.ndarray, list[str]]:
    """Per frame: the lowest height over all parts and the part that has it."""
    names = list(heights)
    table = np.array([heights[n] for n in names])
    return table.min(0), [names[i] for i in table.argmin(0)]


def _surface_samples(triangles: np.ndarray) -> np.ndarray:
    """Points covering (F,3,3) triangles at most ``SAMPLE_SPACING_M`` apart along every edge."""
    edge = np.linalg.norm(triangles - np.roll(triangles, 1, axis=1), axis=2).max(1)
    steps = np.maximum(np.ceil(edge / SAMPLE_SPACING_M).astype(int), 1)
    out = []
    for n in np.unique(steps):
        weights = np.array([(i, j, n - i - j) for i in range(n + 1) for j in range(n + 1 - i)]) / n
        out.append((weights @ triangles[steps == n]).reshape(-1, 3))
    return np.concatenate(out)


def box_penetration(body: DrawnBody, pads: Sequence[BoxPad]) -> tuple[dict, dict]:
    """({part: (T,) depth}, {part: (T,) overlap}) over all pads, in metres, 0 when clear.

    ``depth`` is how far inside-the-box surface lies under the top face (the pipeline's convention,
    at most the pad thickness). ``overlap`` is the distance to the nearest face, so a limb grazing
    the side of a pad reads small there even when it is low down.
    """
    depth: dict[str, np.ndarray] = {}
    overlap: dict[str, np.ndarray] = {}
    for t in range(len(body)):
        for name, (vertices, faces) in body.frame(t).items():
            d = depth.setdefault(name, np.zeros(len(body)))
            o = overlap.setdefault(name, np.zeros(len(body)))
            for pad in pads:
                local = (vertices - pad.center[t]) @ pad.axes[t]
                corners = local[faces]
                near = np.all((corners.max(1) > pad.low) & (corners.min(1) < pad.high), axis=1)
                if not near.any():
                    continue
                points = _surface_samples(corners[near])
                points = points[np.all((points > pad.low) & (points < pad.high), axis=1)]
                if len(points):
                    d[t] = max(d[t], float((pad.high[1] - points[:, 1]).max()))
                    o[t] = max(o[t], float(np.minimum(points - pad.low, pad.high - points).min(1).max()))
    return depth, overlap


def _cylinder_surface(start, end, radius) -> np.ndarray:
    """Points over the side and both end faces of a solid cylinder, at most SAMPLE_SPACING_M apart."""
    length = _norm(end - start)
    axis = (end - start) / length
    side = _unit(_cross(axis, UP), (1., 0., 0.))
    angles = np.linspace(0, 2 * np.pi, max(12, int(np.ceil(2 * np.pi * radius / SAMPLE_SPACING_M))), endpoint=False)
    rim = np.cos(angles)[:, None] * side + np.sin(angles)[:, None] * _cross(axis, side)
    along = np.linspace(0, length, max(2, int(np.ceil(length / SAMPLE_SPACING_M)) + 1))
    radii = np.linspace(0, radius, int(np.ceil(radius / SAMPLE_SPACING_M)) + 1)
    wall = start + along[:, None, None] * axis + radius * rim
    faces = [(tip + radii[:, None, None] * rim) for tip in (start, end)]
    return np.concatenate([x.reshape(-1, 3) for x in (wall, *faces)])


def head_penetration(payload: Mapping, body: DrawnBody) -> float:
    """Deepest any drawn bar, handle, plate or weight reaches inside the drawn head, in metres.

    The head is the mesh the watch draws, crown included; it is convex. ``body``: of the same payload.
    """
    scene = (payload.get("equipmentConstraints") or {}).get("scene") or {}
    cylinders = []  # (surface points (N,3) per frame, as a function of the frame)
    for obj in scene.get("objects", ()):
        if obj.get("worn") or obj.get("barbellRack"):  # clothing; the rack has its own clearance
            continue
        center, rotation = _posed(obj, len(body))
        for piece in obj["parts"]:
            start, end = np.array(piece["start"], float), np.array(piece["end"], float)
            if piece["shape"] != "box" and _norm(end - start) > 1e-6:
                local = _cylinder_surface(start, end, piece["radius"])
                middle = (start + end) / 2
                cylinders.append((local, center, rotation, middle, np.linalg.norm(local - middle, axis=1).max()))
    deepest, flip = 0., _flip(payload)
    for t in range(len(body) if cylinders else 0):
        head = body.frame(t)["head"][0]
        planes = ConvexHull(head).equations
        middle_head = head.mean(0)
        reach = np.linalg.norm(head - middle_head, axis=1).max()
        for local, center, rotation, middle, extent in cylinders:
            if np.linalg.norm((center[t] + rotation[t] @ middle) * flip - middle_head) > reach + extent:
                continue
            points = (center[t] + local @ rotation[t].T) * flip
            inside = -(points @ planes[:, :3].T + planes[:, 3]).max(axis=1)
            deepest = max(deepest, float(inside.max()))
    return deepest


def _posed(obj, frames: int):
    """Per-frame translation (T,3) and rotation (T,3,3) of a scene object."""
    poses = obj["poses"] if len(obj["poses"]) == frames else obj["poses"] * frames
    return (np.array([p["translation"] for p in poses], float),
            Rotation.from_quat([p["quaternionXYZW"] for p in poses]).as_matrix())


def _scene(payload, frames: int, flip: np.ndarray) -> tuple[list[BoxPad], list[Fist]]:
    pads, fists = [], []
    scene = (payload.get("equipmentConstraints") or {}).get("scene") or {}
    for obj in scene.get("objects", ()):
        center, rotation = _posed(obj, frames)
        for piece in obj["parts"]:
            if piece["shape"] == "box" and not obj.get("worn"):  # clothing sits on the body, it is no support
                pads.append(BoxPad(center * flip, flip[:, None] * rotation, np.array(piece["start"], float),
                                   np.array(piece["end"], float), tuple(obj.get("supportJoints", ()))))
        grips = [p for p in obj["parts"] if p["role"] == "grip"]
        for hand, contact in obj["contacts"].items():
            if not hand.endswith("_hand"):
                continue
            contact, nearest = np.array(contact, float), None
            for grip in grips:
                start = np.array(grip["start"], float)
                span = np.array(grip["end"], float) - start
                if _norm(span) < 1e-6:
                    continue
                axis = span / _norm(span)
                along = min(max((contact - start) @ axis, 0.), _norm(span))
                distance = _norm(start + axis * along - contact)
                if nearest is None or distance < nearest[0]:
                    nearest = distance, axis, grip["radius"]
            if nearest and nearest[0] <= FIST_REACH_M:
                ends = [(center + rotation @ (contact + sign * nearest[1] * FIST_HALF_M)) * flip
                        for sign in (-1, 1)]
                fists.append(Fist(hand, *ends, nearest[2] + FINGER_M))
    return pads, fists


def _flip(payload: Mapping) -> np.ndarray:
    """Signs taking a payload's coordinates into the drawn body's, which has Y up."""
    normalization = (payload.get("bakedPreviewConfiguration") or {}).get("wearCoordinateNormalization") or {}
    rotated = bool(normalization.get("sceneInversionRemoved")) and \
        str(normalization.get("transform", "")).lower() == "rotate_x_pi"
    return np.array([1., -1., -1.]) if rotated else np.ones(3)


def load_movement(payload: Mapping) -> tuple[DrawnBody, float | None, list[BoxPad]]:
    """(drawn body, renderFloorY, drawn pads) of a decoded ``wearPreviewSkeleton`` payload."""
    flip = _flip(payload)
    frames = payload["frames"]
    names = tuple(frames[0]["joints"])
    points = np.array([[f["joints"][n] for n in names] for f in frames], float) * flip
    bone_sides = [{tuple(k.split("->", 1)): np.array(v, float) * flip
                   for k, v in (f.get("boneSides") or {}).items()} for f in frames]
    shoe_sides = [{side: np.array(v["side"], float) * flip
                   for side, v in (f.get("shoeOrientation") or {}).items()} for f in frames]
    pads, fists = _scene(payload, len(frames), flip)
    floor = payload.get("renderFloorY")
    body = DrawnBody(points, names, payload["nativeFootGeometry"]["sides"], bone_sides, shoe_sides,
                     bool((payload.get("loop") or {}).get("enabled")), tuple(fists))
    return body, None if floor is None else float(floor) * flip[1], pads
