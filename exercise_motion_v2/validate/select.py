"""Candidate scoring and selection. Pure; weights copied from legacy materialized selection."""
from __future__ import annotations

from math import isfinite
from typing import Mapping, Sequence

from ..contracts import Candidate
from . import policy


def _excursion(row: Mapping) -> float | None:
    low, high = row.get("minDegrees"), row.get("maxDegrees")
    if not all(isinstance(x, (int, float)) and isfinite(x) for x in (low, high)):
        return None
    return high - low if 0 <= low <= high <= 180 else None


def source_excursion_fidelity(diagnostics: Mapping) -> float | None:
    """Fraction of dominant observed angular travel retained on the same side and joint.

    Unlike legacy's normalized phase signal, these are anatomical extrema on the
    selected window. The observed side with more travel carries more weight.
    A larger swing elsewhere cannot compensate for lost motion. This ranking
    signal does not assess timing, phase completeness or movement identity.
    """
    observed, fitted = diagnostics.get("observed"), diagnostics.get("fitted")
    if not observed or not fitted:
        return None
    retained = total = 0.0
    for side in ("left", "right"):
        source = observed.get(side, {})
        ranges = {joint: _excursion(source[joint]) for joint in ("shoulder", "elbow", "knee")
                  if joint in source}
        if any(value is None for value in ranges.values()):
            return None
        dominant = max(ranges.values(), default=0.0)
        if dominant <= 1e-8:
            continue
        peaks = [joint for joint, value in ranges.items() if value == dominant]
        for joint in peaks:
            output = _excursion(fitted.get(side, {}).get(joint, {}))
            if output is None:
                return None
            retained += min(output, dominant) / len(peaks)
        total += dominant
    return retained / total if total else None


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
