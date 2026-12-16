"""``scipy.optimize.least_squares`` with the finite-difference Jacobian evaluated in a process pool.

The smooth proposals call ``least_squares`` with a residual closure and no Jacobian, so SciPy
evaluates ``n`` forward-difference probes one after another. The probes are independent. This
helper generates exactly SciPy's perturbed points (same step, same bound adjustment), evaluates
them as one batch, replays the closure's bookkeeping (call count, best-so-far) in column order,
and lets SciPy's own ``approx_derivative`` assemble the Jacobian from the stored results, so the
Jacobian is bit-identical to ``jac='2-point'``. Any pool problem falls back to the serial call.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import least_squares
from scipy.optimize._numdiff import (
    _adjust_scheme_to_bounds, _compute_absolute_step, approx_derivative)


def least_squares_pooled_fd(fun, pure, record, x0, *, bounds, diff_step, pool=None, **options):
    """``fun(x)``: residual with bookkeeping. ``pure(x)``: side-effect-free ``(residual, tracked)``.

    ``record(x, residual, tracked)`` applies the bookkeeping ``fun`` would have applied.
    """
    if pool is None:
        return least_squares(fun, x0, bounds=bounds, diff_step=diff_step, **options)
    lower, upper = (np.broadcast_to(np.asarray(b, dtype=float), np.shape(x0)) for b in bounds)
    recent = {}

    def tracked_fun(x):
        residual = fun(x)
        if len(recent) >= 4:
            recent.pop(next(iter(recent)))
        recent[np.asarray(x).tobytes()] = residual
        return residual

    def evaluate(x):
        residual, tracked = pure(x)
        return np.append(residual, float(tracked))

    def jacobian(x):
        f0 = recent.get(np.asarray(x).tobytes())
        if f0 is None:
            f0 = tracked_fun(x)
        step = _compute_absolute_step(diff_step, x, f0, "2-point")
        step, _ = _adjust_scheme_to_bounds(x, step, 1, "1-sided", lower, upper)
        points = []
        for index in range(step.size):
            offset = np.zeros_like(step)
            offset[index] = step[index]
            points.append(x + offset)
        results = pool.evaluate(evaluate, [(point,) for point in points])
        if results is None:
            return approx_derivative(tracked_fun, x, rel_step=diff_step, method="2-point",
                                     f0=f0, bounds=(lower, upper))
        stored = {}
        for point, result in zip(points, results):
            record(point, result[:-1], bool(result[-1]))
            stored[point.tobytes()] = result[:-1]
        return approx_derivative(
            lambda value: stored.get(np.asarray(value).tobytes(), None)
            if np.asarray(value).tobytes() in stored else tracked_fun(value),
            x, rel_step=diff_step, method="2-point", f0=f0, bounds=(lower, upper))

    return least_squares(tracked_fun, x0, jac=jacobian, bounds=bounds, **options)


def ground_pool_enabled():
    """Opt-in pooled ground-contact differentiation (``EXERCISE_MOTION_GROUND_POOL=1``)."""
    import os
    return os.environ.get("EXERCISE_MOTION_GROUND_POOL", "").strip() == "1"


def single_thread_numerics(active):
    """One BLAS thread inside a pooled stage: the pool owns the parallelism (24 BLAS threads made the
    same SciPy trust-region step 2.5-3x slower). No-op when inactive or threadpoolctl is missing."""
    import contextlib
    if not active:
        return contextlib.nullcontext()
    try:
        from threadpoolctl import threadpool_limits
    except ImportError:
        return contextlib.nullcontext()
    return threadpool_limits(limits=1)


def smooth_probe_pool(dimension):
    """The shared probe pool when ``dimension`` probes are worth a batch, else None (serial)."""
    from .parallel_probe_pool import MINIMUM_PROBES, shared_pool

    pool = shared_pool()
    return pool if dimension >= MINIMUM_PROBES and not pool.disabled else None
