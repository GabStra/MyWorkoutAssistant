"""Bounded arm-loop initialization. The final fit still needs full physical admission."""
from __future__ import annotations

from collections.abc import Callable

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.optimize import minimize_scalar
from scipy.spatial.transform import Rotation

from . import gates
from .body import body_scale
from .objective import _bend


def _motion(track, root):
    velocity = np.diff(track - track[:, root:root + 1], axis=0)
    return velocity[1:-1], velocity[1:-1] - .5 * (velocity[:-2] + velocity[2:])


def loop_motion_margins(points, names, reference, fps):
    """Signed knot margins, absolute at wrap and source-relative in the interior."""
    count = len(points)
    root = names.index("pelvis")
    scale = body_scale(points, names)
    grid = gates._on_metric_grid(np.concatenate((points, points)), fps)
    rate = max(30., fps)
    clock = np.arange(len(grid)) / rate
    velocity, residual = _motion(grid, root)
    repeated = np.concatenate((reference, reference, reference[:1]))
    source = PchipInterpolator(np.arange(len(repeated)) / fps, repeated, axis=0)(clock)
    _, baseline = _motion(source, root)
    times = clock[2:-1]
    near_wrap = np.abs(times - count / fps) <= 1.5 / fps
    interior = times < count / fps - 1.5 / fps
    locations = np.rint(times * fps).astype(int) % count
    margins = {}
    for j, name in enumerate(names):
        if not name.endswith(gates.DISCONTINUITY_SUFFIXES):
            continue
        limit = np.where(gates._coordinated(velocity, names, j),
                         gates.COORDINATED_STEP_LIMIT, gates.STEP_LIMIT)
        steps = np.linalg.norm(velocity[:, j], axis=-1) / scale * (rate / 30.)
        magnitude = np.linalg.norm(residual[:, j], axis=-1)
        change = gates.CHANGE_LIMIT - magnitude / scale * (rate / 30.) ** 3
        ref = np.linalg.norm(baseline[:, j], axis=-1)
        excess = magnitude - ref
        deviation = np.linalg.norm(residual[:, j] - baseline[:, j], axis=-1)
        magnitude_limit = np.maximum(ref * gates.INTRODUCED_RATIO, gates.INTRODUCED_FLOOR * scale)
        vector_limit = np.maximum(ref * gates.VECTOR_RATIO, gates.VECTOR_FLOOR * scale)
        introduced = np.minimum(magnitude_limit - excess, vector_limit - deviation) / scale
        rows = np.ones(count)
        np.minimum.at(rows, locations[near_wrap], np.maximum(change, limit - steps)[near_wrap])
        np.minimum.at(rows, locations[interior], np.maximum(change, introduced)[interior])
        margins[name] = rows
    return margins


def _transport(offsets):
    """Carry the first bone frame along the track without inventing axial twist."""
    lengths = np.linalg.norm(offsets, axis=1, keepdims=True)
    if np.any(lengths < 1e-9):
        return None
    directions = offsets / lengths
    cross = np.cross(directions[:-1], directions[1:])
    scalar = 1. + np.sum(directions[:-1] * directions[1:], axis=1)
    if np.any(scalar < 1e-9):
        return None  # ambiguous half-turn
    increments = Rotation.from_quat(np.column_stack((cross, scalar))).as_matrix()
    frames = np.empty((len(offsets), 3, 3))
    frames[0] = np.eye(3)
    for i, change in enumerate(increments):
        frames[i + 1] = change @ frames[i]
    return Rotation.from_matrix(frames)


def _chain(points, names, side):
    """Infer shoulder, elbow and wrist rotations from v2's position-only rig."""
    labels = [side + "_" + part for part in ("collar", "shoulder", "elbow", "wrist", "hand")]
    if not all(name in names for name in labels):
        return None
    indices = [names.index(name) for name in labels]
    frame = Rotation.identity(len(points))
    chain = []
    for parent, joint in zip(indices, indices[1:]):
        offset = frame.inv().apply(points[:, joint] - points[:, parent])
        rotation = _transport(offset) if joint != indices[-1] else Rotation.identity(len(points))
        if rotation is None:
            return None
        gap = (rotation[-1] * rotation[0].inv()).as_rotvec()
        chain.append((parent, joint, rotation, gap, rotation.inv().apply(offset)))
        frame = frame * rotation
    return chain


