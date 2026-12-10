"""Reusable CPU continuation solve for source-driven free-foot clearance.

The owner supplies measurement and hinge callbacks so this module contains no
exercise-, rig-, side-, or playback-specific policy.
"""
from __future__ import annotations

from dataclasses import dataclass
from time import monotonic
from typing import Callable

import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import lil_matrix


class CoupledSolveStopped(RuntimeError):
    """Raised when a coupled solve cannot finish inside its budget."""


@dataclass(frozen=True)
class CoupledSolveResult:
    coordinates: np.ndarray
    stage_a: object
    stage_b: object
    stop_reason: str


def interpolate_pose(base, offsets, columns, *, keys_per_knot=4):
    """Apply piecewise-linear knot offsets, preserving all other coordinates.

    Supported source geometry is a uniformly sampled key grid with an integer
    number of keys_per_knot between knots; both endpoints are included.
    """
    base = np.asarray(base)
    if base.ndim != 2 or not np.isfinite(base).all():
        raise ValueError("base coordinates must be a finite 2-D array")
    columns = np.asarray(columns, dtype=int)
    if columns.ndim != 1 or not len(columns) or np.any(columns < 0) or np.any(columns >= base.shape[1]):
        raise ValueError("columns must select valid coordinate dimensions")
    if keys_per_knot < 1 or (len(base) - 1) % keys_per_knot:
        raise ValueError("key count must span a whole number of knot intervals")
    knot_count = (len(base) - 1) // keys_per_knot + 1
    offsets = np.asarray(offsets, dtype=float).reshape(knot_count, len(columns))
    frames = np.arange(len(base))
    knot = np.minimum(frames // keys_per_knot, knot_count - 2)
    fraction = (frames / keys_per_knot - knot)[:, None]
    result = base.copy()
    result[:, columns] += (1 - fraction) * offsets[knot] + fraction * offsets[knot + 1]
    return result

def build_jacobian_sparsity(
    frames: int,
    columns_per_knot: int,
    *,
    keys_per_knot: int,
    floor_clocks,
    ankle_rows: int,
    ray_clocks,
    hinge_rows: int = 0,
    excursion_keys=(),
):
    """Build CSR dependency pattern matching the measured objective row order."""
    from scipy.sparse import lil_matrix

    if frames < 2 or columns_per_knot < 1 or keys_per_knot < 1:
        raise ValueError("invalid geometry")
    if (frames - 1) % keys_per_knot:
        raise ValueError("key count must span a whole number of knot intervals")
    knots = (frames - 1) // keys_per_knot + 1
    nvars = knots * columns_per_knot
    floor_clocks = np.asarray(floor_clocks, dtype=float)
    ray_clocks = np.asarray(ray_clocks, dtype=float)
    if not np.isfinite(floor_clocks).all() or not np.isfinite(ray_clocks).all():
        raise ValueError("sample clocks must be finite")
    excursion_keys = tuple(excursion_keys)
    nrows = (len(floor_clocks) + ankle_rows + len(ray_clocks)
             + hinge_rows + bool(excursion_keys) + nvars
             + max(0, knots - 2) * columns_per_knot)
    pattern = lil_matrix((nrows, nvars), dtype=bool)
    row = 0

    def mark(cursor):
        nonlocal row
        nearby = np.clip(int(cursor) + np.arange(-1, 3), 0, frames - 1)
        key_knots = np.minimum(nearby // keys_per_knot, knots - 2)
        for knot in np.unique(np.r_[key_knots, key_knots + 1]):
            pattern[row, knot * columns_per_knot:(knot + 1) * columns_per_knot] = True
        row += 1

    for clock in floor_clocks:
        mark(clock)
    for key in range(ankle_rows):
        mark(key)
    for clock in ray_clocks:
        mark(clock)
    for key in range(hinge_rows):
        mark(key)
    if excursion_keys:
        selected = set()
        for key in excursion_keys:
            selected.update((max(0, min(int(key), frames - 1)) // keys_per_knot,
                             min(max(0, min(int(key), frames - 1)) // keys_per_knot + 1, knots - 1)))
        for knot in selected:
            pattern[row, knot * columns_per_knot:(knot + 1) * columns_per_knot] = True
        row += 1
    pattern[row + np.arange(nvars), np.arange(nvars)] = True
    row += nvars
    for i in range(max(0, knots - 2)):
        pattern[row + i * columns_per_knot:row + (i + 1) * columns_per_knot,
                i * columns_per_knot:(i + 3) * columns_per_knot] = True
    return pattern.tocsr()


def solve_coupled_foot_clearance(
    source,
    columns,
    measure: Callable[[np.ndarray, int], tuple],
    hinge_margins: Callable[[np.ndarray], np.ndarray],
    *,
    ankle_reference,
    free_ray_mask,
    hinge_key: str = "selected",
    keys_per_knot: int = 4,
    deadline: float | None = None,
    time_cap: float = 50.0,
    clock: Callable[[], float] = monotonic,
):
    """Run the proven stage-A floor solve then stage-B hinge continuation.

    ``measure(coords, density)`` returns ``(floor_by_side, signed_ray_error,
    key_ankle_angles)``; ``hinge_margins(coords)`` returns the selected
    constraint margins. Callbacks own all source and geometry interpretation.
    An absent source or invalid geometry fails closed; deadline expiry raises
    instead of yielding a partial candidate.
    """
    if source is None or columns is None or measure is None or hinge_margins is None:
        raise ValueError("source coordinates and measurement callbacks are required")
    original = np.asarray(source, dtype=float)
    columns = np.asarray(columns, dtype=int)
    if original.ndim != 2 or len(original) < 2 or not np.isfinite(original).all():
        raise ValueError("source coordinates must be finite and two-dimensional")
    if (len(original) - 1) % keys_per_knot or len(original) - 1 > 240 or len(original) - 1 < 4:
        raise ValueError("supported solve requires 4..240 keys divisible by keys_per_knot")
    knot_count = (len(original) - 1) // keys_per_knot + 1
    if len(columns) == 0 or np.any(columns < 0) or np.any(columns >= original.shape[1]):
        raise ValueError("columns must select at least one valid coordinate")
    ankle_reference = np.asarray(ankle_reference, dtype=float)
    free_ray_mask = np.asarray(free_ray_mask, dtype=bool)
    if ankle_reference.shape != (len(original),) or not np.isfinite(ankle_reference).all():
        raise ValueError("ankle reference must provide one finite angle per source key")
    if not free_ray_mask.any():
        raise ValueError("at least one free-side source ray is required")
    stop = min(clock() + time_cap, deadline - 2.0) if deadline is not None else clock() + time_cap
    if stop <= clock():
        raise CoupledSolveStopped("insufficient-deadline")

    def check_deadline():
        if clock() >= stop:
            raise CoupledSolveStopped("deadline")

    frames = np.arange(len(original))
    knot = np.minimum(frames // keys_per_knot, knot_count - 2)
    fraction = (frames / keys_per_knot - knot)[:, None]

    def pose(base, x):
        offsets = x.reshape(knot_count, len(columns))
        result = base.copy()
        result[:, columns] += (1 - fraction) * offsets[knot] + fraction * offsets[knot + 1]
        return result

    def residual_factory(base, stage, low=None, high=None):
        def residual(x):
            check_deadline()
            coords = pose(base, x)
            floor, ray, ankle = measure(coords, 4)
            side = getattr(measure, "free_side", "free")
            common = [1100 * np.minimum(np.asarray(floor[side]) + .0007, 0),
                      6 * (ankle - ankle_reference), 4 * np.asarray(ray)[free_ray_mask]]
            regularize = [.15 * x, 3 * np.diff(x.reshape(knot_count, -1), n=2, axis=0).ravel()]
            if stage == "A":
                return np.concatenate([*common, *regularize])
            margins = np.asarray(hinge_margins(coords), dtype=float)
            if not np.isfinite(margins).all():
                raise ValueError("hinge margins must be finite")
            excursion = 20 * min(ankle[high] - ankle[low] -
                                 .87 * np.ptp(ankle_reference), 0)
            return np.r_[*common, 45 * np.minimum(margins - np.deg2rad(.5), 0),
                         excursion, *regularize]
        return residual

    x0 = np.zeros(knot_count * len(columns))
    floor0, ray0, _ = measure(original, 4)
    free_side = getattr(measure, "free_side", "free")
    if free_side not in floor0 or len(np.asarray(ray0)) != len(free_ray_mask):
        raise ValueError("measurement callback returned incompatible source geometry")
    floor_clocks = np.arange((len(original) - 1) * 4 + 1) / 4
    # Ray sample clocks are carried as an optional measure attribute to keep
    # the numerical API callback-driven without encoding source semantics.
    all_ray_clocks = np.asarray(getattr(measure, "ray_clocks", np.zeros(len(free_ray_mask))), dtype=float)
    if len(all_ray_clocks) != len(free_ray_mask):
        raise ValueError("measure.ray_clocks must match ray observations")
    pattern_a = build_jacobian_sparsity(len(original), len(columns), keys_per_knot=keys_per_knot,
                                        floor_clocks=floor_clocks, ankle_rows=len(original),
                                        ray_clocks=all_ray_clocks[free_ray_mask])
    stage_a = least_squares(residual_factory(original, "A"), x0, jac_sparsity=pattern_a,
                            max_nfev=10, bounds=(-.65, .65), tr_options={"maxiter": 45})
    check_deadline()
    seed = pose(original, stage_a.x)
    _, _, seed_ankle = measure(seed, 4)
    low, high = int(np.argmin(seed_ankle)), int(np.argmax(seed_ankle))
    pattern_b = build_jacobian_sparsity(len(original), len(columns), keys_per_knot=keys_per_knot,
                                        floor_clocks=floor_clocks, ankle_rows=len(original),
                                        ray_clocks=all_ray_clocks[free_ray_mask], hinge_rows=len(original),
                                        excursion_keys=(low, high))
    stage_b = least_squares(residual_factory(seed, "B", low, high), x0,
                            jac_sparsity=pattern_b, max_nfev=8, bounds=(-.35, .35),
                            tr_options={"maxiter": 60})
    check_deadline()
    return CoupledSolveResult(pose(seed, stage_b.x), stage_a, stage_b, "completed")
