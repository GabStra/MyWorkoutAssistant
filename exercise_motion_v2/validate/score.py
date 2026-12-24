"""Overall badness of one generated movement: the worst gate ratio or video mismatch. Lower is better.

Each term is "measured / allowed", so 1.0 is at the limit. Nothing is averaged or weighted: the badness is
the largest term, and its name is the reason. The video terms compare the figure, projected by the
registration camera, with a 2D track that did not place that camera (ViTPose-H). One camera cannot see
pure depth error, and a median over the clip does not see brief glitches.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

import numpy as np

from ..contracts import Check
from .source_agreement import Observation, _observed
from .video_match import video_match

# 90th percentile of the per-joint errors (fractions of the limb) of 16 generated movements against ViTPose-H,
# 2026-12-23. Taken over all of them without their good/bad labels; recalibrate when the corpus grows.
VIDEO_LIMIT = 0.48
LOWER_BOUND_GATES = ("jointRange",)     # pass when value >= limit
# Counts, identities and signed margins: their value over limit means nothing, only the outcome does.
OUTCOME_ONLY = ("bound:", "terminal:well_formed")


@dataclass(frozen=True)
class Score:
    badness: float
    worst: str
    terms: Mapping[str, float]
    video_judged: bool                  # False: no video term, so the badness rests on the gates alone


def gate_ratio(check: Check) -> float:
    """``check`` as measured / allowed: at most 1 when it passed, above 1 when it failed."""
    value, limit = float(check.value), float(check.limit)
    if check.name in LOWER_BOUND_GATES:
        value, limit = limit, value
    if check.name.startswith(OUTCOME_ONLY + ("dense",)) or not (limit > 0 and np.isfinite(value)):
        return 0.0 if check.passed else float("inf")
    ratio = max(value / limit, 0.0)
    if check.passed:
        return min(ratio, 1.0)          # some gates fail only when a second condition breaks too
    return ratio if ratio > 1.0 else float("inf")


def video_errors(points: np.ndarray, names, times_s: np.ndarray, obs: Observation) -> dict[str, float]:
    """Per joint, the median image distance from the video as a fraction of the limb; empty if unjudged."""
    report, _ = video_match(points, list(names), np.asarray(times_s, float), obs, _observed)
    return {joint: row["error"] for joint, row in report.get("joints", {}).items()}


def score(checks: Iterable[Check], points: np.ndarray, names, times_s: np.ndarray, obs: Observation,
          video_limit: float = VIDEO_LIMIT) -> Score:
    """``checks``: ``Verdict.checks``. ``points`` (T, J, 3): the exported joints at source-video ``times_s``.
    ``obs``: the independent track under the registration camera (``independent_observation``)."""
    terms = {f"gate:{c.name}": gate_ratio(c) for c in checks}
    errors = video_errors(points, names, times_s, obs)
    terms.update({f"video:{joint}": error / video_limit for joint, error in errors.items()})
    if not terms:
        raise ValueError("nothing to score")
    worst = max(terms, key=terms.get)
    return Score(terms[worst], worst, terms, bool(errors))
