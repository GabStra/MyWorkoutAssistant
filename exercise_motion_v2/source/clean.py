"""Per-frame cleanup of reconstructed joints. One function per calculation; arrays are (T, J, 3)."""
from __future__ import annotations

import math

import numpy as np

from .skeleton import (LIMB_CHAINS, ROOT, SMPL_NAMES, SMPL_PARENTS, SOCKET_TRIPLES, SPAN_PAIRS, SPINE,
                       bones, index_of)

ONE_EURO = dict(min_cutoff=0.6, beta=0.05, derivative_cutoff=1.0)
OUTLIER_STEP_RATIO, OUTLIER_BODY_RATIO = 8.0, 0.08
SPINE_DEVIATION, SPINE_MARGIN = 0.15, 0.9
SPINE_FOLD_COS = math.cos(math.radians(55.0))


def _consecutive_runs(values):
    """[(first, last)] of consecutive integers in a sorted sequence."""
    runs = []
    for v in values:
        if runs and v == runs[-1][1] + 1:
            runs[-1][1] = v
        else:
            runs.append([v, v])
    return [tuple(r) for r in runs]


def repair_isolated_outliers(points, names):
    """Replace a single-sample, root-relative joint jump that returns to the tracked path.

    A jump qualifies when exactly two consecutive steps are both >=8x the joint's median step and
    >=8% of body height. Longer runs (persistent tracking loss) are left for validation to reject.
    Returns (points, repaired mask (T, J)).
    """
    out, repaired = points.copy(), np.zeros(points.shape[:2], bool)
    root = index_of(names)[ROOT]
    height = np.median(points[..., 1].max(1) - points[..., 1].min(1))
    if len(points) < 4 or height <= 1e-6:
        return out, repaired
    steps = np.linalg.norm(np.diff(points - points[:, root:root + 1], axis=0), axis=-1)  # (T-1, J)
    for j in range(points.shape[1]):
        moving = steps[:, j][steps[:, j] > 1e-7]
        if j == root or len(moving) < 2:
            continue
        median_step = np.median(moving)
        jumps = (steps[:, j] / median_step >= OUTLIER_STEP_RATIO) & (steps[:, j] / height >= OUTLIER_BODY_RATIO)
        for first, last in _consecutive_runs(np.flatnonzero(jumps) + 1):
            if last - first + 1 == 2 and first >= 1 and last < len(points):
                out[first, j] = 0.5 * (out[first - 1, j] + out[last, j])
                repaired[first, j] = True
    return out, repaired


def _smoothing_alpha(cutoff, dt):
    tau = 1.0 / (2.0 * math.pi * max(cutoff, 1e-5))
    return 1.0 / (1.0 + tau / dt)


def smooth_root_xz(points, names, times, *, min_cutoff, beta, derivative_cutoff):
    """One-euro filter the root's x/z path and apply the delta rigidly to every joint (y untouched)."""
    root = index_of(names)[ROOT]
    out = points.copy()
    previous, previous_rate = points[0, root].copy(), np.zeros(3)
    for t in range(1, len(points)):
        dt = max(times[t] - times[t - 1], 1e-6)
        current = points[t, root]
        rate = previous_rate + _smoothing_alpha(derivative_cutoff, dt) * ((current - previous) / dt - previous_rate)
        cutoff = min_cutoff + beta * np.linalg.norm(rate)
        filtered = previous + _smoothing_alpha(cutoff, dt) * (current - previous)
        out[t] += np.array([filtered[0] - current[0], 0.0, filtered[2] - current[2]])
        previous, previous_rate = filtered, rate
    return out


def center_sockets(points, names):
    """Remove each socket joint's along-span offset from its bilateral pair's midpoint."""
    out, idx = points.copy(), index_of(names)
    for left, right, centre in SOCKET_TRIPLES:
        if not {left, right, centre} <= idx.keys():
            continue
        li, ri, ci = idx[left], idx[right], idx[centre]
        span = out[:, ri] - out[:, li]
        offset = out[:, ci] - 0.5 * (out[:, li] + out[:, ri])
        along = np.sum(offset * span, -1) / np.maximum(np.sum(span * span, -1), 1e-12)
        out[:, ci] -= span * along[:, None]
    return out


def symmetrize_limbs(points, names):
    """Rescale each left/right bone pair onto its per-frame mean length, proximal to distal."""
    out, idx = points.copy(), index_of(names)
    for chain in LIMB_CHAINS:
        for parent, child in zip(chain[:-1], chain[1:]):
            ids = [idx.get(f"{side}_{n}") for side in ("left", "right") for n in (parent, child)]
            if None in ids:
                continue
            l_parent, l_child, r_parent, r_child = ids
            l_vec, r_vec = out[:, l_child] - out[:, l_parent], out[:, r_child] - out[:, r_parent]
            l_len, r_len = np.linalg.norm(l_vec, axis=-1), np.linalg.norm(r_vec, axis=-1)
            target = (0.5 * (l_len + r_len))[:, None]
            out[:, l_child] = out[:, l_parent] + l_vec / np.maximum(l_len, 1e-12)[:, None] * target
            out[:, r_child] = out[:, r_parent] + r_vec / np.maximum(r_len, 1e-12)[:, None] * target
    return out


