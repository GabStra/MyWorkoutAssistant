"""CPU fit admission, priority and the active session context shared by callers."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import threading
from time import monotonic

from ..contracts.fit_budget import DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS
from ..motion_scheduler import cpu_resource_slot
from ..resource_budget import cpu_fit_slot_limit


_CURRENT = ContextVar('movement_fit_session', default=None)
_SPECULATIVE_FIT = ContextVar('speculative_fit', default=False)
_FIT_GUARD = threading.Condition(threading.Lock())
_FIT_IN_USE = 0
_PRIORITY_WORKSPACES: dict[str, int] = {}
_ACTIVE_SPECULATIVE_WORKSPACES: set[str] = set()
_ABANDONED_SPECULATIVE_WORKSPACES: set[str] = set()

# Threads inside prioritize_fit_workspaces must never block on the priority
# gate: two finalizations can otherwise deadlock (one holds the RECONSTRUCTION-exclusive
# section and waits for a fit slot, the other holds its priority context open
# and waits for the exclusive section). Priority reorders work; it must not
# gate correctness.
_PRIORITY_DEPTH = ContextVar('fit_priority_depth', default=0)

# A stale priority registration (a thread that died between enter and exit,
# or any future leak) must not wedge the pipeline permanently. Priority
# preemption only reorders work, so after this grace a blocked fit proceeds.
PRIORITY_BLOCK_GRACE_SECONDS = 120.0


class SpeculativePrefetchAbandoned(Exception):
    """Speculative prefetch yielded because final validation owns the workspace."""


class FitSlotTimeout(TimeoutError):
    """A fit could not acquire a CPU lane within its available budget."""

    def __init__(self, waited_seconds: float) -> None:
        self.waited_seconds = max(0.0, float(waited_seconds))
        super().__init__(
            "Timed out waiting for a CPU fit lane after "
            f"{self.waited_seconds:.1f}s"
        )


def current_fit_session():
    return _CURRENT.get()


def _workspace_key(workspace) -> str | None:
    if workspace is None:
        return None
    return str(Path(workspace).expanduser().resolve())


@contextmanager
def speculative_fit_context():
    """Mark prefetch bake/fit so finalization priority can preempt it."""
    token = _SPECULATIVE_FIT.set(True)
    try:
        yield
    finally:
        _SPECULATIVE_FIT.reset(token)


@contextmanager
def speculative_workspace(workspace):
    """Track speculative prefetch for a workspace across browser-worker threads."""
    key = _workspace_key(workspace)
    if key is None:
        yield
        return
    with _FIT_GUARD:
        _ACTIVE_SPECULATIVE_WORKSPACES.add(key)
        _FIT_GUARD.notify_all()
    try:
        yield
    finally:
        with _FIT_GUARD:
            _ACTIVE_SPECULATIVE_WORKSPACES.discard(key)
            _ABANDONED_SPECULATIVE_WORKSPACES.discard(key)
            _FIT_GUARD.notify_all()


def active_speculative_workspace(workspace) -> bool:
    key = _workspace_key(workspace)
    if key is None:
        return False
    with _FIT_GUARD:
        return key in _ACTIVE_SPECULATIVE_WORKSPACES


def abandon_speculative_workspace(workspace) -> None:
    """Stop speculative prefetch/fit for a workspace entering final validation."""
    key = _workspace_key(workspace)
    if key is None:
        return
    with _FIT_GUARD:
        _ABANDONED_SPECULATIVE_WORKSPACES.add(key)
        _FIT_GUARD.notify_all()


def clear_speculative_workspace_state(workspace) -> None:
    """Remove request-local speculative state after its worker has stopped."""
    key = _workspace_key(workspace)
    if key is None:
        return
    with _FIT_GUARD:
        _ACTIVE_SPECULATIVE_WORKSPACES.discard(key)
        _ABANDONED_SPECULATIVE_WORKSPACES.discard(key)
        _FIT_GUARD.notify_all()


def speculative_prefetch_abandoned(workspace) -> bool:
    key = _workspace_key(workspace)
    if key is None:
        return False
    with _FIT_GUARD:
        return key in _ABANDONED_SPECULATIVE_WORKSPACES


def fit_should_yield_for_priority() -> bool:
    """Speculative fits yield whenever any final validation needs the CPU fit."""
    session = current_fit_session()
    workspace = _workspace_key(session.path.parent) if session is not None and session.path else None
    with _FIT_GUARD:
        speculative = bool(_SPECULATIVE_FIT.get())
        if not speculative:
            return False
        if workspace is not None and workspace in _ABANDONED_SPECULATIVE_WORKSPACES:
            return True
        if _PRIORITY_DEPTH.get() > 0:
            # This thread's own finalization owns the priority: yielding to it
            # would abort the fit that finalization is waiting for.
            return False
        return (bool(_PRIORITY_WORKSPACES) and workspace not in _PRIORITY_WORKSPACES) or (
            workspace is not None and workspace in _ABANDONED_SPECULATIVE_WORKSPACES
        )


@contextmanager
def prioritize_fit_workspaces(workspaces):
    """Prefer CPU fitting for candidates about to enter final validation."""
    keys = {_workspace_key(workspace) for workspace in workspaces}
    keys.discard(None)
    token = _PRIORITY_DEPTH.set(_PRIORITY_DEPTH.get() + 1)
    try:
        if not keys:
            yield
            return
        with _FIT_GUARD:
            for key in keys:
                _PRIORITY_WORKSPACES[key] = _PRIORITY_WORKSPACES.get(key, 0) + 1
            _FIT_GUARD.notify_all()
        try:
            yield
        finally:
            with _FIT_GUARD:
                for key in keys:
                    remaining = _PRIORITY_WORKSPACES[key] - 1
                    if remaining:
                        _PRIORITY_WORKSPACES[key] = remaining
                    else:
                        del _PRIORITY_WORKSPACES[key]
                _FIT_GUARD.notify_all()
    finally:
        _PRIORITY_DEPTH.reset(token)


@contextmanager
def cpu_fit_slot(*, timeout_seconds=None):
    """Bound concurrent solvers and stop waiting when the candidate budget expires."""
    global _FIT_IN_USE
    from ..motion_scheduler import check_run_cancelled
    queued = monotonic()
    session = current_fit_session()
    workspace = _workspace_key(session.path.parent) if session is not None and session.path else None
    wait_budget = timeout_seconds
    if wait_budget is None:
        wait_budget = (
            session.remaining()
            if session is not None
            else DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS
        )
    deadline = queued + max(0.0, float(wait_budget))

    def fit_admission_locked():
        speculative = bool(_SPECULATIVE_FIT.get())
        own_priority = _PRIORITY_DEPTH.get() > 0
        priority = own_priority or (
            workspace is not None and workspace in _PRIORITY_WORKSPACES
        )
        abandoned = (
            speculative
            and workspace is not None
            and workspace in _ABANDONED_SPECULATIVE_WORKSPACES
        )
        priority_blocked = (
            not priority
            and (
                (speculative and bool(_PRIORITY_WORKSPACES))
                or (
                    not speculative
                    and _PRIORITY_WORKSPACES
                    and workspace is not None
                    and workspace not in _PRIORITY_WORKSPACES
                )
            )
        )
        return priority, abandoned, priority_blocked

    while True:
        with _FIT_GUARD:
            wait_started = monotonic()
            while True:
                check_run_cancelled()
                priority, abandoned, priority_blocked = fit_admission_locked()
                if abandoned:
                    raise SpeculativePrefetchAbandoned()
                if priority_blocked and monotonic() - wait_started > PRIORITY_BLOCK_GRACE_SECONDS:
                    # Priority preemption is an ordering optimization; a stale
                    # registration must never wedge the pipeline permanently.
                    print(
                        f"[fit-runtime] priority block exceeded "
                        f"{PRIORITY_BLOCK_GRACE_SECONDS:.0f}s; proceeding",
                        flush=True,
                    )
                    priority_blocked = False
                if _FIT_IN_USE < cpu_fit_slot_limit() and not priority_blocked:
                    break
                remaining = deadline - monotonic()
                if remaining <= 0.0:
                    waited = monotonic() - queued
                    if session is not None and session.started is not None:
                        session.started += waited
                    raise FitSlotTimeout(waited)
                _FIT_GUARD.wait(timeout=min(0.25, remaining))

        # Do not reserve a fit lane while waiting for shared CPU admission. A
        # final-validation request can then pass queued speculative fits.
        machine_slot = cpu_resource_slot(
            priority=priority,
            timeout_seconds=max(0.0, deadline - monotonic()),
        )
        try:
            machine_slot.__enter__()
        except TimeoutError as exc:
            waited = monotonic() - queued
            if session is not None and session.started is not None:
                session.started += waited
            raise FitSlotTimeout(waited) from exc
        try:
            with _FIT_GUARD:
                check_run_cancelled()
                priority, abandoned, priority_blocked = fit_admission_locked()
                if abandoned:
                    raise SpeculativePrefetchAbandoned()
                if _FIT_IN_USE >= cpu_fit_slot_limit() or priority_blocked:
                    continue
                _FIT_IN_USE += 1
            try:
                waited = monotonic() - queued
                if session is not None and session.started is not None:
                    session.started += waited
                yield waited
                return
            finally:
                with _FIT_GUARD:
                    _FIT_IN_USE = max(0, _FIT_IN_USE - 1)
                    _FIT_GUARD.notify_all()
        finally:
            machine_slot.__exit__(None, None, None)
