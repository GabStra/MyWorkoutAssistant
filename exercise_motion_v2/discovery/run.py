"""Composition root: wires the pure discovery logic to the edge. The only module that imports ``edge``."""
from __future__ import annotations

from pathlib import Path
from typing import Sequence

from exercise_motion_v2.discovery import edge
from exercise_motion_v2.discovery.contract import query_aliases
from exercise_motion_v2.discovery.model import Budget, ClientError, ModelClient, Outcome, Source, Window
from exercise_motion_v2.discovery.prefilter import score_window
from exercise_motion_v2.discovery.queries import build_queries
from exercise_motion_v2.discovery.review import search_sources
from exercise_motion_v2.discovery.segments import candidate_windows, motion_intervals


def list_sources(name: str, contract: dict | None = None) -> list[Source]:
    """Search every planned query; keep the best rank per video; a failing query is skipped."""
    queries = build_queries(name, query_aliases(contract), (contract or {}).get("completionMode"))
    found: dict[str, Source] = {}
    for q in queries:
        try:
            for s in edge.search_youtube(q):
                found.setdefault(s.video_id, s)
        except ClientError:
            continue
    return list(found.values())


def discover(exercise_key: str, name: str, client: ModelClient, workdir: Path, contract: dict | None = None,
             budget: Budget = Budget(), excluded: dict[str, str] | None = None,
             sources: Sequence[Source] | None = None) -> Outcome:
    """List sources, then review motion-ranked, pose-prefiltered windows of each until one is accepted."""
    needs_motion = (contract or {}).get("completionMode") != "stable_hold"
    paths: dict[str, Path] = {}

    def video(s: Source) -> Path:
        return paths.setdefault(s.video_id, edge.download(s.video_id, workdir / "videos"))

    def passes(s: Source, w: Window) -> bool:
        samples, width, height = edge.pose_samples(video(s), w)
        return not score_window(samples, width, height, needs_motion).blocking

    def windows(s: Source) -> list[Window]:
        times, scores = edge.motion_scores(video(s))
        picks = candidate_windows(motion_intervals(times, scores, s.duration_s), s.duration_s, budget.window_attempts * 2)
        return [w for w in picks if passes(s, w)]

    return search_sources(sources if sources is not None else list_sources(name, contract), exercise_key, client,
                          windows, lambda s, w: edge.review_frames(video(s), w), budget, excluded=excluded)
