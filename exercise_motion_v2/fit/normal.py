"""Assemble the fit's normal equations from per-frame Jacobian blocks and the temporal basis.

A residual row depends on the rig parameters of one to three frames, so its derivative is stored per
frame: a term's Jacobian is a list of row groups, each a list of ``(frames (R,), block (R, N))`` parts
whose rows line up with the group's residuals. The basis (T, K) is applied only here, which gives the
same ``J^T J`` as the dense (R, K*N) Jacobian without ever building it.
"""
from __future__ import annotations

import numpy as np


def dense_jacobian(groups, basis: np.ndarray, width: int) -> np.ndarray:
    """(R, K*width) Jacobian with respect to the basis coefficients (verification only)."""
    rows = []
    for parts in groups:
        wide = 0.0
        for frames, block in parts:
            wide = wide + (basis[frames][:, :, None] * block[:, None, :]).reshape(len(frames), basis.shape[1] * width)
        rows.append(wide)
    return np.concatenate(rows) if rows else np.zeros((0, basis.shape[1] * width))


def _add_by_frame(out: np.ndarray, frames: np.ndarray, values: np.ndarray) -> None:
    """``np.add.at(out, frames, values)``, summing runs first when the frames are already ordered."""
    if len(frames) and np.all(frames[1:] >= frames[:-1]):
        starts = np.concatenate([[0], 1 + np.flatnonzero(frames[1:] != frames[:-1])])
        out[frames[starts]] += np.add.reduceat(values, starts, axis=0)
    else:
        np.add.at(out, frames, values)


def normal_equations(groups, residual: np.ndarray, basis: np.ndarray, width: int):
    """(J^T r, J^T J) for coefficients ordered ``basis index * width + parameter``."""
    count, size = basis.shape
    gradient = np.zeros((count, width))
    pairs = {False: ([], [], []), True: ([], [], [])}  # crosses two frames -> (keys, left rows, right rows)
    offset = 0
    for parts in groups:
        rows = len(parts[0][0])
        r = residual[offset:offset + rows]
        offset += rows
        for i, (frames, block) in enumerate(parts):
            _add_by_frame(gradient, frames, block * r[:, None])
            for other, (seen, second) in enumerate(parts[i:], i):
                keys, left, right = pairs[other != i]
                keys.append(frames * count + seen)
                left.append(block)
                right.append(second)
    if offset != len(residual):
        raise ValueError("Jacobian rows do not match the residual")
    products: dict[int, np.ndarray] = {}
    for cross, (keys, left, right) in pairs.items():
        if not keys:
            continue
        keys = np.concatenate(keys)
        order = np.argsort(keys, kind="stable")
        keys, a = keys[order], np.concatenate(left)[order]
        b = np.concatenate(right)[order] if cross else a
        edges = np.concatenate([[0], 1 + np.flatnonzero(np.diff(keys)), [len(keys)]])
        for start, stop in zip(edges[:-1], edges[1:]):
            block = a[start:stop].T @ b[start:stop]
            f, g = divmod(int(keys[start]), count)
            products[f * count + g] = products.get(f * count + g, 0.0) + block
            if cross:
                products[g * count + f] = products.get(g * count + f, 0.0) + block.T
    # Contract one frame index at a time: first the column frame g, then the row frame f.
    by_frame: list[list[int]] = [[] for _ in range(count)]
    for key in products:
        by_frame[key // count].append(key)
    half = np.zeros((count, size, width * width))
    for f, keys in enumerate(by_frame):
        if keys:
            columns = basis[[key % count for key in keys]]
            half[f] = columns.T @ np.stack([products[key] for key in keys]).reshape(len(keys), -1)
    normal = (basis.T @ half.reshape(count, -1)).reshape(size, size, width, width)
    normal = normal.transpose(0, 2, 1, 3).reshape(size * width, size * width)
    return (basis.T @ gradient).ravel(), normal
