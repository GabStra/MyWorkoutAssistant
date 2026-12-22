"""Move the arms so a rigid bar or attachment keeps one hand spacing and stays outside the body.

The source gives the hand path; depth error puts it inside the legs or lets the hands drift apart. Both arms
are re-solved (same bone lengths, same elbow side) toward the nearest hand path a real bar could follow.
Clearance is measured by the same probes as the equipment gate, which still decides acceptance.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

from .grip import palm_center
from .grip_held import obstacle_gaps, select_held

CLEARANCE_M = .006          # spare room for the interpolation between stored frames
MAX_PUSH_M, PUSH_STEP_M = .20, .004
SMOOTH_SECONDS = .1
PASSES = 3                  # the palm turns with the forearm, so reach is solved iteratively


def solve_arm(points, names, side, wrist_target) -> None:
    """Two-bone reach from the fixed shoulder; the elbow stays on its current side."""
    shoulder, elbow, wrist, hand = (names.index(f"{side}_{part}") for part in ("shoulder", "elbow", "wrist", "hand"))
    s, e, w = points[:, shoulder], points[:, elbow], points[:, wrist]
    upper = np.linalg.norm(e - s, axis=1, keepdims=True)
    fore = np.linalg.norm(w - e, axis=1, keepdims=True)
    reach = np.linalg.norm(wrist_target - s, axis=1, keepdims=True)
    u = (wrist_target - s) / np.maximum(reach, 1e-9)
    distance = np.clip(reach, np.abs(upper - fore) + 1e-4, upper + fore - 1e-6)
    bend = (e - s) - np.sum((e - s) * u, axis=1, keepdims=True) * u
    away = np.array([0., 0., -1. if side == "left" else 1.])
    bend = np.where(np.linalg.norm(bend, axis=1, keepdims=True) > 1e-6, bend,
                    away - np.sum(away * u, axis=1, keepdims=True) * u)
    bend /= np.linalg.norm(bend, axis=1, keepdims=True)
    along = (upper ** 2 - fore ** 2 + distance ** 2) / (2 * distance)
    new_elbow = s + along * u + np.sqrt(np.maximum(upper ** 2 - along ** 2, 0.)) * bend
    new_wrist = s + distance * u
    # The hand keeps its angle to the forearm.
    a, b = (w - e) / fore, (new_wrist - new_elbow) / fore
    axis, cosine = np.cross(a, b), np.sum(a * b, axis=1, keepdims=True)
    offset = points[:, hand] - w
    turned = offset * cosine + np.cross(axis, offset) + axis * np.sum(axis * offset, axis=1, keepdims=True) / (1 + cosine)
    points[:, elbow], points[:, wrist], points[:, hand] = new_elbow, new_wrist, new_wrist + turned


def _reach(points, names, targets) -> np.ndarray:
    out = points.copy()
    for _ in range(PASSES):
        for side in ("left", "right"):
            wrist = out[:, names.index(f"{side}_wrist")]
            solve_arm(out, names, side, wrist + targets[side] - palm_center(out, names, side))
    return out


def hold_rings(points: np.ndarray, names) -> np.ndarray:
    """Hanging support: when the body travels more than the hands, the hands hold the rings still."""
    names = tuple(names)
    palms = {side: palm_center(points, names, side) for side in ("left", "right")}
    chest = np.linalg.norm(np.ptp(points[:, names.index("spine3")], axis=0))
    if max(np.linalg.norm(np.ptp(p, axis=0)) for p in palms.values()) >= chest:
        return points
    return _reach(points, names, {s: np.broadcast_to(np.median(p, axis=0), p.shape) for s, p in palms.items()})


def place_at(points, names, middle, across, half) -> np.ndarray:
    return _reach(points, names, {"left": middle - across * half, "right": middle + across * half})


def body_normals(points, names) -> np.ndarray:
    """(T, S, 3) anterior normal of each obstacle segment, in ``obstacle_gaps`` order."""
    def joint(name):
        return points[:, names.index(name)]

    lateral = joint("right_hip") - joint("left_hip")
    ups = [joint("spine3") - joint("pelvis"), joint("head") - joint("neck")]
    ups += [joint(f"{side}_{a}") - joint(f"{side}_{b}") for side in ("left", "right")
            for a, b in (("hip", "knee"), ("knee", "ankle"))]
    normals = np.stack([np.cross(up, lateral) for up in ups], axis=1)
    return normals / np.maximum(np.linalg.norm(normals, axis=2, keepdims=True), 1e-9)


def separating_direction(points, names, choice, centre, fps: float, *, loop: bool) -> np.ndarray:
    """(T, 3) way out of the body: the surface normal of the segment the implement is deepest in.

    A bar is in front of the body unless it rests on the upper back (behind the chest, at shoulder height).
    Normals follow the body, so a lying trunk is left upwards and standing legs are left forwards.
    """
    gaps = obstacle_gaps(points, names, choice.handles, choice.kind == "BARBELL")
    normals = body_normals(points, names)
    chest = points[:, names.index("spine3")]
    up = chest - points[:, names.index("pelvis")]
    up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-9)
    offset = centre - chest
    if np.median(np.sum(offset * normals[:, 0], axis=1)) < 0 and np.median(np.sum(offset * up, axis=1)) > -.05:
        normals = -normals
    deepest = gaps.argmin(axis=1)
    direction = normals[np.arange(len(points)), deepest]
    inside = np.flatnonzero(gaps.min(axis=1) < CLEARANCE_M)
    if not len(inside):
        return direction
    frames = np.arange(len(points))
    direction = direction[inside[np.abs(inside[None, :] - frames[:, None]).argmin(axis=1)]]
    direction = gaussian_filter1d(direction, max(1., SMOOTH_SECONDS * fps), axis=0, mode="wrap" if loop else "nearest")
    return direction / np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-9)


def hold_bar(points: np.ndarray, names, fps: float, *, loop: bool, kind: str = "BARBELL",
                   anchor: tuple = ()) -> np.ndarray:
    """Joints whose palms keep the clip's median spacing with the implement pushed just clear of the body."""
    names = tuple(names)
    if kind == "CABLE" and "bar" not in select_held(points, names, kind, *anchor).handles:
        return points  # two independent cables impose no spacing
    left, right = (palm_center(points, names, side) for side in ("left", "right"))
    half = .5 * float(np.median(np.linalg.norm(right - left, axis=1)))
    across = (right - left) / np.linalg.norm(right - left, axis=1, keepdims=True)
    centre = .5 * (left + right)
    base = select_held(place_at(points, names, centre, across, half), names, kind, *anchor)
    direction = separating_direction(points, names, base, centre, fps, loop=loop)

    def place(push):
        return place_at(points, names, centre + push[:, None] * direction, across, half)

    push = np.full(len(points), np.nan)
    for step in np.arange(0., MAX_PUSH_M + PUSH_STEP_M, PUSH_STEP_M):
        clear = select_held(place(np.full(len(points), step)), names, kind, *anchor).margins_m >= CLEARANCE_M
        push = np.where(np.isnan(push) & clear, step, push)
        if not np.isnan(push).any():
            break
    push = np.nan_to_num(push)  # no clear position: leave that frame for the gate to reject
    window, mode = max(1, int(round(SMOOTH_SECONDS * fps))), "wrap" if loop else "nearest"
    push = gaussian_filter1d(maximum_filter1d(push, 4 * window + 1, mode=mode), window, mode=mode)
    return place(push)
