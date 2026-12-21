"""Scale motion fitting to the host CPU while bounding shared concurrency."""
from __future__ import annotations

import os
from pathlib import Path


CODING_HEADROOM_LOGICAL_CORES = 0
MACHINE_FIT_LANES_ENV_VAR = "EXERCISE_MOTION_MACHINE_FIT_LANES"
RENDER_PREFETCH_ENV_VAR = "EXERCISE_MOTION_RENDER_PREFETCH"


def logical_core_count() -> int:
    return max(1, os.cpu_count() or 2)


def usable_logical_cores() -> int:
    return max(1, logical_core_count() - CODING_HEADROOM_LOGICAL_CORES)


def cpu_fit_slot_limit() -> int:
    """Numerical work shares machine permits, including source reconstruction."""
    try:
        configured = int(os.environ.get("EXERCISE_MOTION_FIT_LANES", "0"))
    except ValueError:
        configured = 0
    limit = configured if configured >= 1 else logical_core_count()
    if os.environ.get("EXERCISE_MOTION_GUARDED_CPU") != "1":
        return limit
    # The live scope includes model weights and active workers. Preserve the
    # pool's 2 GiB reserve and require another 2 GiB for concurrent work.
    capacity = _pool_memory_capacity() or 0
    if limit < 2 or logical_core_count() < 2 or capacity < 2:
        return 1
    # A third numerical permit keeps reconstruction independent of the two
    # finalizers. Leave 12 GiB free before admitting the second browser + fit.
    return 3 if limit >= 3 and logical_core_count() >= 3 and capacity >= 10 else 2


def heavy_fit_slot_limit() -> int:
    slots = cpu_fit_slot_limit()
    return max(1, slots - 1) if os.environ.get("EXERCISE_MOTION_GUARDED_CPU") == "1" else slots


def machinewide_cpu_fit_slot_limit() -> int:
    """Return the shared per-user fit capacity across generator processes.

    The host-derived default is stable across separate workspaces. Existing
    per-process overrides may lower it, and the machine-wide override can only
    lower it further; neither setting can create more global lanes than the
    host CPU count.
    """
    host_default = logical_core_count()
    configured_process_limit = max(1, int(cpu_fit_slot_limit()))
    override = os.environ.get(MACHINE_FIT_LANES_ENV_VAR)
    if override:
        try:
            configured_machine_limit = int(override)
        except ValueError:
            configured_machine_limit = 0
        if configured_machine_limit >= 1:
            return max(1, min(host_default, configured_process_limit, configured_machine_limit))
    return max(1, min(host_default, configured_process_limit))


def final_validation_worker_limit(ready_count: int, *, overlap_review: bool = False) -> int:
    """A review coordinator does not grant another fit or browser permit."""
    return min(
        max(1, int(heavy_fit_slot_limit())) + int(overlap_review),
        max(1, int(ready_count)),
    )


def render_prefetch_worker_limit(ready_count: int) -> int:
    """Speculative post-RECONSTRUCTION bake/fit prep shares the same CPU fit slots."""
    return min(max(1, int(heavy_fit_slot_limit())), max(1, int(ready_count)))


def render_prefetch_enabled() -> bool:
    """Return whether speculative render preparation is enabled for this process."""
    setting = os.environ.get(RENDER_PREFETCH_ENV_VAR, "on").strip().casefold()
    if setting not in {"on", "off"}:
        raise ValueError(f"{RENDER_PREFETCH_ENV_VAR} must be 'on' or 'off'")
    return setting == "on"


def browser_worker_limit() -> int:
    return min(heavy_fit_slot_limit(), logical_core_count())


def staged_generation_cpu_workers() -> int:
    return min(heavy_fit_slot_limit(), logical_core_count())


SOLVER_POOL_CORES_ENV_VAR = "EXERCISE_MOTION_SOLVER_POOL_CORES"
MINIMUM_SOLVER_POOL_WORKERS = 2


def solver_pool_core_capacity() -> int:
    """Worker processes all concurrent fits on this host may run in solver pools."""
    override = os.environ.get(SOLVER_POOL_CORES_ENV_VAR)
    if override:
        try:
            value = int(override)
        except ValueError:
            value = 0
        if value >= 1:
            return value
    return logical_core_count()


def _pool_memory_capacity() -> int | None:
    """Recheck the live scope after model loading, just before allocating a pool."""
    try:
        group = Path("/proc/self/cgroup").read_text().strip().removeprefix("0::")
        if "/mwa-motion-" not in group:
            return None
        scope = Path("/sys/fs/cgroup") / group.lstrip("/")
        remaining = int((scope / "memory.max").read_text()) - int((scope / "memory.current").read_text())
    except (OSError, ValueError):
        return None
    # Workers reached 603 MiB each during initialization. Allow 1 GiB
    # per process and leave 2 GiB for the running fit and source review.
    return max(0, remaining // (1024 ** 3) - 2)


class SolverPoolLease:
    """Machine-wide share of solver pool workers, so concurrent fits never oversubscribe.

    Each live fit records its grant in a small file; a new fit receives what is left
    (at most what it asked for) or nothing when fewer than two workers remain, in which
    case it solves serially. Leases of exited processes are ignored.
    """

    def __init__(self, requested: int, directory=None) -> None:
        import tempfile
        from pathlib import Path

        self.requested = max(0, int(requested))
        self.directory = Path(directory) if directory else (
            Path(tempfile.gettempdir()) / "exercise-motion-solver-pool-leases")
        self.path = None

    def _live_workers(self) -> int:
        import json
        from exercise_motion_pkg.process_lock import process_identity, process_is_running

        total = 0
        for path in self.directory.glob("*.json"):
            try:
                lease = json.loads(path.read_text(encoding="utf-8"))
                pid = int(lease["pid"])
                workers = int(lease["workers"])
                if pid <= 0 or workers < 0:
                    continue  # Malformed metadata does not authorize removal.
                identity = process_identity(pid)
                owner_identity = lease.get("identity")
                if identity is not None and owner_identity is not None:
                    # A different start identity proves PID reuse, not ownership.
                    alive = identity == owner_identity
                else:
                    # Missing /proc metadata can mean exit or denied access.
                    # Only a confirmed nonexistent PID authorizes reclaiming it.
                    try:
                        alive = process_is_running(pid)
                    except OSError:
                        alive = True
                if alive:
                    total += workers
                else:
                    path.unlink(missing_ok=True)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return total

    def live_workers(self) -> int:
        """Workers currently leased by live fits (including this one once acquired)."""
        return self._live_workers()

    def acquire(self) -> int:
        import json
        import time
        import uuid
        from exercise_motion_pkg.process_lock import InterProcessFileLock, process_identity

        self.directory.mkdir(parents=True, exist_ok=True)
        with InterProcessFileLock(self.directory / ".lock", stage="solver_pool_lease",
                                  timeout_seconds=15., stale_after_seconds=60.):
            free = solver_pool_core_capacity() - self._live_workers()
            memory_capacity = _pool_memory_capacity()
            if memory_capacity is not None:
                free = min(free, memory_capacity)
            granted = min(self.requested, free)
            if granted < MINIMUM_SOLVER_POOL_WORKERS:
                return 0
            self.path = self.directory / f"{os.getpid()}-{uuid.uuid4().hex}.json"
            self.path.write_text(json.dumps({
                "pid": os.getpid(), "identity": process_identity(os.getpid()),
                "workers": granted, "createdAt": time.time()}), encoding="utf-8")
            return granted

    def release(self) -> None:
        if self.path is not None:
            self.path.unlink(missing_ok=True)
            self.path = None
