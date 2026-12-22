"""Soften impossible kinks between consecutive spine segments.

``clamp_spine`` bounds how far spine joints sit off the trunk axis, but joints inside that bound can still
zigzag. A frame whose sharpest kink exceeds the limit has its segment directions blended toward their mean,
keeping every bone length; limbs and head follow their spine anchor. The clip is changed only when every
folded frame is fixed without moving the neck or shoulders further than the bound.
"""
from __future__ import annotations

import numpy as np

from .repair_record import Repair
from .skeleton import SMPL_NAMES, SMPL_PARENTS, index_of

CHAIN = ("pelvis", "spine1", "spine2", "spine3", "neck")
FOLD_DEG = 50.0        # the SMPL rest spine already kinks by up to about 30 degrees
TARGET_DEG = 45.0
MAX_SHIFT_M = 0.05


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _kinks(directions):
    """(T,) sharpest angle in degrees between consecutive segment directions (T, S, 3)."""
    cos = np.sum(directions[:, 1:] * directions[:, :-1], axis=-1)
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))).max(axis=1)


def _descendants(names, root):
    out = {root}
    for name, parent in zip(SMPL_NAMES, SMPL_PARENTS):
        if parent >= 0 and SMPL_NAMES[parent] in out:
            out.add(name)
    return [names.index(n) for n in names if n in out]


def repair_spine_fold(points: np.ndarray, names) -> tuple[np.ndarray, tuple[Repair, ...]]:
    names = list(names)
    idx = index_of(names)
    if not set(CHAIN) <= idx.keys():
        return points, ()
    chain = points[:, [idx[n] for n in CHAIN]]
    segments = np.diff(chain, axis=1)
    lengths = np.linalg.norm(segments, axis=-1, keepdims=True)
    if np.any(lengths < 1e-6):
        return points, ()
    directions = segments / lengths
    before = _kinks(directions)
    folded = before > FOLD_DEG
    if not folded.any():
        return points, ()
    mean = _unit(directions.sum(axis=1, keepdims=True))
    low, high = np.zeros(len(points)), np.ones(len(points))
    for _ in range(30):                                   # smallest blend that reaches the target, per frame
        alpha = (low + high) / 2
        kink = _kinks(_unit((1 - alpha[:, None, None]) * directions + alpha[:, None, None] * mean))
        low, high = np.where(kink > TARGET_DEG, alpha, low), np.where(kink > TARGET_DEG, high, alpha)
    alpha = np.where(folded, high, 0.0)[:, None, None]
    blended = _unit((1 - alpha) * directions + alpha * mean)
    rebuilt = chain[:, :1] + np.concatenate([np.zeros_like(chain[:, :1]), np.cumsum(blended * lengths, axis=1)], axis=1)
    delta = rebuilt - chain
    out = points.copy()
    for k in (1, 2):
        out[:, idx[CHAIN[k]]] += delta[:, k]
    collars = [n for n in ("left_collar", "right_collar") if n in idx]
    for root, shift in [("neck", delta[:, 4]), *((n, delta[:, 3]) for n in collars)]:
        out[:, _descendants(names, root)] += shift[:, None]
    out[:, idx["spine3"]] += delta[:, 3]
    after = _kinks(blended)
    moved = float(np.linalg.norm(delta, axis=-1).max())
    reason = ("" if moved <= MAX_SHIFT_M and after[folded].max() <= FOLD_DEG
              else f"unfolding would move the upper trunk {moved:.3f} m (limit {MAX_SHIFT_M})")
    record = Repair("spine_fold", "spine", float(before.max()), float(after.max()), not reason, reason)
    return (out if not reason else points), (record,)
