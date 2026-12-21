"""Normalized frame axes, including a fallback for degenerate lateral vectors."""

import numpy as np


def unit(values):
    return values / np.maximum(np.linalg.norm(values, axis=-1, keepdims=True), 1e-12)


def frame_basis(up, lateral):
    up = unit(up)
    side = lateral - up * np.sum(lateral * up, axis=-1, keepdims=True)
    degenerate = np.linalg.norm(side, axis=-1) < 1e-6
    if degenerate.any():
        fallback = np.eye(3)[np.argmin(np.abs(up[degenerate]), axis=-1)]
        side[degenerate] = fallback - up[degenerate] * np.sum(fallback * up[degenerate], axis=-1, keepdims=True)
    side = unit(side)
    return np.stack([side, up, unit(np.cross(side, up))], axis=-1)
