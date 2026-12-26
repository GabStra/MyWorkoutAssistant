"""Torso surface shell: the single owner of the body volume that contacts bench pads.

The shell is a stack of 8-corner rounded rings along the spine. Ring dimensions are fixed
fractions of the first-valid-frame shoulder width (the design of the shared humanoid mesh), so
physics and rendering measure the same surface. Corners 4..7 are posterior (-forward).
"""
from __future__ import annotations

import numpy as np

from .geometry import dot, joint_index, require_finite, unit
from ..mannequin import CAPS, PROFILES, SHOULDER_WIDENING

ROUND = np.array([[.94, .34], [.15, .99], [-.15, .99], [-.94, .34],
                  [-.94, -.34], [-.15, -.99], [.15, -.99], [.94, -.34]])
SQUARE = np.array([[1., .24], [.24, 1.], [-.24, 1.], [-1., .24],
                   [-1., -.24], [-.24, -1.], [.24, -1.], [1., -.24]])
REQUIRED = ("pelvis", "neck", "left_hip", "right_hip", "left_shoulder", "right_shoulder")


def body_dimensions(points: np.ndarray, names) -> dict[str, np.ndarray | float]:
    """Dimensions bound to the first frame with non-degenerate hips and shoulders."""
    ix = joint_index(names)
    for row in points:
        hip = np.linalg.norm(row[ix["right_hip"]] - row[ix["left_hip"]])
        sw = np.linalg.norm(row[ix["right_shoulder"]] - row[ix["left_shoulder"]])
        if hip > 1e-4 and sw > 1e-4:
            seg = lambda a, b: [float(np.linalg.norm(row[ix[s + a]] - row[ix[s + b]])) if s + a in ix and s + b in ix
                                else 0. for s in ("left", "right")]
            return {"sw": float(sw), "hip": float(hip), "arm": np.array(seg("_elbow", "_shoulder")),
                    "thigh": np.array(seg("_knee", "_hip"))}
    raise ValueError("torso dimensions unavailable")


def stable_axes(points: np.ndarray, names, radius: int = 3) -> np.ndarray:
    """(T,3,3) side/up/forward, hip and spine axes averaged over a triangular window."""
    ix = joint_index(names)
    nrm = lambda a: a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)
    side = nrm(points[:, ix["right_hip"]] - points[:, ix["left_hip"]])
    up = nrm(points[:, ix["neck"]] - points[:, ix["pelvis"]])
    out = []
    for i in range(len(points)):
        k = np.arange(max(0, i - radius), min(len(points), i + radius + 1))
        w = (radius + 1 - abs(k - i))[:, None]
        pick = lambda a: a[k] * np.where((a[k] @ a[i])[:, None] < 0, -w, w)
        u = nrm(pick(up).sum(0))
        s = pick(side).sum(0)
        s = nrm(s - u * np.dot(s, u))
        out.append([s, u, nrm(np.cross(s, u))])
    return np.asarray(out)


def _ring(center, frame, half_width, front, back, back_scale=1., outline=ROUND):
    w = np.reshape(half_width, (-1, 1)) * outline[None, :, 0] * np.where(outline[None, :, 1] < 0, max(1., back_scale), 1.)
    d = outline[:, 1] * np.where(outline[:, 1] < 0, back, front)
    return center[:, None] + frame[0][:, None] * w[:, :, None] + frame[2][:, None] * d[None, :, None]


def _box_ring(center, frame, half_width, front, back, bevel):
    c = [center + frame[0] * half_width + frame[2] * front, center - frame[0] * half_width + frame[2] * front,
         center - frame[0] * half_width - frame[2] * back, center + frame[0] * half_width - frame[2] * back]
    pts = []
    for i in range(4):
        pts += [c[i] * (1 - bevel) + c[(i - 1) % 4] * bevel, c[i] * (1 - bevel) + c[(i + 1) % 4] * bevel]
    return np.stack(pts, axis=1)


def _axes_along(prev, center, nxt, ref):
    tangent = unit(nxt - prev, unit(nxt - center, ref[1]))
    side = unit(ref[0] - tangent * dot(ref[0], tangent), ref[0])
    side = np.where(dot(side, ref[0]) < 0, -side, side)
    return side, tangent, unit(np.cross(side, tangent), ref[2])