def rigidify_spans(points, names):
    """Project shoulder and hip spans onto their temporal median length, symmetrically."""
    out, idx = points.copy(), index_of(names)
    for left, right in SPAN_PAIRS:
        if left not in idx or right not in idx:
            continue
        li, ri = idx[left], idx[right]
        delta = out[:, ri] - out[:, li]
        length = np.linalg.norm(delta, axis=-1)
        median = float(np.median(length))
        if median > 1e-6:
            shift = 0.5 * delta / np.maximum(length, 1e-12)[:, None] * (median - length)[:, None]
            out[:, li] -= shift
            out[:, ri] += shift
    return out


def _split_axis(vectors, axis):
    """(component along unit ``axis``, perpendicular remainder)."""
    along = np.sum(vectors * axis, -1)
    return along, vectors - along[:, None] * axis


def _capped_off_axis(joint, parent, source_segment, root, axis, limit):
    """Joint position with its off-axis offset capped at ``limit`` (reachable from parent), bone length kept."""
    bone = np.linalg.norm(source_segment, axis=-1)
    progress, off = _split_axis(joint - root, axis)
    deviation = np.linalg.norm(off, axis=-1)
    parent_progress, parent_off = _split_axis(parent - root, axis)
    capped = off * np.minimum(1.0, limit / np.maximum(deviation, 1e-9))[:, None]
    reach = np.linalg.norm(capped - parent_off, axis=-1)
    shrink = np.minimum(1.0, bone / np.maximum(reach, 1e-9))[:, None]
    capped = parent_off + (capped - parent_off) * shrink
    along = np.sqrt(np.maximum(bone ** 2 - np.linalg.norm(capped - parent_off, axis=-1) ** 2, 0.0))
    source_along = np.sum(source_segment * axis, -1)
    sign = np.where(np.abs(source_along) > 1e-9, np.sign(source_along), np.where(progress >= 0, 1.0, -1.0))
    moved = root + (parent_progress + sign * along)[:, None] * axis + capped
    needs_cap = (deviation > limit) & (bone > 1e-9)
    return np.where(needs_cap[:, None], moved, joint)


def _unfolded(joint, parent, axis):
    """Joint position with a backwards-pointing segment (past 55 degrees) rotated into the cone, length kept."""
    segment = joint - parent
    length = np.linalg.norm(segment, axis=-1)
    along, off = _split_axis(segment, axis)
    off_len = np.linalg.norm(off, axis=-1)[:, None]
    helper = np.eye(3)[np.argmin(np.abs(axis), axis=1)]  # per-frame non-parallel fallback direction
    fallback = np.cross(axis, helper)
    fallback /= np.maximum(np.linalg.norm(fallback, axis=-1, keepdims=True), 1e-9)
    direction = np.where(off_len > 1e-9, off / np.maximum(off_len, 1e-9), fallback)
    new_along = SPINE_FOLD_COS * length
    new_off = np.sqrt(np.maximum(length ** 2 - new_along ** 2, 0.0))
    moved = parent + new_along[:, None] * axis + new_off[:, None] * direction
    folded = (length > 1e-9) & (along / np.maximum(length, 1e-9) < SPINE_FOLD_COS)
    return np.where(folded[:, None], moved, joint)


def clamp_spine(points, names):
    """Keep spine1-3 inside the anatomy cone around the pelvis->neck axis with bone lengths exact."""
    idx = index_of(names)
    out = points.copy()
    if not {ROOT, "neck", *SPINE} <= idx.keys():
        return out
    root = out[:, idx[ROOT]]
    trunk = out[:, idx["neck"]] - root
    height = np.linalg.norm(trunk, axis=-1)
    if np.any(height <= 1e-9):
        return out
    axis = trunk / height[:, None]
    limit = SPINE_DEVIATION * SPINE_MARGIN * height
    for name in SPINE:
        j = idx[name]
        parent = idx[SMPL_NAMES[SMPL_PARENTS[SMPL_NAMES.index(name)]]]
        out[:, j] = _capped_off_axis(out[:, j], out[:, parent], points[:, j] - points[:, parent], root, axis, limit)
        out[:, j] = _unfolded(out[:, j], out[:, parent], axis)
    return out


def rigidify_bones(points, names):
    """Rescale every bone to its temporal median length (left/right share one), keeping direction.

    Directions come from the input; positions are rebuilt parents-first so a correction never rotates
    downstream joints.
    """
    out, pairs, idx = points.copy(), bones(names), index_of(names)
    length = {(c, p): float(np.median(np.linalg.norm(points[:, c] - points[:, p], axis=-1))) for c, p in pairs}
    for (c, p) in list(length):
        mirror = idx.get(names[c].replace("left_", "right_", 1)) if names[c].startswith("left_") else None
        if (mirror, p) in length:
            length[(c, p)] = length[(mirror, p)] = 0.5 * (length[(c, p)] + length[(mirror, p)])
    for c, p in pairs:
        delta = points[:, c] - points[:, p]
        norm = np.linalg.norm(delta, axis=1, keepdims=True)
        rebuilt = out[:, p] + delta / np.maximum(norm, 1e-12) * length[(c, p)]
        out[:, c] = np.where(norm > 1e-9, rebuilt, out[:, c])
    return out


def enforce_anatomy(points, names):
    """Make the regressor's skeleton centred, symmetric and rigid (the order is part of the contract)."""
    p = center_sockets(points, names)
    for _ in range(2):  # spans move shoulders/hips, so symmetry is re-applied after each span pass
        p = rigidify_spans(symmetrize_limbs(p, names), names)
    return rigidify_bones(clamp_spine(p, names), names)
