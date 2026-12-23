"""Initialize the body's vertical position against fixed bench planes before leg IK."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d, minimum_filter1d

from ..contracts import SupportPlan
from .geometry import require_finite
from .support import PENETRATION_LIMIT_M, Pad, pad_gaps
from .torso import torso_shell

SMOOTH_SECONDS = .05
RESTING_RANGE_M = .05  # a support gap varying less than this is translation noise, not travel off the pad


def rest_on_pads(points: np.ndarray, names, pads: list[Pad], *, fps: float = 30.) -> np.ndarray:
    """Hold a resting trunk at one contact depth on its fixed supports, for use on the technique target.

    Contact with a rigid pad fixes the trunk's translation along that pad's normal. Each frame is
    moved within the vertical/longitudinal plane so every pad keeps its median gap; two tilted pads
    fix both directions, one flat pad fixes height only. Articulation is unchanged and the median
    position is kept. A pad the trunk really leaves (gap range above the noise band) is not used.
    Apply before the target becomes the travel reference and before pads are re-inferred from it.
    """
    out = require_finite(points, names).copy()
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError("invalid pad placement clock")
    if not pads:
        return out
    shell = torso_shell(out, names)
    gaps = np.stack([pad_gaps(shell, pad).gap_m for pad in pads], axis=1)
    resting = [i for i in range(len(pads))
               if np.isfinite(gaps[:, i]).all() and np.ptp(gaps[:, i]) <= RESTING_RANGE_M]
    if not resting:
        return out
    up = np.array([0., 1., 0.])
    side = pads[resting[0]].axes[:, 2]
    forward = np.cross(up, side)
    directions = np.stack([forward / np.linalg.norm(forward), up])
    jacobian = np.stack([directions @ pads[i].axes[:, 1] for i in resting])
    # Near-parallel pads cannot determine a slide; the cutoff keeps it at zero instead of amplifying noise.
    solve = np.linalg.pinv(jacobian, rcond=.2) @ (np.median(gaps[:, resting], axis=0) - gaps[:, resting]).T
    shift = gaussian_filter1d(solve.T @ directions, SMOOTH_SECONDS * fps, axis=0, mode="nearest")
    return out + shift[:, None]


def place_on_pads(points: np.ndarray, names, pads: list[Pad], plan: SupportPlan,
                  *, fps: float = 30.) -> np.ndarray:
    """Settle a supported pose under gravity, preserving articulation and horizontal travel.

    Only the source plan's near-contact intervals can request a drop. They are
    geometric hypotheses, not direct observations. Every pad limits the drop
    to its existing peak compression or the physical limit, whichever is less.
    """
    out = require_finite(points, names).copy()
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError("invalid pad placement clock")
    if not pads:
        return out
    shell = torso_shell(out, names)
    desired = np.zeros(len(out))
    clearance = np.full(len(out), PENETRATION_LIMIT_M)
    bounds = []
    for pad in pads:
        vertical = pad.axes[1, 1]
        if not np.isfinite(vertical) or vertical <= 0:
            raise ValueError("support plane must face upwards")
        gap = pad_gaps(shell, pad).gap_m
        active = np.zeros(len(out), bool)
        for row in plan.contacts:
            if row.surface == pad.surface and row.joint in pad.support_joints:
                if not 0 <= row.start <= row.end < len(out):
                    raise ValueError("pad contact outside pose clock")
                active[row.start:row.end + 1] = True
        eligible = active & (gap <= PENETRATION_LIMIT_M)
        desired = np.maximum(desired, np.where(eligible, gap / vertical, 0.))
        lower = np.clip(gap.min(), -PENETRATION_LIMIT_M, 0.)
        clearance = np.minimum(clearance, np.maximum(0., (gap - lower) / vertical))
        bounds.append((pad, lower, eligible))

    # Anticipate tight clearances over the smoothing window. Never extend a
    # supported interval into flight or push a compressed pose further down.
    sigma = SMOOTH_SECONDS * fps
    nearby = minimum_filter1d(clearance, size=2 * int(np.ceil(sigma)) + 1)
    smoothed = gaussian_filter1d(np.minimum(desired, nearby), sigma)
    drop = np.where(desired > 0, np.minimum(smoothed, clearance), 0.)
    # Vertical travel also changes the footprint on an inclined pad. Recheck
    # actual vertices and decline a shift that loses contact or exceeds depth.
    shifted = shell.copy()
    shifted[..., 1] -= drop[:, None]
    for pad, lower, eligible in bounds:
        gap = pad_gaps(shifted, pad).gap_m
        drop[(gap < lower - 1e-12) | (eligible & ~np.isfinite(gap))] = 0.
    out[..., 1] -= drop[:, None]
    return out
