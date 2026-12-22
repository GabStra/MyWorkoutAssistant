"""One record per source repair decision: what was detected and why it was or was not applied."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Repair:
    kind: str
    target: str
    before: float          # defect measure on the input (kind-specific units)
    after: float           # the same measure on the proposal
    applied: bool
    reason: str = ""       # why the input was kept; empty when applied
