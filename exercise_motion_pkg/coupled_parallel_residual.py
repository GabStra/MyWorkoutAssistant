"""Process-pool evaluation of the coupled solver's independent finite-difference probes.

The colored finite-difference Jacobian evaluates one residual per column group,
and those evaluations are independent. Workers hold their own copy of the solved
problem and return only the rows a group's columns touch. A self-check against
the parent's serial residual disables the pool on any mismatch, so a stale or
partial worker state can never change a Jacobian.
"""
from __future__ import annotations

import os
import pickle
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

_STATE = {}


def default_worker_count():
    """Opt-in via COUPLED_SOLVER_WORKERS.

    Measured on the calf raise (16 workers): the soft Jacobian took 65.6 s against
    47 s serial, because parent-side assembly of the conservative 267M-entry
    pattern (30.8M true nonzeros) dominates, not the residual evaluations.
    """
    return max(0, int(os.environ.get("COUPLED_SOLVER_WORKERS") or 0))


def _initialize(problem_path, subdivisions):
    with open(problem_path, "rb") as stream:
        _STATE["problem"] = pickle.load(stream)
    _STATE["subdivisions"] = subdivisions


def _joint_rows(task):
    value, rows = task
    residual = _STATE["problem"].joint_residual(value, _STATE["subdivisions"]).ravel()
    return residual[rows]


class ParallelJointResidual:
    """``rows(value, rows)`` batches over a pool; use as a context manager."""

    def __init__(self, problem, subdivisions, directory, workers):
        path = Path(directory) / "parallel-problem.pkl"
        with path.open("wb") as stream:
            pickle.dump(problem, stream, protocol=pickle.HIGHEST_PROTOCOL)
        self.workers = workers
        self._pool = ProcessPoolExecutor(
            workers, initializer=_initialize, initargs=(str(path), subdivisions))

    def evaluate(self, tasks):
        """Yield residual[rows] for each (full value, rows) task, in order."""
        return self._pool.map(_joint_rows, tasks, chunksize=1)

    def verified_against(self, value, expected, rows):
        """True only if a worker reproduces the parent's residual on ``rows``."""
        got = next(iter(self.evaluate([(value, rows)])))
        return bool(np.allclose(got, expected[rows], rtol=1e-9, atol=1e-12))

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
