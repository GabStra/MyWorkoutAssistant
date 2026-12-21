"""Process-pool evaluation of independent hard-margin probes around one linearization point.

The hard-margin finite-difference loops (restoration colors, temporal-chart basis
probes) evaluate many perturbed copies of one pose. Each probe is independent
once a worker's playback replay is seeded at the same linearization point, so
workers hold their own copy of the problem and return only the requested rows.
The first probe of every linearization is recomputed serially by the caller and
must match; any mismatch or pool failure disables the pool, so a stale worker
can never change a Jacobian.
"""
from __future__ import annotations

import os
import pickle
import uuid
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

_STATE = {}
MINIMUM_PARALLEL_ITEMS = 8
_THREAD_VARIABLES = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                     "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")


def default_worker_count():
    """``COUPLED_SOLVER_WORKERS`` overrides; otherwise half the cores, at most 8.

    Batches are latency-bound by one evaluation plus result transfer, so more workers
    only add contention (120 probes: 8 workers 3.6 s, 16 workers 4.0 s, 28 workers 4.8 s).
    """
    configured = os.environ.get("COUPLED_SOLVER_WORKERS")
    if configured not in (None, ""):
        return max(0, int(configured))
    return max(0, min(8, (os.cpu_count() or 1) // 2))


SAMPLER_MAX_WORKERS = 16


def requested_worker_count(sampler_live, live_leased_workers, capacity):
    """Pool size to request and why: ``(workers, reason)``.

    ``COUPLED_SOLVER_WORKERS`` always wins. The device-sampler path keeps scaling with workers
    (warm window 8/12/16 workers: 2.34/2.09/1.77 s, pooled CPU stays flat), so an isolated fit
    asks for up to 16. Any other live lease means concurrent fits are expected, and the
    first-come lease is not fair, so those keep the conservative default.
    """
    if os.environ.get("COUPLED_SOLVER_WORKERS") not in (None, ""):
        return default_worker_count(), "explicit_override"
    if not sampler_live:
        return default_worker_count(), "cpu_default"
    if live_leased_workers > 0:
        return default_worker_count(), "concurrent_fits_expected"
    return max(default_worker_count(), min(SAMPLER_MAX_WORKERS, int(capacity))), "sampler_isolated"


def _initialize(problem_path):
    with open(problem_path, "rb") as stream:
        _STATE["problem"] = pickle.load(stream)


def selected_rows_with_ray_exposures(problem, value, subdivisions, rows, side_obs, _capture=None):
    """``evaluate_selected_rows`` with per-frame foot-ray exposures in the p95 slots.

    The ray restoration exposes each failing foot-ray exposure in an unused row
    of its side's p95 column. Serial and pooled probes share this one definition.
    """
    out = np.asarray(problem.evaluate_selected_rows(
        value, subdivisions, rows, **({} if _capture is None else {"_capture": _capture}))).copy()
    if not side_obs:
        return out
    width = len(problem.labels)
    row_array = np.asarray(rows, dtype=int)
    need_cols = {int(r % width) for r in row_array
                 if int(r % width) in side_obs and int(r // width) >= 1}
    if need_cols:
        angles, degenerate, tolerance = problem.foot_ray_exposure_angles(value)
        grid = out.reshape(-1, width)
        for column in need_cols:
            observations = side_obs[column]
            grid[1:1 + len(observations), column] = np.where(
                degenerate[observations], -np.pi,
                np.deg2rad((tolerance - 0.05) - angles[observations]))
    return out


def _evaluate_chunk(seeds, items, side_obs=None):
    problem = _STATE["problem"]
    results = []
    with problem.hard_margin_difference_replay():
        for value, subdivisions in seeds:
            problem.hard_contract_margins(value, subdivisions=subdivisions)
        for value, subdivisions, rows in items:
            if rows is None:
                results.append(problem.hard_contract_margins(
                    value, subdivisions=subdivisions).ravel())
            else:
                results.append(selected_rows_with_ray_exposures(
                    problem, value, subdivisions, rows, side_obs).ravel()[rows])
    return results


def _evaluate_chunk_split(seeds, items, side_obs, skip, joints):
    """Like ``_evaluate_chunk`` but rows of the ``skip`` families stay zero and the
    sampled poses (``joints`` only) of every requested sample are returned for the
    accelerator that owns those families."""
    problem = _STATE["problem"]
    results = []
    with problem.hard_margin_difference_replay():
        for value, subdivisions in seeds:
            problem.hard_contract_margins(value, subdivisions=subdivisions)
        for value, subdivisions, rows in items:
            capture = {"skip": skip}
            values = selected_rows_with_ray_exposures(
                problem, value, subdivisions, rows, side_obs, _capture=capture).ravel()[rows]
            axes = capture["side_axes"]
            results.append((values, capture["sample_indices"],
                            np.ascontiguousarray(capture["sampled"][:, joints]),
                            {side: np.ascontiguousarray(axis) for side, axis in axes.items()}))
    return results


def _plan_chunk(values):
    """``(plan, prepared payload)`` per value (``coupled_gpu_sampling.build_plan``), or the reason it is unsupported.

    The prepared evaluation payload travels with the plan so the CPU-owned rows never rebuild it."""
    from exercise_motion_pkg.coupled_gpu_sampling import UnsupportedPayload, build_plan

    problem = _STATE["problem"]
    plans = []
    for value in values:
        try:
            prepared = problem._prepare_evaluation_payload(value)
            plan = build_plan(prepared[4])
            plans.append((plan, prepared))
        except UnsupportedPayload as error:
            plans.append(str(error))
        except ValueError as error:  # a reference-path validation failure: let the CPU report it
            plans.append(f"reference validation: {error}")
    return plans


def _evaluate_chunk_precomputed(items, side_obs, skip):
    """CPU-owned rows of probes whose playback samples were produced elsewhere (no resampling)."""
    problem = _STATE["problem"]
    results = []
    with problem.hard_margin_difference_replay():
        for value, subdivisions, rows, precomputed, prepared, extra in items:
            prepared[4]["_injectedSamples"] = extra
            capture = {"skip": skip, "precomputed": precomputed, "prepared": prepared}
            results.append(selected_rows_with_ray_exposures(
                problem, value, subdivisions, rows, side_obs, _capture=capture).ravel()[rows])
    return results


def derivative_payload(kind, problem, value, argument):
    """One finite-difference color's raw geometry; shared by the serial and pooled paths."""
    if kind == "points_y":
        points = problem.rig.decode(problem.coordinates(value))
        return np.ascontiguousarray(points[:, argument, 1])
    if kind == "sampled_y":
        from exercise_motion_pkg.coupled_playback import _sample_playback_domain
        joints, cursors = argument
        payload = problem._prepare_evaluation_payload(value)[4]
        sampled = _sample_playback_domain(payload, cursors, cyclic=problem.cyclic)[0]
        return np.ascontiguousarray(sampled[:, joints, 1])
    if kind == "ray":
        angles, degenerate, _ = problem.foot_ray_exposure_angles(value)
        return np.asarray(angles), np.asarray(degenerate)
    raise ValueError(f"unknown derivative payload kind {kind!r}")


def payloads_equal(left, right):
    if isinstance(left, tuple):
        return all(np.array_equal(a, b) for a, b in zip(left, right))
    return np.array_equal(left, right)


def _derivative_chunk(kind, values, argument):
    problem = _STATE["problem"]
    return [derivative_payload(kind, problem, value, argument) for value in values]


DOMAIN_ERRORS = (ValueError, FloatingPointError, ArithmeticError)


def _evaluate_full_trial(value, subdivisions):
    """Full-grid signed margins of one trial, outside any derivative replay.

    Returns ``("ok", rows)`` or ``("domain", message)`` so a legitimate domain
    rejection surfaces at its original ordinal in the parent's reducer.
    """
    try:
        return "ok", _STATE["problem"].hard_contract_margins(
            value, subdivisions=subdivisions).ravel()
    except DOMAIN_ERRORS as error:
        return "domain", str(error)


class ParallelHardMargins:
    """``evaluate(seeds, items, verify)`` returns one array per item, or None to fall back."""

    def __init__(self, problem, directory, workers):
        # Concurrent solver lanes share one evidence directory, so each pool owns its
        # snapshot file; a shared name was truncated mid-read by sibling pools.
        path = Path(directory) / f"parallel-margins-problem-{os.getpid()}-{uuid.uuid4().hex[:8]}.pkl"
        with path.open("wb") as stream:
            pickle.dump(problem, stream, protocol=pickle.HIGHEST_PROTOCOL)
        self._path = path
        self.workers = workers
        self.failed = False
        self.failure = None
        self._verified = set()
        # Each worker is one core of parallelism; BLAS/OpenMP threads inside
        # every worker would oversubscribe the machine and slow all of them.
        # Children inherit the environment when the pool spawns them.
        self._saved_environment = {name: os.environ.get(name) for name in _THREAD_VARIABLES}
        for name in _THREAD_VARIABLES:
            os.environ[name] = "1"
        self._pool = ProcessPoolExecutor(
            workers, initializer=_initialize, initargs=(str(path),))

    def evaluate(self, seeds, items, verify, side_obs=None, minimum=MINIMUM_PARALLEL_ITEMS):
        """Evaluate ``items`` (value, subdivisions, rows|None) at the seeded linearization.

        ``verify()`` recomputes ``items[0]`` serially; it runs once per distinct
        seed set so each linearization is checked against the parent.
        """
        if self.failed or len(items) < minimum:
            return None
        size = -(-len(items) // self.workers)
        chunks = [items[start:start + size] for start in range(0, len(items), size)]
        try:
            parts = list(self._pool.map(
                _evaluate_chunk, [seeds] * len(chunks), chunks,
                [side_obs] * len(chunks)))
        except Exception as error:
            self.failed = True
            self.failure = f"worker {error!r}"
            return None
        results = [row for part in parts for row in part]
        key = b"".join(np.asarray(value).tobytes() + bytes([subdivisions % 251])
                       for value, subdivisions in seeds)
        if key not in self._verified:
            expected = np.asarray(verify()).ravel()
            if not (results[0].shape == expected.shape
                    and np.allclose(results[0], expected, rtol=1e-9, atol=1e-12)):
                self.failed = True
                same = results[0].shape == expected.shape
                self.failure = (f"mismatch shape {results[0].shape} vs {expected.shape}" if not same else
                                f"mismatch max {float(np.max(np.abs(results[0] - expected))):.3e}")
                return None
            self._verified.add(key)
        return results

    def evaluate_split(self, seeds, items, side_obs, skip, joints, minimum=MINIMUM_PARALLEL_ITEMS):
        """``(cpu_rows, sample_indices, sampled[joints], side_axes)`` per item, or None."""
        if self.failed or len(items) < minimum:
            return None
        size = -(-len(items) // self.workers)
        chunks = [items[start:start + size] for start in range(0, len(items), size)]
        try:
            parts = list(self._pool.map(
                _evaluate_chunk_split, [seeds] * len(chunks), chunks,
                [side_obs] * len(chunks), [tuple(skip)] * len(chunks),
                [list(joints)] * len(chunks)))
        except Exception as error:
            self.failed = True
            self.failure = f"split worker {error!r}"
            return None
        return [row for part in parts for row in part]

    def _map_chunks(self, function, payloads, *constants):
        size = -(-len(payloads) // self.workers)
        chunks = [payloads[start:start + size] for start in range(0, len(payloads), size)]
        try:
            parts = list(self._pool.map(function, chunks, *[[c] * len(chunks) for c in constants]))
        except Exception as error:
            self.failed = True
            self.failure = f"{function.__name__} worker {error!r}"
            return None
        return [row for part in parts for row in part]

    def plan_probes(self, values):
        """Sampler plans, one per value (a string where the payload is outside the supported class)."""
        return None if self.failed or not values else self._map_chunks(
            _plan_chunk, list(values))

    def evaluate_precomputed(self, items, side_obs, skip):
        """CPU-owned rows per ``(value, subdivisions, rows, precomputed)`` item, or None."""
        return None if self.failed or not items else self._map_chunks(
            _evaluate_chunk_precomputed, list(items), side_obs, tuple(skip))

    def derivative_payloads(self, kind, values, argument):
        """Per-color raw payloads in input order, or None when the pool failed."""
        if self.failed:
            return None
        size = -(-len(values) // self.workers)
        chunks = [values[start:start + size] for start in range(0, len(values), size)]
        try:
            parts = list(self._pool.map(
                _derivative_chunk, [kind] * len(chunks), chunks, [argument] * len(chunks)))
        except Exception as error:
            self.failed = True
            self.failure = f"derivative worker {error!r}"
            return None
        return [row for part in parts for row in part]

    def submit_trials(self, items):
        """Futures of ``_evaluate_full_trial`` for ``items`` (value, subdivisions); None if failed."""
        if self.failed:
            return None
        try:
            return [self._pool.submit(_evaluate_full_trial, value, subdivisions)
                    for value, subdivisions in items]
        except Exception as error:
            self.failed = True
            self.failure = f"trial submit {error!r}"
            return None

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
        try:
            self._path.unlink(missing_ok=True)
        except OSError:  # a worker may still be starting on Windows; the file is only a cache
            pass
        for name, value in self._saved_environment.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
