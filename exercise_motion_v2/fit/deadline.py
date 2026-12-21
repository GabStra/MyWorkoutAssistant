"""Wall-clock deadline with a finalization reserve. The clock is injected, so it is testable."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

FINALIZATION_RESERVE_S = 180.0  # policy: time kept back for validation/render/export after the fit


@dataclass(frozen=True)
class Deadline:
    """The fit may use ``seconds - reserve_s`` of wall clock from ``started``; never less than one evaluation."""
    seconds: float
    started: float
    reserve_s: float = FINALIZATION_RESERVE_S
    clock: Callable[[], float] = time.monotonic

    @classmethod
    def start(cls, seconds: float, reserve_s: float = FINALIZATION_RESERVE_S,
              clock: Callable[[], float] = time.monotonic) -> "Deadline":
        return cls(seconds, clock(), reserve_s, clock)

    def expired(self) -> bool:
        return self.clock() - self.started >= max(self.seconds - self.reserve_s, 0.0)