def _correct(joints, chains, weights, rows):
    trial = joints[rows].copy()
    for chain in chains:
        frame = Rotation.identity(len(trial))
        for parent, joint, rotation, gap, offset in chain:
            correction = Rotation.from_rotvec(weights[:, None] * gap)
            frame = frame * correction * rotation[rows]
            trial[:, joint] = trial[:, parent] + frame.apply(offset[rows])
    return trial


def _balanced_share(joints, observed, chains, fraction):
    """Split the same angular closure to minimize the worst observed endpoint distortion.

    One share for both arms preserves coupled motion. Optimize only two poses,
    then recheck the complete transition against the original loop margins.
    """
    endpoints = [0, -1]
    hinges = np.array([(a[0], a[1], b[1]) for chain in chains for a, b in zip(chain, chain[1:])])
    source = _bend(observed[endpoints], hinges)

    def loss(share):
        correction = fraction * np.array([share, share - 1.])
        trial = _correct(joints, chains, correction, endpoints)
        return float(np.max(np.abs(_bend(trial, hinges) - source)))

    result = minimize_scalar(loss, method="bounded", bounds=(0., 1.), options={"xatol": 1.e-4})
    return result.x if result.success and result.fun < loss(.5) else .5


def arm_wrap_seed(joints: np.ndarray, names: tuple[str, ...], reference: np.ndarray, *,
                  fps: float, cyclic: bool,
                  observed: np.ndarray | None = None,
                  admissible: Callable[[np.ndarray], bool] | None = None) -> np.ndarray | None:
    """Propose a seed only for isolated distal arm failures at the two loop endpoints.

    The caller owns contact, equipment, solver bounds and final validation. Returning
    None leaves the original candidate intact. No frame or source clock is replaced.
    """
    count = len(joints)
    if not cyclic or count < 5 or "pelvis" not in names:
        return None
    if (not np.isfinite(fps) or fps <= 0 or reference.shape != joints.shape
            or not np.isfinite(joints).all() or not np.isfinite(reference).all()):
        return None
    original = loop_motion_margins(joints, names, reference, fps)
    sides = set()
    for name, margins in original.items():
        if not np.isfinite(margins).all() or np.any(margins[1:-1] < 0):
            return None
        if np.any(margins < 0):
            side, _, part = name.partition("_")
            if side not in ("left", "right") or part not in ("elbow", "wrist", "hand"):
                return None
            sides.add(side)
    if not sides:
        return None
    chains = [_chain(joints, names, side) for side in sorted(sides)]
    if None in chains:
        return None
    span = min(count // 4, max(2, round(.3 * fps)))
    taper = .5 * (1. + np.cos(np.pi * np.arange(span) / span))
    rows = np.r_[0:span, count - span:count]

    def candidate(fraction, share):
        weights = fraction * np.r_[share * taper, (share - 1.) * taper[::-1]]
        trial = joints.copy()
        trial[rows] = _correct(joints, chains, weights, rows)
        tested = loop_motion_margins(trial, names, reference, fps)
        if any(not np.isfinite(row).all() or np.any((row < 0) & (original[name] >= 0))
               for name, row in tested.items()) or (admissible is not None and not admissible(trial)):
            return None, False
        return trial, all(np.all(row >= 0) for row in tested.values())

    low, high = 0., 1.
    for _ in range(5):
        fraction = (low + high) / 2
        trial, valid = candidate(fraction, .5)
        if trial is None:
            high = fraction
        elif valid:
            if observed is not None:
                share = _balanced_share(joints, observed, chains, fraction)
                if share != .5:
                    balanced, feasible = candidate(fraction, share)
                    if feasible:
                        return balanced
            return trial
        else:
            low = fraction
    return None


def loop_motion_check(points, names, reference, fps):
    """Check the final trajectory, including changes made after arm initialization."""
    from ..contracts import Check
    margins = loop_motion_margins(points, names, reference, fps)
    failures = sum(int(np.count_nonzero(~np.isfinite(row) | (row < 0))) for row in margins.values())
    return Check("loopMotion", bool(margins) and failures == 0, float(failures), 0., "fit.arm_wrap")
