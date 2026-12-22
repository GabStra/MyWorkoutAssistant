"""Dense sub-frame sampling of pad gaps: ``subdivisions`` samples per frame interval at fixed offsets.

Playback interpolates between stored frames, so contact must hold between them too. Joints are
sampled on the playback curve; torso axes are interpolated and re-orthonormalised so dimensions and frame
smoothing stay bound to the stored clip. ``loop=True`` closes the clip: the last interval runs
back to frame 0.
"""
from __future__ import annotations

import numpy as np

from ..sampling import PLAYBACK_METHOD, dense_cursors as sample_positions, sample_playback, sample_many
from .geometry import dot, unit
from .support import Pad, PadGaps, pad_gaps
from .torso import body_dimensions, stable_axes, torso_shell

SUBDIVISIONS = 16
OFFSETS = (0.0, 0.5)


def _orthonormal_axes(axes: np.ndarray) -> np.ndarray:
    """Re-orthonormalise interpolated (N,3,3) side/up/forward rows."""
    up = unit(axes[:, 1], np.array([0., 1., 0.]))
    side = unit(axes[:, 0] - up * dot(axes[:, 0], up), axes[:, 0])
    return np.stack([side, up, np.cross(side, up)], axis=1)


def dense_shell(points: np.ndarray, names, positions: np.ndarray, loop: bool, sampled=None) -> np.ndarray:
    dims = body_dimensions(points, names)
    axes = _orthonormal_axes(sample_many(stable_axes(points, names), positions, loop, PLAYBACK_METHOD))
    if sampled is None:
        sampled = sample_playback(points, names, positions, loop)
    return torso_shell(sampled, names, dims=dims, axes=axes)


def dense_pad_gaps(points: np.ndarray, names, pads: list[Pad], *, subdivisions: int = SUBDIVISIONS,
                   offsets: tuple[float, ...] = OFFSETS, loop: bool = True) -> dict[float, tuple[PadGaps, ...]]:
    """Per-offset signed gaps for every pad on the dense sample grid."""
    result = {}
    for offset in offsets:
        positions = sample_positions(len(points), subdivisions, offset, loop)
        shell = dense_shell(points, names, positions, loop)
        result[offset] = tuple(pad_gaps(shell, pad) for pad in pads)
    return result
