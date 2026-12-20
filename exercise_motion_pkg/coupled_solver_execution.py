"""Process boundary and evidence for the coupled solver (no motion generation).

The worker receives only a locally generated pickle, never an external artifact.
The stdin gate lets the supervisor establish ownership before any solver work.
"""
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import pickle
import signal
import subprocess
import sys
import tempfile
from time import monotonic


def atomic_pickle(path, value):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            pickle.dump(value, stream, protocol=pickle.HIGHEST_PROTOCOL)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def restoration_block_basis(margins, jacobian, row_layout):
    """Propose a small whole-chart search space, NOT a translated derivative.

    One regularized direction per deficient family balances column units locally.
    Historical models may suggest this space, but callers must differentiate
    and separate every row at their actual new base. No observed zero establishes
    structural sparsity. Row-L1 normalization keeps a reduced infinity trust box
    inside the same full-coordinate box.
    """
    import numpy as np

    margins = np.asarray(margins, float)
    if (margins.ndim != 1 or jacobian.shape[0] != margins.size
            or sum(count for _, count in row_layout) != margins.size
            or not np.isfinite(margins).all()
            or not np.isfinite(jacobian.data).all()):
        raise ValueError("invalid block restoration model")
    directions, offset = [], 0
    for _, count in row_layout:
        indices = np.flatnonzero(margins[offset:offset + count] < 0) + offset
        offset += count
        if not len(indices):
            continue
        block = jacobian[indices].toarray()
        scale = np.linalg.norm(block, axis=0)
        scale[scale == 0] = 1.
        normalized = block / scale
        gram = normalized.T @ normalized
        ridge = max(float(np.trace(gram)) / gram.shape[0], 1.) * 1e-6
        direction = np.linalg.solve(
            gram + ridge * np.eye(gram.shape[0]),
            normalized.T @ (-margins[indices])) / scale
        maximum = float(np.max(abs(direction)))
        if maximum > 0:
            directions.append(direction / maximum)
    if not directions:
        raise ValueError("no deficient-family search direction")
    u, singular, _ = np.linalg.svd(np.column_stack(directions), full_matrices=False)
    rank = int(np.sum(singular > np.finfo(float).eps * max(u.shape) * singular[0]))
    basis = u[:, :rank]
    basis /= np.max(np.sum(abs(basis), axis=1))
    if not np.isfinite(basis).all() or not rank:
        raise ValueError("invalid restoration search basis")
    return basis


def run_owned_process(command, *, directory, deadline, cwd=None, memory_limit_bytes=None):
    """Wait only to the absolute deadline; always reap the exact owned child.

    On Windows the existing kill-on-close Job owns descendants too. On POSIX a
    dedicated session owns the process group. Cleanup is also run on interruption.
    """
    from .child_process import ChildProcessOwner

    if monotonic() >= deadline:
        return "deadline", None
    owner = None
    with (Path(directory) / "worker.log").open("wb") as log:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=log, stderr=log,
            cwd=cwd,
            start_new_session=os.name != "nt",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            owner = (ChildProcessOwner(process) if memory_limit_bytes is None else
                     ChildProcessOwner(process, memory_limit_bytes=memory_limit_bytes))
            try:
                process.communicate(b"go\n", timeout=max(0., deadline-monotonic()))
                outcome = "completed"
            except subprocess.TimeoutExpired:
                outcome = "deadline"
        finally:
            if owner is not None:
                owner.close()
            if os.name != "nt":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5.)
            if process.stdin is not None:
                process.stdin.close()
        return outcome, process.returncode


def supervise_source_conic(problem, initial, bounds, *, directory, runtime,
                           seconds, memory_limit_bytes, trial_guard=None, **policy):
    """Run the actual source chart in an owned, pinned, bounded CPU worker.

    Requests are trusted local pickles. A nonzero exit or deadline never loads
    a result. Callers must still establish source admission independently.
    """
    import math
    import shutil
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("finite positive source conic budget required")
    if type(memory_limit_bytes) is not int or memory_limit_bytes <= 0:
        raise ValueError("positive source conic memory budget required")
    directory = Path(directory).resolve()
    directory.mkdir(exist_ok=False, parents=True)
    runtime = Path(runtime).resolve()
    started = monotonic()
    deadline = started+seconds
    package = Path(__file__).resolve().parent
    snapshot = directory / "producer-snapshot" / package.name
    shutil.copytree(package, snapshot, ignore=shutil.ignore_patterns("__pycache__"))
    snapshot_hashes = _source_conic_snapshot_hashes(snapshot)
    atomic_pickle(directory / "request.pkl", dict(
        problem=problem, initial=initial, bounds=bounds, deadline=deadline,
        trial_guard=trial_guard, policy=policy, runtime=str(runtime),
        snapshot_hashes=snapshot_hashes))
    code = ("import sys; from pathlib import Path; "
            "sys.path.insert(0, str(Path(sys.argv[1]) / 'producer-snapshot')); "
            "from exercise_motion_pkg.coupled_solver_execution import "
            "_source_conic_worker; _source_conic_worker()")
    outcome, returncode = run_owned_process(
        [sys.executable, "-B", "-c", code, str(directory)], directory=directory,
        deadline=deadline, memory_limit_bytes=memory_limit_bytes)
    receipt = dict(outcome=outcome, returncode=returncode,
                   seconds=monotonic()-started, wallBudgetSeconds=seconds,
                   memoryLimitBytes=memory_limit_bytes, runtime=str(runtime),
                   admitted=False)
    (directory / "supervisor.json").write_text(json.dumps(receipt), encoding="utf-8")
    if outcome != "completed" or returncode != 0:
        return None
    with (directory / "result.pkl").open("rb") as stream:
        return pickle.load(stream)


def _source_conic_snapshot_hashes(package):
    return {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(package.rglob("*")) if path.is_file()
    }


def _source_conic_worker():
    if sys.stdin.buffer.readline() != b"go\n":
        raise RuntimeError("source conic ownership gate not released")
    directory = Path(sys.argv[1])
    package = directory / "producer-snapshot" / "exercise_motion_pkg"
    if Path(__file__).resolve().parent != package:
        raise RuntimeError("source conic worker did not load from its producer snapshot")
    with (directory / "request.pkl").open("rb") as stream:
        request = pickle.load(stream)
    snapshot_hashes = request.pop("snapshot_hashes")

    def verify_snapshot():
        if _source_conic_snapshot_hashes(package) != snapshot_hashes:
            raise RuntimeError("source conic producer snapshot changed")
        for name, module in tuple(sys.modules.items()):
            if name == "exercise_motion_pkg" or name.startswith("exercise_motion_pkg."):
                origin = getattr(module, "__file__", None)
                if origin is None or not Path(origin).resolve().is_relative_to(package):
                    raise RuntimeError(f"source conic package import escaped snapshot: {name}")

    verify_snapshot()
    sources = {path.name: path.read_bytes() for path in package.glob("*.py")}
    atomic_pickle(directory / "producer-sources.pkl", sources)
    (directory / "producer-hashes.json").write_text(json.dumps({
        name: hashlib.sha256(content).hexdigest() for name, content in sources.items()
    }), encoding="utf-8")
    runtime = Path(request.pop("runtime"))
    sys.path.insert(1, str(runtime))
    import clarabel
    if (clarabel.__version__ != "0.11.1"
            or not Path(clarabel.__file__).resolve().is_relative_to(runtime)):
        raise RuntimeError("isolated pinned Clarabel 0.11.1 required")
    problem = request.pop("problem")
    policy = request.pop("policy")
    policy["require_final_replay"] = True
    result = problem.restore_conic_contract(
        **request, **policy, evidence=SolverEvidence(directory))
    verify_snapshot()
    result["producerSnapshot"] = {
        "root": str(package),
        "sha256": hashlib.sha256(
            json.dumps(snapshot_hashes, sort_keys=True).encode()).hexdigest(),
    }
    atomic_pickle(directory / "result.pkl", result)


def _json_numpy_scalar(value):
    """Preserve numeric evidence emitted by NumPy without hiding other errors."""
    import numpy as np
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


class SolverEvidence:
    def __init__(self, directory, *, checkpoint_name="checkpoint.pkl"):
        self.directory = Path(directory)
        self.checkpoint_name = checkpoint_name
        self.started = monotonic()
        self.totals = {}
        self.counts = {}

    def event(self, event, **fields):
        with (self.directory / "phases.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(dict(event=event, seconds=monotonic()-self.started,
                                         monotonicSeconds=monotonic(), pid=os.getpid(),
                                         **fields), default=_json_numpy_scalar) + "\n")
            stream.flush()

    @contextmanager
    def phase(self, name):
        start = monotonic()
        self.event("begin", phase=name)
        try:
            yield
        finally:
            seconds = monotonic()-start
            self.totals[name] = self.totals.get(name, 0.) + seconds
            self.counts[name] = self.counts.get(name, 0) + 1
            self.event("end", phase=name, elapsedSeconds=seconds)

    def checkpoint(self, value, kind, **metadata):
        atomic_pickle(self.directory / self.checkpoint_name,
                      dict(value=value.copy(), kind=kind, **metadata))
        self.event("checkpoint", kind=kind, **metadata)


class ProfileComplete(Exception):
    """The first linearization was measured; no trial trajectory was evaluated."""


class InitialFeasibilityRequired(ValueError):
    """The seed needs restoration; this is not an infeasibility certificate."""


PARALLEL_PROBE_WINDOW = 256
# A window holds one trial vector per color; bound the resident bytes.
PARALLEL_PROBE_WINDOW_BYTES = 128 * 2**20


