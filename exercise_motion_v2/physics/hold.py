"""Move the arms so a rigid bar or attachment keeps one hand spacing and stays outside the body.

The source gives the hand path; depth error puts it inside the legs or lets the hands drift apart. Both arms
are re-solved (same bone lengths, same elbow side) toward the nearest hand path a real bar could follow.
Clearance is measured by the same probes as the equipment gate, which still decides acceptance.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

from ..contacts import two_bone
from ..implements import DUMBBELL_HEAD_M
from .grip import palm_center
from .grip_held import HeldChoice, obstacle_gaps, select_held
from .grip_selection import cup_palms, measure_grip, select_grip, shared_grip

CLEARANCE_M = .006          # spare room for the interpolation between stored frames
# Declared resting place -> (bar ahead of the shoulder line, elbow direction ahead and up), in the trunk's frame.
# The bar starts just inside the trunk and the clearance search below seats it on the surface.
RESTS = {"upper_back": (-.07, (-.4, -1.)), "front_rack": (.08, (1., -.3))}
GRIP_OUTSIDE_SHOULDER_M = .08
MAX_PUSH_M, PUSH_STEP_M = .20, .004
SMOOTH_SECONDS = .1
PASSES = 3                  # the palm turns with the forearm, so reach is solved iteratively
MAX_ELBOW_CHANGE = np.radians(20.)  # the source-articulation allowance


def _turn(v, a, b):
    """``v`` rotated by the shortest rotation taking unit vectors ``a`` onto ``b``."""
    axis, cosine = np.cross(a, b), np.sum(a * b, axis=1, keepdims=True)
    return v * cosine + np.cross(axis, v) + axis * np.sum(axis * v, axis=1, keepdims=True) / np.maximum(1 + cosine, 1e-9)


def solve_arm(points, names, side, wrist_target, elbow_toward=None) -> None:
    """Two-bone reach from the fixed shoulder; the elbow turns with the reach line, so it keeps its side."""
    shoulder, elbow, wrist, hand = (names.index(f"{side}_{part}") for part in ("shoulder", "elbow", "wrist", "hand"))
    s, e, w = points[:, shoulder], points[:, elbow], points[:, wrist]
    upper = np.linalg.norm(e - s, axis=1, keepdims=True)
    fore = np.linalg.norm(w - e, axis=1, keepdims=True)
    reach = np.linalg.norm(wrist_target - s, axis=1, keepdims=True)
    u = (wrist_target - s) / np.maximum(reach, 1e-9)
    distance = np.clip(reach, np.abs(upper - fore) + 1e-4, upper + fore - 1e-6)
    was = (w - s) / np.maximum(np.linalg.norm(w - s, axis=1, keepdims=True), 1e-9)
    # Projecting the old elbow onto the new line would flip it whenever that line passes near the elbow.
    bend = _turn((e - s) - np.sum((e - s) * was, axis=1, keepdims=True) * was, was, u)
    if elbow_toward is not None:
        bend = elbow_toward - np.sum(elbow_toward * u, axis=1, keepdims=True) * u
    away = np.array([0., 0., -1. if side == "left" else 1.])
    bend = np.where(np.linalg.norm(bend, axis=1, keepdims=True) > 1e-6, bend,
                    away - np.sum(away * u, axis=1, keepdims=True) * u)
    bend /= np.linalg.norm(bend, axis=1, keepdims=True)
    new_wrist = s + distance * u
    new_elbow = two_bone(s, new_wrist, bend, upper, fore)
    # The hand keeps its angle to the forearm.
    a, b = (w - e) / fore, (new_wrist - new_elbow) / fore
    turned = _turn(points[:, hand] - w, a, b)
    points[:, elbow], points[:, wrist], points[:, hand] = new_elbow, new_wrist, new_wrist + turned


def _reach(points, names, targets, elbows=None) -> np.ndarray:
    out = points.copy()
    for _ in range(PASSES):
        for side in ("left", "right"):
            wrist = out[:, names.index(f"{side}_wrist")]
            solve_arm(out, names, side, wrist + targets[side] - palm_center(out, names, side),
                      elbows[side] if isinstance(elbows, dict) else elbows)
    return out


def _elbow_angle(points, names, side) -> np.ndarray:
    s, e, w = (points[:, names.index(f"{side}_{part}")] for part in ("shoulder", "elbow", "wrist"))
    a, b = e - s, w - e
    cosine = np.sum(a * b, axis=1) / np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-9)
    return np.arccos(np.clip(cosine, -1., 1.))


def hold_rings(points: np.ndarray, names) -> np.ndarray:
    """Hanging support: when the body travels more than the hands, the hands hold the rings still.

    Only where the observed arms can follow. If still hands would change an elbow beyond the source
    articulation allowance, the observation contradicts them (rings swing, or the body's travel is misplaced)
    and pinning would fold the arms into the body.
    """
    names = tuple(names)
    palms = {side: palm_center(points, names, side) for side in ("left", "right")}
    chest = np.linalg.norm(np.ptp(points[:, names.index("spine3")], axis=0))
    if max(np.linalg.norm(np.ptp(p, axis=0)) for p in palms.values()) >= chest:
        return points
    held = _reach(points, names, {s: np.broadcast_to(np.median(p, axis=0), p.shape) for s, p in palms.items()})
    changed = max(np.percentile(np.abs(_elbow_angle(held, names, s) - _elbow_angle(points, names, s)), 95)
                  for s in palms)
    return held if changed <= MAX_ELBOW_CHANGE else points


def place_at(points, names, middle, across, half, elbows=None) -> np.ndarray:
    return _reach(points, names, {"left": middle - across * half, "right": middle + across * half}, elbows)


def _resting(points, names, rest):
    """Bar middle, hand direction, smallest half spacing and elbow direction for a bar resting on the trunk."""
    ahead, (elbow_ahead, elbow_up) = RESTS[rest]
    left, right = (points[:, names.index(f"{side}_shoulder")] for side in ("left", "right"))
    front = body_normals(points, names)[:, 0]
    across = right - left
    width = np.linalg.norm(across, axis=1, keepdims=True)
    up = points[:, names.index("neck")] - points[:, names.index("pelvis")]
    up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-9)
    half = .5 * float(np.median(width)) + GRIP_OUTSIDE_SHOULDER_M
    return .5 * (left + right) + front * ahead, across / width, half, front * elbow_ahead + up * elbow_up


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
    shoulders = .5 * (points[:, names.index("left_shoulder")] + points[:, names.index("right_shoulder")])
    up = points[:, names.index("neck")] - points[:, names.index("pelvis")]
    up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-9)
    ahead = np.cross(up, points[:, names.index("right_hip")] - points[:, names.index("left_hip")])
    ahead /= np.maximum(np.linalg.norm(ahead, axis=1, keepdims=True), 1e-9)
    offset = centre - shoulders
    # Which side the bar is on is told by the frames where it is closest to the body; far from it (pressed overhead,
    # it is often a little behind the shoulders) says nothing about the side it passes the head on.
    near = gaps.min(axis=1) <= np.percentile(gaps.min(axis=1), 25)
    if np.median(np.sum(offset * ahead, axis=1)[near]) < 0 and np.median(np.sum(offset * up, axis=1)[near]) > -.2:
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


CLASPED_HALF_M = .04               # half the distance between two fists stacked on one handle


def hold_bar(points: np.ndarray, names, fps: float, *, loop: bool, kind: str = "BARBELL",
                   anchor: tuple = (), rest: str | None = None, clasped: bool = False,
                   clearance: float = CLEARANCE_M) -> np.ndarray:
    """Joints whose palms keep the clip's median spacing with the implement pushed just clear of the body.

    A declared ``rest`` place overrides the observed hand path: depth error cannot put a racked bar elsewhere.
    """
    names = tuple(names)
    if kind == "CABLE" and "bar" not in select_held(points, names, kind, *anchor).handles:
        return points  # two independent cables impose no spacing
    left, right = (palm_center(points, names, side) for side in ("left", "right"))
    half = .5 * float(np.median(np.linalg.norm(right - left, axis=1)))
    across = (right - left) / np.linalg.norm(right - left, axis=1, keepdims=True)
    if clasped:  # both fists on one handle
        half = CLASPED_HALF_M
    centre = .5 * (left + right)
    elbows = None
    if rest:
        centre, across, narrowest, elbows = _resting(points, names, rest)
        half = max(half, narrowest)
    base = select_held(place_at(points, names, centre, across, half, elbows), names, kind, *anchor)
    direction = separating_direction(points, names, base, centre, fps, loop=loop)

    def place(push):
        return place_at(points, names, centre + push[:, None] * direction, across, half, elbows)

    push = np.full(len(points), np.nan)
    for step in np.arange(0., MAX_PUSH_M + PUSH_STEP_M, PUSH_STEP_M):
        clear = select_held(place(np.full(len(points), step)), names, kind, *anchor).margins_m >= clearance
        push = np.where(np.isnan(push) & clear, step, push)
        if not np.isnan(push).any():
            break
    push = np.nan_to_num(push)  # no clear position: leave that frame for the gate to reject
    window, mode = max(1, int(round(SMOOTH_SECONDS * fps))), "wrap" if loop else "nearest"
    push = gaussian_filter1d(maximum_filter1d(push, 4 * window + 1, mode=mode), window, mode=mode)
    return place(push)


def _elbows_in(points, names) -> dict:
    """Where each elbow aims with the hands together: square to the shoulder line and to the way the arm reaches,
    so it is not sent out, and to the side the arms mostly bend to, one way for both and the whole clip."""
    at = lambda name: points[:, names.index(name)]
    out = at("right_shoulder") - at("left_shoulder")
    out = out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)
    hands = .5 * (at("left_wrist") + at("right_wrist"))
    pole, bent = {}, 0.
    for side in ("left", "right"):
        reach = hands - at(f"{side}_shoulder")
        normal = np.cross(out, reach - out * np.sum(reach * out, axis=1, keepdims=True))
        pole[side] = normal / np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-9)
        bent += float(np.sum((at(f"{side}_elbow") - at(f"{side}_shoulder")) * pole[side]))
    return {side: way if bent >= 0 else -way for side, way in pole.items()}


def cup_hands(points: np.ndarray, names, apart: float, bend: np.ndarray) -> np.ndarray:
    """Both arms re-solved to hands ``apart`` with each elbow bent ``bend`` (T,) radians, as the footage shows them,
    and not sent out: arms rebuilt spread that the footage shows together had their depth, and so their bend, guessed
    wrong. Each arm keeps the way it reaches from between the shoulders to between the hands."""
    names = tuple(names)
    at = lambda name: points[:, names.index(name)]
    pole = _elbows_in(points, names)
    across = at("right_shoulder") - at("left_shoulder")
    width = np.linalg.norm(across, axis=1, keepdims=True)
    across = across / np.maximum(width, 1e-9)
    reach = .5 * (at("left_wrist") + at("right_wrist") - at("left_shoulder") - at("right_shoulder"))
    reach = reach - across * np.sum(reach * across, axis=1, keepdims=True)
    reach = reach / np.maximum(np.linalg.norm(reach, axis=1, keepdims=True), 1e-9)
    out = points.copy()
    for side, sign in (("left", 1.), ("right", -1.)):
        upper = np.linalg.norm(at(f"{side}_elbow") - at(f"{side}_shoulder"), axis=1, keepdims=True)
        fore = np.linalg.norm(at(f"{side}_wrist") - at(f"{side}_elbow"), axis=1, keepdims=True)
        length = np.sqrt(upper ** 2 + fore ** 2 + 2 * upper * fore * np.cos(bend)[:, None])
        inward = (width - apart) / 2
        ahead = np.sqrt(np.maximum(length ** 2 - inward ** 2, 0.))
        solve_arm(out, names, side, at(f"{side}_shoulder") + reach * ahead + sign * across * inward, pole[side])
    return out


def hold_weight(points: np.ndarray, names, fps: float, *, loop: bool, apart: float | None = None) -> np.ndarray:
    """Both hands on one free weight, a palm under each head or (``apart``) both cupping one, with the weight pushed
    just clear of the body."""
    names = tuple(names)
    left, right = (palm_center(points, names, side) for side in ("left", "right"))
    across = (right - left) / np.maximum(np.linalg.norm(right - left, axis=1, keepdims=True), 1e-9)
    centre, half, elbows = .5 * (left + right), DUMBBELL_HEAD_M, None
    if apart is not None:
        half, elbows = apart / 2, _elbows_in(points, names)

    def held(points):
        return points if apart is None else cup_palms(points, names)

    def place(push):
        return held(place_at(points, names, centre + push[:, None] * direction, across, half, elbows))

    base = shared_grip(held(place_at(points, names, centre, across, half, elbows)), names, apart)
    direction = separating_direction(points, names, HeldChoice("DUMBBELL", base.handles, base.margins_m),
                                     centre, fps, loop=loop)
    push = np.full(len(points), np.nan)
    for step in np.arange(0., MAX_PUSH_M + PUSH_STEP_M, PUSH_STEP_M):
        clear = shared_grip(place(np.full(len(points), step)), names, apart).other_body_m >= CLEARANCE_M
        push = np.where(np.isnan(push) & clear, step, push)
        if not np.isnan(push).any():
            break
    push = np.nan_to_num(push)  # no clear position: leave that frame for the gate to reject
    window, mode = max(1, int(round(SMOOTH_SECONDS * fps))), "wrap" if loop else "nearest"
    return place(gaussian_filter1d(maximum_filter1d(push, 4 * window + 1, mode=mode), window, mode=mode))


def straighten_wrists(points: np.ndarray, names, grip: str | None = None) -> np.ndarray:
    """Unbend both wrists just far enough that neither weight passes into an arm or the body.

    No detector sees the hand, so its bend is the least observed angle of the arm. One share serves the whole
    clip and both sides, which keeps the grip steady and mirrored arms mirrored.
    """
    names = tuple(names)

    def bent(share):
        out = np.array(points)
        for side in ("left", "right"):
            elbow, wrist, hand = (names.index(f"{side}_{part}") for part in ("elbow", "wrist", "hand"))
            forearm = out[:, wrist] - out[:, elbow]
            forearm /= np.maximum(np.linalg.norm(forearm, axis=1, keepdims=True), 1e-9)
            offset = out[:, hand] - out[:, wrist]
            length = np.linalg.norm(offset, axis=1, keepdims=True)
            aim = (1 - share) * forearm + share * offset / np.maximum(length, 1e-9)
            out[:, hand] = out[:, wrist] + length * aim / np.maximum(np.linalg.norm(aim, axis=1, keepdims=True), 1e-9)
        return out

    def clear(joints):
        return select_grip(joints, names, stated=grip).clearance_m >= 0.0

    if clear(points) or not clear(bent(0.0)):  # nothing to gain, or the wrist is not the cause
        return points
    low, high = 0.0, 1.0
    for _ in range(PASSES):
        middle = (low + high) / 2
        low, high = (middle, high) if clear(bent(middle)) else (low, middle)
    return bent(low)


def _wrists_clear(points, names) -> bool:
    """True when turning the wrists alone keeps the weights off each other and the body."""
    return any(turned.plate_clearance_m >= CLEARANCE_M and turned.clearance_m >= 0.0
               for turned in (measure_grip(points, names, angle) for angle in range(-85, 91, 5)))


def separate_dumbbells(points: np.ndarray, names, fps: float, *, loop: bool,
                       grip: str | None = None) -> np.ndarray:
    """Move two dumbbells apart where they would pass through each other; depth error brings the hands together."""
    names = tuple(names)
    points = straighten_wrists(points, names, grip)
    push = np.zeros(len(points))
    out = points
    for _ in range(PASSES):
        chosen = select_grip(out, names, stated=grip)
        short = np.maximum(CLEARANCE_M - chosen.pair_m, 0.)
        if not short.any() or _wrists_clear(out, names):
            break
        push += short
        window, mode = max(1, int(round(SMOOTH_SECONDS * fps))), "wrap" if loop else "nearest"
        spread = gaussian_filter1d(maximum_filter1d(push, 4 * window + 1, mode=mode), window, mode=mode)
        palms = {side: palm_center(points, names, side) for side in ("left", "right")}
        apart = palms["right"] - palms["left"]
        apart /= np.maximum(np.linalg.norm(apart, axis=1, keepdims=True), 1e-9)
        out = _reach(points, names, {"left": palms["left"] - apart * spread[:, None] / 2,
                                     "right": palms["right"] + apart * spread[:, None] / 2})
    return out
