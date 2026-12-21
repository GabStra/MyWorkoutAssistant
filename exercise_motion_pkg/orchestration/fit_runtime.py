"""One candidate budget and resumable, content-addressed anatomy repairs."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import threading
from pathlib import Path
from time import monotonic
from typing import Any

from exercise_motion_pkg.contracts.fit_budget import (
    DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS,
    MIN_USEFUL_FIT_SECONDS as MIN_USEFUL_FIT_SECONDS,
    RETAINED_INTERVAL_VALIDATION_RESERVE_SECONDS as RETAINED_INTERVAL_VALIDATION_RESERVE_SECONDS,
    fit_time_budget,
    retained_interval_minimum_budget_seconds,
)
from exercise_motion_pkg.infrastructure.fit_slots import (
    _workspace_key as _workspace_key,
    _CURRENT, _FIT_GUARD, _SPECULATIVE_FIT,
    _PRIORITY_WORKSPACES as _PRIORITY_WORKSPACES,
    FitSlotTimeout,
    PRIORITY_BLOCK_GRACE_SECONDS as PRIORITY_BLOCK_GRACE_SECONDS,
    SpeculativePrefetchAbandoned as SpeculativePrefetchAbandoned,
    abandon_speculative_workspace as abandon_speculative_workspace,
    active_speculative_workspace as active_speculative_workspace,
    clear_speculative_workspace_state as clear_speculative_workspace_state,
    cpu_fit_slot as cpu_fit_slot,
    cpu_fit_slot_limit as cpu_fit_slot_limit,
    current_fit_session,
    fit_should_yield_for_priority as fit_should_yield_for_priority,
    prioritize_fit_workspaces as prioritize_fit_workspaces,
    speculative_fit_context as speculative_fit_context,
    speculative_prefetch_abandoned as speculative_prefetch_abandoned,
    speculative_workspace as speculative_workspace,
)
from exercise_motion_pkg.resource_budget import heavy_fit_slot_limit
from exercise_motion_pkg.motion_scheduler import MACHINE_CPU_SLOT_WAIT_TIMEOUT_SECONDS, cpu_resource_slot
from exercise_motion_pkg import fit_cache
from exercise_motion_pkg.fit_cache import (
    FIT_CACHE_SOURCE_MODULES as FIT_CACHE_SOURCE_MODULES,
    fit_cache_source_paths as fit_cache_source_paths,
    fit_input_key as fit_input_key,
)


_PROGRESSIVE_PASS = ContextVar('progressive_fit_pass', default=None)
_FINALIZATIONS_IN_USE = 0
_FINAL_WAITERS = []
_FINALIZATION = threading.local()
_LOCAL_FIT = threading.Lock()
_FIT_HISTORY_BY_INPUT: dict[tuple, tuple[float, dict]] = {}

# Keep enough of the shared candidate deadline for one primary fit and the
# 120-second retained-interval validation fallback used by controlled motion.
FINALIZATION_FIT_RESERVE_SECONDS = 180.
SPECULATIVE_CANDIDATE_FIT_BUDGET_SECONDS = max(
    0.0, DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS - FINALIZATION_FIT_RESERVE_SECONDS
)


@dataclass
class FitPass:
    stage: int
    next_stage: int | None = None
    reason: str | None = None


@contextmanager
def progressive_fit_pass(stage: int):
    """The staged coordinator owns retries. Browser workers inherit its context."""
    progress = FitPass(stage)
    token = _PROGRESSIVE_PASS.set(progress)
    try:
        yield progress
    finally:
        _PROGRESSIVE_PASS.reset(token)


def current_fit_pass():
    return None if _SPECULATIVE_FIT.get() else _PROGRESSIVE_PASS.get()


def defer_fit_until(stage: int, reason: str) -> bool:
    progress = current_fit_pass()
    if progress is None or progress.stage >= stage:
        return False
    if progress.next_stage is None or stage < progress.next_stage:
        progress.next_stage = stage
        progress.reason = reason
    return True


def ensure_final_validation_lane():
    """Re-enter after review only if this staged finalizer needs more heavy work."""
    global _FINALIZATIONS_IN_USE
    if getattr(_FINALIZATION, "held", None) is not False:
        return
    from exercise_motion_pkg.motion_scheduler import check_run_cancelled, current_gpu_stage_deadline, timeout_with_candidate_deadline

    timeout = timeout_with_candidate_deadline(
        MACHINE_CPU_SLOT_WAIT_TIMEOUT_SECONDS, current_gpu_stage_deadline(),
        stage_name="final validation",
    )
    queued = monotonic()
    progress = current_fit_pass()
    ticket = (progress.stage if progress else 0, queued, threading.get_ident())
    with _FIT_GUARD:
        # Age resumed work into FIFO so a stream of new exercises cannot starve it.
        _FINAL_WAITERS.append(ticket)
        try:
            while True:
                check_run_cancelled()
                now = monotonic()
                if now - queued >= timeout:
                    raise FitSlotTimeout(now - queued)
                oldest = _FINAL_WAITERS[0]
                next_ticket = oldest if now - oldest[1] >= 30 else min(_FINAL_WAITERS)
                if next_ticket == ticket and _FINALIZATIONS_IN_USE < heavy_fit_slot_limit():
                    break
                _FIT_GUARD.wait(min(.25, timeout - (now - queued)))
            _FINALIZATIONS_IN_USE += 1
            _FINALIZATION.held = True
        finally:
            _FINAL_WAITERS.remove(ticket)
            _FIT_GUARD.notify_all()


def release_final_validation_lane():
    """The owner can finish a review without queuing behind the next fit."""
    global _FINALIZATIONS_IN_USE
    if getattr(_FINALIZATION, "held", False):
        with _FIT_GUARD:
            _FINALIZATIONS_IN_USE -= 1
            _FINALIZATION.held = False
            _FIT_GUARD.notify_all()


def render_with_cpu_slot(compute: Any, *, task_name: str | None = None) -> Any:
    """Bound browser CPU pressure while other workers can submit GPU reviews."""
    from exercise_motion_pkg.browser_workers import run_browser_work

    release_final_validation_lane()
    return run_browser_work(compute, task_name=task_name)


@contextmanager
def final_validation_lane():
    """Admit each staged finalizer before starting its exercise clock.

    A copied browser or solver context must not release its caller's permit.
    Numerical slots are acquired separately by the actual CPU operations.
    """
    if hasattr(_FINALIZATION, "held"):
        ensure_final_validation_lane()
        yield
        return
    _FINALIZATION.held = False
    try:
        ensure_final_validation_lane()
        yield
    finally:
        release_final_validation_lane()
        del _FINALIZATION.held


class CandidateFitSession:
    def __init__(self, workspace=None, *, budget_seconds=DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS):
        self.budget_seconds = budget_seconds
        self.started = None
        self.path = Path(workspace)/'anatomy_repair_checkpoint.json' if workspace else None
        self.repairs = {}
        self.trajectories = {}
        self.results = {}
        self.fit_calls = 0
        self.reused_fits = 0
        self.articulation_rejections = {}
        self.reused_frames = 0
        self.cache_namespace = fit_cache_source_namespace()
        self.budget_key = None
        if self.path:
            self.budget_key = fit_cache.budget_key(self.path, self.cache_namespace)
        with _FIT_GUARD:
            if self.budget_key is not None:
                self.previously_spent, self.results = _FIT_HISTORY_BY_INPUT.setdefault(
                    self.budget_key, (0., {}))
            else:
                self.previously_spent = 0.
        if self.path:
            self.repairs, self.trajectories = fit_cache.load_checkpoint(self.path, self.cache_namespace)

    def remaining(self):
        active_seconds = max(0., monotonic()-self.started) if self.started is not None else 0.
        return max(0., self.budget_seconds-self.previously_spent-active_seconds)

    def save(self):
        if self.path:
            fit_cache.save_checkpoint(self.path, self.cache_namespace, self.repairs, self.trajectories)


def _isolated_articulation(session, fit, payload, options):
    from exercise_motion_pkg.motion_scheduler import get_motion_resource_scheduler

    # The submitting browser thread keeps its machine permit until we return.
    scheduler = get_motion_resource_scheduler()
    token = _CURRENT.set(session)
    try:
        with scheduler.delegated_cpu_slot():
            result = fit(payload, **options)
            return result, session
    finally:
        _CURRENT.reset(token)


def fit_browser_payload(fit, payload, **options):
    """Run outside Chromium and isolate overlapping Python solvers."""
    ensure_final_validation_lane()
    import os
    session = current_fit_session()
    if (os.environ.get("EXERCISE_MOTION_GUARDED_CPU") != "1" or session is None
            or not session.automatic_final_budget):
        return fit(payload, **options)
    if _LOCAL_FIT.acquire(blocking=False):
        try:
            return fit(payload, **options)
        finally:
            _LOCAL_FIT.release()

    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    with cpu_resource_slot(), ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("spawn")) as worker:
        result, updated = worker.submit(_isolated_articulation, session, fit, payload, options).result()
    # Preserve the shared result map used by retries in the parent process.
    session.results.update(updated.results)
    updated.results = session.results
    vars(session).update(vars(updated))
    return result


def fund_dependent_cycle_fit(frames):
    """Fund one derived cycle after its full-clip parent, never per retry."""
    session = current_fit_session()
    if session is None or not getattr(session, 'automatic_final_budget', False):
        return
    # Absolute cap, not remaining time + another allowance. Subsequent
    # variants and resumed sessions inherit all time spent on this input.
    required = fit_time_budget({'frames': frames})
    session.budget_seconds = max(session.budget_seconds, DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS
                                 + required + retained_interval_minimum_budget_seconds())


def candidate_fit_budget_available(minimum_seconds):
    session = current_fit_session()
    return session is None or session.remaining() >= float(minimum_seconds)


def candidate_fit_timeout_seconds(timeout_seconds=None):
    """Bound a fit by both the candidate and caller's remaining budgets."""
    session = current_fit_session()
    available = session.remaining() if session is not None else None
    if timeout_seconds is not None:
        available = float(timeout_seconds) if available is None else min(available, float(timeout_seconds))
    return None if available is None else max(0., available)


