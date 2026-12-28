"""Choose a consistent dumbbell grip from measured clearance over the entire clip."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.spatial.transform import Rotation, Slerp

from ..implements import DUMBBELL_HEAD_RADIUS_M, grip_rotations
from ..sampling import sample_many

from .geometry import require_finite, unit
from ..mannequin import limb_radius
from .grip import HANDLE_HALF_M, HANDLE_RADIUS_M, Handle, neutral_axes, palm_center

SIDES = ("left", "right")
# Local axial centre, half length and radius of the five rendered cylinders (metres).
PARTS = np.array([(0., HANDLE_HALF_M, HANDLE_RADIUS_M)] + [
    (sign * (HANDLE_HALF_M + inset + half), half, radius)
    for sign in (-1, 1) for inset, half, radius in ((0., .0425, .025), (.012, .034, .078))])


@dataclass(frozen=True)
class GripChoice:
    angle_deg: float
    handles: dict[str, Handle]
    arm_m: np.ndarray
    pair_m: np.ndarray
    other_body_m: np.ndarray
    cupped: bool = False  # both hands cup one head of the one weight, not a palm under each

    @property
    def margins_m(self):
        return np.minimum.reduce((self.arm_m, self.pair_m, self.other_body_m))

    @property
    def clearance_m(self):
        return float(self.margins_m.min())

    @property
    def spare_m(self):
        """Clearance from everything that moves on its own; the holding forearm always sits against the handle."""
        return float(min(self.pair_m.min(), self.other_body_m.min()))

    @property
    def arm_clearance_m(self):
        return float(self.arm_m.min())

    @property
    def plate_clearance_m(self):
        return float(self.pair_m.min())


def _body_probes(points, names):
    """Legacy seven samples per limb and trunk segment. Hands hold the grip."""
    def limb(side, a, b):
        bone = points[:, names.index(f"{side}_{b}")] - points[:, names.index(f"{side}_{a}")]
        return f"{side}_{a}", f"{side}_{b}", limb_radius(a, float(np.median(np.linalg.norm(bone, axis=1))))

    segments = [(names.index(a), names.index(b), radius) for a, b, radius in
                [limb(side, a, b) for side in SIDES for a, b in (("shoulder", "elbow"), ("elbow", "wrist"))]]
    other = [("pelvis", "spine3", .105), ("neck", "head", .085)] + [
        limb(side, a, b) for side in SIDES for a, b in (("hip", "knee"), ("knee", "ankle"))
        if f"{side}_{a}" in names and f"{side}_{b}" in names]
    segments.extend((names.index(a), names.index(b), r) for a, b, r in other if a in names and b in names)
    a, b, radii = zip(*segments)
    t = np.linspace(0, 1, 7)[None, None, :, None]
    probes = points[:, a, None] * (1 - t) + points[:, b, None] * t
    return probes.reshape(len(points), -1, 3), np.repeat(radii, 7)


def _body_gap(probes, radii, center, axis):
    """Signed distance to capped cylinders. The magnitudes fold the symmetric ends together."""
    delta = probes - center[:, None]
    axial = np.abs(np.einsum("tij,tj->ti", delta, axis))
    radial = np.sqrt(np.maximum(0., np.sum(delta**2, axis=-1) - axial**2))
    gaps = []
    for offset, half, radius in PARTS[PARTS[:, 0] >= 0]:
        side, cap = radial - radius, np.abs(axial - offset) - half
        distance = np.hypot(np.maximum(side, 0), np.maximum(cap, 0)) + np.minimum(np.maximum(side, cap), 0)
        gaps.append(distance - radii)
    return np.minimum.reduce(gaps)


def _pair_gap(left, right, x, y):
    """Conservative separation certificate for all 25 cylinder pairs, including plate edges."""
    offset, half, radius = PARTS.T
    delta = right[:, None] + offset[:, None] * y[:, None]
    delta = delta[:, None] - (left[:, None] + offset[:, None] * x[:, None])[:, :, None]
    extent = np.hypot(half, radius)
    gap = np.linalg.norm(delta, axis=-1) - extent[:, None] - extent
    # Match the legacy broad phase: use one policy for each part pair across the clip.
    near = np.where(np.broadcast_to(np.any(gap <= 0, axis=0), gap.shape))
    if near[0].size:
        frame, a, b = near
        u, v, diff = x[frame], y[frame], delta[near]
        axes = np.stack((diff, u, v, np.cross(u, v)))
        length = np.linalg.norm(axes, axis=-1)
        axes /= np.maximum(length[..., None], 1e-12)

        def support(direction, part):
            cosine = np.abs(np.sum(axes * direction, axis=-1))
            return half[part] * cosine + radius[part] * np.sqrt(np.maximum(0., 1 - cosine**2))

        distance = np.abs(np.sum(axes * diff, axis=-1)) - support(u, a) - support(v, b)
        gap[near] = np.maximum(gap[near], np.where(length > 1e-8, distance, -np.inf).max(axis=0))
    return gap.min(axis=(1, 2))


def measure_grip(points, names, angle_deg: float, sides=SIDES) -> GripChoice:
    """Apply the same anatomical angle to each observed arm. Zero is a neutral grip."""
    points = require_finite(points, names)
    if not len(points) or not np.isfinite(angle_deg):
        raise ValueError("invalid grip track or angle")

    def joint(side, name):
        return points[:, names.index(f"{side}_{name}")]

    angle = np.deg2rad(angle_deg)
    if not sides or set(sides) - set(SIDES) or len(sides) != len(set(sides)):
        raise ValueError("invalid acting side")
    handles = {}
    for side, sign in zip(SIDES, (1, -1)):
        if side not in sides:
            continue
        arm = unit(joint(side, "wrist") - joint(side, "elbow"), np.zeros(3))
        if np.any(np.linalg.norm(arm, axis=-1) < .5):
            raise ValueError("unresolved grip orientation")
        neutral = neutral_axes(points, names, side)
        axis = unit(np.cos(angle) * neutral + sign * np.sin(angle) * np.cross(arm, neutral), np.zeros(3))
        center = palm_center(points, names, side)
        half = axis * HANDLE_HALF_M
        handles[side] = Handle(center - half, center + half, center)
    return _clearance(points, names, angle_deg, handles)


def _clearance(points, names, angle_deg, handles):
    probes, radii = _body_probes(points, names)
    axes = [(h.end - h.start) / (2 * HANDLE_HALF_M) for h in handles.values()]
    gaps = [_body_gap(probes, radii, h.center, axis) for h, axis in zip(handles.values(), axes)]
    pair = (_pair_gap(handles["left"].center, handles["right"].center, *axes)
            if len(handles) == 2 else np.full(len(points), np.inf))
    clearance = np.minimum.reduce(gaps)
    arm_count = 4 * 7
    return GripChoice(angle_deg, handles, clearance[:, :arm_count].min(axis=1), pair,
                      clearance[:, arm_count:].min(axis=1, initial=np.inf))


SHARED = "both"


# Two ways both hands hold one weight. A palm under each head puts the palms a head spacing apart; hands closer
# than one head is wide cannot be doing that, so they cup one head together and the rest hangs below them.
CUPPED_MAX_M = 2 * DUMBBELL_HEAD_RADIUS_M
CUPPED_MIN_M = .11      # two forearms either side of the handle
HAND_HALF_WIDTH_M, HAND_HALF_DEPTH_M = .021, .008   # the drawn hand
CUP_AT_M = HANDLE_HALF_M + .012 - HAND_HALF_DEPTH_M    # palms along the handle from the middle: flat on the held plate
PALM_ASIDE_M = HANDLE_RADIUS_M + HAND_HALF_WIDTH_M      # palms from the handle's axis: either side, touching it
PALM_RISE = np.radians(30.)        # hands angled up to that plate, the wrists below it
MAX_WRIST_BEND = np.radians(85.)
MIN_LATERAL_IN_VIEW = .35          # share of the body's left-right axis the camera must see to measure a spacing
MAX_TILT_DEG, TILT_STEP_DEG = 75, 5


def seen_hand_gap(wrists, shoulders, confidence, shoulder_width: float, lateral_in_view: float) -> float | None:
    """Metres between the wrists sideways, from the detections: their gap along the seen shoulder line, as a share of
    it. ``wrists``, ``shoulders``: (T,2,2) left and right image points; ``confidence``: (T,) lowest of the four.
    None where the camera looked too nearly along the shoulders or too little was detected."""
    across = shoulders[:, 1] - shoulders[:, 0]
    square = np.sum(across * across, axis=1)
    good = (confidence >= .5) & np.isfinite(square) & (square > 1e-12) & np.isfinite(wrists).all((1, 2))
    if lateral_in_view < MIN_LATERAL_IN_VIEW or good.sum() < max(3, .25 * len(good)):
        return None
    share = np.sum((wrists[good, 1] - wrists[good, 0]) * across[good], axis=1) / square[good]
    return float(np.median(np.abs(share)) * shoulder_width)


def cupped_gap(seen: float | None) -> float | None:
    """The spacing of hands cupping one head, or None where the evidence says a palm is under each (or nothing)."""
    return None if seen is None or seen >= CUPPED_MAX_M else max(seen, CUPPED_MIN_M)


def cup_pose(points, names) -> tuple[np.ndarray, np.ndarray]:
    """``(centre, axis)`` (T,3) of a weight hanging from two hands cupped under its upper head, ``axis`` towards
    that head. It hangs plumb, and swings aside only as far as the arms and body require, one way for the clip."""
    points = require_finite(points, names)
    palms = [palm_center(points, names, side) for side in SIDES]
    middle = (palms[0] + palms[1]) * .5
    across = unit((palms[1] - palms[0]) * [1., 0., 1.], np.array([1., 0., 0.]))
    aside = np.cross(np.broadcast_to([0., 1., 0.], across.shape), across)
    probes, radii = _body_probes(points, names)
    tilts = np.radians(np.arange(0, MAX_TILT_DEG + 1, TILT_STEP_DEG))

    def pose(tilt, sign):
        axis = np.cos(tilt)[:, None] * [0., 1., 0.] - sign * np.sin(tilt)[:, None] * aside
        return middle - CUP_AT_M * axis, axis

    def needed(sign):
        gaps = np.stack([_body_gap(probes, radii, *pose(np.full(len(points), t), sign)).min(axis=1) for t in tilts])
        clear = gaps >= 0.
        best = np.where(clear.any(axis=0), clear.argmax(axis=0), gaps.argmax(axis=0))
        return float(-np.minimum(gaps[best, np.arange(len(points))], 0.).sum()), float(tilts[best].mean()), sign, tilts[best]

    _, _, sign, tilt = min((needed(sign) for sign in (1., -1.)), key=lambda row: row[:2])
    window = min(5, len(points))
    tilt = gaussian_filter1d(maximum_filter1d(tilt, window, mode="wrap"), window / 3, mode="wrap")
    return pose(tilt, sign)


def cup_palms(points, names) -> np.ndarray:
    """Both wrists bent so the palms sit under the held head, side by side with the handle between them: each hand
    rises to the plate, square to the line between the wrists, pointing the way the forearms mostly lean."""
    points = require_finite(points, names)
    up = np.broadcast_to([0., 1., 0.], (len(points), 3))     # the weight hangs plumb
    at = lambda name: points[:, names.index(name)]
    across = unit((at("right_wrist") - at("left_wrist")) * [1., 0., 1.], np.array([1., 0., 0.]))
    way = np.cross(up, across)
    way = way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9)
    forearms = {side: unit(at(f"{side}_wrist") - at(f"{side}_elbow"), np.array([0., 1., 0.])) for side in SIDES}
    if sum(float(np.sum(forearm * way)) for forearm in forearms.values()) < 0:
        way = -way
    gap = np.linalg.norm((at("right_wrist") - at("left_wrist")) * [1., 0., 1.], axis=1)
    out = points.copy()
    for side, forearm in forearms.items():
        wrist, hand = names.index(f"{side}_wrist"), names.index(f"{side}_hand")
        length = np.linalg.norm(points[:, hand] - points[:, wrist], axis=1, keepdims=True)
        reach = np.linalg.norm(palm_center(points, names, side) - points[:, wrist], axis=1)
        inward = np.clip((gap / 2 - PALM_ASIDE_M) / np.maximum(reach, 1e-9), -.8, .8)[:, None]   # turned in to the handle
        aim = np.sqrt(1. - inward ** 2) * way + inward * (across if side == "left" else -across)
        aim = np.cos(PALM_RISE) * aim + np.sin(PALM_RISE) * up
        cosine = np.clip(np.sum(forearm * aim, axis=1), -1., 1.)
        bend = np.arccos(cosine)
        aside = aim - forearm * cosine[:, None]
        aside = aside / np.maximum(np.linalg.norm(aside, axis=1, keepdims=True), 1e-9)
        turn = np.minimum(bend, MAX_WRIST_BEND)[:, None]
        out[:, hand] = points[:, wrist] + length * (np.cos(turn) * forearm + np.sin(turn) * aside)
    return out


def shared_grip(points, names, apart: float | None = None) -> GripChoice:
    """One weight held by both hands. ``apart`` (``cupped_gap``): both cup one head. None: a palm under each head,
    the handle along the line joining them. Two forearms do not fit on one handle."""
    points = require_finite(points, names)
    if apart is not None:
        center, axis = cup_pose(points, names)
        half = axis * HANDLE_HALF_M
        return replace(_clearance(points, names, 0., {SHARED: Handle(center - half, center + half, center)}),
                       cupped=True)
    left, right = (palm_center(points, names, side) for side in SIDES)
    across = unit(right - left, np.array([0., 0., 1.]))
    reach = sum(unit(palm - points[:, names.index(f"{side}_elbow")], np.array([0., 1., 0.]))
                for side, palm in zip(SIDES, (left, right)))
    beyond = unit(reach - np.sum(reach * across, axis=1, keepdims=True) * across, np.array([0., 1., 0.]))
    half = across * HANDLE_HALF_M
    center = (left + right) * .5 + beyond * DUMBBELL_HEAD_RADIUS_M
    return _clearance(points, names, 0., {SHARED: Handle(center - half, center + half, center)})


SPARE_M = .006         # room for the interpolation between stored frames
# Both palm-turned grips put a symmetric handle across the forearm, so they share one angle.
STATED_GRIPS = {"neutral": 0., "pronated": 90., "supinated": 90.}


def select_grip(points, names, sides=SIDES, stated: str | None = None,
                apart: float | None = None) -> GripChoice:
    """The grip nearest the intended one that keeps the weight clear, the same for every frame and hand."""
    if tuple(sides) == (SHARED,):
        return shared_grip(points, names, apart)
    # The approved definition decides, else the unstrained palm-in grip; turn only as far as clearance needs.
    target = STATED_GRIPS[stated or "neutral"]
    choices = []
    for angle in sorted(range(-85, 91, 5), key=lambda a: min(abs(a - target), 180 - abs(a - target))):
        choices.append(measure_grip(points, names, angle, sides))
        if choices[-1].clearance_m >= 0.0 and choices[-1].spare_m >= SPARE_M:
            return choices[-1]
    return next((g for g in choices if g.clearance_m >= 0.0), max(choices, key=lambda g: g.clearance_m))


def sample_grip(grip, points, names, positions, loop):
    """Match the production object's linear translations and shortest-arc quaternion SLERP."""
    handles = {}
    for side, handle in grip.handles.items():
        quats = grip_rotations(handle.end - handle.start)
        if loop:
            quats = np.vstack((quats, quats[0]))
        rotations = Slerp(np.arange(len(quats)), Rotation.from_quat(quats))(positions)
        half = rotations.apply([HANDLE_HALF_M, 0., 0.])
        center = sample_many(handle.center, positions, loop, "linear")
        handles[side] = Handle(center - half, center + half, center, handle.radius)
    return replace(_clearance(points, names, grip.angle_deg, handles), cupped=grip.cupped)
