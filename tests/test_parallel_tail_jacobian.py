import time

import pytest

import numpy as np
from scipy.sparse import csr_matrix

from exercise_motion_pkg import parallel_tail_jacobian as overlap


def _tail(seconds, offset=0.):
    def tail(values):
        time.sleep(seconds)
        return csr_matrix(np.diag(np.asarray(values, dtype=float) * 2. + offset))
    return tail


def test_overlap_engages_and_matches_serial(monkeypatch):
    monkeypatch.setattr(overlap, 'MINIMUM_OVERLAP_SECONDS', 0.2)
    tail = _tail(0.3)
    runner = overlap.TailJacobianOverlap(tail)
    try:
        for step in range(3):
            values = np.arange(4.) + step
            local, offloaded = runner.evaluate(lambda v: csr_matrix(np.eye(4)), values)
            assert (offloaded != tail(values)).nnz == 0
        assert runner.stats['mode'] == 'overlap' and runner.stats['overlappedCalls'] == 2
    finally:
        runner.close()


def test_cheap_or_failing_tail_stays_serial():
    runner = overlap.TailJacobianOverlap(_tail(0.))
    try:
        local, tail = runner.evaluate(lambda v: csr_matrix(np.eye(3)), np.ones(3))
        assert runner.stats['mode'] == 'off' and tail.shape == (3, 3)
    finally:
        runner.close()


def test_probe_pool_matches_serial_and_rejects_small_batches():
    from exercise_motion_pkg import parallel_probe_pool as pool_module

    offset = np.arange(6.).reshape(2, 3)

    def evaluate(points):
        return np.sin(points) @ offset.T

    sets = [(np.full((4, 3), float(i)),) for i in range(20)]
    pool = pool_module.ProbePool(2)
    try:
        assert pool.evaluate(evaluate, sets[:3]) is None
        results = pool.evaluate(evaluate, sets)
        assert results is not None
        assert all(np.array_equal(result, evaluate(*probes)) for result, probes in zip(results, sets))
    finally:
        pool.close()



def test_native_axis_jacobian_pool_matches_serial(monkeypatch):
    import exercise_motion_pkg.controlled_motion as cm
    from exercise_motion_pkg.parallel_probe_pool import ProbePool

    coordinates = np.linspace(.1, 1., 24).reshape(4, 6)

    def rows(axes):
        return np.stack([np.sin(axes).sum(axis=1), (axes ** 2).sum(axis=1)], axis=1)

    args = (rows, lambda q: q, coordinates, [0, 3])
    kwargs = dict(row_start=1, row_stride=4, axis_scale=2., fd_step=1e-6)
    serial = cm._native_material_subframe_axis_jacobian(*args, **kwargs)
    pool = ProbePool(2)
    monkeypatch.setattr('exercise_motion_pkg.parallel_probe_pool.MINIMUM_PROBES', 2)
    monkeypatch.setattr(cm, 'shared_pool', lambda: pool)
    try:
        pooled = cm._native_material_subframe_axis_jacobian(*args, **kwargs)
        assert pool.stats['batches'] == 1
    finally:
        pool.close()
    assert (pooled != serial).nnz == 0


def test_pooled_finite_difference_least_squares_matches_serial_and_ordered_bookkeeping():
    from scipy.optimize import least_squares
    from exercise_motion_pkg.batched_least_squares import least_squares_pooled_fd

    def pure(x):
        residual = np.array([x[0] ** 2 + x[1] - 1., np.sin(x[2]) - x[0], x[1] * x[2] - .3, x[3] - 2 * x[0]])
        return residual, bool(x[0] > -1.)

    def run(pool):
        state = {"count": 0, "best": np.inf, "order": []}

        def record(x, residual, tracked):
            state["count"] += 1
            if tracked:
                cost = .5 * float(residual @ residual)
                if cost < state["best"]:
                    state["best"] = cost
                    state["order"].append(float(cost))

        def fun(x):
            residual, tracked = pure(x)
            record(x, residual, tracked)
            return residual

        x0 = np.array([.3, .2, .5, .1])
        solution = least_squares_pooled_fd(
            fun, pure, record, x0, bounds=(x0 - .6, x0 + .6), diff_step=1e-4, pool=pool,
            max_nfev=30, ftol=1e-4, xtol=1e-4)
        return solution, state

    class InProcessPool:
        calls = 0

        def evaluate(self, evaluate, probe_sets):
            self.calls += 1
            return [evaluate(*probes) for probes in probe_sets]

    pool = InProcessPool()
    serial, serial_state = run(None)
    pooled, pooled_state = run(pool)
    reference = least_squares(
        lambda x: pure(x)[0], np.array([.3, .2, .5, .1]), bounds=(np.array([.3, .2, .5, .1]) - .6, np.array([.3, .2, .5, .1]) + .6),
        max_nfev=30, diff_step=1e-4, ftol=1e-4, xtol=1e-4)
    assert pool.calls and np.array_equal(pooled.x, serial.x) and np.array_equal(pooled.x, reference.x)
    assert pooled.nfev == serial.nfev == reference.nfev
    # Counting every probe once and in column order gives the same best-so-far trace.
    assert pooled_state["count"] == serial_state["count"]
    assert pooled_state["order"] == serial_state["order"]


class _InlinePool:
    """Evaluates the batch in-process, in order; ``fail`` mimics a pool that cannot serve it."""
    def __init__(self, fail=False):
        self.fail = fail

    def evaluate(self, function, arguments):
        return None if self.fail else [function(*args) for args in arguments]


def _pooled_problem(deadline_after=None):
    calls = [0]
    best = {"cost": np.inf, "x": None}

    def pure(x):
        calls[0] += 1
        if deadline_after is not None and calls[0] > deadline_after:
            raise TimeoutError("deadline")
        return np.array([x[0] - 1., 3.*(x[1] + .5), x[0]*x[1]]), True

    def record(x, residual, tracked):
        cost = .5*float(residual @ residual)
        if tracked and cost < best["cost"]:
            best.update(cost=cost, x=np.array(x))

    def fun(x):
        residual, tracked = pure(x)
        record(x, residual, tracked)
        return residual
    return fun, pure, record, best, calls


def test_pooled_least_squares_matches_serial_and_keeps_the_best_on_interruption():
    from exercise_motion_pkg.batched_least_squares import least_squares_pooled_fd

    options = dict(bounds=(np.full(2, -2.), np.full(2, 2.)), diff_step=1e-4, ftol=1e-10, xtol=1e-10)
    x0 = np.array([.3, .4])
    serial = least_squares_pooled_fd(*_pooled_problem()[:3], x0, pool=None, **options)
    pooled = least_squares_pooled_fd(*_pooled_problem()[:3], x0, pool=_InlinePool(), **options)
    unsupported = least_squares_pooled_fd(*_pooled_problem()[:3], x0, pool=_InlinePool(fail=True), **options)
    np.testing.assert_array_equal(serial.x, pooled.x)
    np.testing.assert_array_equal(serial.x, unsupported.x)
    assert serial.nfev == pooled.nfev == unsupported.nfev

    fun, pure, record, best, _ = _pooled_problem(deadline_after=6)
    with pytest.raises(TimeoutError):
        least_squares_pooled_fd(fun, pure, record, x0, pool=_InlinePool(), **options)
    assert best["x"] is not None and np.isfinite(best["cost"])        # best-so-far survives the interruption
