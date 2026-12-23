"""Opt-in v2 orchestration. Importing this package never touches legacy defaults."""
import os

# Set before numpy loads: candidates run in parallel processes, one core each. Callers may override.
for _variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_variable, "1")

from .pipeline import Pipeline, RunResult, StageRecord, StageSet
from .policy import Policy, RetryableError, StageError

__all__ = ["Pipeline", "RunResult", "StageRecord", "StageSet", "Policy", "RetryableError", "StageError"]