def fit_cache_source_namespace(source_paths=None):
    return fit_cache.fit_cache_source_namespace(
        fit_cache_source_paths() if source_paths is None else source_paths)


@contextmanager
def candidate_fit_session(workspace=None, *, budget_seconds=None):
    existing = current_fit_session()
    if existing is not None:
        yield existing
        return
    automatic_final_budget = budget_seconds is None and not _SPECULATIVE_FIT.get()
    if budget_seconds is None:
        budget_seconds = (
            SPECULATIVE_CANDIDATE_FIT_BUDGET_SECONDS
            if _SPECULATIVE_FIT.get()
            else DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS
        )
    session = CandidateFitSession(workspace, budget_seconds=budget_seconds)
    session.automatic_final_budget = automatic_final_budget
    # Spawned numerical workers receive the session, not the browser context.
    progress = current_fit_pass()
    session.fit_stage = progress.stage if automatic_final_budget and progress else None
    token = _CURRENT.set(session)
    try:
        yield session
    finally:
        try:
            session.save()
        finally:
            if session.budget_key is not None:
                with _FIT_GUARD:
                    active_seconds = max(0., monotonic()-session.started) if session.started is not None else 0.
                    # Finalization inherits the evidence that consumed its budget.
                    _FIT_HISTORY_BY_INPUT[session.budget_key] = (
                        session.previously_spent + active_seconds, session.results)
            _CURRENT.reset(token)
