"""Choose a consistent dumbbell grip from measured clearance over the entire clip."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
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


def shared_grip(points, names) -> GripChoice:
    """One weight cradled by both hands: a palm under each head, the handle along the line joining them.

    The detector has no object, so the hold is assumed: two forearms do not fit on one handle.
    """
    points = require_finite(points, names)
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


def select_grip(points, names, sides=SIDES, stated: str | None = None) -> GripChoice:
    """The grip nearest the intended one that keeps the weight clear, the same for every frame and hand."""
    if tuple(sides) == (SHARED,):
        return shared_grip(points, names)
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
    return _clearance(points, names, grip.angle_deg, handles)
