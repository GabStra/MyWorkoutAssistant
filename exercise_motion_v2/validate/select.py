"""Candidate scoring and selection. Pure; weights copied from legacy materialized selection."""
from __future__ import annotations

from typing import Mapping, Sequence

from ..contracts import Candidate
from . import policy


def _unit(value: float | None, default: float = 1.0) -> float:
    return min(1.0, max(0.0, default if value is None else float(value)))


def score_components(identity: float, *, phase_complete: bool, source_fidelity: float | None,
                     readability: float | None, kinematic: float | None) -> dict[str, float]:
    return {"identity": _unit(identity, 0.0), "phaseCompleteness": 1.0 if phase_complete else 0.0,
            "sourceOutputFidelity": _unit(source_fidelity), "readability": _unit(readability),
            "kinematicPlausibility": _unit(kinematic)}


def selection_score(components: Mapping[str, float], warnings: Sequence[str] = ()) -> float:
    base = sum(components[name] * weight for name, weight in policy.SELECTION_WEIGHTS)
    penalty = min(policy.WARNING_PENALTY_CAP, policy.WARNING_PENALTY_EACH * len(set(warnings)))
    return _unit(base - penalty)


def select(candidates: Sequence[Candidate]) -> Candidate | None:
    """Best-scoring candidate whose verdict is accepted; ties keep input order. None when none qualify."""
    accepted = [c for c in candidates if c.verdict.accepted]
    return max(accepted, key=lambda c: c.score, default=None)
