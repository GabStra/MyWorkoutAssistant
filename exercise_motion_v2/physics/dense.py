"""Dense sub-frame sampling of pad gaps: ``subdivisions`` samples per frame interval at fixed offsets.

Playback interpolates between stored frames, so contact must hold between them too. Joints are
interpolated linearly; torso axes are interpolated and re-orthonormalised so dimensions and frame
smoothing stay bound to the stored clip. ``loop=True`` closes the clip: the last interval runs
back to frame 0.
"""
from __future__ import annotations

import numpy as np

from .geometry import dot, unit
from .support import Pad, PadGaps, pad_gaps
from .torso import body_dimensions, stable_axes, torso_shell

SUBDIVISIONS = 16
OFFSETS = (0.0, 0.5)


def sample_positions(frames: int, subdivisions: int, offset: float, loop: bool) -> np.ndarray:
    intervals = frames if loop else frames - 1
    return (np.arange(intervals * subdivisions) + offset) / subdivisions


def interpolate(values: np.ndarray, positions: np.ndarray, loop: bool) -> np.ndarray:
    """Linear interpolation of (T,...) values at fractional frame ``positions``."""
    frames = len(values)
    lower = np.floor(positions).astype(int)
    frac = (positions - lower).reshape((-1,) + (1,) * (values.ndim - 1))
    upper = lower + 1
    lower, upper = (lower % frames, upper % frames) if loop else (np.minimum(lower, frames - 1), np.minimum(upper, frames - 1))
    return values[lower] * (1 - frac) + values[upper] * frac


def _orthonormal_axes(axes: np.ndarray) -> np.ndarray:
    """Re-orthonormalise interpolated (N,3,3) side/up/forward rows."""
    up = unit(axes[:, 1], np.array([0., 1., 0.]))
    side = unit(axes[:, 0] - up * dot(axes[:, 0], up), axes[:, 0])
    return np.stack([side, up, np.cross(side, up)], axis=1)


def dense_shell(points: np.ndarray, names, positions: np.ndarray, loop: bool) -> np.ndarray:
    dims = body_dimensions(points, names)
    axes = _orthonormal_axes(interpolate(stable_axes(points, names), positions, loop))
    return torso_shell(interpolate(points, positions, loop), names, dims=dims, axes=axes)


def dense_pad_gaps(points: np.ndarray, names, pads: list[Pad], *, subdivisions: int = SUBDIVISIONS,
                   offsets: tuple[float, ...] = OFFSETS, loop: bool = True) -> dict[float, tuple[PadGaps, ...]]:
    """Per-offset signed gaps for every pad on the dense sample grid."""
    result = {}
    for offset in offsets:
        positions = sample_positions(len(points), subdivisions, offset, loop)
        shell = dense_shell(points, names, positions, loop)
        result[offset] = tuple(pad_gaps(shell, pad) for pad in pads)
    return result
