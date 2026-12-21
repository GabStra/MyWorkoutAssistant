"""Budgets, retry bounds and exit codes. Numbers mirror legacy contracts/fit_budget.py (never lowered)."""
from __future__ import annotations

from dataclasses import dataclass

EXIT_OK = 0
EXIT_REJECTED = 1          # no accepted candidate / stage failure (legacy SystemExit(1))
EXIT_USAGE = 2
EXIT_INSUFFICIENT_STORAGE = 75  # legacy INSUFFICIENT_STORAGE_EXIT_CODE
EXIT_INTERRUPTED = 130


class StageError(RuntimeError):
    """A stage failed for good. Carries the stage name and candidate id for propagation."""

    def __init__(self, stage: str, candidate: str, cause: BaseException):
        super().__init__(f"{stage}[{candidate}] failed: {type(cause).__name__}: {cause}")
        self.stage, self.candidate, self.cause = stage, candidate, cause


class RetryableError(RuntimeError):
    """Raised by a stage for transient failures (contention, OOM). Retried within bounds."""


@dataclass(frozen=True)
class Policy:
    fit_budget_s: float = 360.0           # DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS
    finalization_reserve_s: float = 180.0  # kept free after a fit for physics/validate/render
    min_useful_fit_s: float = 30.0         # MIN_USEFUL_FIT_SECONDS: do not start a hopeless fit
    candidate_deadline_s: float = 900.0    # wall clock per candidate across all attempts
    max_fit_attempts: int = 2              # attempt index changes the solver seed, never the budget
    max_transient_retries: int = 2         # per stage call, RetryableError only
    overrun_grace_s: float = 30.0          # fit returning later than budget+grace is not retried
    gpu_wait_s: float = 3600.0
    cpu_slots: int = 2
    min_free_bytes: int = 256 * 1024 * 1024

    def effective_fit_budget(self, remaining_s: float) -> float:
        """Budget for one fit: configured cap, shrunk only to leave the finalization reserve."""
        return min(self.fit_budget_s, remaining_s - self.finalization_reserve_s)

    def can_start_fit(self, remaining_s: float) -> bool:
        return self.effective_fit_budget(remaining_s) >= self.min_useful_fit_s
