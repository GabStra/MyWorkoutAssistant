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


def prefilter(sources, exercise_key: str, budget: Budget, excluded: dict[str, str]):
    """Return (ranked sources, new exclusions). Rank: title word overlap, then search order, then id."""
    keep, out = [], {}
    for s in sources:
        if s.video_id in excluded:
            continue
        if not budget.min_duration_s <= s.duration_s <= budget.max_duration_s:
            out[s.video_id] = "duration_out_of_range"
        else:
            keep.append(s)
    terms = _words(exercise_key.replace("_", " "))
    keep.sort(key=lambda s: (-len(terms & _words(s.title)), s.query_rank, s.video_id))
    return keep[:budget.candidate_budget], out