def _skeleton(points, names, dims, axes):
    """Spine anchor points and ring frames derived from joints (shared by every ring)."""
    ix = joint_index(names)
    at = lambda n: points[:, ix[n]]
    side, up, fwd = np.moveaxis(axes, 1, 0)
    sw = dims["sw"]
    off = unit(at("left_shoulder") - at("right_shoulder"), -side) * sw * SHOULDER_WIDENING
    left, right = at("left_shoulder") + off, at("right_shoulder") - off
    hip = (at("left_hip") + at("right_hip")) * .5
    neck = at("neck")
    torso_up = unit(neck - hip, up)
    src_w = at("spine1") if "spine1" in ix else hip + (neck - hip) * .4
    src_c = at("spine2") if "spine2" in ix else src_w * .55 + neck * .45
    src_u = at("spine3") if "spine3" in ix else src_c * .65 + neck * .35
    waist, chest, upper = src_w * .5 + (hip + src_c) * .25, src_c * .5 + (src_w + src_u) * .25, src_u * .5 + (src_c + neck) * .25
    sh_side = unit(left - right, -side)
    sh_up = unit(neck - src_u - sh_side * dot(neck - src_u, sh_side), torso_up)
    sh_fwd = unit(np.cross(sh_side, sh_up), -fwd)
    upper_chest = (left + right) * .5 + sh_up * float(np.mean(dims["arm"])) * PROFILES["shoulder"][1] * PROFILES["shoulder"][3] * .35
    neck_len = np.minimum(sw * .10, np.maximum(dot(neck - upper_chest, sh_up) * .55, sw * .05))
    pelvis_up = unit(waist - hip, torso_up)
    hs = at("left_hip") - at("right_hip")
    p_side = unit(hs - pelvis_up * dot(hs, pelvis_up), -side)
    pelvis_axes = (p_side, pelvis_up, unit(np.cross(p_side, pelvis_up), -fwd))
    waist_ax = _axes_along(hip, waist, chest, pelvis_axes)
    chest_ax = _axes_along(waist, chest, upper, waist_ax)
    upper_ax = _axes_along(chest, upper, upper_chest, chest_ax)
    sh_side = np.where(dot(sh_side, upper_ax[0]) < 0, -sh_side, sh_side)
    sh_axes = (sh_side, sh_up, unit(np.cross(sh_side, sh_up), sh_fwd))
    return dict(at=at, left=left, right=right, hip=hip, neck=neck, waist=waist, chest=chest, upper=upper,
                upper_chest=upper_chest, transition=neck - sh_up * neck_len, sh_axes=sh_axes, sh_up=sh_up,
                pelvis_axes=pelvis_axes, waist_ax=waist_ax, chest_ax=chest_ax, upper_ax=upper_ax)


def _upper_rings(s, dims):
    """Waist..neck rings. Returns dict of name -> (T,8,3)."""
    sw, arm = dims["sw"], dims["arm"]
    wr = _ring(s["waist"] + s["waist_ax"][2] * sw * .012, s["waist_ax"], sw * 1.15 * .295, sw * .165, sw * .1752)
    cr = _ring(s["chest"] + s["chest_ax"][2] * sw * .02, s["chest_ax"], sw * 1.15 * .38, sw * .21, sw * .255 * .88, 1.07)
    br = _ring(s["upper"], s["upper_ax"], sw * 1.15 * .44, sw * .26, sw * .255)
    sa, uc, up = s["sh_axes"], s["upper_chest"], s["sh_up"]
    center = uc + sa[2] * (dot(s["neck"] - uc, sa[2]) - (sw * .24 - sw * .255 * .86) * .495)
    cap = arm * CAPS["shoulder"][1][0][2]
    hw = np.maximum(np.linalg.norm(s["left"] - s["right"], axis=1, keepdims=True) * .5 - cap.sum() * .30, .001)
    sr = _ring(center, sa, hw[:, 0], sw * .24, sw * .255 * .86)
    collar = (br + sr) * .5
    for corner in (0, 3, 4, 7):
        pos = corner in (0, 7)
        c, r = (s["left"], cap[0]) if pos else (s["right"], cap[1])
        d = collar[:, corner] - c
        collar[:, corner] = c + d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12) * (r * .60)
        sr[:, corner] = c + sa[0] * ((-1 if pos else 1) * r * .45) + sa[2] * ((1 if corner < 4 else -1) * r * .40) + up * r * .25
    tr = _box_ring(s["transition"], sa, sw * .12, sw * .09, sw * .09, .38)
    rise = np.maximum(np.sum((tr - sr) * up[:, None], axis=2, keepdims=True), 0.)
    bias = up[:, None] * np.maximum(rise * .35, sw * .05) + sa[2][:, None] * np.where(np.arange(8)[None, :, None] >= 4, -sw * .025, 0.)
    traps = (sr + tr) * .5 + bias * .5
    return dict(waist=wr, chest=cr, back=br, collar=collar, upper_chest=sr, traps=traps, transition=tr)


