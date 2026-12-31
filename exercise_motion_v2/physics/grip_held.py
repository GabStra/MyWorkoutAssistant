"""Barbell, cable and ring implements held by the hands: geometry per frame and clearance from the body.

One implement is chosen for the whole clip from the palm tracks. A bar joins both palms, a cable adds a
stationary anchor, rings hang from anchors above. Arms hold the implement, so only the trunk, head and
legs are obstacles. Nothing here knows exercise names.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..implements import BAR_RADIUS_M, HANDLE_HALF_M, HANDLE_RADIUS_M
from ..sampling import sample_many, sample_playback
from .dense import OFFSETS, SUBDIVISIONS, sample_positions
from .gates import DEFAULT_SPACING_TOLERANCE_M, RigidPair
from .geometry import require_finite, unit
from .grip import Handle, grip_axis, palm_center, segment_distance
from .grip_selection import _body_probes
from .support import PENETRATION_LIMIT_M

ARM_PROBES = 4 * 7                 # upper arm and forearm samples lead the probe list
HEAD_SEGMENT = 1                   # among the probes after the arms: trunk, head, then the legs
SHARED_GRIP_M = .25                # palms closer than this share one cable attachment
ATTACHMENT_MAX_M = .70             # longest one-piece cable bar
ATTACHMENT_DRIFT_M = .10           # spacing spread a rigid attachment can show through reconstruction noise
ANCHOR_REACH_M, ANCHOR_RISE_M = .65, .55
LEVEL_TRAVEL_M = .15               # hand height range that reveals a high or low pulley
RING_ANCHOR_RISE_M = 1.2
CABLE_RADIUS_M = .006
REACH_STEP_M = .05
UP = np.array([0., 1., 0.])


@dataclass(frozen=True)
class HeldHandle(Handle):
    anchor: np.ndarray | None = None   # (3,) stationary cable or strap origin


@dataclass(frozen=True)
class HeldChoice:
    """Same reading surface as ``GripChoice`` so reports and export treat every implement alike."""
    kind: str
    handles: dict[str, HeldHandle]
    margins_m: np.ndarray
    angle_deg: float = 0.0

    @property
    def clearance_m(self) -> float:
        return float(self.margins_m.min())


def bar_spacing(points: np.ndarray, names) -> RigidPair:
    """A rigid bar fixes the hand spacing at the clip's median."""
    left, right = (palm_center(points, names, side) for side in ("left", "right"))
    return RigidPair(float(np.median(np.linalg.norm(right - left, axis=1))), DEFAULT_SPACING_TOLERANCE_M)


def _handle(center, axis, half, radius, anchor=None) -> HeldHandle:
    offset = unit(axis, np.array([1., 0., 0.])) * half
    return HeldHandle(center - offset, center + offset, center, radius, anchor)