def _colored_csr_difference(probe, x, base, bounds, pattern, groups, rows,
                            *, precomputed_stencil=None, selective_probe=None,
                            batch_probe=None, deadline=None):
    """Write nonzero differences into CSR storage without a dense/COO assembly."""
    import numpy as np
    from scipy.optimize._numdiff import _adjust_scheme_to_bounds, _compute_absolute_step
    from scipy.sparse import csr_matrix

    rows = np.asarray(rows, dtype=int)
    if rows.size > 1 and np.any(np.diff(rows) <= 0):
        rows = np.unique(rows)
        precomputed_stencil = None
    stencil = pattern[rows].tocsr() if precomputed_stencil is None else precomputed_stencil
    columns = stencil.indices
    samples = np.repeat(rows, np.diff(stencil.indptr))
    colors = groups[columns]
    order = np.argsort(colors, kind="stable")
    partitions = np.searchsorted(colors[order], np.arange(groups.max()+2))
    steps = _compute_absolute_step(None, x, base, "2-point")
    steps, _ = _adjust_scheme_to_bounds(x, steps, 1, "1-sided", *bounds)
    data = np.empty(len(columns), dtype=float)
    colors = [(start, end) for start, end in zip(partitions[:-1], partitions[1:])
              if start != end]

    def trial_for(start, end):
        indices = order[start:end]
        # Columns outside every sampled row's stencil have no modeled
        # influence on those rows and need not invalidate playback intervals.
        changed = np.unique(columns[indices])
        trial = x.copy()
        trial[changed] += steps[changed]
        return indices, trial, samples[indices]

    def store(indices, trial, sample, values):
        column = columns[indices]
        data[indices] = (values[sample]-base[sample])/(trial[column]-x[column])

    def store_compact(indices, trial, sample, subset, inverse, compact):
        # ``compact`` holds values only at ``subset``; ``inverse`` maps every
        # sampled row of this color to its compact position (no full-length
        # zero buffer per color).
        column = columns[indices]
        data[indices] = (np.asarray(compact)[inverse]-base[sample])/(trial[column]-x[column])

    window = 1
    if batch_probe is not None and selective_probe is not None:
        window = int(max(8, min(PARALLEL_PROBE_WINDOW,
                                PARALLEL_PROBE_WINDOW_BYTES // max(8*len(x), 1))))
    for first in range(0, len(colors), window):
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError("coupled restoration deadline")
        work = [trial_for(start, end) for start, end in colors[first:first + window]]
        batch = None
        if window > 1:
            uniques = [np.unique(sample, return_inverse=True) for _, _, sample in work]
            batch = batch_probe(x, [(trial, unique[0])
                                    for (_, trial, _), unique in zip(work, uniques)])
        for number, (indices, trial, sample) in enumerate(work):
            if batch is not None:
                subset, inverse = uniques[number]
                store_compact(indices, trial, sample, subset, inverse, batch[number])
                continue
            if selective_probe is not None:
                values = selective_probe(trial, np.unique(sample))
            else:
                values = probe(trial)
            store(indices, trial, sample, values)
    counts = np.zeros(len(base), dtype=stencil.indptr.dtype)
    counts[rows] = np.diff(stencil.indptr)
    indptr = np.r_[0, np.cumsum(counts, dtype=counts.dtype)]
    result = csr_matrix((data, columns, indptr), shape=pattern.shape)
    result.eliminate_zeros()
    return result


# Frozen dense wave latency: widths 2-4 cost 0.49-0.51 s, 5 costs 0.60 s, 6+ 0.9 s+. Across
# the 18 retained backtrack prefixes fixed width 4 needs 24 waves; 2-4-2 needs 32.
TRIAL_WAVE_WIDTHS = (4,)
# Near-feasible scalar restoration aims every unprotected selected row, not only
# the failing ones, this far inside its bound so one microscopic negative does not
# become the next iteration's deficit. Applied only while every deficit is within
# NEAR_FEASIBLE_DEFICIT (100x the margin); any failure retries the original LP.
INTERIOR_TARGET_MARGIN = 1e-8
BREACH_WITNESSES_PER_FAMILY = 8
# Row curvature measured by rejected or accepted trials describes the row, not one
# linearization center; relinearizing at a point a fraction of a step away keeps it.
CURVATURE_RETENTION_PER_LINEARIZATION = 1.0
# A row that fell below its linear model is concave along the step: its loss is
# quadratic in the step on its own stencil.  The safety factor keeps the tangent ball
# a corrected step is pulled into inside the measured one.
CONCAVE_LOSS_SAFETY = 1.5
CONCAVE_PROJECTION_SWEEPS = 3
# Tangent-ball outer approximation needs enough supporting facets to converge
# in high-dimensional stencils; permit bounded LP refinement before fallback.
CONCAVE_BALL_CUT_ITERATIONS = 24
# The loss is the row's own only if the step moved its stencil.  A stencil that
# carried less than this share of the step did not take part in it: what the row
# lost there is rounding, and a coefficient fitted to it grows without bound as
# steps shrink.
CONCAVE_MIN_STENCIL_SHARE = 1e-6
# A retained linear model stays valid only while every accepted step keeps the
# measured ratio above .75 and the position within .005 of its center; the cap
# bounds repeated reuse beyond those measured guards.
LINEARIZATION_REUSE_LIMIT = 6
EVALUATION_CREDIT_CEILING_FACTOR = 4
EVALUATION_CREDIT_MIN_RELATIVE_GAIN = 0.05
NEAR_FEASIBLE_DEFICIT = 1e-6
LOCAL_DIRECTION_ENV_VAR = "EXERCISE_MOTION_RESTORATION_DIRECTION"
LOCAL_DIRECTION_ELASTIC_TOLERANCE = 1e-12


def local_direction_enabled():
    """Opt-in: a restoration step first tries only coordinates that touch violated rows."""
    return os.environ.get(LOCAL_DIRECTION_ENV_VAR, "").strip() == "local"


def lifted_lp_enabled():
    """Factor each unfixed episode's shared mean-height derivative out of the LP rows (opt-out)."""
    return os.environ.get(LP_LIFT_ENV_VAR, "").strip().lower() not in {"off", "0", "false", "none"}


def lifted_shared_height_lp(matrix, rhs, cost, bounds, options, n_step, row_groups):
    """The direction LP with each episode's shared derivative row factored out, or ``(None, report)``.

    Rows of one episode share ``A_r = R_r + u_r g^T`` (one mean of keyframe heights enters every
    sample row through the same signed coefficient row ``g``). ``z = g^T d`` is one free variable;
    the rows keep ``R_r d + u_r z`` with their slack, bounds, penalty and right-hand side untouched,
    ``R = A - u g^T`` exactly. The step is rebuilt on the ORIGINAL matrix and rejected unless every
    original constraint holds; any failure returns None so the caller solves the original LP.
    """
    import time as _time
    import numpy as np
    from scipy.optimize import linprog, OptimizeResult
    from scipy.sparse import csr_matrix, hstack, vstack
    from scipy.stats import mode

    report = {}
    started = _time.perf_counter()
    row_groups = np.asarray(row_groups)
    A = matrix.tocsr()
    u_entries, g_rows, lifted_rows = [], [], []
    for group in np.unique(row_groups[row_groups >= 0]):
        rows = np.flatnonzero(row_groups == group)
        if rows.size < LIFT_MINIMUM_ROWS:
            continue
        block = A[rows][:, :n_step].toarray()
        counts = np.count_nonzero(block, axis=0)
        if not counts.any():
            continue
        dominant_col = int(np.argmax(counts))
        sign = np.sign(block[:, dominant_col])
        sign[sign == 0] = 1.
        # Estimate the shared row vector from an evenly spaced slice (<=25 rows) instead
        # of running scipy.stats.mode over the full dense block; membership and exact
        # reconstruction are still checked against every row of A below.
        sample_idx = (np.linspace(0, rows.size - 1, 25, dtype=int)
                      if rows.size > 25 else np.arange(rows.size))
        for _ in range(2):
            sample_block = block[sample_idx] * sign[sample_idx, None]
            g = np.asarray(mode(sample_block, axis=0, keepdims=False).mode, dtype=float)
            pos = np.sum(block == g, axis=1)
            neg = np.sum(block == -g, axis=1)
            sign = np.where(pos >= neg, 1., -1.)
        support = int(np.count_nonzero(g))
        if support < LIFT_MINIMUM_SUPPORT:
            continue
        agree = np.sum((block == sign[:, None]*g) & (g != 0), axis=1)
        member = agree >= support/2
        if member.sum() < LIFT_MINIMUM_ROWS:
            continue
        u = np.zeros(A.shape[0])
        u[rows[member]] = sign[member]
        u_entries.append(u)
        g_rows.append(g)
        lifted_rows.append(int(member.sum()))
    if not g_rows:
        return None, dict(reason="no shared derivative row")
    U = csr_matrix(np.stack(u_entries, axis=1))                      # [rows, groups]
    G = csr_matrix(np.pad(np.stack(g_rows), ((0, 0), (0, A.shape[1] - n_step))))   # [groups, columns]
    R = (A - U @ G).tocsr()
    R.eliminate_zeros()
    count = len(g_rows)
    lifted = hstack((R, U), format="csr")
    equality = hstack((-G, csr_matrix(np.eye(count))), format="csr")
    nnz_before, nnz_after = int(A.nnz), int(lifted.nnz + equality.nnz)
    report.update(groups=count, liftedRows=lifted_rows, nnzBefore=nnz_before, nnzAfter=nnz_after,
                  prepSeconds=_time.perf_counter() - started)
    if nnz_after > LIFT_MINIMUM_REDUCTION*nnz_before:
        report["reason"] = "no meaningful reduction"
        return None, report
    solve_started = _time.perf_counter()
    result = linprog(np.r_[cost, np.zeros(count)], A_ub=lifted, b_ub=rhs, A_eq=equality,
                     b_eq=np.zeros(count), bounds=list(bounds) + [(None, None)]*count,
                     method="highs", options=dict(options))
    report["solveSeconds"] = _time.perf_counter() - solve_started
    if not result.success:
        report["reason"] = f"lifted LP status {result.status}"
        return None, report
    x = np.asarray(result.x[:len(cost)], dtype=float)
    violation = float(np.max(A @ x - rhs)) if A.shape[0] else 0.
    lower = np.array([-np.inf if b[0] is None else b[0] for b in bounds])
    upper = np.array([np.inf if b[1] is None else b[1] for b in bounds])
    outside = float(max(np.max(lower - x), np.max(x - upper), 0.))
    report.update(maximumViolation=violation, boundViolation=outside)
    if not np.isfinite(x).all() or violation > LIFT_FEASIBILITY_TOLERANCE or outside > LIFT_FEASIBILITY_TOLERANCE:
        report["reason"] = "reconstruction violates the original constraints"
        return None, report
    return OptimizeResult(x=x, fun=float(cost @ x), success=True, status=0,
                          message="lifted shared-height LP", nit=result.nit), report


LP_LIFT_ENV_VAR = "EXERCISE_MOTION_LP_LIFT"
LIFT_MINIMUM_ROWS = 8
LIFT_MINIMUM_SUPPORT = 32
LIFT_MINIMUM_REDUCTION = 0.8      # use the lifted model only when it holds <= 80% of the nonzeros
LIFT_FEASIBILITY_TOLERANCE = 1e-7
TRIAL_SPECULATION_HEADROOM_SECONDS = 3.0


def restore_feasibility(margins, initial, bounds, sparse, deadline, evidence,
                        *, checkpoint_value=lambda x: x, max_nfev=60,
                        trial_guard=None, row_layout=None, norm_constraints=None,
                        difference_replay=None, coloring_stencil=None, linearization_feedback=None,
                        phase_local_direction=None, family_width=None,
                        selective_margins=None, dense_row_jacobian=None,
                        family_protected=False, parallel_probe=None,
                        trial_batch=None,
                        shared_row_groups=None,
                        stall_patience=None,
                        stall_min_relative_improvement=0.0):
    """Restore deficits without trading away any initially satisfied hard row.

    Restoration iterates are diagnostic, not feasible checkpoints. The caller
    owns margin units/limits and the production sampling clock. A bounded stop
    without all margins satisfied is not evidence that the problem is infeasible.
    Signed-margin linearizations constrain protected rows before proposing a
    step. Exact nonlinear rejection remains authoritative.
    ``trial_guard`` optionally vetoes nonlinear trials using independent
    serialized checks; it is never evaluated as a finite-difference residual.
    ``norm_constraints`` reads the latest margins evaluation's (row_ids, data),
    with data columns (vx, vy, vz, lower_length, upper_length). Bounds may
    depend on the parameters. It must describe the exact scalar production
    rows; it does not supply alternative admission thresholds.
    """
    import numpy as np

    def checked(x):
        if monotonic() >= deadline:
            raise TimeoutError("coupled restoration deadline")
        result = np.asarray(margins(x), dtype=float).ravel()
        if not np.isfinite(result).all():
            raise ValueError("nonfinite hard constraint margins")
        return result

    seed = checked(initial)
    if np.all(seed >= 0.):
        return initial.copy() if trial_guard is None or trial_guard(initial) else None
    if family_protected and family_width is not None:
        protected = np.broadcast_to(
            (seed.reshape(-1, family_width) >= 0.).all(axis=0),
            (len(seed) // family_width, family_width),
        ).ravel().copy()
    else:
        protected = seed >= 0.
    evidence.event("restoration_required", violatedRows=int((seed < 0.).sum()),
                   minimumMargin=float(seed.min()))
    restoration = SolverEvidence(evidence.directory, checkpoint_name="restoration.pkl")
    restoration.totals = evidence.totals
    restoration.counts = evidence.counts

    def preserves_satisfied_rows(current):
        rejected = np.flatnonzero(protected & (current < 0.))
        if rejected.size:
            worst = rejected[np.argsort(current[rejected])[:16]]
            evidence.event(
                "restoration_protected_rejection", violatedRows=int(rejected.size),
                worstRows=worst.tolist(), margins=current[worst].tolist())
        return not rejected.size

    try:
        fit = _constrained_restoration(
            checked, initial, bounds, sparse, deadline, restoration,
            protected, preserves_satisfied_rows, checkpoint_value, max_nfev,
            trial_guard=trial_guard, row_layout=row_layout,
            norm_constraints=norm_constraints, difference_replay=difference_replay,
            coloring_stencil=coloring_stencil, linearization_feedback=linearization_feedback,
            phase_local_direction=phase_local_direction, family_width=family_width,
            selective_margins=selective_margins, dense_row_jacobian=dense_row_jacobian,
            parallel_probe=parallel_probe, trial_batch=trial_batch,
            shared_row_groups=shared_row_groups,
            stall_patience=stall_patience,
            stall_min_relative_improvement=stall_min_relative_improvement)
    except TimeoutError:
        evidence.event("restoration_stopped", reason="deadline", feasible=False)
        raise
    remaining = checked(fit.x)
    feasible = bool(np.all(remaining >= 0.)
                    and (trial_guard is None or trial_guard(fit.x)))
    evidence.event("restoration_stopped", reason=str(fit.message), feasible=feasible,
                   violatedRows=int((remaining < 0.).sum()),
                   minimumMargin=float(remaining.min()))
    return fit.x.copy() if feasible else None


def restoration_family_regressions(before, after, row_layout):
    """Report every family whose worst or total deficit increased."""
    import numpy as np

    before, after = np.asarray(before), np.asarray(after)
    if before.shape != after.shape or before.ndim != 1:
        raise ValueError("family rows must have identical vector shape")
    offset, regressions = 0, []
    for name, count in row_layout:
        if not isinstance(count, (int, np.integer)) or count <= 0:
            raise ValueError("invalid family row count")
        old = np.maximum(-before[offset:offset+count], 0.)
        new = np.maximum(-after[offset:offset+count], 0.)
        if len(old) != count or not np.isfinite(old).all() or not np.isfinite(new).all():
            raise ValueError("invalid family rows")
        if new.sum() > old.sum() or new.max() > old.max():
            regressions.append(name)
        offset += count
    if offset != len(before):
        raise ValueError("family layout must cover every production row")
    return regressions


def restoration_tradeoff_filter(before, after, row_layout, relative_budget, family_weights=None):
    """Dimensionless local feasibility filter, never a final-motion tolerance.

    Normalize each failing family's sum and peak by the immutable trial base.
    Require aggregate normalized improvement and bound every family's temporary
    regression. Previously passing rows are still exact hard constraints.
    """
    import numpy as np

    if not np.isfinite(relative_budget) or not 0 < relative_budget <= 1:
        raise ValueError("tradeoff budget must be in (0, 1]")
    restoration_family_regressions(before, after, row_layout)
    before, after = np.asarray(before), np.asarray(after)
    ratios, offset = [], 0
    for name, count in row_layout:
        old = np.maximum(-before[offset:offset+count], 0.)
        new = np.maximum(-after[offset:offset+count], 0.)
        if old.sum() > 0:
            ratios.append((name, float(new.sum()/old.sum()), float(new.max()/old.max())))
        offset += count
    protected_failures = int(np.sum((before >= 0) & (after < 0)))
    weights = family_weights or {}
    mean_total = float(np.average([r[1] for r in ratios],
                                  weights=[weights.get(r[0], 1.) for r in ratios])) if ratios else 0.
    worst_peak = max((r[2] for r in ratios), default=0.)
    within_budget = all(max(total, peak) <= 1+relative_budget
                        for _, total, peak in ratios)
    improves = mean_total < 1.
    return dict(
        passed=bool(not protected_failures and within_budget and improves),
        relativeBudget=float(relative_budget), normalizedMeanTotal=mean_total,
        normalizedWorstPeak=worst_peak, protectedRowFailures=protected_failures,
        withinBudget=within_budget, familyRatios=ratios,
        finalMotionAdmission=False)


class RetryableConicProposalError(RuntimeError):
    """A trust box failed to yield a proposal, not a proof of infeasibility."""


def bounded_nonlinear_acceptance(base, base_margins, protected, propose, predict,
                                 separate, *, identity, expected_identity,
                                 deadline, evidence, radius=.1, max_trials=6,
                                 trial_guard=None, row_layout=None,
                                 failed_family_tradeoff=0., model_step_guard=None,
                                 trust_step_size=None, refine_rejected_model=None,
                                 max_ray_contractions=0, family_weights=None):
    """Try bounded models at one immutable reference, never promote a motion.

    ``propose(radius)`` returns a displacement for that infinity-norm box.
    Numerical bound overshoot is contracted before prediction and separation.
    ``predict(step)`` must separate the complete saved model, not its working
    set. ``separate`` must return every production row in the bound identity's
    order. Identity includes reference, producer, clock and row provenance.
    A returned restoration step requires relinearization before another step
    and independent serialized admission before becoming usable motion.
    """
    import numpy as np

    x = np.asarray(base, dtype=float).copy()
    current = np.asarray(base_margins, dtype=float).copy()
    protected = np.asarray(protected, dtype=bool).copy()
    if (x.ndim != 1 or current.ndim != 1 or not current.size
            or protected.shape != current.shape or not np.isfinite(x).all()
            or not np.isfinite(current).all() or np.any(current[protected] < 0.)
            or not np.isfinite(radius) or radius <= 0 or max_trials < 1
            or type(max_ray_contractions) is not int or max_ray_contractions < 0):
        raise ValueError("invalid bounded nonlinear reference")

    def check_identity():
        if identity() != expected_identity:
            raise ValueError("linearization reference/producer identity changed")
        if monotonic() >= deadline:
            raise TimeoutError("bounded nonlinear acceptance deadline")

    def checked_rows(value):
        rows = np.asarray(value, dtype=float)
        if rows.shape != current.shape or not np.isfinite(rows).all():
            raise ValueError("nonfinite or changed production rows")
        return rows

    check_identity()
    if not 0 <= failed_family_tradeoff <= 1 or (
            failed_family_tradeoff and row_layout is None):
        raise ValueError("invalid failed-family tradeoff policy")
    reproduced = checked_rows(separate(x.copy()))
    check_identity()
    if not np.array_equal(reproduced, current):
        raise ValueError("saved linearization base margins changed")
    merit = float(np.maximum(-current, 0.).sum())
    retry_step = None
    contractions = 0
    for iteration in range(max_trials):
        check_identity()
        if retry_step is None:
            contractions = 0
            try:
                step = np.asarray(propose(radius), dtype=float).copy()
            except RetryableConicProposalError as failure:
                evidence.event("bounded_proposal_retry", iteration=iteration, radius=radius,
                               reason=str(failure), admitted=False)
                radius *= .25
                continue
        else:
            step, retry_step = retry_step, None
        check_identity()
        if step.shape != x.shape or not np.isfinite(step).all():
            raise ValueError("invalid bounded proposal")
        largest = (float(np.max(abs(step), initial=0.)) if trust_step_size is None
                   else float(trust_step_size(step, radius)))
        if largest > radius:
            step *= radius/largest
            if trust_step_size is None:
                step = np.clip(step, -radius, radius)
            evidence.event("bounded_proposal_contraction", maximumRawStep=largest,
                           radius=radius)
        prediction = checked_rows(predict(step.copy()))
        predicted_reduction = merit-float(np.maximum(-prediction, 0.).sum())
        model_regressions = (restoration_family_regressions(current, prediction, row_layout)
                             if row_layout is not None else [])
        model_filter = (restoration_tradeoff_filter(
            current, prediction, row_layout, failed_family_tradeoff, family_weights)
            if failed_family_tradeoff else None)
        if model_filter is not None:
            predicted_reduction = 1.-model_filter["normalizedMeanTotal"]
        model_guard_passed = model_step_guard is None or bool(model_step_guard(step.copy()))
        if (np.any(prediction[protected] < 0.) or predicted_reduction <= 0.
                or not model_guard_passed
                or (not model_filter["passed"] if model_filter is not None
                    else bool(model_regressions))):
            failures = np.flatnonzero(protected & (prediction < 0.))
            atomic_pickle(evidence.directory / f"model-rejection-{iteration}.pkl",
                          dict(base=x.copy(), step=step.copy(), predicted=prediction,
                               protectedFailures=failures, identity=expected_identity,
                               familyRegressions=model_regressions,
                               radius=radius, admitted=False, acceptedRestorationStep=False))
            evidence.event("bounded_model_rejection", iteration=iteration, radius=radius,
                           protectedFailures=int(failures.size),
                           minimumProtectedPrediction=float(prediction[protected].min())
                           if protected.any() else None,
                           modelGuardPassed=model_guard_passed,
                           predictedReduction=predicted_reduction)
            radius *= .25
            continue
        check_identity()
        trial = x+step
        candidate = checked_rows(separate(trial.copy()))
        check_identity()
        reduction = merit-float(np.maximum(-candidate, 0.).sum())
        failed = np.flatnonzero(protected & (candidate < 0.))
        regressions = (restoration_family_regressions(current, candidate, row_layout)
                       if row_layout is not None else [])
        candidate_filter = (restoration_tradeoff_filter(
            current, candidate, row_layout, failed_family_tradeoff, family_weights)
            if failed_family_tradeoff else None)
        if candidate_filter is not None:
            reduction = 1.-candidate_filter["normalizedMeanTotal"]
        ratio = reduction/predicted_reduction
        safe = not failed.size and (
            candidate_filter["passed"] if candidate_filter is not None else not regressions)
        if safe and reduction > 0. and ratio > .05 and trial_guard is not None:
            safe = bool(trial_guard(trial.copy())) and safe
        check_identity()
        accepted = bool(safe and reduction > 0. and ratio > .05)
        error = prediction-candidate
        record = dict(base=x.copy(), value=trial, margins=candidate,
                      predicted=prediction, radius=radius, ratio=ratio,
                      predictedReduction=predicted_reduction, actualReduction=reduction,
                      protectedFailures=failed, familyRegressions=regressions, modelError=error,
                      modelTradeoffFilter=model_filter, nonlinearTradeoffFilter=candidate_filter,
                      reductionMetric=("normalized_family_mean" if candidate_filter is not None
                                       else "sum_deficits"),
                      identity=expected_identity, acceptedRestorationStep=accepted,
                      admitted=False, requiresRelinearization=accepted)
        atomic_pickle(evidence.directory / f"bounded-trial-{iteration}.pkl", record)
        evidence.event("bounded_nonlinear_trial", iteration=iteration, radius=radius,
                       protectedFailures=int(failed.size), ratio=ratio,
                       actualReduction=reduction, predictedReduction=predicted_reduction,
                       maximumModelError=float(np.max(abs(error))),
                       acceptedRestorationStep=accepted, admitted=False)
        if accepted:
            return record
        if refine_rejected_model is not None and refine_rejected_model(record):
            continue
        # A smaller box reoptimizes the direction and can land on the same
        # nonlinear boundary again. Try the interior of this particular ray
        # instead. The retry consumes a normal trial and rechecks every gate.
        if predicted_reduction > 0. and contractions < max_ray_contractions:
            contractions += 1
            retry_step = .5 * step
            evidence.event("bounded_rejected_ray_contraction", iteration=iteration,
                           radius=radius, contractions=contractions, admitted=False)
            continue
        radius *= .25
    return None


def contract_protected_model(step, predict, protected, *, max_contractions=8):
    """Find a strictly checked dyadic contraction, without changing tolerances.

    Solver feasibility tolerances do not certify the returned point. Contract
    toward the already checked base and evaluate every model row again. This
    does not assume convexity of lower norm bounds and does not certify the
    nonlinear artifact. If no checked point is found, retain the original
    proposal for the ordinary fail-closed rejection path.
    """
    import numpy as np

    original = np.asarray(step, dtype=float).copy()
    candidate = original.copy()
    for count in range(max_contractions + 1):
        rows = np.asarray(predict(candidate), dtype=float)
        if rows.shape != protected.shape or not np.isfinite(rows).all():
            raise ValueError("invalid complete model prediction")
        if np.all(rows[protected] >= 0.):
            return candidate, count
        candidate *= .5
    return original, None


def bounded_conic_restoration(initial, separate, linearize, *, identity,
                              expected_identity, bounds, deadline, evidence,
                              trial_guard, radius=.1, max_bases=3,
                              max_trials=4, max_active_sets=6,
                              minimum_relative_reduction=.01,
                              checkpoint_value=lambda value: value,
                              failed_family_tradeoff=0., model_step_guard=None,
                              chart_trust_box=None, on_accepted=None,
                              max_ray_contractions=0, family_weights=None,
                              exact_guard_cuts=None, initial_guard_cuts=None):
    """Bounded restoration, with a new model at EVERY accepted base.

    ``linearize(x)`` returns base, margins, jacobian, norm_rows, norm_vectors,
    norm_jacobian, row_layout and identity. The identity callback must bind all
    source/producer/row provenance. The caller must run this inside an owned,
    memory-limited worker: cooperative deadlines cannot interrupt native code.
    The mandatory guard owns independent serialized checks, not model checks.
    Returned checkpoints are restoration evidence, never motion admission.
    """
    import numpy as np

    if (trial_guard is None or min(max_bases, max_trials, max_active_sets) < 1
            or not 0 < minimum_relative_reduction < 1):
        raise ValueError("invalid bounded conic policy")
    x = np.asarray(initial, dtype=float).copy()
    lower, upper = np.broadcast_arrays(*bounds, x)[:2]

    def check():
        if identity() != expected_identity:
            raise ValueError("source/producer/row identity changed")
        if monotonic() >= deadline:
            raise TimeoutError("bounded conic deadline")

    check()
    current = np.asarray(separate(x.copy()), dtype=float)
    if (current.ndim != 1 or not current.size or not np.isfinite(current).all()
            or not np.isfinite(x).all() or np.any(x < lower) or np.any(x > upper)):
        raise ValueError("invalid conic base")
    protected = current >= 0.
    accepted = []
    for iteration in range(max_bases):
        check()
        if np.all(current >= 0.):
            break
        with evidence.phase("fresh_conic_linearization"):
            model = linearize(x.copy())
        check()
        if (model["identity"] != expected_identity
                or not np.array_equal(model["base"], x)
                or not np.array_equal(model["margins"], current)):
            raise ValueError("stale conic linearization identity/base")
        active = restoration_active_rows(current, protected, model["row_layout"])
        ids = model["norm_rows"]
        reserve = np.zeros_like(current)
        refinements = {}
        cut_base = x.copy()
        cut_identity = expected_identity
        exact_planes = (None if initial_guard_cuts is None
                        else initial_guard_cuts(x.copy(), bounds))
        check()
        boundary_planes = {}

        def refine_rejected_model(record):
            nonlocal exact_planes, cut_base, cut_identity
            if cut_identity != expected_identity or not np.array_equal(cut_base, x):
                exact_planes = None
                cut_base = x.copy()
                cut_identity = expected_identity
            if exact_guard_cuts is not None:
                updated_planes = exact_guard_cuts(x.copy(), bounds)
                if updated_planes is not None:
                    exact_planes = updated_planes
                    evidence.event("conic_guard_cuts_relinearized",
                                   baseDigest=hashlib.sha256(
                                       np.asarray(x, dtype=np.float64).tobytes()).hexdigest(),
                                   cutCount=len(updated_planes[0]), admitted=False)
                    check()
                    return True
            failed = record["protectedFailures"]
            box = record["radius"]
            if not len(failed) or refinements.get(box, 0) >= 2:
                return False
            # A reserve capped by the available slack cannot repair a row
            # already on its boundary. Add a directional secant at that
            # witness instead; unlike a positive reserve it keeps zero
            # feasible. This is only a search cut, not a certificate.
            step = record["value"] - x
            squared_step = float(step @ step)
            boundary = failed[current[failed] == 0.]
            cut_rows = []
            if squared_step > 0.:
                for row in boundary:
                    gradient = model["jacobian"][int(row)].toarray().ravel()
                    mismatch = float(gradient @ step - record["margins"][row])
                    if mismatch > 0.:
                        boundary_planes.setdefault(box, []).append(
                            gradient - (2. * mismatch / squared_step) * step)
                        cut_rows.append(int(row))
            previous = reserve[failed]
            updated = np.minimum(.5 * current[failed], np.maximum(
                2. * previous, 2. * np.maximum(record["modelError"][failed], 0.)))
            changed = updated > previous
            if not changed.any() and not cut_rows:
                return False
            rows = failed[changed]
            reserve[rows] = updated[changed]
            active[rows] = True
            refinements[box] = refinements.get(box, 0) + 1
            evidence.event("conic_nonlinear_model_refinement", base=iteration,
                           radius=box, rows=rows.tolist(), reserve=reserve[rows].tolist(),
                           boundaryCutRows=cut_rows,
                           admitted=False)
            return True

        def predict(step):
            rows = np.asarray(current + model["jacobian"] @ step).copy()
            data = model["norm_vectors"] + np.einsum(
                "ijk,k->ij", model["norm_jacobian"], step)
            lengths = np.linalg.norm(data[:, :3], axis=1)
            norm_margins = np.minimum(data[:, 4]-lengths, lengths-data[:, 3])
            # An active SOC can return a slightly negative margin at solver
            # precision. In particular a zero-margin source envelope cannot
            # reliably be repaired by scaling a tangent step toward zero.
            # Canonicalize only the proposal model; nonlinear and serialized
            # rows retain their strict sign and original units.
            magnitude = np.maximum.reduce((lengths, abs(data[:, 3]), abs(data[:, 4])))
            dust = protected[ids] & (norm_margins < 0.) & (
                norm_margins >= -1e-10 * magnitude)
            rows[ids] = np.where(dust, 0., norm_margins)
            return rows

        def propose(box):
            chart_box = None if chart_trust_box is None else chart_trust_box(x, box)
            step_lo, step_hi = ((None, None) if chart_box is not None else
                                (np.maximum(lower-x, -box), np.minimum(upper-x, box)))
            # Keep zero feasible while giving locally nonlinear protected
            # witnesses some room inside the affine/SOC proposal boundary.
            guarded_vectors = model["norm_vectors"].copy()
            guarded_vectors[:, 3] += reserve[ids]
            guarded_vectors[:, 4] -= reserve[ids]
            for active_iteration in range(max_active_sets):
                check()
                result = conic_restoration_direction(
                    current-reserve, model["jacobian"], protected, np.flatnonzero(active),
                    ids, guarded_vectors, model["norm_jacobian"],
                    step_lo, step_hi, chart_box=chart_box,
                    seconds=min(30., deadline-monotonic()),
                    row_layout=model["row_layout"],
                    rms_envelope=model.get("rms_envelope"),
                    failed_family_tradeoff=failed_family_tradeoff, family_weights=family_weights,
                    exact_guard_planes=proposal_planes(box))
                check()
                evidence.event("conic_active_set", base=iteration,
                               selectedRows=int(active.sum()),
                               diagnostics=result["diagnostics"])
                atomic_pickle(
                    evidence.directory / f"conic-subproblem-{iteration}-{active_iteration}.pkl",
                    dict(result=result, identity=expected_identity, admitted=False,
                         acceptedRestorationStep=False))
                status = result["diagnostics"]["status"]
                if status not in ("Solved", "AlmostSolved"):
                    if status in ("InsufficientProgress", "NumericalError", "MaxIterations"):
                        raise RetryableConicProposalError(f"conic status: {status}")
                    raise RuntimeError(f"conic solve did not complete: {status}")
                if not np.isfinite(result["step"]).all():
                    raise ValueError("nonfinite conic proposal")
                if status == "AlmostSolved":
                    # A search direction, never a feasibility certificate.
                    # Full model separation, protected-row contraction, the
                    # nonlinear filter and independent guard still apply below.
                    evidence.event("approximate_conic_direction",
                                   solverCertified=False,
                                   fullModelAndNonlinearGuardRequired=True)
                if chart_box is None:
                    step = np.clip(result["step"], step_lo, step_hi)
                else:
                    basis, chart_lo, chart_hi = chart_box
                    step = result["step"]
                    correction = basis @ step
                    # Scaling toward zero preserves cancellation between modes.
                    # Clipping coefficients does not preserve the mapped box.
                    outside_hi = correction > chart_hi
                    outside_lo = correction < chart_lo
                    if outside_hi.any() or outside_lo.any():
                        fraction = min(
                            np.min(chart_hi[outside_hi] / correction[outside_hi], initial=1.),
                            np.min(chart_lo[outside_lo] / correction[outside_lo], initial=1.))
                        step = step * np.nextafter(fraction, 0.)
                rows = predict(step)
                atomic_pickle(
                    evidence.directory /
                    f"conic-proposal-{iteration}-{float(box).hex()}-{active_iteration}.pkl",
                    dict(result=result, clippedStep=step, predicted=rows,
                         active=active.copy(), identity=expected_identity,
                         admitted=False, acceptedRestorationStep=False))
                # All deficits start active. No omitted negative prediction is
                # allowed, including individually sampled protected witnesses.
                omitted = (~active) & (rows < 0.)
                if not omitted.any():
                    contracted, count = contract_protected_model(step, predict, protected)
                    if count:
                        evidence.event("conic_protected_model_contraction",
                                       base=iteration, contractions=count,
                                       scale=2.**-count, admitted=False)
                    return contracted
                active[omitted] = True
            raise RetryableConicProposalError("conic active-set budget exhausted")

        def proposal_planes(box):
            if box not in boundary_planes:
                return exact_planes
            gradients = np.vstack(boundary_planes[box])
            margins = np.zeros(len(gradients))
            if exact_planes is not None:
                margins = np.r_[exact_planes[0], margins]
                gradients = np.vstack((exact_planes[1], gradients))
            return margins, gradients

        directory = evidence.directory / f"conic-base-{iteration}"
        directory.mkdir(exist_ok=False)

        def chart_step_size(step, box):
            basis, chart_lo, chart_hi = chart_trust_box(x, box)
            correction = basis @ step
            magnitude = abs(correction)
            extent = np.where(correction < 0, -chart_lo, chart_hi)
            ratio = np.divide(magnitude, extent, out=np.zeros_like(magnitude),
                              where=extent > 0)
            ratio[(extent == 0) & (magnitude > 0)] = np.inf
            return box * np.max(ratio, initial=0.)

        record = bounded_nonlinear_acceptance(
            x, current, protected, propose, predict, separate,
            identity=identity, expected_identity=expected_identity,
            deadline=deadline, evidence=SolverEvidence(directory),
            radius=radius, max_trials=max_trials, trial_guard=trial_guard,
            row_layout=model["row_layout"],
            trust_step_size=None if chart_trust_box is None else chart_step_size,
            model_step_guard=(None if model_step_guard is None else
                              lambda step: model_step_guard(model, step)),
            failed_family_tradeoff=failed_family_tradeoff,
            refine_rejected_model=refine_rejected_model,
            max_ray_contractions=max_ray_contractions, family_weights=family_weights)
        if record is None:
            break
        check()
        merit = float(np.maximum(-current, 0.).sum())
        x, current = record["value"].copy(), record["margins"].copy()
        if on_accepted is not None:
            on_accepted(x.copy())
        protected |= current >= 0.
        accepted.append(record)
        evidence.checkpoint(checkpoint_value(x), "accepted_restoration", admitted=False,
                            identity=expected_identity, base=iteration)
        relative_reduction = (record["actualReduction"] if failed_family_tradeoff
                              else record["actualReduction"] / merit)
        # A guard-contracted step can yield a small absolute improvement
        # despite an accurate model. This is not a stationarity test.
        if relative_reduction < minimum_relative_reduction and record["ratio"] < .75:
            evidence.event("conic_stopped", reason="tiny_relative_progress",
                           reduction=relative_reduction, ratio=record["ratio"])
            break
        radius = record["radius"]
        # Deliberately discard the old Jacobian, active set and norm derivatives.
    return dict(value=x, margins=current, accepted=accepted, admitted=False)


def _protected_flip_diagnostics(flipped, current, predicted, actual, family_width, limit=6):
    """Worst protected rows a trial broke: where they sit and how wrong the model was."""
    import numpy as np

    rows = np.flatnonzero(flipped)
    rows = rows[np.argsort(actual[rows])[:limit]]
    return [dict(row=int(r), column=None if family_width is None else int(r % family_width),
                 current=float(current[r]), predicted=float(predicted[r]), actual=float(actual[r]))
            for r in rows]


def concave_row_ball(margin, gradient, coefficient):
    """Steps ``d`` with ``margin + gradient.d - coefficient*||d||^2 >= 0`` form a ball.

    A row that fell below its linear model at a trial is concave along the step:
    norm rows a tangent step leaves (loop discontinuity on its tolerance, min over
    vertices).  Its feasible steps are the ball centred at ``gradient/(2c)``, tangent
    to the current point, so every tangent step leaves it, however small.  Returns
    ``(centre, radius)`` or ``None`` when the model admits no such step.
    """
    import numpy as np

    centre = gradient/(2.*coefficient)
    radius_squared = margin/coefficient + float(centre @ centre)
    if not radius_squared > 0.:
        return None
    return centre, float(np.sqrt(radius_squared))


def concave_loss_coefficient(error, stencil_displacement, step_squared):
    """Quadratic loss coefficient a row carries on its stencil, or ``None``.

    A row that lost ``error`` below its linear model after a step is concave along
    it.  The coefficient is identified only when the step moved that stencil: one
    which carried a negligible share of ``step_squared`` did not take part in the
    step, so the loss is rounding or another row's motion, never its own curvature.
    """
    squared = float(stencil_displacement @ stencil_displacement)
    if squared <= CONCAVE_MIN_STENCIL_SHARE*step_squared:
        return None
    return CONCAVE_LOSS_SAFETY*float(error)/squared


def restoration_active_rows(current, protected, row_layout=None):
    """Keep sample identity, including tied witnesses on either side of zero.

    Families seed a working set only; they never replace individual margins.
    All deficits are retained, and all omitted protected rows are separated
    against the complete linear prediction before any nonlinear trial.
    """
    import numpy as np

    active = current <= 0.
    if row_layout is not None:
        offset = 0
        for _, count in row_layout:
            end = offset + count
            for category in (protected[offset:end], ~protected[offset:end]):
                indices = np.flatnonzero(category) + offset
                if indices.size:
                    active[indices[current[indices] == current[indices].min()]] = True
            offset = end
        if offset != len(current):
            raise ValueError("hard-row layout does not cover every sample")
    return active


def conic_restoration_direction(current, jacobian, protected, selected, norm_rows,
                                norm_vectors, norm_jacobian, lo, hi, *, seconds=30.,
                                support_steps=None, row_layout=None, max_iterations=100,
                                failed_family_tradeoff=0., rms_envelope=None,
                                chart_box=None, family_weights=None, exact_guard_planes=None,
                                rms_envelopes=(), restoration_rows=(), restoration_groups=None,
                                affine_soc_guards=None):
    """Solve a zero-curvature elastic/L1 model with SOCs and inner lower planes.

    Optional Clarabel dependency; callers own process lifetime and must separate
    ALL omitted rows, then run nonlinear admission. This result is not admission.
    This is the initial saved subproblem, not a replacement for later curvature
    cuts in the nonlinear restoration loop.
    No derivative locality is inferred from stored numerical zeros.
    ``chart_box=(B, lower, upper)`` replaces the coefficient box with
    ``lower <= B @ step <= upper``. Bounds are in full-chart units;
    pass None for both lo and hi in this mode.
    """
    import clarabel
    import numpy as np
    from scipy.sparse import csr_matrix, csc_matrix, hstack, vstack, eye, issparse

    current = np.asarray(current)
    if restoration_groups is not None and support_steps is not None:
        raise ValueError("family contraction requires the complete conic model")
    if type(max_iterations) is not int or max_iterations < 1:
        raise ValueError("positive conic iteration cap required")
    if not 0 <= failed_family_tradeoff <= 1 or (
            failed_family_tradeoff and row_layout is None):
        raise ValueError("invalid failed-family tradeoff policy")
    selected, norm_rows = np.asarray(selected), np.asarray(norm_rows)
    if chart_box is None:
        trust = eye(len(lo), format="csr")
    else:
        if lo is not None or hi is not None:
            raise ValueError("chart and coefficient trust boxes are mutually exclusive")
        basis, lo, hi = chart_box
        trust = csr_matrix(basis, dtype=float)
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    chart_width, n = trust.shape
    if (not n or not chart_width or lo.shape != (chart_width,) or hi.shape != lo.shape
            or not np.isfinite(trust.data).all() or not np.isfinite(lo).all()
            or not np.isfinite(hi).all() or np.any(lo > hi)):
        raise ValueError("invalid trust box")
    # Row-major (constraint, vector component) storage avoids a dense
    # constraints x 5 x all-native-keys tensor. It preserves every measured
    # derivative; sparsity here is storage, not an inferred locality stencil.
    sparse_norms = issparse(norm_jacobian)
    expected_norm_shape = ((5*len(norm_rows), n) if sparse_norms
                           else (len(norm_rows), 5, n))
    if (len(np.unique(norm_rows)) != len(norm_rows)
            or np.any(norm_rows < 0) or np.any(norm_rows >= len(current))
            or norm_vectors.shape != (len(norm_rows), 5)
            or norm_jacobian.shape != expected_norm_shape
            or np.any(norm_vectors[:, 3] > norm_vectors[:, 4])
            or not np.isfinite(norm_vectors).all()
            or not np.isfinite(norm_jacobian.data if sparse_norms else norm_jacobian).all()):
        raise ValueError("invalid norm constraint domain/identity")
    norm_derivatives = (csr_matrix(norm_jacobian) if sparse_norms else
                        csr_matrix(norm_jacobian.reshape(5*len(norm_rows), n)))
    lengths = np.linalg.norm(norm_vectors[:, :3], axis=1)
    if not np.allclose(current[norm_rows], np.minimum(
            norm_vectors[:, 4]-lengths, lengths-norm_vectors[:, 3]),
            atol=1e-12, rtol=1e-12):
        raise ValueError("norm constraints do not match production margins")
    restoration_rows = np.asarray(restoration_rows, dtype=int)
    if (len(np.unique(restoration_rows)) != len(restoration_rows)
            or not np.isin(restoration_rows, selected).all()
            or np.any(protected[restoration_rows])
            or (len(restoration_rows) and row_layout is not None)):
        raise ValueError("invalid intermediate restoration rows")
    # Explicit opt-in for a feasibility search, never final admission. The
    # original margins and RMS limits are unchanged; these slacks let an
    # internal iterate cross a previously passing boundary.
    slack_rows = selected[((current[selected] < 0)
                           | np.isin(selected, restoration_rows)) & ~protected[selected]]
    m, total = len(slack_rows), 2*n+len(slack_rows)
    slack_index = {int(row): i for i, row in enumerate(slack_rows)}
    def elastic(rows):
        pairs = [(i, slack_index[int(row)]) for i, row in enumerate(rows)
                 if int(row) in slack_index]
        return csr_matrix((-np.ones(len(pairs)),
                           ([p[0] for p in pairs], [p[1] for p in pairs])),
                          shape=(len(rows), m))
    # An optional fourth envelope item binds its elastic variable to the
    # measured RMS row. Keep the full residual cone, not only its tangent.
    envelopes = list(rms_envelopes)
    if rms_envelope is not None:
        envelopes.insert(0, rms_envelope)
    rms_rows = []
    for envelope in envelopes:
        if len(envelope) not in (3, 4):
            raise ValueError("invalid RMS envelope arity")
        if len(envelope) == 4:
            residual, derivative, limit, rms_row = envelope
            if (not isinstance(rms_row, (int, np.integer))
                    or rms_row not in selected or rms_row in norm_rows or rms_row in rms_rows
                    or not np.isclose(current[rms_row], limit-np.linalg.norm(residual),
                                      atol=1e-10, rtol=1e-10)):
                raise ValueError("RMS envelope does not match its production row")
            rms_rows.append(rms_row)
    scalar = selected[~np.isin(selected, norm_rows)]
    scalar = scalar[~np.isin(scalar, rms_rows)]
    scalar_rhs = current[scalar].copy()
    if row_layout is None and restoration_groups is None:
        scalar_rhs[np.isin(scalar, slack_rows)] -= 1e-8
    linear = [hstack((-jacobian[scalar], elastic(scalar), csr_matrix((len(scalar), n))))]
    rhs = [scalar_rhs]
    if exact_guard_planes is not None:
        margins, gradients = map(np.asarray, exact_guard_planes)
        if (margins.ndim != 1 or gradients.shape != (len(margins), n)
                or not np.isfinite(gradients).all()
                or not np.isfinite(margins).all()):
            raise ValueError("invalid exact guard planes")
        # A constant nonnegative plane cannot restrict the chart; sending
        # a zero row with zero slack to the cone only adds degeneracy.
        moving = np.any(gradients != 0., axis=1)
        margins, gradients = margins[moving], gradients[moving]
        linear.append(hstack((-csr_matrix(gradients),
                              csr_matrix((len(margins), m+n)))))
        rhs.append(margins)
    chosen = np.flatnonzero(np.isin(norm_rows, selected))
    vectors = norm_vectors[chosen]
    component_rows = 5*chosen[:, None] + np.arange(5)
    derivatives = norm_derivatives[component_rows.ravel()]
    normals = vectors[:, :3]/np.maximum(lengths[chosen, None], 1e-300)
    # ||v|| >= lower is nonconvex: retain the existing conservative center plane.
    normal_projection = csr_matrix((
        normals.ravel(), (np.repeat(np.arange(len(chosen)), 3),
                          (5*np.arange(len(chosen))[:, None] + np.arange(3)).ravel())),
        shape=(len(chosen), 5*len(chosen)))
    lower_gradient = derivatives[3::5] - normal_projection @ derivatives
    lower_rhs = np.einsum("ij,ij->i", normals, vectors[:, :3])-vectors[:, 3]
    linear.append(hstack((csr_matrix(lower_gradient), elastic(norm_rows[chosen]),
                         csr_matrix((len(chosen), n)))))
    rhs.append(lower_rhs)
    zero = csr_matrix((n, m))
    trust_padding = csr_matrix((chart_width, m+n))
    linear.extend([hstack((eye(n), zero, -eye(n))),
                   hstack((-eye(n), zero, -eye(n))),
                   hstack((trust, trust_padding)),
                   hstack((-trust, trust_padding)),
                   hstack((csr_matrix((m+n, n)), -eye(m+n)))])
    rhs.extend([np.zeros(n), np.zeros(n), np.asarray(hi), -np.asarray(lo),
                np.zeros(m+n)])
    slack_costs = np.ones(m)
    if row_layout is not None:
        restoration_family_regressions(current, current, row_layout)
        offset = 0
        for name, count in row_layout:
            family = np.flatnonzero((slack_rows >= offset) & (slack_rows < offset+count))
            if len(family):
                old = np.maximum(-current[offset:offset+count], 0.)
                if failed_family_tradeoff:
                    slack_costs[family] = 1./old.sum()
                if family_weights:
                    weight = family_weights.get(name, 1.)
                    if not np.isfinite(weight) or weight <= 0.:
                        raise ValueError("family weights must be positive and finite")
                    slack_costs[family] *= weight
                # Elastic variables bound both scalar and SOC violations.
                # Bound local tradeoffs without allowing a sparse seam to
                # disappear in thousands of contact rows. Zero preserves the
                # legacy monotone policy; a positive budget permits coupled
                # feasibility progress and is checked nonlinearly by the filter.
                cap = csr_matrix((np.ones(len(family)),
                                  (np.zeros(len(family), dtype=int), family)),
                                 shape=(1, m))
                individual = csr_matrix((np.ones(len(family)),
                    (np.arange(len(family)), family)), shape=(len(family), m))
                for matrix, bound in (
                        (cap, np.array([old.sum()*(1+failed_family_tradeoff)])),
                        (individual, np.full(len(family), old.max()*(1+failed_family_tradeoff)))):
                    linear.append(hstack((csr_matrix((matrix.shape[0], n)), matrix,
                                          csr_matrix((matrix.shape[0], n)))))
                    rhs.append(bound)
            offset += count
    nonnegative = vstack(linear, format="csc")
    # Each cone is (upper + Ju*d + elastic, v + Jv*d).
    cone_derivatives = -derivatives[
        (5*np.arange(len(chosen))[:, None] + np.array([4, 0, 1, 2])).ravel()]
    cone_rows = np.repeat(norm_rows[chosen], 4)
    cone_elastic = elastic(cone_rows).tolil()
    for row in range(len(cone_rows)):
        if row % 4:
            cone_elastic.rows[row], cone_elastic.data[row] = [], []
    cones_matrix = hstack((csr_matrix(cone_derivatives), cone_elastic.tocsr(),
                          csr_matrix((len(cone_rows), n))))
    A = vstack((nonnegative, cones_matrix), format="csc")
    b = np.r_[np.concatenate(rhs), vectors[:, [4, 0, 1, 2]].ravel()]
    guard_count = 0
    if affine_soc_guards is not None:
        guard_values, guard_derivative = affine_soc_guards
        guard_values = np.asarray(guard_values, dtype=float)
        guard_derivative = csr_matrix(guard_derivative)
        if (guard_values.ndim != 2 or guard_values.shape[1] != 4
                or guard_derivative.shape != (guard_values.size, n)
                or not np.isfinite(guard_values).all()
                or not np.isfinite(guard_derivative.data).all()):
            raise ValueError("invalid affine detector cones")
        guard_count = len(guard_values)
        A = vstack((A, hstack((-guard_derivative,
                    csr_matrix((guard_values.size, m+n))))), format="csc")
        b = np.r_[b, guard_values.ravel()]
    q = np.r_[np.zeros(n), slack_costs, np.full(n, 1e-6)]
    rms_sizes = []
    for envelope in envelopes:
        residual, derivative, limit = envelope[:3]
        rms_row = envelope[3] if len(envelope) == 4 else None
        residual = np.asarray(residual)
        derivative = csr_matrix(derivative)
        if (residual.ndim != 1 or not residual.size
                or derivative.shape != (residual.size, n)
                or not np.isfinite(residual).all() or not np.isfinite(derivative.data).all()
                or not np.isfinite(limit) or limit < 0):
            raise ValueError("invalid affine RMS envelope")
        if support_steps is not None:
            raise ValueError("LP comparison does not support the RMS cone")
        rms_size = 1 + residual.size
        rms_sizes.append(rms_size)
        rms_elastic = csr_matrix((rms_size, m))
        if rms_row in slack_index:
            rms_elastic = csr_matrix(
                ([-1.], ([0], [slack_index[rms_row]])), shape=(rms_size, m))
        rms_matrix = hstack((vstack((csr_matrix((1, n)), -derivative)),
                             rms_elastic, csr_matrix((rms_size, n))))
        A = vstack((A, rms_matrix), format="csc")
        b = np.r_[b, limit, residual]
    if support_steps is not None:
        if guard_count:
            raise ValueError("LP comparison does not support detector cones")
        # Controlled LP comparator: same variables, objective, lower planes and
        # bounds, replacing each upper cone by caller-supplied support planes.
        # Warm cuts are not a warm-started basis and do not certify the cone.
        from scipy.optimize import linprog
        projections = []
        for step in support_steps:
            modeled = vectors[:, :3] + np.asarray(derivatives @ step).reshape(-1, 5)[:, :3]
            unit = modeled / np.maximum(np.linalg.norm(modeled, axis=1)[:, None], 1e-300)
            projections.append(csr_matrix(
                (np.c_[np.ones(len(chosen)), -unit].ravel(),
                 (np.repeat(np.arange(len(chosen)), 4), np.arange(4*len(chosen)))),
                shape=(len(chosen), 4*len(chosen))))
        if not projections:
            raise ValueError("LP comparison requires support planes")
        projection = vstack(projections, format="csr")
        lp_A = vstack((nonnegative, projection@cones_matrix), format="csc")
        lp_b = np.r_[np.concatenate(rhs), projection@b[nonnegative.shape[0]:]]
        started = monotonic()
        lp = linprog(q, A_ub=lp_A, b_ub=lp_b, bounds=[(None, None)]*total,
                     method="highs", options={"time_limit": seconds,
                         "primal_feasibility_tolerance": 1e-9,
                         "dual_feasibility_tolerance": 1e-9})
        diagnostics = dict(status=str(lp.message), success=bool(lp.success),
                           seconds=monotonic()-started)
        if lp.x is None:
            return dict(solution=None, diagnostics=diagnostics)
        z = lp.x
        dual = -lp.ineqlin.marginals
        remaining = lp_b-lp_A@z
        diagnostics.update(objective=float(q@z), dualObjective=float(-lp_b@dual),
            primalViolation=float(max(0., -remaining.min())),
            stationarityInfinity=float(np.max(abs(lp_A.T@dual+q))),
            complementarity=float(abs(remaining@dual)))
        return dict(solution=z, step=z[:n], slackRows=slack_rows,
                    selected=selected, diagnostics=diagnostics)
    split = nonnegative.shape[0]
    if restoration_groups is not None:
        # A common contraction factor gives sparse source/temporal families
        # equal standing with thousands of sampled contacts. Both total and
        # maximum deficits are bounded; zero-deficit families stay protected.
        groups = [np.asarray(group, dtype=int) for group in restoration_groups]
        flattened = np.concatenate(groups) if groups else np.array([], dtype=int)
        if (any(group.ndim != 1 or not len(group) for group in groups)
                or not np.array_equal(np.sort(flattened), np.sort(slack_rows))):
            raise ValueError("restoration groups must partition all elastic rows")
        rows, columns, entries = [], [], []
        cursor = 0
        for group in groups:
            deficits = np.maximum(-current[group], 0.)
            elastic_columns = [n+slack_index[int(index)] for index in group]
            rows.extend([cursor]*(len(group)+1))
            columns.extend([*elastic_columns, total])
            entries.extend([1.]*len(group)+[-float(deficits.sum())])
            cursor += 1
            for column in elastic_columns:
                rows.extend([cursor, cursor])
                columns.extend([column, total])
                entries.extend([1., -float(deficits.max())])
                cursor += 1
        caps = csr_matrix((entries, (rows, columns)), shape=(cursor, total+1))
        A = vstack((caps, hstack((A, csr_matrix((A.shape[0], 1))))), format="csc")
        b = np.r_[np.zeros(cursor), b]
        q = np.r_[np.zeros(total), 1.]
        total += 1
        split += cursor
    cones = [clarabel.NonnegativeConeT(split)]
    cones.extend(clarabel.SecondOrderConeT(4) for _ in range(len(chosen)+guard_count))
    cones.extend(clarabel.SecondOrderConeT(size) for size in rms_sizes)
    settings = clarabel.DefaultSettings()
    settings.verbose = False
    settings.time_limit = seconds
    settings.max_iter = max_iterations
    settings.max_threads = 1
    settings.tol_gap_abs = settings.tol_gap_rel = settings.tol_feas = 1e-10
    solver = clarabel.DefaultSolver(csc_matrix((total, total)), q, A, b, cones, settings)
    result = solver.solve()
    z, dual, s = np.asarray(result.x), np.asarray(result.z), np.asarray(result.s)
    remaining = b-A@z
    peak_end = split + 4*(len(chosen)+guard_count)

    def cone_violation(values):
        peak = values[split:peak_end].reshape(-1, 4)
        violation = np.max(np.linalg.norm(peak[:, 1:], axis=1)-peak[:, 0], initial=0.)
        offset = peak_end
        for size in rms_sizes:
            violation = max(violation, np.linalg.norm(values[offset+1:offset+size])-values[offset])
            offset += size
        return violation

    diagnostics = dict(
        status=str(result.status), seconds=result.solve_time, iterations=result.iterations,
        objective=float(q@z), dualObjective=float(-b@dual),
        primalEquationInfinity=float(np.max(abs(A@z+s-b))),
        stationarityInfinity=float(np.max(abs(A.T@dual+q))),
        complementarity=float(abs(s@dual)),
        primalViolation=float(max(0., -remaining[:split].min(),
            cone_violation(remaining))),
        dualViolation=float(max(0., -dual[:split].min(),
            cone_violation(dual))),
        matrixNonzeros=A.nnz,
        matrixBytes=A.data.nbytes+A.indices.nbytes+A.indptr.nbytes,
    )
    if restoration_groups is not None:
        diagnostics["familyContraction"] = float(z[-1])
    return dict(solution=z, step=z[:n], slackRows=slack_rows, selected=selected,
                diagnostics=diagnostics)


def _cached_group_columns(coloring):
    import hashlib
    import tempfile
    import numpy as np
    from scipy.optimize._numdiff import group_columns

    csr = coloring.tocsr()
    digest = hashlib.sha256()
    digest.update(f"{csr.shape[0]}x{csr.shape[1]}:".encode())
    digest.update(csr.indptr.tobytes())
    digest.update(csr.indices.tobytes())
    cache_dir = Path(tempfile.gettempdir()) / "mwa-coloring-cache"
    cache_path = cache_dir / f"{digest.hexdigest()[:24]}.npy"
    if cache_path.is_file():
        return np.load(cache_path)
    groups = group_columns(coloring)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_suffix(f".{os.getpid()}.tmp.npy")
        np.save(tmp, groups)
        tmp.replace(cache_path)
    except OSError:
        pass
    return groups


def _constrained_restoration(margins, initial, bounds, sparse, deadline, evidence,
                            protected, trial_feasible, checkpoint_value, max_nfev,
                            *, trial_guard=None, row_layout=None, norm_constraints=None,
                            difference_replay=None, coloring_stencil=None,
                            linearization_feedback=None, phase_local_direction=None,
                            family_width=None, selective_margins=None,
                            dense_row_jacobian=None, parallel_probe=None,
                            trial_batch=None, shared_row_groups=None,
                            stall_patience=None,
                            stall_min_relative_improvement=0.0):
    """Separated convex vector-norm models with an exact nonlinear barrier.

    Elastic variables belong only to currently violated, unprotected rows.
    Start with violated and locally near-active rows, then separate against the
    COMPLETE nonlinear contract. Active-set membership is search policy only.
    Signed derivatives retain boundary normals; nonlinear model errors tighten
    protected inequalities without changing their admission threshold.
    Norm upper bounds use supporting-plane separation, and lower bounds use
    conservative center planes. Subproblem convergence is only a prediction:
    every surviving step still goes through the complete nonlinear contract.
    """
    import numpy as np
    from scipy.optimize import linprog, OptimizeResult
    from scipy.optimize._numdiff import approx_derivative, group_columns
    from scipy.sparse import csr_matrix, hstack, vstack, eye, save_npz

    x = np.asarray(initial).copy()
    lower, upper = np.broadcast_arrays(*bounds, x)[:2]
    with evidence.phase("coloring"):
        # Only constructors that emit every distinct row stencil may supply
        # this representation. Differencing still receives the full mask.
        if coloring_stencil is not None and (
                sparse is None or coloring_stencil.shape[1] != sparse.shape[1]):
            raise ValueError("restoration coloring stencil column mismatch")
        coloring = sparse if coloring_stencil is None else coloring_stencil
        if coloring is not None:
            groups = _cached_group_columns(coloring)
        else:
            groups = None
    if sparse is not None:
        evidence.event("sparsity", rows=sparse.shape[0], columns=sparse.shape[1],
                       nonzeros=int(sparse.nnz), groups=int(groups.max()+1))
    else:
        evidence.event("uncolored_derivatives", columns=len(x),
                       structuralZerosAssumed=False)
    current = margins(x)
    radius = .1
    evidence.checkpoint(checkpoint_value(x), "initial")
    best_family_score = None
    family_budget = None

    def family_deficits(values):
        deficits = np.maximum(-values.reshape(-1, family_width), 0.)
        return deficits.max(axis=0), np.sqrt(np.mean(deficits**2, axis=0))

    if family_width is not None:
        # Intermediate regressions in already failing families are bounded
        # relative to the entry point, not compounded per accepted step.
        family_budget = tuple(1.05 * part for part in family_deficits(current))

    def within_family_budget(values):
        return family_budget is None or all(
            np.all(part <= limit) for part, limit in
            zip(family_deficits(values), family_budget, strict=True))

    def family_budget_breaches(values):
        """Columns whose worst or RMS deficit exceeds the entry-point budget."""
        if family_budget is None:
            return []
        worst, rms = family_deficits(values)
        over = np.flatnonzero((worst > family_budget[0]) | (rms > family_budget[1]))
        return [dict(column=int(c), worst=float(worst[c]), worstBudget=float(family_budget[0][c]),
                     rms=float(rms[c]), rmsBudget=float(family_budget[1][c]),
                     worstRow=int(np.argmin(values.reshape(-1, family_width)[:, c])*family_width + c))
                for c in over]

    def budget_breach_rows(values):
        """Mask of every sample in a family column whose entry budget ``values`` exceed."""
        mask = np.zeros(len(values), dtype=bool)
        for breach in family_budget_breaches(values):
            mask[breach["column"]::family_width] = True
        return mask

    def retain_family_ranked(value, margins, iteration):
        nonlocal best_family_score
        if family_width is None:
            return
        worst, rms = family_deficits(margins)
        score = (int(np.count_nonzero(worst)), float(worst.max()), float(rms.sum()))
        if best_family_score is None or score < best_family_score:
            best_family_score = score
            atomic_pickle(evidence.directory / "best-family-restoration.pkl", {
                "value": checkpoint_value(value).copy(), "kind": "family_ranked_restoration",
                "admitted": False, "iteration": int(iteration), "rank": score,
                "worstNormalizedDeficitByFamily": worst, "rmsNormalizedDeficitByFamily": rms,
            })
            evidence.event("best_family_restoration", iteration=int(iteration), rank=list(score))

    retain_family_ranked(x, current, 0)
    message = "evaluation budget"
    nfev = 1
    jac = None
    jacobian_center = None
    jacobian_base = None
    jacobian_reuses = 0
    sparse_jac_cache = None
    special_handled_rows = None
    # Center at which every sparse row of ``sparse_jac_cache`` was measured, and
    # how many special-only refreshes have reused it since.
    sparse_cache_center = None
    dense_refresh_count = 0
    dense_refresh_only = False
    phase_fallback_attempted = False
    active = np.zeros(len(current), dtype=bool)
    dense_witnesses = np.zeros(len(current), dtype=bool)
    # ``curvature`` is each row's quadratic loss coefficient on its own stencil;
    # ``box_curvature`` serves rows with no measured derivative, whose loss can
    # only bound the trust box.
    curvature = np.zeros(len(current))
    box_curvature = np.zeros(len(current))
    # The tangent-ball model replaces the trust-box demand only when the LP step
    # is much shorter than the trust box (the regime the box scaling over-demands
    # by orders of magnitude).  A step that fills the box is measured at the box
    # scale and keeps the box-scaled demand.
    concave_long_step = False
    norm_ids = None
    norm_cuts = []
    adaptive = sparse is not None and family_width is not None and norm_constraints is None
    probe_cache = {}
    probe_cache_bytes = 0

    def concave_allowance(row):
        """Deficit the acceptance rule still grants a row: its family's worst budget.

        A protected row must stay nonnegative; a row of a failing family may sit
        anywhere within the deficit its family was granted at entry.
        """
        if protected[row] or family_budget is None:
            return 0.
        return float(family_budget[0][row % family_width])

    def learn_concavity(mask, error, displacement, scale, rejected=False):
        """Rows that lost ``error`` below the linear model after ``displacement``.

        The loss is quadratic in the step on the row's own stencil, where the step
        moved it.  Learning is immediate: a reused linear model that fails a trial
        must not drop what the trial taught, and the next trial of the same ladder
        needs it.  A row whose loss is not of that tangent form (the linear term
        predicted the loss, or the gradient is too small to move the row over the
        step) keeps the box-scaled demand on ``scale`` (the step the loss was
        measured at) for accepted trials, and its rejected-fraction demand is
        folded in when the whole ladder rejects; an unsampled row has no model yet
        and is left to the witnesses that measure it.
        """
        step_squared = float(displacement @ displacement)
        displacement_norm = float(np.sqrt(step_squared))
        for row in np.flatnonzero(mask):
            if concave_long_step:
                if not rejected and scale > 0.:
                    box_curvature[row] = max(
                        box_curvature[row],
                        CONCAVE_LOSS_SAFETY*float(error[row])/scale**2)
                continue
            begin, end = int(jac.indptr[row]), int(jac.indptr[row + 1])
            stencil = jac.indices[begin:end]
            gradient = jac.data[begin:end]
            stencil_step = displacement[stencil]
            tangent = True
            if stencil.size:
                linear_change = float(gradient @ stencil_step)
                loss = float(error[row])
                # A linear model that predicted a large improvement the trial
                # reversed is a branch kink, not a tangent cone.  A gradient too
                # small to move the row over the step is a hidden validity switch
                # (e.g. contact retraction reaching its kinematic limit), not
                # curvature on these coordinates.
                if linear_change > .25 * loss:
                    tangent = False
                if float(np.abs(gradient).max()) * displacement_norm < .01 * loss:
                    tangent = False
            coefficient = (concave_loss_coefficient(error[row], stencil_step, step_squared)
                           if stencil.size and tangent else None)
            if coefficient is not None:
                curvature[row] = max(curvature[row], coefficient)
            elif not rejected and scale > 0. and (not stencil.size or not tangent) \
                    and sampled_derivatives[row]:
                box_curvature[row] = max(
                    box_curvature[row], CONCAVE_LOSS_SAFETY*float(error[row])/scale**2)

    def within_concave_rows(displacement):
        """Pull a proposed step into every learned concave row's tangent ball.

        The linear program keeps such a row tangent and cannot carry its quadratic
        loss, so the nonlinear trial rejects the step the model called feasible.
        Projecting the step (closed form, before any evaluation) gives it the
        second-order margin.  Rows whose stencils share columns are swept in turn;
        the complete nonlinear contract still judges the corrected trial.
        """
        rows = np.flatnonzero(active & (curvature > 0.))
        if not rows.size or concave_long_step:
            return displacement
        step = displacement.copy()
        changed = False
        for _ in range(CONCAVE_PROJECTION_SWEEPS):
            moved_any = False
            for row in rows:
                begin, end = int(jac.indptr[row]), int(jac.indptr[row + 1])
                stencil = jac.indices[begin:end]
                if not stencil.size:
                    continue
                ball = concave_row_ball(
                    current[row] + concave_allowance(int(row)),
                    jac.data[begin:end], curvature[row])
                if ball is None:
                    continue
                centre, radius = ball
                offset = step[stencil] - centre
                length = float(np.linalg.norm(offset))
                if length <= radius:
                    continue
                step[stencil] = centre + offset*(radius/length)
                changed = moved_any = True
            if not moved_any:
                break
        return step if changed else displacement

    def adaptive_probe(center, base, rows, *, extend=False):
        nonlocal probe_cache_bytes, sparse_jac_cache, special_handled_rows
        replay_seeded = False

        def ensure_replay_seeded():
            nonlocal replay_seeded, base
            if difference_replay is not None and not replay_seeded:
                with evidence.phase("difference_residual"):
                    replayed = margins(center)
                if not np.array_equal(replayed, base):
                    # The scoped replay may reduce in a different order than the
                    # dense evaluation that produced ``base``; last-bit drift is
                    # numerical noise, not a different state. Differences are taken
                    # against the replayed values so probes and base share one path.
                    if (replayed.shape != base.shape
                            or not np.allclose(replayed, base, rtol=1e-9, atol=1e-12)):
                        raise ValueError("restoration derivative base differs from dense replay")
                    evidence.event("derivative_base_replay_drift",
                                   maximumAbsoluteDifference=float(np.max(np.abs(replayed - base))))
                    base = replayed.copy()
                replay_seeded = True

        def evaluate(value):
            nonlocal probe_cache_bytes, sparse_jac_cache, special_handled_rows
            # Witness extension may use a smaller stencil for a color. Reuse
            # only identical perturbations at the same linearization center.
            key = value.tobytes()
            cached = probe_cache.get(key)
            if cached is not None:
                return cached
            ensure_replay_seeded()
            with evidence.phase("difference_residual"):
                result = margins(value)
            size = len(key) + result.nbytes
            if probe_cache_bytes + size <= 64 * 1024**2:
                probe_cache[key] = result.copy()
                probe_cache_bytes += size
            return result

        def evaluate_selective(value, row_subset):
            if monotonic() >= deadline:
                raise TimeoutError("coupled restoration deadline")
            ensure_replay_seeded()
            with evidence.phase("difference_residual"):
                result = np.asarray(selective_margins(value, row_subset), dtype=float).ravel()
            if not np.isfinite(result).all():
                raise ValueError("nonfinite hard constraint margins")
            return result

        with (nullcontext() if difference_replay is None else difference_replay()):
            ensure_replay_seeded()
            special_jac = None
            sparse_rows = np.asarray(rows, dtype=int)
            if dense_row_jacobian is not None and sparse_rows.size:
                special_started = monotonic()
                if os.environ.get("EXERCISE_MOTION_PROFILE_SPECIAL") == "1":
                    import cProfile, pstats, io
                    profiler = cProfile.Profile()
                    handled_rows, special_jac = profiler.runcall(
                        dense_row_jacobian, center, base, sparse_rows, bounds)
                    buffer = io.StringIO()
                    pstats.Stats(profiler, stream=buffer).sort_stats("cumulative").print_stats(28)
                    (evidence.directory / f"special-profile-{int(special_started)}.txt").write_text(buffer.getvalue())
                else:
                    handled_rows, special_jac = dense_row_jacobian(
                        center, base, sparse_rows, bounds)
                evidence.event("special_rows_jacobian", rows=int(sparse_rows.size),
                               handled=int(0 if handled_rows is None else len(handled_rows)),
                               specialSeconds=monotonic() - special_started)
                if handled_rows is not None and len(handled_rows):
                    sparse_rows = np.setdiff1d(sparse_rows, handled_rows)
                else:
                    sparse_rows = np.unique(sparse_rows)
            def remember(sparse_part, handled):
                nonlocal sparse_jac_cache, special_handled_rows
                # An extension adds rows to the full model's cache; replacing it
                # would drop every earlier row, which a later special-only
                # refresh would then read as zero derivatives.
                handled = (np.asarray(handled, dtype=int)
                           if dense_row_jacobian is not None and handled is not None and len(handled)
                           else None)
                if extend and sparse_jac_cache is not None:
                    sparse_jac_cache = sparse_jac_cache + sparse_part
                    if handled is not None:
                        special_handled_rows = (
                            handled if special_handled_rows is None
                            else np.union1d(special_handled_rows, handled))
                else:
                    sparse_jac_cache, special_handled_rows = sparse_part, handled

            if not sparse_rows.size:
                remember(csr_matrix((len(base), len(center))),
                         handled_rows if dense_row_jacobian is not None else None)
                return special_jac if special_jac is not None else csr_matrix((len(base), len(center)))
            sub_stencil = sparse[sparse_rows].tocsr()
            local_groups = group_columns(sub_stencil)
            probe_colors = int(np.unique(local_groups[sub_stencil.indices]).size) if sub_stencil.nnz else 0
            evidence.event("adaptive_probe_colors", colors=probe_colors, requestedRows=int(sparse_rows.size),
                           stencilColumns=int(np.unique(sub_stencil.indices).size))
            def batch_probe(center_value, items):
                if monotonic() >= deadline:
                    raise TimeoutError("coupled restoration deadline")
                ensure_replay_seeded()
                with evidence.phase("difference_residual"):
                    return parallel_probe(center_value, items)

            sparse_jac = _colored_csr_difference(
                evaluate, center, base, bounds, sparse, local_groups, sparse_rows,
                precomputed_stencil=sub_stencil,
                selective_probe=evaluate_selective if selective_margins is not None else None,
                batch_probe=batch_probe if parallel_probe is not None else None,
                deadline=deadline)
            remember(sparse_jac, handled_rows if dense_row_jacobian is not None else None)
            return sparse_jac if special_jac is None else (sparse_jac + special_jac)

    def norm_snapshot(values):
        nonlocal norm_ids
        ids, data = norm_constraints()
        ids, data = np.asarray(ids), np.asarray(data, dtype=float)
        if (ids.ndim != 1 or ids.dtype.kind not in "iu"
                or len(np.unique(ids)) != len(ids)
                or np.any(ids < 0) or np.any(ids >= len(values))
                or data.shape != (len(ids), 5) or not np.isfinite(data).all()
                or np.any(data[:, 3] > data[:, 4])):
            raise ValueError("invalid norm constraint domain/identity")
        if norm_ids is not None and not np.array_equal(ids, norm_ids):
            raise ValueError("norm row identity changed")
        norm_ids = ids.copy()
        length = np.linalg.norm(data[:, :3], axis=1)
        actual = np.minimum(data[:, 4]-length, length-data[:, 3])
        if not np.allclose(actual, values[ids], atol=1e-12, rtol=1e-12):
            raise ValueError("norm constraints do not match production margins")
        return data.copy()

    interior_disabled, interior_applied = False, False
    best_stall_cost = float(np.minimum(current, 0.) @ np.minimum(current, 0.))
    stalled_steps = 0
    # Evaluations are a bound on unproductive search: a step that measurably cuts the
    # deficit returns the evaluations its backtracking ladder spent, so large problems
    # that need many accepted steps are limited by the deadline, not by a fixed count.
    eval_limit = max_nfev
    eval_limit_ceiling = EVALUATION_CREDIT_CEILING_FACTOR * max_nfev
    for iteration in range(eval_limit_ceiling):
        if np.all(current >= 0.):
            message = "hard feasible"
            break
        if monotonic() >= deadline:
            raise TimeoutError("coupled restoration deadline")
        # One iteration per unit of allowance, exactly as a fixed count always
        # allowed; the ladder and the trial below bound the evaluations themselves.
        if iteration + 1 > eval_limit:
            break
        nfev_at_iteration_start = nfev
        if jac is None:
            probe_cache.clear()
            probe_cache_bytes = 0
            active = restoration_active_rows(current, protected, row_layout) | dense_witnesses
            if adaptive:
                # Sample each family's weakest exposure, every tight satisfied knot (protected or not: a
                # full step moves an unsampled row by millimetres), and exact witnesses.
                by_sample = current.reshape(-1, family_width)
                weak = np.argmin(by_sample, axis=0)*family_width + np.arange(family_width)
                active[weak] = True
                protected_2d = protected.reshape(-1, family_width)
                tight_mask = (by_sample >= 0.) & (by_sample <= 0.01)
                if np.any(tight_mask):
                    row_nnz = np.diff(sparse.indptr) if hasattr(sparse, "indptr") else None
                    for fam in np.flatnonzero(tight_mask.any(axis=0)):
                        tight_s = np.flatnonzero(tight_mask[:, fam])
                        if tight_s.size > 72:
                            tight_s = tight_s[np.argsort(by_sample[tight_s, fam])[:72]]
                        flat_ids = tight_s * family_width + fam
                        if row_nnz is not None:
                            flat_ids = flat_ids[row_nnz[flat_ids] > 0]
                        else:
                            flat_ids = flat_ids[sparse[flat_ids].getnnz(axis=1) > 0]
                        if flat_ids.size:
                            active[flat_ids] = True
                # A learned concave row keeps a measured gradient: its tangent ball
                # is rebuilt from it at every center.
                active |= curvature > 0.
                sampled_derivatives = active.copy()
                derivative_rows = np.flatnonzero(active)
                evidence.event("adaptive_derivative_rows", sampledRows=len(derivative_rows),
                               totalRows=len(current), retainedWitnesses=int(dense_witnesses.sum()))
            # The callback reads the vectors from the SAME production sampling
            # as margins. No second sampler or inferred dependency mask is used.
            if norm_constraints is not None:
                current = margins(x)
                norm_base = norm_snapshot(current)
            def probe(value):
                with evidence.phase("difference_residual"):
                    values = margins(value)
                    return (values if norm_constraints is None else
                            np.r_[values, norm_snapshot(values).ravel()])
            with evidence.phase("jacobian"):
                try:
                    if (adaptive and dense_refresh_only and sparse_jac_cache is not None
                            and special_handled_rows is not None and dense_row_jacobian is not None):
                        _, new_special = dense_row_jacobian(
                            x, current, special_handled_rows, bounds)
                        jac = (sparse_jac_cache if new_special is None
                               else (sparse_jac_cache + new_special))
                        dense_refresh_only = False
                        dense_refresh_count += 1
                    elif adaptive:
                        probe_started = monotonic()
                        jac = adaptive_probe(x, current, derivative_rows)
                        evidence.event("restoration_jacobian_model",
                                       rows=int(len(derivative_rows)),
                                       modelSeconds=monotonic() - probe_started)
                        sparse_cache_center = x.copy()
                        dense_refresh_count = 0
                    else:
                        with (nullcontext() if difference_replay is None else difference_replay()):
                            if difference_replay is not None:
                                # Seed the replay with the base of finite differences.
                                probe(x)
                            jac = approx_derivative(probe, x, method="2-point",
                                            f0=(current if norm_constraints is None else
                                                np.r_[current, norm_base.ravel()]),
                                            bounds=bounds,
                                            sparsity=(sparse, groups) if sparse is not None and norm_constraints is None else None)
                    if norm_constraints is not None:
                        norm_jac = np.asarray(jac[len(current):]).reshape(-1, 5, len(x))
                        jac = jac[:len(current)]
                        norm_cuts = []
                    # Compress only AFTER evaluating every uncolored column.
                    # Stored numerical zeros never become a dependency pattern.
                    jac = csr_matrix(jac)
                except (ValueError, FloatingPointError, ArithmeticError) as error:
                    evidence.event("derivative_domain_error", detail=str(error))
                    message = "signed derivative unavailable"
                    break
                stored = int(jac.nnz)
                jac.eliminate_zeros()
                if not np.isfinite(jac.data).all():
                    message = "nonfinite signed derivative"
                    break
                evidence.event("jacobian_storage", before=stored, after=int(jac.nnz),
                               denseFloat64Bytes=int(jac.shape[0]*jac.shape[1]*8),
                               csrBytes=int(jac.data.nbytes+jac.indices.nbytes+jac.indptr.nbytes))
                save_npz(evidence.directory / f"restoration-jacobian-{iteration}.npz", jac)
                atomic_pickle(evidence.directory / f"linearization-{iteration}.pkl",
                              dict(x=x.copy(), margins=current.copy(), iteration=iteration))
                if linearization_feedback is not None:
                    linearization_feedback(current, jac, iteration)
                if norm_constraints is not None:
                    atomic_pickle(evidence.directory / f"norm-linearization-{iteration}.pkl",
                                  dict(x=x.copy(), rows=norm_ids, vectors=norm_base,
                                       jacobian=norm_jac))
            curvature *= CURVATURE_RETENTION_PER_LINEARIZATION
            box_curvature *= CURVATURE_RETENTION_PER_LINEARIZATION
            jacobian_center = x.copy()
            jacobian_base = current.copy() if adaptive else None
            jacobian_reuses = 0
            phase_fallback_attempted = False
        elif adaptive and np.any(active & ~sampled_derivatives):
            # A rejected trial leaves the center unchanged. For a recently
            # reused model, compute the missing exact rows at its original
            # center too; do not mix different linearization points.
            additional = np.flatnonzero(active & ~sampled_derivatives)
            with evidence.phase("jacobian_witness_extension"):
                try:
                    added_jac = adaptive_probe(jacobian_center, jacobian_base, additional, extend=True)
                except (ValueError, FloatingPointError, ArithmeticError) as error:
                    evidence.event("derivative_domain_error", detail=str(error))
                    message = "signed witness derivative unavailable"
                    break
                if not np.isfinite(added_jac.data).all():
                    message = "nonfinite witness derivative"
                    break
                jac = jac + added_jac
                sampled_derivatives[additional] = True
                save_npz(evidence.directory / f"restoration-jacobian-{iteration}.npz", jac)
                atomic_pickle(evidence.directory / f"linearization-{iteration}.pkl",
                              dict(x=jacobian_center.copy(), margins=jacobian_base.copy(),
                                   iteration=iteration))
                evidence.event("adaptive_derivative_witness_extension", rows=additional.tolist())
        lo = np.maximum(lower-x, -radius)
        hi = np.minimum(upper-x, radius)
        # A small fraction of local linear reach initializes the working set.
        # This is NOT a certificate that omitted rows cannot be threatened.
        reach = np.asarray(abs(jac) @ np.maximum(abs(lo), abs(hi))).ravel()
        active |= current <= .01*reach
        selected = np.flatnonzero(active)
        violated = (current[selected] < 0.) & ~protected[selected]
        slack_rows = np.flatnonzero(violated)
        elastic = csr_matrix((np.ones(len(slack_rows)),
                              (slack_rows, np.arange(len(slack_rows)))),
                             shape=(len(selected), len(slack_rows)))
        n = len(x)
        base_shared = None
        if (lifted_lp_enabled() and shared_row_groups is not None
                and norm_constraints is None):
            base_shared = np.asarray(shared_row_groups(selected))
            if not (base_shared >= 0).any():
                base_shared = None
        # Split d = d+ - d-: the 1e-6 * ||d||_1 tie-break costs the same objective
        # as the two block identity rows implementing t >= |d|, without the 2n
        # extra rows (which were 87% of the LP rows on the squat main lane).
        lean = norm_constraints is None and base_shared is None
        if lean:
            matrix = hstack((-jac[selected], jac[selected], -elastic), format="csr")
        else:
            matrix = vstack((
                hstack((-jac[selected], -elastic, csr_matrix((len(selected), n)))),
                hstack((eye(n), csr_matrix((n, len(slack_rows))), -eye(n))),
                hstack((-eye(n), csr_matrix((n, len(slack_rows))), -eye(n))),
            ), format="csr")
        rhs = current[selected].copy()
        if adaptive:
            # A concave row's quadratic loss is carried by projecting the step into
            # its tangent ball, never as a box-scaled linear demand.
            rhs -= box_curvature[selected]*radius**2
        else:
            rhs -= curvature[selected]*radius**2
        # Interior target only for deficits; never relax any hard bound.
        rhs[violated] -= 1e-8
        interior_applied = False
        if (not interior_disabled and norm_constraints is None and family_width is not None
                and violated.any()
                and float(-current[selected][violated].min()) <= NEAR_FEASIBLE_DEFICIT):
            interior = ~violated & ~protected[selected]
            rhs[interior] -= INTERIOR_TARGET_MARGIN
            interior_applied = bool(interior.any())
        if norm_constraints is not None:
            # Replace scalar norm tangents rather than accidentally intersecting
            # the convex vector model with an abs/norm branch linearization.
            norm_selected = np.isin(selected, norm_ids)
            if norm_selected.any():
                matrix = matrix.tolil()
                for row in np.flatnonzero(norm_selected):
                    matrix.rows[row], matrix.data[row] = [], []
                matrix = matrix.tocsr()
                rhs[norm_selected] = 0.
            # Upper bounds are enforced by separated supporting planes of
            # ||v + Jv d||. The lower bound uses the center's supporting plane,
            # a conservative inner approximation, never the tangent of abs().
            normals = norm_base[:, :3] / np.maximum(
                np.linalg.norm(norm_base[:, :3], axis=1)[:, None], 1e-300)
            if not norm_cuts:
                norm_cuts = [(i, normal.copy(), sign)
                             for i, normal in enumerate(normals)
                             for sign in (1, -1)]
            row_to_slack = {int(selected[row]): j for j, row in enumerate(slack_rows)}
            selected_set = set(selected.tolist())
            cut_gradients, cut_rhs, cut_slack_rows, cut_slack_columns = [], [], [], []
            for i, normal, sign in norm_cuts:
                row = int(norm_ids[i])
                # Only violated, unprotected rows can own elastic allowance.
                if row not in selected_set:
                    continue
                bound_column = 4 if sign == 1 else 3
                gradient = sign*(normal @ norm_jac[i, :3] - norm_jac[i, bound_column])
                limit = sign*(norm_base[i, bound_column] - normal @ norm_base[i, :3])
                if row in row_to_slack:
                    cut_slack_rows.append(len(cut_gradients))
                    cut_slack_columns.append(row_to_slack[row])
                cut_gradients.append(gradient)
                cut_rhs.append(limit-curvature[row]*radius**2)
            if cut_gradients:
                # Elastic variables are row-local. Do not materialize their
                # quadratic-sized zero block for a full production grid.
                cut_elastic = csr_matrix(
                    (-np.ones(len(cut_slack_rows)),
                     (cut_slack_rows, cut_slack_columns)),
                    shape=(len(cut_gradients), len(slack_rows)))
                cut_matrix = hstack((
                    csr_matrix(np.asarray(cut_gradients)), cut_elastic,
                    csr_matrix((len(cut_gradients), n))), format="csr")
                matrix = vstack((matrix, cut_matrix), format="csr")
            full_rhs = np.r_[rhs, np.zeros(2*n), cut_rhs]
        elif lean:
            full_rhs = rhs
        else:
            full_rhs = np.r_[rhs, np.zeros(2*n)]
        remaining = deadline-monotonic()
        if remaining <= 0.:
            raise TimeoutError("coupled restoration deadline")
        cut_rows = []
        pending_ball_cuts = []
        cut_details = []
        ball_iterations = 0
        # Support-first runs its coarse proposal lane under a dense trial guard;
        # keep its established projection behavior. The main lane solves the
        # direct hard grid and uses ball cuts so projection cannot invalidate
        # the LP's linear rows.
        use_ball_cuts = adaptive and trial_guard is None

        def ball_cut_constraints(candidate, details=None):
            if not use_ball_cuts:
                return []
            if float(np.max(np.abs(candidate))) > .55 * radius:
                return []
            cuts = []
            curved_rows = np.flatnonzero(active & (curvature > 0.))
            for row in curved_rows:
                begin, finish = int(jac.indptr[row]), int(jac.indptr[row + 1])
                stencil = jac.indices[begin:finish]
                if not stencil.size:
                    continue
                ball = concave_row_ball(
                    current[row] + concave_allowance(int(row)),
                    jac.data[begin:finish], curvature[row])
                if ball is None:
                    continue
                centre, ball_radius = ball
                offset = candidate[stencil] - centre
                length = float(np.linalg.norm(offset))
                if length <= ball_radius + 1e-10 * max(1., ball_radius):
                    continue
                normal = offset / length
                cuts.append((stencil.copy(), normal,
                             float(normal @ centre + ball_radius)))
                if details is not None:
                    details.append(dict(
                        row=int(row), labelColumn=int(row % family_width)
                        if family_width else int(row),
                        margin=float(current[row] + concave_allowance(int(row))),
                        curvature=float(curvature[row]),
                        radius=float(ball_radius), distance=float(length),
                        gradientNorm=float(np.linalg.norm(jac.data[begin:finish])),
                        stencilSize=int(stencil.size)))
            return cuts

        def build_ball_cut_matrix(cuts):
            if not cuts:
                return None, None
            data = np.concatenate([normal for _, normal, _ in cuts])
            indices = np.concatenate([stencil for stencil, _, _ in cuts])
            indptr = np.r_[0, np.cumsum([len(stencil) for stencil, _, _ in cuts])]
            cut = csr_matrix((data, indices, indptr), shape=(len(cuts), n))
            if lean:
                matrix_part = hstack((
                    cut, -cut, csr_matrix((len(cuts), len(slack_rows)))), format="csr")
            else:
                matrix_part = hstack((
                    cut, csr_matrix((len(cuts), len(slack_rows) + n))), format="csr")
            bounds = np.asarray([bound for _, _, bound in cuts], dtype=float)
            return matrix_part, bounds

        with evidence.phase("constrained_linear_direction"):
            if lean:
                lp_cost = np.r_[np.full(2*n, 1e-6), np.ones(len(slack_rows))]
                lp_bounds = ([(0., float(h)) for h in np.maximum(hi, 0.)]
                             + [(0., float(v)) for v in np.maximum(-lo, 0.)]
                             + [(0., None)]*len(slack_rows))
            else:
                lp_cost = np.r_[np.zeros(n), np.ones(len(slack_rows)), np.full(n, 1e-6)]
                lp_bounds = list(zip(lo, hi)) + [(0., None)]*(len(slack_rows)+n)
            lp_options = {"time_limit": min(30., remaining),
                          "primal_feasibility_tolerance": 1e-9,
                          "dual_feasibility_tolerance": 1e-9}
            lp_deadline = monotonic() + lp_options["time_limit"]   # one budget for attempt and retry
            result = None
            base_result = None
            row_groups = None
            if base_shared is not None:
                row_groups = np.full(matrix.shape[0], -1, dtype=int)
                row_groups[:len(selected)] = base_shared

            for ball_iteration in range(CONCAVE_BALL_CUT_ITERATIONS):
                ball_iterations = ball_iteration + 1
                matrix_solve = matrix
                rhs_solve = full_rhs
                groups_solve = row_groups
                if cut_rows:
                    cut_matrix, cut_rhs = build_ball_cut_matrix(cut_rows)
                    matrix_solve = vstack((matrix, cut_matrix), format="csr")
                    rhs_solve = np.r_[full_rhs, cut_rhs]
                    if row_groups is not None:
                        groups_solve = np.r_[
                            row_groups, np.full(len(cut_rows), -1, dtype=int)]

                def solve_direction(bounds_, options_):
                    if groups_solve is not None and (groups_solve >= 0).any():
                        lifted, report = lifted_shared_height_lp(
                            matrix_solve, rhs_solve, lp_cost, bounds_, options_, n, groups_solve)
                        evidence.event("lifted_lp", accepted=lifted is not None, **report)
                        if lifted is not None:
                            return lifted
                        remaining_lp = lp_deadline - monotonic()
                        if remaining_lp <= 0.:
                            return OptimizeResult(x=None, fun=None, success=False, status=1,
                                                  message="LP time budget exhausted after the lifted attempt")
                        options_ = {**options_, "time_limit": remaining_lp}
                    return linprog(lp_cost, A_ub=matrix_solve, b_ub=rhs_solve, bounds=bounds_,
                                   method="highs", options=dict(options_))

                result = None
                if (norm_constraints is None and slack_rows.size
                        and local_direction_enabled()):
                    # Local-direction proposal: let only the coordinates that influence a violated
                    # row move. Accept it only when it removes every violation (zero elastic);
                    # otherwise solve the unrestricted LP below within the same budget.
                    violated_rows = csr_matrix(jac)[selected[slack_rows]]
                    support = np.unique(violated_rows.indices)
                    support_mask = np.zeros(n, dtype=bool)
                    support_mask[support] = True
                    if 0 < support.size < n:
                        local_bounds = list(lp_bounds)
                        for column in np.setdiff1d(np.arange(n), support, assume_unique=True):
                            local_bounds[column] = (0., 0.)
                            if lean:
                                local_bounds[n + column] = (0., 0.)
                        local_started = monotonic()
                        local_result = solve_direction(local_bounds, lp_options)
                        slack_start = 2*n if lean else n
                        accepted = bool(
                            local_result.success
                            and float(local_result.x[slack_start:slack_start+len(slack_rows)].sum())
                            <= LOCAL_DIRECTION_ELASTIC_TOLERANCE)
                        evidence.event("local_direction_lp", accepted=accepted,
                                       freeColumns=int(support.size), columns=int(n),
                                       lpSeconds=monotonic() - local_started)
                        if accepted:
                            result = local_result
                        else:
                            remaining_lp = lp_deadline - monotonic()
                            if remaining_lp <= 0.:
                                result = OptimizeResult(
                                    x=None, fun=None, success=False, status=1,
                                    message="LP time budget exhausted before the unrestricted retry")
                            else:
                                lp_options["time_limit"] = remaining_lp
                if result is None:
                    result = solve_direction(lp_bounds, lp_options)
                if not result.success:
                    break
                candidate_step = (result.x[:n] - result.x[n:2*n]
                                  if lean else result.x[:n])
                if ball_iteration == 0:
                    base_result = result
                cut_details = []
                pending_ball_cuts = ball_cut_constraints(candidate_step, cut_details)
                if not pending_ball_cuts:
                    break
                if ball_iteration >= CONCAVE_BALL_CUT_ITERATIONS - 1:
                    # Cutting planes did not meet the learned balls in budget.
                    # Restore the exact pre-change fallback: solve the original
                    # LP without cuts, then apply the old explicit projection.
                    if base_result is not None and base_result.success:
                        result = base_result
                        base_step = (result.x[:n] - result.x[n:2*n]
                                     if lean else result.x[:n])
                        cut_details = []
                        pending_ball_cuts = ball_cut_constraints(base_step, cut_details)
                    break
                cut_rows.extend(pending_ball_cuts)
            evidence.event("concave_ball_linearization",
                           iterations=ball_iterations, cutsAdded=len(cut_rows),
                           remainingViolations=len(pending_ball_cuts),
                           remainingDiagnostics=cut_details[:12])
        evidence.event("linear_direction", status=int(result.status),
                       constrainedRows=len(selected), elasticRows=len(slack_rows),
                       radius=radius)
        if not result.success and interior_applied:
            interior_disabled = True
            evidence.event("interior_target_fallback", reason="linear_direction_failed")
            continue
        if not result.success:
            message = "bounded linear direction failed: " + result.message
            radius *= .25
            if radius < 1e-10:
                break
            continue
        # A recovered LP failure is not the eventual stopping reason if the
        # bounded loop later exhausts its iterations during separation.
        message = "evaluation budget"
        if lean:
            step = result.x[:len(x)] - result.x[len(x):2*len(x)]
        else:
            step = result.x[:len(x)]
        concave_long_step = float(np.max(np.abs(step))) > .55*radius
        trial = x+step
        # Persist the actual optimizer output before separation can reject it.
        # This is model evidence only, never a nonlinear/admitted checkpoint.
        atomic_pickle(evidence.directory / f"pending-linear-direction-{iteration}.pkl",
                      dict(x=x.copy(), step=step.copy(), selected=selected.copy(),
                           slackRows=selected[slack_rows].copy(),
                           solution=result.x.copy(), objective=float(result.fun),
                           radius=radius, status=int(result.status),
                           iteration=iteration, nonlinearEvaluated=False,
                           admitted=False))
        if adaptive and not use_ball_cuts:
            if pending_ball_cuts:
                evidence.event("concave_ball_projection_fallback",
                               remainingRows=len(pending_ball_cuts))
            step = within_concave_rows(step)
            trial = x+step
        predicted = current+jac@step
        if norm_constraints is not None:
            model = norm_base + np.einsum("ijk,k->ij", norm_jac, step)
            lengths = np.linalg.norm(model[:, :3], axis=1)
            predicted[norm_ids] = np.minimum(model[:, 4]-lengths, lengths-model[:, 3])
            # Separate every norm row, including rows omitted from the LP.
            allowance = np.zeros(len(current))
            allowance[selected[slack_rows]] = result.x[n:n+len(slack_rows)]
            failed = predicted[norm_ids] + allowance[norm_ids] < -1e-10
            if np.any(failed):
                for i in np.flatnonzero(failed):
                    active[norm_ids[i]] = True
                    if lengths[i] > 0.:
                        norm_cuts.append((int(i), model[i, :3]/lengths[i], 1))
                evidence.event("norm_separation", addedRows=int(failed.sum()), radius=radius)
                continue
        atomic_pickle(evidence.directory / f"linear-direction-{iteration}.pkl",
                      dict(x=x.copy(), step=step.copy(), selected=selected,
                           predicted=predicted, radius=radius, status=int(result.status)))
        # A known linear violation is a missing working-set constraint, not
        # evidence of nonlinear curvature. Separate before sampling the trial
        # so unrelated satisfied branch/sentinel changes cannot shrink this box.
        # The complete nonlinear contract still guards every candidate that
        # survives this model-only check; no Jacobian entries are omitted.
        missing = protected & (predicted < 0.) & ~active
        candidate = None
        # The unreplayed full-step path accepts the whole LP step.
        accepted_fraction = 1.0
        if np.any(missing) or (adaptive and difference_replay is not None):
            active |= missing
            evidence.event("linear_separation", addedRows=int(missing.sum()),
                           radius=radius)
            if difference_replay is not None and norm_constraints is None:
                # The dense linear model is not a certificate of a nonlinear
                # violation. Reuse this actual direction at a few fractions
                # rather than paying for another LP before testing any motion.
                prior_deficit = float(-np.minimum(current, 0.).sum())
                def variants():
                    nonlocal phase_fallback_attempted
                    # The LP step minimizes every modeled hard row across the
                    # whole body; test its trust ladder first.  A weaker local
                    # source-phase proposal used to run first, so a small safe
                    # phase step was accepted before a much larger feasible
                    # whole-body fraction, forcing repeated relinearizations.
                    fractions = (.25, .125, .0625, .03125) if np.any(missing) else (
                        1., .5, .25, .125, .0625, .03125)
                    if adaptive:
                        fractions += (.015625, .0078125)
                    for fraction in fractions:
                        yield "whole_body", fraction, step, predicted-current
                    if phase_local_direction is not None and not phase_fallback_attempted:
                        phase_fallback_attempted = True
                        local_step = phase_local_direction(current, jac, step)
                        if local_step is not None:
                            projected = jac @ local_step
                            for fraction in (.25, .0625):
                                yield "source_phase", fraction, local_step, projected

                nearest_rejected = None
                clean_family_witnesses = np.zeros(len(current), dtype=bool)
                accepted_fraction = 1.0
                rejected_curvature = np.zeros(len(current))
                if adaptive:
                    if family_width is not None:
                        clean_family_protected = np.broadcast_to(
                            (current.reshape(-1, family_width) >= 0.).all(axis=0),
                            (len(current) // family_width, family_width),
                        ).ravel()
                    else:
                        clean_family_protected = protected
                # Ordered speculation: workers evaluate later fractions while the
                # parent evaluates the first of each wave. The single reducer below
                # still consumes results in serial order, so acceptance, witnesses
                # and counters are unchanged; unconsumed suffix results are dropped.
                speculate = trial_batch is not None and trial_guard is None

                def into_concave_rows(variant):
                    """The variant's displacement pulled into learned tangent balls.

                    A serial ladder corrects each variant as it is consumed, so a row
                    the previous trial taught already protects the next trial;
                    speculation materializes its list up front and corrects it once.
                    """
                    kind, fraction, direction, change = variant
                    if not adaptive:
                        return variant
                    raw = fraction*direction
                    displacement = within_concave_rows(raw)
                    if displacement is raw:
                        return variant
                    return kind, fraction, displacement/fraction, np.asarray(jac @ displacement).ravel()

                variant_source = ([into_concave_rows(variant) for variant in variants()]
                                  if speculate else variants())
                trial_futures, wave_end, wave_index = {}, 0, 0

                def trial_rows(ordinal, proposed):
                    future = trial_futures.pop(ordinal, None)
                    if future is None:
                        return margins(proposed)
                    if monotonic() >= deadline:
                        raise TimeoutError("coupled restoration deadline")
                    try:
                        status, payload = future.result()
                    except Exception as error:  # broken pool: serial reference decides
                        trial_batch.disable(f"trial worker {error!r}")
                        return margins(proposed)
                    if status != "ok":
                        raise ValueError(payload)
                    rows = np.asarray(payload, dtype=float).ravel()
                    if not np.isfinite(rows).all():
                        raise ValueError("nonfinite hard constraint margins")
                    return rows

                for ordinal, variant in enumerate(variant_source):
                    if nfev + 1 >= eval_limit or monotonic() >= deadline:
                        break
                    kind, fraction, direction, predicted_change = (
                        variant if speculate else into_concave_rows(variant))
                    proposed = x + fraction*direction
                    if speculate and ordinal >= wave_end:
                        # A source-phase ladder is usually accepted on its first
                        # variant; submitting whole-body siblings would waste
                        # worker slots that the next Jacobian can use.
                        width = (1 if variant_source[ordinal][0] == "source_phase" else
                                 TRIAL_WAVE_WIDTHS[min(wave_index, len(TRIAL_WAVE_WIDTHS) - 1)])
                        wave_index += 1
                        width = max(1, min(width, len(variant_source) - ordinal,
                                           eval_limit - nfev - 1))
                        wave_end = ordinal + width
                        if (width >= 2 and trial_batch.enabled
                                and deadline - monotonic() > TRIAL_SPECULATION_HEADROOM_SECONDS):
                            # The first wave also sends the parent's own trial so the
                            # worker's result can be compared once per pool.
                            first = ordinal if trial_batch.parity_pending else ordinal + 1
                            futures = trial_batch.submit(
                                [x + variant_source[i][1]*variant_source[i][2]
                                 for i in range(first, wave_end)])
                            if futures is not None:
                                trial_futures.update(zip(range(first, wave_end), futures))
                    try:
                        if ordinal in trial_futures and trial_batch.parity_pending:
                            rows = margins(proposed)
                            trial_batch.check_parity(trial_futures.pop(ordinal), rows)
                            if not trial_batch.enabled:
                                for pending in trial_futures.values():
                                    pending.cancel()
                                trial_futures.clear()
                        else:
                            rows = trial_rows(ordinal, proposed)
                    except (ValueError, FloatingPointError, ArithmeticError):
                        nfev += 1
                        continue
                    witnessed = rows < 0.
                    if not adaptive:
                        dense_witnesses |= witnessed
                        active |= witnessed
                    deficit = float(-np.minimum(rows, 0.).sum())
                    protected_violated = bool(np.any(witnessed & protected))
                    family_budget_ok = within_family_budget(rows)
                    safe = not protected_violated and family_budget_ok
                    evidence.event("dense_direction_backtrack", fraction=fraction, directionKind=kind,
                                   remainingDeficit=deficit, protected=safe,
                                   protectedRowsViolated=int(np.count_nonzero(witnessed & protected)),
                                   withinFamilyBudget=bool(family_budget_ok),
                                   familyBudgetBreaches=family_budget_breaches(rows),
                                   breachRowDiagnostics=[
                                       dict(row=b["worstRow"], current=float(current[b["worstRow"]]),
                                            predicted=float((current + fraction*predicted_change)[b["worstRow"]]),
                                            actual=float(rows[b["worstRow"]]),
                                            inLinearProgram=bool(active[b["worstRow"]]))
                                       for b in family_budget_breaches(rows)],
                                   protectedRowDiagnostics=_protected_flip_diagnostics(
                                       witnessed & protected, current, current + fraction*predicted_change,
                                       rows, family_width))
                    if safe and deficit < prior_deficit:
                        trial, candidate = proposed, rows
                        predicted = current + fraction*predicted_change
                        accepted_fraction = float(fraction)
                        break
                    breach_scope = budget_breach_rows(rows)
                    if np.any(witnessed & (protected | breach_scope)):
                        predicted_f = current + fraction * predicted_change
                        err = np.maximum(predicted_f - rows, 0.)
                        step_norm = max(float(np.max(np.abs(fraction * direction))), 1e-12)
                        # Rows of a family the entry budget freezes are as untouchable as
                        # protected rows but are never protected (the family fails at
                        # entry), so their curvature was never learned and every
                        # relinearization proposed the same infeasible-by-model-error step.
                        mask = witnessed & (protected | breach_scope) & (err > 0.)
                        if np.any(mask):
                            rejected_curvature[mask] = np.maximum(
                                rejected_curvature[mask], 1.5 * err[mask] / step_norm**2
                            )
                            if adaptive:
                                learn_concavity(mask, err, fraction*direction, step_norm,
                                                rejected=True)
                    # Preserve the actual boundary witness of the contracted
                    # search, plus the worst sample per newly failing clean
                    # family so unsampled families enter the LP immediately.
                    if adaptive and np.any(witnessed & clean_family_protected):
                        if family_width is not None:
                            failing_fams = np.flatnonzero(
                                (witnessed & clean_family_protected)
                                .reshape(-1, family_width)
                                .any(axis=0)
                            )
                            for fam in failing_fams:
                                fam_rows = rows[fam::family_width]
                                bad_s = np.flatnonzero(fam_rows < 0.)
                                if bad_s.size > 4:
                                    bad_s = bad_s[np.argsort(fam_rows[bad_s])[:4]]
                                clean_family_witnesses[bad_s * family_width + fam] = True
                        else:
                            masked = np.where(witnessed & clean_family_protected, rows, np.inf)
                            clean_family_witnesses[int(np.argmin(masked))] = True
                    if adaptive and family_width is not None and not family_budget_ok:
                        # A trial rejected by a family's entry budget is a violated
                        # constraint the linear program has never seen: the family
                        # is not clean, so no row of it is protected or witnessed.
                        # Without these rows every iteration proposes the same step.
                        for fam in {b["column"] for b in family_budget_breaches(rows)}:
                            fam_rows = rows[fam::family_width]
                            bad_s = np.flatnonzero(fam_rows < 0.)
                            if bad_s.size > BREACH_WITNESSES_PER_FAMILY:
                                bad_s = bad_s[np.argsort(fam_rows[bad_s])[:BREACH_WITNESSES_PER_FAMILY]]
                            clean_family_witnesses[bad_s * family_width + fam] = True
                    if adaptive and np.any(witnessed & protected):
                        nearest_rejected = witnessed & protected
                    nfev += 1
                for pending in trial_futures.values():
                    pending.cancel()
                if clean_family_witnesses.any():
                    dense_witnesses |= clean_family_witnesses
                    active |= clean_family_witnesses
                if nearest_rejected is not None:
                    dense_witnesses |= nearest_rejected
                    active |= nearest_rejected
            if candidate is None:
                if nfev + 1 >= eval_limit:
                    message = "evaluation budget"
                    break
                if interior_applied:
                    interior_disabled = True
                    evidence.event("interior_target_fallback", reason="no_safe_trial")
                    continue
                if jacobian_reuses > 0:
                    jac = None
                    jacobian_reuses = 0
                    sparse_jac_cache = None
                    special_handled_rows = None
                    dense_refresh_only = False
                else:
                    # Adaptive learning is immediate and stencil-based (see
                    # ``learn_concavity``); the box-scaled merge is the other paths'.
                    if 'rejected_curvature' in locals() and rejected_curvature.any():
                        if adaptive:
                            learned = rejected_curvature > 0.
                            k = int(family_width or 0)
                            if k:
                                learned &= protected & (curvature <= 0.)
                            box_curvature[learned] = np.maximum(
                                box_curvature[learned], rejected_curvature[learned])
                        else:
                            learned = rejected_curvature > 0.
                            curvature[learned] = np.maximum(
                                curvature[learned], rejected_curvature[learned]
                            )
                    if adaptive:
                        radius *= .25
                continue
        try:
            if candidate is None:
                candidate = margins(trial)
            if norm_constraints is not None:
                norm_snapshot(candidate)
        except (ValueError, FloatingPointError, ArithmeticError) as error:
            evidence.event("trial_domain_rejection", detail=str(error), radius=radius)
            radius *= .25
            nfev += 1
            if radius < 1e-10:
                message = "domain trust box exhausted"
                break
            continue
        nfev += 1
        evaluations_before_step = nfev_at_iteration_start
        new_witnesses = (candidate < 0.) & ~dense_witnesses
        dense_witnesses |= candidate < 0.
        trial_record = dict(value=checkpoint_value(trial).copy(), kind="unaccepted",
                            margins=candidate.copy(), predicted=predicted.copy(),
                            denseWitnessRows=np.flatnonzero(dense_witnesses),
                            radius=radius, iteration=iteration,
                            cost=float(np.minimum(candidate, 0.) @ np.minimum(candidate, 0.)))
        atomic_pickle(evidence.directory / f"trial-{iteration}.pkl", trial_record)
        atomic_pickle(evidence.directory / "last-trial.pkl", trial_record)
        old_merit = float(-np.minimum(current, 0.).sum())
        new_merit = float(-np.minimum(candidate, 0.).sum())
        # Every proposed point is evaluated densely, including omitted rows.
        threatened = (candidate < .01*reach) | (predicted < 0.)
        added = threatened & ~active
        active |= threatened
        safe = trial_feasible(candidate) and within_family_budget(candidate)
        if trial_guard is not None:
            # Independent production/readback guards are not differentiable
            # search rows. They still run on every nonlinear trial.
            safe = bool(trial_guard(trial)) and safe
        error = np.maximum(predicted-candidate, 0.)
        if adaptive:
            learn_concavity(protected & (error > 0.), error, trial - x, radius)
        else:
            curvature[protected] = np.maximum(
                curvature[protected], 1.5*error[protected]/radius**2)
        predicted_reduction = old_merit-float(-np.minimum(predicted, 0.).sum())
        ratio = ((old_merit-new_merit)/predicted_reduction
                 if predicted_reduction > 0. else -np.inf)
        evidence.event("dense_separation", addedRows=int(added.sum()),
                       newDenseWitnessRows=int(new_witnesses.sum()),
                       retainedDenseWitnessRows=int(dense_witnesses.sum()),
                       protectedFailures=int(np.sum(protected & (candidate < 0.))),
                       oldMerit=old_merit, newMerit=new_merit, ratio=float(ratio),
                       maximumModelError=float(error.max()))
        if safe and new_merit < old_merit and ratio > .05:
            if old_merit - new_merit >= EVALUATION_CREDIT_MIN_RELATIVE_GAIN * old_merit:
                eval_limit = min(eval_limit_ceiling,
                                 eval_limit + nfev - evaluations_before_step - 1)
            x, current = trial, candidate
            interior_disabled = False
            retain_family_ranked(x, current, iteration+1)
            evidence.checkpoint(checkpoint_value(x), "iteration", iteration=iteration+1,
                                admitted=False, retainedDenseWitnessRows=int(dense_witnesses.sum()),
                                nfev=nfev, cost=float(np.minimum(current, 0.) @ np.minimum(current, 0.)))
            # Only reuse a recent linear model after a measured, very small
            # step that it predicted accurately. Every subsequent candidate
            # still executes the complete nonlinear witness and acceptance
            # checks. Limit both distance from the linearization and reuse count.
            displacement = float(np.max(np.abs(x - jacobian_center)))
            if (adaptive and dense_row_jacobian is not None
                    and accepted_fraction >= 0.25
                    and sparse_jac_cache is not None and special_handled_rows is not None
                    and special_handled_rows.size and displacement <= .015
                    and sparse_cache_center is not None
                    and float(np.max(np.abs(x - sparse_cache_center))) <= .015
                    and dense_refresh_count < 25
                    and jacobian_reuses < 25
                    and np.all(np.isin(np.flatnonzero(current < 0.), special_handled_rows))):
                jac = None
                dense_refresh_only = True
                jacobian_reuses += 1
            elif (difference_replay is not None and norm_constraints is None
                    and accepted_fraction >= 0.25
                    and ratio > .75 and displacement <= .005
                    and jacobian_reuses < LINEARIZATION_REUSE_LIMIT):
                jacobian_reuses += 1
                evidence.event("retained_local_linearization", reuse=jacobian_reuses,
                               maximumDisplacement=displacement, observedRatio=ratio)
            else:
                jac = None
                sparse_jac_cache = None
                special_handled_rows = None
                dense_refresh_only = False
            grown = radius*(2. if ratio > .75 else (
                1.5 if ratio > .25 and accepted_fraction >= 1.0 else 1.))
            if (trial_guard is None and phase_local_direction is not None
                    and accepted_fraction < 1.):
                # A fractional step did not validate the current box; keep
                # the next LP near the accepted displacement instead of
                # repeating a long step that only small fractions survive.
                grown = min(grown, max(radius*accepted_fraction*2., 1e-4))
            radius = min(.1, grown)
            if stall_patience is not None and not np.all(current >= 0.):
                step_cost = float(np.minimum(current, 0.) @ np.minimum(current, 0.))
                if step_cost < best_stall_cost * (1. - stall_min_relative_improvement):
                    best_stall_cost = step_cost
                    stalled_steps = 0
                else:
                    stalled_steps += 1
                    if stalled_steps >= stall_patience:
                        message = "restoration stalled"
                        evidence.event("restoration_stalled", iteration=iteration + 1,
                                       cost=step_cost, bestCost=best_stall_cost,
                                       stalledSteps=stalled_steps)
                        break
        else:
            evidence.event("trial_rejected", reason="hard_contract_or_no_progress")
            if interior_applied:
                interior_disabled = True
                evidence.event("interior_target_fallback", reason="trial_rejected")
            else:
                radius *= .25
        if adaptive and np.any(active & ~sampled_derivatives):
            # A zero-filled unsampled derivative is not a measured zero.
            # Materialize its derivative before it enters the next LP.
            dense_witnesses |= active & ~sampled_derivatives
        if radius < 1e-10:
            message = "trust box exhausted"
            break
    return OptimizeResult(x=x, message=message, nfev=nfev)


PARALLEL_JACOBIAN_WINDOW_GROUPS = 96


def _parallel_colored_jacobian(evaluate_rows, expand, x, f0, bounds, pattern, groups,
                               check_deadline):
    """Colored two-point Jacobian with the column groups probed in a worker pool.

    Matches ``approx_derivative(method="2-point", sparsity=(pattern, groups))``:
    each group perturbs all of its columns by their one-sided steps, and a
    column's entries are the group's residual change on that column's rows
    divided by the realized step. ``evaluate_rows`` receives (full value, rows)
    tasks and yields the residual restricted to those rows.
    """
    import numpy as np
    from scipy.optimize._numdiff import _adjust_scheme_to_bounds, _compute_absolute_step
    from scipy.sparse import csc_matrix

    steps = _compute_absolute_step(None, x, f0, "2-point")
    steps, _ = _adjust_scheme_to_bounds(x, steps, 1, "1-sided", *bounds)
    order = np.argsort(groups, kind="stable")
    partitions = np.searchsorted(groups[order], np.arange(groups.max()+2))
    data = np.empty(len(pattern.indices), dtype=float)
    spans = [(int(start), int(end)) for start, end in zip(partitions[:-1], partitions[1:])
             if start != end]
    for first in range(0, len(spans), PARALLEL_JACOBIAN_WINDOW_GROUPS):
        check_deadline()
        window, tasks = [], []
        for start, end in spans[first:first+PARALLEL_JACOBIAN_WINDOW_GROUPS]:
            columns = order[start:end]
            trial = x.copy()
            trial[columns] += steps[columns]
            realized = trial[columns] - x[columns]
            rows = np.concatenate([pattern.indices[pattern.indptr[c]:pattern.indptr[c+1]]
                                   for c in columns])
            window.append((columns, realized, rows))
            tasks.append((expand(trial), rows))
        for (columns, realized, _), values in zip(window, evaluate_rows(tasks)):
            check_deadline()
            cursor = 0
            for column, step in zip(columns, realized):
                begin, finish = pattern.indptr[column], pattern.indptr[column+1]
                length = finish - begin
                rows = pattern.indices[begin:finish]
                data[begin:finish] = (values[cursor:cursor+length] - f0[rows]) / step
                cursor += length
    return csc_matrix((data, pattern.indices, pattern.indptr), shape=pattern.shape).tocsr()


class SoftSolveUnaffordable(TimeoutError):
    """The remaining budget cannot pay for the minimum useful number of Jacobians."""


def measured_least_squares(fun, initial, bounds, sparse, deadline, evidence,
                           *, checkpoint_value=lambda x: x, max_nfev=60,
                           profile_only=False, trial_feasible=None,
                           parallel_residual_rows=None, minimum_jacobians=0,
                           groups=None):
    """Measure the installed SciPy path without selecting differentiation probes.

    SciPy calls a callable jacobian as jac(x), not jac(x, f). Its callback uses
    OptimizeResult only when the parameter is named exactly intermediate_result.
    """
    import numpy as np
    import scipy
    from scipy.optimize import least_squares
    from scipy.optimize._numdiff import approx_derivative, group_columns
    import scipy.optimize._lsq.trf as trf

    evidence.event("solver_configuration", scipyVersion=scipy.__version__,
                   maxNfev=max_nfev, jacobian="2-point", trustRegionSolver="lsmr")

    def check_deadline():
        if monotonic() >= deadline:
            raise TimeoutError("coupled solve deadline")

    check_deadline()
    if trial_feasible is not None and not trial_feasible(initial):
        evidence.event("initial_requires_restoration")
        raise InitialFeasibilityRequired("initial violates hard trial contract")
    check_deadline()
    evidence.checkpoint(checkpoint_value(initial), "initial")
    if groups is None:
        with evidence.phase("coloring"):
            groups = _cached_group_columns(sparse)
    else:
        groups = np.asarray(groups)
        if groups.shape != (sparse.shape[1],):
            raise ValueError("provided Jacobian colouring does not match the pattern columns")
    evidence.event("sparsity", rows=sparse.shape[0], columns=sparse.shape[1],
                   nonzeros=int(sparse.nnz), groups=int(groups.max()+1))
    if minimum_jacobians:
        # A trust-region step needs a Jacobian (one residual evaluation per
        # color group) and then a trial. A solve whose remaining time cannot
        # pay for a few Jacobians only spends it on the first one and returns
        # the initial point, so stop now and keep that already-checked point.
        probe_start = monotonic()
        fun(initial)
        estimated_jacobian = (monotonic() - probe_start) * int(groups.max() + 1)
        remaining = deadline - monotonic()
        evidence.event("soft_solve_affordability", estimatedJacobianSeconds=estimated_jacobian,
                       remainingSeconds=remaining, requiredJacobians=minimum_jacobians)
        if remaining < minimum_jacobians * estimated_jacobian:
            raise SoftSolveUnaffordable(
                f"{remaining:.0f}s left, {minimum_jacobians} Jacobians need "
                f"{minimum_jacobians * estimated_jacobian:.0f}s")
    cached = None
    differentiating = False
    checkpointed = np.asarray(initial).copy()

    def residual(x):
        nonlocal cached
        check_deadline()
        if profile_only and not differentiating and cached is not None:
            evidence.event("profile_stop_before_trial")
            raise ProfileComplete
        with evidence.phase("difference_residual" if differentiating else "residual"):
            result = np.asarray(fun(x))
        if not np.isfinite(result).all():
            raise ValueError("nonfinite joint image/physical trajectory residual")
        if not differentiating:
            # A trial is evidence, never an accepted checkpoint.
            atomic_pickle(evidence.directory / "last-trial.pkl",
                          dict(value=checkpoint_value(x).copy(), kind="unaccepted",
                               cost=float(result @ result)))
            if trial_feasible is not None and not trial_feasible(x):
                check_deadline()
                evidence.event("trial_rejected", reason="hard_contract",
                               unconstrainedCost=float(result @ result))
                # TRF rejects a nonfinite trial before computing its Jacobian
                # and contracts its trust region. Numerical differentiation
                # deliberately bypasses this barrier and sees the true residual.
                return np.full_like(result, np.inf, dtype=float)
            check_deadline()
            cached = x.copy(), result.copy()
        return result

    column_pattern = []

    def sparse_by_column():
        if not column_pattern:
            column_pattern.append(sparse.tocsc())
        return column_pattern[0]

    def jacobian(x):
        nonlocal differentiating
        check_deadline()
        f0 = cached[1] if cached is not None and np.array_equal(cached[0], x) else residual(x)
        start = monotonic()
        residual_seconds = evidence.totals.get("difference_residual", 0.)
        with evidence.phase("jacobian"):
            differentiating = True
            try:
                if parallel_residual_rows is None:
                    result = approx_derivative(
                        residual, x, method="2-point", f0=f0, bounds=bounds,
                        sparsity=(sparse, groups))
                else:
                    result = _parallel_colored_jacobian(
                        parallel_residual_rows, checkpoint_value, x, f0, bounds,
                        sparse_by_column(), groups, check_deadline)
                # Conservative dependencies remain intact for every future
                # differentiation. Only omit explicitly stored exact zeros in
                # this evaluated matrix; never threshold small derivatives.
                stored = int(result.nnz)
                with evidence.phase("jacobian_exact_zero_compaction"):
                    result.eliminate_zeros()
                evidence.event("jacobian_storage", before=stored, after=int(result.nnz))
                return result
            finally:
                differentiating = False
                evidence.event(
                    "jacobian_overhead",
                    # Includes sparse assembly and differencing bookkeeping,
                    # not a claim that all this time is sparse assembly.
                    nonResidualSeconds=max(0., monotonic()-start
                        - (evidence.totals.get("difference_residual", 0.)-residual_seconds)))

    def callback(intermediate_result):
        nonlocal checkpointed
        check_deadline()
        # TRF may call back after a rejected trial with the unchanged iterate.
        # This is not a new accepted trajectory or a new checkpoint.
        if np.array_equal(checkpointed, intermediate_result.x):
            return
        if trial_feasible is not None and not trial_feasible(intermediate_result.x):
            raise RuntimeError("SciPy accepted a hard-contract-invalid trial")
        check_deadline()
        evidence.checkpoint(checkpoint_value(intermediate_result.x), "iteration",
                            cost=float(2*intermediate_result.cost),
                            nfev=int(intermediate_result.nfev),
                            iteration=int(intermediate_result.nit))
        checkpointed = intermediate_result.x.copy()
        check_deadline()

    # This instrumentation is confined to the isolated worker. Restore even if
    # SciPy raises; tests also verify this private hook against installed SciPy.
    original_lsmr = trf.lsmr

    def measured_lsmr(operator, rhs, **options):
        from scipy.sparse.linalg import LinearOperator, aslinearoperator

        check_deadline()
        original_operator = aslinearoperator(operator)

        def product(method, value):
            check_deadline()
            result = method(value)
            check_deadline()
            return result

        operator = LinearOperator(
            original_operator.shape, dtype=original_operator.dtype,
            matvec=lambda v: product(original_operator.matvec, v),
            rmatvec=lambda v: product(original_operator.rmatvec, v))
        # Match SciPy's existing default, but record an explicit bounded policy.
        options.setdefault("maxiter", min(operator.shape))
        evidence.event("linear_start", shape=list(operator.shape),
                       maxiter=options["maxiter"])
        with evidence.phase("lsmr"):
            result = original_lsmr(operator, rhs, **options)
        evidence.event("linear_end", stopCode=int(result[1]), iterations=int(result[2]))
        check_deadline()
        return result

    trf.lsmr = measured_lsmr
    try:
        with evidence.phase("least_squares"):
            return least_squares(
                residual, initial, jac=jacobian, bounds=bounds, tr_solver="lsmr",
                callback=callback, max_nfev=max_nfev,
                ftol=1e-8, xtol=1e-9, gtol=1e-8)
    finally:
        trf.lsmr = original_lsmr


def supervise_contract_profile(contract, directory, seconds, worker_command):
    """Profile a locally built, pickleable exact residual contract, never a fit.

    The entrypoint must define the contract's class and call contract_profile_worker.
    Numerical execution, ownership, deadlines and checkpoints remain shared here.
    """
    import numpy as np

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise ValueError("coupled checkpoint directory must be empty")
    if not np.isfinite(seconds) or seconds <= 0:
        raise ValueError("profile budget must be finite and positive")
    atomic_pickle(directory / "request.pkl", contract)
    identity = hashlib.sha256((directory / "request.pkl").read_bytes()).hexdigest()
    atomic_pickle(directory / "input.pkl", dict(value=contract.initial.copy(),
                  bounds=contract.bounds, requestSha256=identity))
    evidence = SolverEvidence(directory)
    evidence.checkpoint(contract.initial, "input", requestSha256=identity)
    deadline = monotonic() + seconds
    outcome, code = run_owned_process(
        [*worker_command, str(directory.resolve()), repr(deadline), identity],
        directory=directory, deadline=deadline,
        cwd=str(Path(__file__).resolve().parents[1]))
    evidence.event("worker_exit", outcome=outcome, returncode=code)
    with (directory / "checkpoint.pkl").open("rb") as stream:
        checkpoint = pickle.load(stream)
    if checkpoint["value"].tobytes() != contract.initial.tobytes():
        raise AssertionError("profile changed the exact initial checkpoint")
    report = dict(outcome=outcome, returncode=code, requestSha256=identity,
                  seconds=monotonic()-evidence.started, budgetSeconds=seconds,
                  exactSeedCheckpoint=True, admission="not_run", candidateProduced=False)
    (directory / "supervisor.json").write_text(json.dumps(report, indent=2))
    return report


def contract_profile_worker(*, residual_only=False):
    """Shared guarded bootstrap for a retained execution contract."""
    import faulthandler
    import numpy as np

    if sys.stdin.buffer.readline() != b"go\n":
        raise RuntimeError("solver worker ownership gate not released")
    directory, deadline, identity = Path(sys.argv[-3]), float(sys.argv[-2]), sys.argv[-1]
    request = (directory / "request.pkl").read_bytes()
    if hashlib.sha256(request).hexdigest() != identity:
        raise ValueError("solver request identity mismatch")
    remaining = deadline-monotonic()
    if remaining <= 0:
        raise TimeoutError("deadline before worker initialization")
    with (directory / "stack.log").open("w") as stack:
        faulthandler.dump_traceback_later(max(.001, remaining*.9), file=stack)
        evidence = SolverEvidence(directory)
        try:
            with evidence.phase("contract_load"):
                contract = pickle.loads(request)
            evidence.event("contract_identity", requestSha256=identity,
                           inputIdentity=contract.input_identity)
            # Compare the first child residual with the parent's exact retained
            # residual, not merely the dimensions or the input file names.
            first = True

            def residual(x):
                nonlocal first
                result = contract.residual(x, evidence)
                if first:
                    np.testing.assert_array_equal(result, contract.initial_residual)
                    evidence.event("exact_initial_residual_verified")
                    first = False
                return result

            reason = "solver_returned_at_seed"
            try:
                if residual_only:
                    import cProfile
                    import pstats

                    profiler = cProfile.Profile()
                    with evidence.phase("profiled_seed_residual"):
                        profiler.runcall(residual, contract.initial)
                    profiler.dump_stats(str(directory / "residual.prof"))
                    with (directory / "residual-profile.txt").open("w") as stream:
                        stats = pstats.Stats(profiler, stream=stream)
                        stats.sort_stats("cumulative").print_stats(40)
                        stats.sort_stats("tottime").print_stats(30)
                    reason = "seed_residual_profile_complete"
                else:
                    measured_least_squares(
                        residual, contract.initial, contract.bounds, contract.sparse,
                        deadline, evidence, max_nfev=contract.max_nfev, profile_only=True)
            except ProfileComplete:
                reason = "profile_complete_before_trial"
            except TimeoutError:
                reason = "deadline"
            evidence.event("profile_result", reason=reason, totals=evidence.totals,
                           counts=evidence.counts, candidateProduced=False)
        finally:
            faulthandler.cancel_dump_traceback_later()


def snapshot_observed_problem(problem):
    """Detach initializer-only callbacks, retaining every observed-solve input.

    ProductionTrajectory's observed path uses retract_contacts; neither project
    nor the old initializer's projectEmittedPoints hook is consumed by it.
    """
    from copy import copy

    if not problem.regions:
        raise ValueError("isolated observed solver requires region observations")
    worker_problem = copy(problem)
    worker_problem.project = None
    worker_problem.cache = None
    if hasattr(problem, "specs"):
        worker_problem.specs = [
            {key: value for key, value in spec.items() if key != "projectEmittedPoints"}
            for spec in problem.specs]
    return worker_problem


def supervise_observed_solve(problem, initial, bounds, deadline, subdivisions,
                             checkpoint_directory=None, *, coarse_seed=False):
    directory = Path(checkpoint_directory) if checkpoint_directory else Path(
        tempfile.mkdtemp(prefix="coupled-solve-"))
    directory.mkdir(parents=True, exist_ok=True)
    # Never overwrite an earlier run's evidence or checkpoint.
    request_path = directory / "request.pkl"
    if any(directory.iterdir()):
        raise ValueError("coupled checkpoint directory must be empty")
    worker_problem = snapshot_observed_problem(problem)
    from .solver_result_cache import SolverResultCache, request_key
    cache = SolverResultCache() if SolverResultCache.enabled() else None
    budget_seconds = deadline - monotonic()
    cache_key = (request_key(worker_problem, initial, bounds, subdivisions, coarse_seed)
                 if cache else None)
    cached = cache.lookup(cache_key, budget_seconds) if cache else None
    if cached is not None:
        return cached
    request = (worker_problem, initial, bounds, deadline, subdivisions)
    if coarse_seed:
        request += (True,)
    atomic_pickle(request_path, request)
    identity = hashlib.sha256(request_path.read_bytes()).hexdigest()
    atomic_pickle(directory / "input.pkl",
                  dict(value=initial.copy(), bounds=bounds.copy(), requestSha256=identity))
    evidence = SolverEvidence(directory)
    evidence.checkpoint(initial, "input", requestSha256=identity)
    command = [sys.executable, "-m", "exercise_motion_pkg.coupled_solver_execution",
               str(directory.resolve()), repr(deadline)]
    outcome, code = run_owned_process(
        command, directory=directory, deadline=deadline,
        cwd=str(Path(__file__).resolve().parents[1]))
    evidence.event("worker_exit", outcome=outcome, returncode=code)
    if outcome == "completed" and code == 0:
        with (directory / "result.pkl").open("rb") as stream:
            q, offsets, report = pickle.load(stream)
    else:
        q = offsets = None
        report = dict(feasible=False, status="bounded_solver_failure",
                      infeasibilityProven=False,
                      stopReason="worker_failure" if outcome == "completed" else outcome,
                      workerReturnCode=code, admission="not_completed")
        if outcome == "completed" and code:
            log = directory / "worker.log"
            if log.is_file():
                with log.open("rb") as stream:
                    stream.seek(max(0, stream.seek(0, 2) - 1200))
                    report["workerError"] = stream.read().decode("utf-8", errors="replace").strip()
        # A terminated process cannot return its aggregate timings. Recover
        # completed phases from the journal, without deserializing a pose as
        # a result or treating a partial phase as complete.
        open_phases = {}
        for line in (directory / "phases.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue  # The worker may have died during its last write.
            phase = event.get("phase")
            phase_key = (event["pid"], phase)
            if event["event"] == "begin":
                open_phases[phase_key] = event["monotonicSeconds"]
            elif event["event"] == "end":
                open_phases.pop(phase_key, None)
                evidence.totals[phase] = evidence.totals.get(phase, 0.) + event["elapsedSeconds"]
                evidence.counts[phase] = evidence.counts.get(phase, 0) + 1
        report.update(solverPhaseSeconds=evidence.totals,
                      solverPhaseCounts=evidence.counts,
                      unfinishedSolverPhases=[
                          dict(phase=phase, elapsedSeconds=max(0., monotonic() - started))
                          for (_, phase), started in open_phases.items()])
        for name in ("checkpoint", "restoration"):
            path = directory / f"{name}.pkl"
            if path.exists():
                with path.open("rb") as stream:
                    saved = pickle.load(stream)
                report[f"{name}Kind"] = saved["kind"]
    report.update(checkpointDirectory=str(directory.resolve()), inputSha256=identity)
    if cache:
        cache.store(cache_key, budget_seconds, (q, offsets, report))
    return q, offsets, report


def _main():
    if sys.stdin.buffer.readline() != b"go\n":
        raise RuntimeError("solver worker ownership gate not released")
    directory = Path(sys.argv[1])
    import faulthandler
    deadline = float(sys.argv[2])
    remaining = deadline-monotonic()
    if remaining <= 0:
        raise TimeoutError("deadline before worker initialization")
    with (directory / "stack.log").open("w") as stack:
        # Windows access violations coincided with incomplete asynchronous
        # watchdog dumps. Keep native-fault logging and the supervisor's
        # absolute deadline, without that secondary asynchronous stack walk.
        watchdog = os.name != "nt"
        faulthandler.enable(file=stack)
        if watchdog:
            faulthandler.dump_traceback_later(max(.001, remaining*.9), file=stack)
        try:
            evidence = SolverEvidence(directory)
            evidence.event("worker_stack_diagnostics", asyncWatchdog=watchdog, nativeFaults=True)
            with evidence.phase("worker_import_and_input"):
                with (directory / "request.pkl").open("rb") as stream:
                    problem, initial, bounds, saved_deadline, subdivisions, *options = pickle.load(stream)
                if saved_deadline != deadline:
                    raise ValueError("solver request deadline mismatch")
                if options not in ([], [True]):
                    raise ValueError("unsupported observed solver options")
                from .coupled_trajectory_initialization import _solve_observed_trajectory_in_process
            result = _solve_observed_trajectory_in_process(
                problem, initial, bounds, deadline, subdivisions=subdivisions,
                evidence=evidence, **({"coarse_seed": True} if options else {}))
            from .solver_result_cache import loaded_module_hashes
            result = (result[0], result[1],
                      dict(result[2], solverModuleHashes=loaded_module_hashes()))
            atomic_pickle(directory / "result.pkl", result)
        finally:
            if watchdog:
                faulthandler.cancel_dump_traceback_later()
            faulthandler.disable()


if __name__ == "__main__":
    _main()