def _lower_rings(s, dims, pts_at):
    sw, hipw, thigh = dims["sw"], dims["hip"], dims["thigh"]
    pa, hip, waist = s["pelvis_axes"], s["hip"], s["waist"]
    disp_hip = max(hipw * 1.25, sw * 1.15 * .56)
    pelvis_w = max(disp_hip * 1.08, sw * .64)
    depth = max(hipw * .36, sw * .18)
    cap_r = max(thigh) * CAPS["hip"][1][0][2]
    sep = np.linalg.norm(pts_at("left_hip") - pts_at("right_hip"), axis=1, keepdims=True)
    socket = np.maximum(disp_hip * .50, sep * .50 + cap_r * .95)
    mid = hip + (waist - hip) * .38
    bottom = hip + pa[1] * (-cap_r * .50)
    junction = mid + (waist - mid) * .52

    def torso_ring(c, hw, half_depth, lat_d, erec, bevel, min_back=0.):
        """Returns (ring, back_depth); back depth never shrinks below ``min_back``."""
        front = max(half_depth * .85, min(half_depth * 1.08, half_depth * (.90 + lat_d * .08)))
        back = max(half_depth * .86, min(half_depth * 1.12, half_depth * (.92 + erec * .04)), min_back)
        return _box_ring(c, pa, hw, front, back, bevel), back

    br, bottom_back = torso_ring(bottom + pa[2] * (-pelvis_w * .015), socket * .40, depth * .65, .42, 1.08, .44)
    ext = sep * .5 + cap_r * .65
    for corner in (0, 3, 4, 7):
        off = br[:, corner] - hip
        br[:, corner] += pa[0] * (np.sign(dot(off, pa[0])) * ext - dot(off, pa[0]))
        br[:, corner] += pa[1] * (cap_r * .25 - dot(off, pa[1])[:, 0])[:, None]
    mr, _ = torso_ring(mid + pa[2] * (-pelvis_w * .025), socket, max(depth * 1.25, cap_r * 1.4), .40, 1.14, .38, bottom_back)
    jr = _box_ring(junction, pa, sw * 1.15 * .297, sw * .155, sw * .1752 * .95, .38)
    return br, mr, jr, bottom - pa[1] * cap_r * .30 - pa[2] * pelvis_w * .015


def torso_shell(points, names, *, dims=None, axes=None) -> np.ndarray:
    """(T, 113, 3) torso shell vertices: 14 rings of 8 corners plus an underside apex."""
    points = require_finite(points, names)
    if not all(n in names for n in REQUIRED):
        raise ValueError("torso shell requires pelvis, neck, hips and shoulders")
    dims = dims or body_dimensions(points, names)
    axes = stable_axes(points, names) if axes is None else axes
    s = _skeleton(points, names, dims, axes)
    up = _upper_rings(s, dims)
    pb, pm, pj, apex = _lower_rings(s, dims, s["at"])
    sw, sa = dims["sw"], s["sh_axes"]
    neck_ax = _axes_along(s["transition"], s["transition"] + (s["neck"] - s["transition"]) * .55, s["neck"], sa)
    nm = _box_ring(s["transition"] + (s["neck"] - s["transition"]) * .55, neck_ax, sw * .115, sw * .085, sw * .085, .38)
    nu = _box_ring(s["neck"], neck_ax, sw * .10, sw * .075, sw * .075, .38)
    rings = [pb, pm, pj, up["waist"], up["chest"], up["back"], up["collar"], up["upper_chest"], up["traps"],
             up["transition"], nm, nu]
    smooth = [rings[0]]
    for i, (lo, hi) in enumerate(zip(rings[:-1], rings[1:])):
        smooth.append((lo + hi) * .5)
        if i + 1 == 7:
            smooth.append(hi)
    smooth.append(rings[-1])
    return np.concatenate([*smooth, apex[:, None]], axis=1)


def upper_back_mount(points, names, radius):
    """Shaft centre tangent to the ridge where the upper chest meets the traps."""
    shell = torso_shell(points, names)
    # Posterior corners on the rings immediately below, at and above the shoulder line.
    ridge = shell[:, 7 * 8:10 * 8].reshape(len(points), 3, 8, 3)[:, :, 5:7].mean(axis=2)
    below, contact, above = ridge.transpose(1, 0, 2)
    ix = joint_index(names)
    across = points[:, ix["left_shoulder"]] - points[:, ix["right_shoulder"]]
    rear = np.cross(points[:, ix["neck"]] - points[:, ix["pelvis"]], across)
    lower = unit(np.cross(contact - below, across), rear)
    upper = unit(np.cross(above - contact, across), rear)
    return contact + radius * unit(lower + upper, lower)


def upper_back_correction(points, names, bar, radius):
    """Shortest translation from a rigid shaft to the deforming posterior shoulder surface."""
    shell = torso_shell(points, names)
    back = shell[:, 6 * 8:10 * 8].reshape(len(points), 4, 8, 3)[:, :, 5:7]
    # Project both posterior edges into the plane perpendicular to the shaft.
    axis = bar[:, None, None, 3:]
    delta = back - bar[:, None, None, :3]
    projected = delta - axis * dot(delta, axis)
    start, edge = projected[:, :-1], np.diff(projected, axis=1)
    t = np.clip(-dot(start, edge) / np.maximum(dot(edge, edge), 1e-12), 0., 1.)
    offsets = (start + t * edge).reshape(len(points), -1, 3)
    distances = np.linalg.norm(offsets, axis=-1)
    nearest = np.arange(len(points)), distances.argmin(axis=1)
    # A shaft centre on the surface is buried by its full radius.
    if np.any(distances[nearest] < 1e-12):
        raise ValueError("bar axis intersects the upper back")
    return offsets[nearest] * (1. - radius / distances[nearest])[:, None]