def _clearance(points, names, handles, resting: bool) -> np.ndarray:
    """(T,) smallest signed gap of shafts and cables to the body. A resting bar may compress the trunk."""
    probes, radii = _body_probes(points, names)
    probes, radii = probes[:, ARM_PROBES:], radii[ARM_PROBES:].copy()
    if resting:
        radii = radii - np.where(np.arange(len(radii)) < 7, PENETRATION_LIMIT_M, 0.)
    gaps = [segment_distance(probes[:, v], handle.start, handle.end) - radii[v] - handle.radius
            for handle in handles.values() for v in range(probes.shape[1])]
    # The head holds no cable off: a rope's strands pass either side of it, and it moves out of a bar's way. The one
    # line drawn from the middle of the grip would otherwise push a pulley the rope hangs from far off the vertical.
    gaps += [segment_distance(probes[:, v], handle.center, np.broadcast_to(handle.anchor, handle.center.shape))
             - radii[v] - CABLE_RADIUS_M for handle in handles.values() if handle.anchor is not None
             for v in range(probes.shape[1]) if v // 7 != HEAD_SEGMENT]
    return np.min(gaps, axis=0)


def obstacle_gaps(points, names, handles, resting: bool) -> np.ndarray:
    """(T, S) smallest signed gap of the implement to each body segment: trunk, head, then thigh and shin per side."""
    probes, radii = _body_probes(points, names)
    probes, radii = probes[:, ARM_PROBES:], radii[ARM_PROBES:]
    radii = radii - np.where(np.arange(len(radii)) < 7, PENETRATION_LIMIT_M if resting else 0., 0.)
    gaps = [np.min([segment_distance(probes[:, v], h.start, h.end) - radii[v] - h.radius for h in handles.values()],
                   axis=0) for v in range(probes.shape[1])]
    return np.stack(gaps, axis=1).reshape(len(points), -1, 7).min(axis=2)


def _anchor(points, names, center, side: str | None, level: str | None = None) -> np.ndarray:
    """Stationary pulley: declared level and side first, else the hand path and the best body clearance."""
    shoulders = (points[:, names.index("left_shoulder")] + points[:, names.index("right_shoulder")]) * .5
    across = np.median(points[:, names.index("right_shoulder")] - points[:, names.index("left_shoulder")], axis=0)
    lateral = unit(across * [1., 0., 1.], np.array([0., 0., 1.]))
    reach = np.median(center - shoulders, axis=0) * [1., 0., 1.]
    forward = unit(reach if np.linalg.norm(reach) > .05 else np.cross(lateral, UP), lateral)
    facing = unit(np.cross(UP, lateral), forward)     # the body's front, wherever the hands are
    offsets = {"left": [-lateral], "right": [lateral], "side": [-lateral, lateral], "front": [facing],
               "behind": [-facing]}.get(side, [forward, -forward, lateral, -lateral])
    middle = np.median(center, axis=0)
    options = []
    # A cable resists the way the hands travel: working up and down, its pulley stands as close as the body
    # allows; working level, it stands at a distance.
    travel = np.ptp(center - shoulders, axis=0)
    upright = level in ("high", "low") and travel[1] > np.hypot(travel[0], travel[2])
    reaches = np.arange(0., ANCHOR_REACH_M, REACH_STEP_M) if upright else [ANCHOR_REACH_M]
    for offset, reach_m in ((o, r) for r in reaches for o in offsets):
        anchor = middle + offset * reach_m
        height = level if level in ("high", "low") else None
        if height is None and level is None and np.ptp(center[:, 1]) > LEVEL_TRAVEL_M:
            height = "high" if np.median(center[:, 1] - shoulders[:, 1]) < 0 else "low"
        if height:
            anchor[1] = (max(center[:, 1].max(), shoulders[:, 1].max()) + ANCHOR_RISE_M if height == "high"
                         else points[:, names.index("left_ankle"), 1].min())
        probe = {"cable": _handle(center, np.broadcast_to(lateral, center.shape), HANDLE_HALF_M, HANDLE_RADIUS_M, anchor)}
        options.append((min(.01, float(_clearance(points, names, probe, False).min())), anchor))
    return max(options, key=lambda option: option[0])[1]


def _cable(points, names, palms, anchor_side, anchor_level=None, single_hand: bool = False):
    left, right = palms
    if single_hand:
        # Attach a single cable handle only to the more active hand; leave the idle hand free.
        travel = {side: float(np.sum(np.linalg.norm(np.diff(center, axis=0), axis=1)))
                  for side, center in zip(("left", "right"), palms)}
        active = max(travel, key=travel.get)
        center = left if active == "left" else right
        return max(({active: _handle(center, grip_axis(points, names, active, angle), HANDLE_HALF_M, HANDLE_RADIUS_M,
                                     _anchor(points, names, center, anchor_side, anchor_level))}
                    for angle in ("neutral", "pronated")),
                   key=lambda handles: _clearance(points, names, handles, False).min())
    spacing = np.linalg.norm(right - left, axis=1)
    # Hands that stay a fixed distance apart hold one attachment; two cables let that distance change.
    rigid = np.median(spacing) <= ATTACHMENT_MAX_M and np.ptp(np.percentile(spacing, (10, 90))) <= ATTACHMENT_DRIFT_M
    if np.median(spacing) < SHARED_GRIP_M or rigid:
        center = (left + right) * .5
        axis = right - left if np.median(spacing) > .08 else grip_axis(points, names, "right", "pronated")
        half = max(float(np.median(spacing)) * .5 + .05, HANDLE_HALF_M)
        return {"bar": _handle(center, axis, half, HANDLE_RADIUS_M, _anchor(points, names, center, anchor_side, anchor_level))}

    def both(angle):
        return {side: _handle(center, grip_axis(points, names, side, angle), HANDLE_HALF_M, HANDLE_RADIUS_M,
                              _anchor(points, names, center, anchor_side, anchor_level))
                for side, center in zip(("left", "right"), palms)}
    return max((both(angle) for angle in ("neutral", "pronated")),
               key=lambda handles: _clearance(points, names, handles, False).min())


def select_held(points, names, kind: str, anchor_side: str | None = None,
                anchor_level: str | None = None, single_hand: bool = False) -> HeldChoice:
    points = require_finite(points, names)
    palms = [palm_center(points, names, side) for side in ("left", "right")]
    if kind == "BARBELL":
        center, delta = (palms[0] + palms[1]) * .5, palms[1] - palms[0]
        handles = {"bar": _handle(center, delta, float(np.median(np.linalg.norm(delta, axis=1))) * .5, BAR_RADIUS_M)}
    elif kind == "CABLE":
        handles = _cable(points, names, palms, anchor_side, anchor_level, single_hand=single_hand)
    elif kind == "RINGS":
        handles = {side: _handle(center, grip_axis(points, names, side, "neutral"), HANDLE_HALF_M, HANDLE_RADIUS_M,
                                 np.median(center, axis=0) + UP * RING_ANCHOR_RISE_M)
                   for side, center in zip(("left", "right"), palms)}
    else:
        raise ValueError(f"unknown held implement {kind!r}")
    return HeldChoice(kind, handles, _clearance(points, names, handles, kind == "BARBELL"))


def held_margins(choice: HeldChoice, points, names, loop: bool) -> dict[float, np.ndarray]:
    """Clearance on each dense offset, with objects moving as the exported scene interpolates them."""
    out = {}
    for offset in OFFSETS:
        positions = sample_positions(len(points), SUBDIVISIONS, offset, loop)
        handles = {}
        for key, handle in choice.handles.items():
            center = sample_many(handle.center, positions, loop, "linear")
            axis = sample_many(handle.end - handle.start, positions, loop, "linear")
            half = float(np.linalg.norm(handle.end[0] - handle.start[0])) * .5
            handles[key] = _handle(center, axis, half, handle.radius, handle.anchor)
        out[offset] = _clearance(sample_playback(points, names, positions, loop), names, handles,
                                 choice.kind == "BARBELL")
    return out
