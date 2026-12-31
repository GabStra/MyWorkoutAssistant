"""Candidate-source model: pure data, pre-filter exclusions and ranking, the model-client Protocol."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol, Sequence

from exercise_motion_v2.contracts import SourceClip
from exercise_motion_v2.discovery import policy

DECISIONS = ("accept", "next_window", "reject")


class ClientError(Exception):
    """Model client or source access failed (timeout, transport, HTTP status, unavailable video)."""


class ModelClient(Protocol):
    def ask(self, prompt: str, images: Sequence[bytes], timeout_s: float) -> str:
        """Return the raw model text. Raise ``ClientError`` on timeout/transport failure."""


@dataclass(frozen=True)
class Budget:
    window_attempts: int = policy.WINDOW_ATTEMPTS
    request_timeout_s: float = policy.REQUEST_TIMEOUT_S
    exercise_budget_s: float = policy.EXERCISE_BUDGET_S
    candidate_budget: int = policy.CANDIDATE_BUDGET
    min_duration_s: float = policy.MIN_DURATION_S
    max_duration_s: float = policy.MAX_DURATION_S


@dataclass(frozen=True)
class Source:
    video_id: str
    title: str
    duration_s: float
    query_rank: int = 0  # position in the search result list, 0 = best


@dataclass(frozen=True)
class Window:
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Accepted:
    source: Source
    window: Window
    reason: str

    def clip(self, video_sha: str, fps: float, exercise_key: str) -> SourceClip:
        return SourceClip(video_sha, self.window.start_s, self.window.end_s, fps, exercise_key)


@dataclass(frozen=True)
class Outcome:
    accepted: Accepted | None
    exclusions: dict[str, str]  # video_id -> reason; feed back as ``excluded`` to resume
    attempts: tuple[tuple[str, Window, str], ...] = field(default_factory=tuple)  # (video_id, window, decision|error)
    stop: str = ""  # "", "time_budget_exhausted", "sources_exhausted"


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _source_rank_key(s: Source, terms: set[str]):
    """Order by empirically measured pass rate (n=2,719 cached YouTube videos):
    - duration: <=30s (10.5-11.7%) > 30-120s (7.2-7.6%) > >120s (2.0-3.8%)
    - title signal: 'guide'/'demo' (15.3-22.4%) > neutral > 'beginner'/'workout' (0.8-2.9%)
    - tie-break: title word overlap, query rank, video_id.
    """
    duration_tier = 0 if s.duration_s <= 30.0 else 1 if s.duration_s <= 120.0 else 2
    title_low = s.title.lower()
    if any(tok in title_low for tok in ("workout", "beginner")):
        title_tier = 1
    elif any(tok in title_low for tok in ("guide", "demo")):
        title_tier = -1
    else:
        title_tier = 0
    return (duration_tier, title_tier, -len(terms & _words(s.title)), s.query_rank, s.video_id)


def prefilter(sources, exercise_key: str, budget: Budget, excluded: dict[str, str]):
    """Return (ranked sources, new exclusions). Orders high-yield short demo clips first without dropping valid videos."""
    keep, out = [], {}
    for s in sources:
        if s.video_id in excluded:
            continue
        if not budget.min_duration_s <= s.duration_s <= budget.max_duration_s:
            out[s.video_id] = "duration_out_of_range"
        else:
            keep.append(s)
    terms = _words(exercise_key.replace("_", " "))
    keep.sort(key=lambda s: _source_rank_key(s, terms))
    return keep[:budget.candidate_budget], out
