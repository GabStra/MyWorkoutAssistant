"""Composition root: wires the pure discovery logic to the edge. The only module that imports ``edge``."""
from __future__ import annotations

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterator, Sequence

from exercise_motion_v2 import cache, suitability
from exercise_motion_v2.discovery import edge
from exercise_motion_v2.discovery.policy import SUITABILITY_POOL
from exercise_motion_v2.discovery.contract import query_aliases
from exercise_motion_v2.discovery.equipment import motion_view
from exercise_motion_v2.discovery.model import (
    Budget, ClientError, ModelClient, Outcome, Source, Window, prefilter)
from exercise_motion_v2.discovery.prefilter import is_micro_rom, score_window
from exercise_motion_v2.discovery.queries import build_queries
from exercise_motion_v2.discovery.review import search_sources
from exercise_motion_v2.discovery.segments import candidate_windows, motion_intervals
from exercise_motion_v2.resources import carried, is_out_of_memory


def list_sources(name: str, contract: dict | None = None) -> list[Source]:
    """Search every planned query in parallel; cache non-empty results across runs; keep the best rank per video."""
    aliases = query_aliases(contract)
    mode = (contract or {}).get("completionMode")
    view = motion_view(contract or {})
    queries = build_queries(name, aliases, mode, view)
    stored = cache.entry("sources", "sources.json", name, aliases, mode, view, queries)
    if stored.is_file():
        try:
            rows = json.loads(stored.read_text(encoding="utf-8"))
            return [Source(r["video_id"], r["title"], float(r["duration_s"]), int(r["query_rank"])) for r in rows]
        except (OSError, ValueError, KeyError):
            pass
    def _search(q: str) -> list[Source]:
        try:
            return edge.search_youtube(q)
        except ClientError:
            return []

    found: dict[str, Source] = {}
    with ThreadPoolExecutor(max(1, min(4, len(queries)))) as pool:
        for batch in pool.map(_search, queries):
            for s in batch:
                if s.video_id not in found or s.query_rank < found[s.video_id].query_rank:
                    found[s.video_id] = s
    result = list(found.values())
    if result:
        stored.parent.mkdir(parents=True, exist_ok=True)
        partial = stored.with_suffix(f".{threading.get_ident()}.part")
        partial.write_text(json.dumps([
            {"video_id": s.video_id, "title": s.title, "duration_s": s.duration_s, "query_rank": s.query_rank}
            for s in result
        ]), encoding="utf-8")
        partial.replace(stored)
    return result


def screener(contract: dict | None, seen: dict | None = None) -> Callable[[Path], object]:
    """video -> its ``screen_video`` result, or None when it could not be screened; ``seen`` memoizes by path."""
    context = (contract or {}).get("motionContext") or {}
    raw_view = (context.get("exerciseDefinition") or {}).get("motionView") or (contract or {}).get("motionView")
    view = motion_view(contract) if raw_view is not None else None
    moving_regions = tuple((contract or {}).get("primaryMovingRegions") or ())
    seen = {} if seen is None else seen
    try:
        from exercise_motion_v2.discovery.screen import allow_cropped_legs, screen_video
    except ModuleNotFoundError as exc:
        if exc.name != "exercise_motion_v2.discovery.screen":
            raise
        allow_cropped_legs = lambda _contract: False
        screen_video = None
    if view is None or screen_video is None:
        why = "the definition has no motionView" if view is None else "no screen module"
        print(f"warning: videos are not screened: {why}", file=sys.stderr)
        return lambda video: None
    cropped_ok = allow_cropped_legs(contract)

    def screen(video: Path):
        if str(video) not in seen:
            try:
                seen[str(video)] = screen_video(video, view, moving_regions=moving_regions,
                                                cropped_legs_ok=cropped_ok)
            except (ClientError, OSError, ValueError, RuntimeError) as exc:
                if is_out_of_memory(exc):  # ranking it as unscreened could deliver a worse video
                    raise
                print(f"warning: {Path(video).name}: not screened: {exc}", file=sys.stderr)
                return None
        return seen[str(video)]

    return screen


def screen_order(result) -> tuple[int, float]:
    """Sort key: passed by score, then unscreened, then failed by score."""
    return (1, 0.0) if result is None else (0 if result.ok else 2, -result.score)


MAJOR_SUITABILITY_WARNINGS = frozenset({
    "multiple_people", "cropped_body", "camera_or_track_instability",
    "low_required_joint_visibility", "no_person_detected",
})


def suitability_tier(measure: dict | None) -> int:
    """Caller-side tier over cached suitability output without invalidating v2-cache/suitability."""
    if measure is None:
        return 3
    values = measure.get("values") or {}
    warnings = set(measure.get("warnings") or ())
    usable = float(values.get("usable_windows") or 0.0) > 0.0
    reps = float(values.get("repetitions") or 0.0) >= 1.0
    if usable and reps and not (warnings & MAJOR_SUITABILITY_WARNINGS):
        return 0
    if usable:
        return 1
    return 2


def discover(exercise_key: str, name: str, client: ModelClient, workdir: Path, contract: dict | None = None,
             budget: Budget = Budget(), excluded: dict[str, str] | None = None,
             sources: Sequence[Source] | None = None, screened: dict | None = None) -> Outcome:
    """List sources, then review motion-ranked, pose-prefiltered windows of each until one is accepted."""
    needs_motion = (contract or {}).get("completionMode") != "stable_hold"
    paths: dict[str, Path] = {}

    detector = edge.PoseDetector()
    screen = screener(contract, screened)
    candidates = sources if sources is not None else list_sources(name, contract)
    order = [s.video_id for s in prefilter(candidates, exercise_key, budget, excluded or {})[0]]
    ahead = ThreadPoolExecutor(edge.PARALLEL_DOWNLOADS)
    queued: set[str] = set()

    def video(s: Source) -> Path:
        if s.video_id not in paths:
            # Start the next few in review order now; a failed one is reported when its turn comes.
            at = order.index(s.video_id)
            for video_id in order[at:at + edge.PARALLEL_DOWNLOADS]:
                if video_id not in queued:
                    queued.add(video_id)
                    ahead.submit(carried(edge.fetch), video_id)
            paths[s.video_id] = edge.download(s.video_id, workdir / "videos")
        return paths[s.video_id]

    def prefer(ranked: list[Source]) -> list[Source]:
        pool = ranked[:SUITABILITY_POOL]
        for s in pool:
            queued.add(s.video_id)
            ahead.submit(carried(edge.fetch), s.video_id)

        def screen_key(s: Source) -> tuple[int, float]:
            try:
                return screen_order(screen(video(s)))
            except ClientError:
                return screen_order(None)  # reported when the review reaches it

        # Screen cheaply first so expensive 60s YOLO suitability surveys skip rejected videos.
        screened_pool = [(s, screen_key(s)) for s in pool]
        ok_items = [s for s, sk in screened_pool if sk[0] < 2]
        bad_items = [s for s, sk in screened_pool if sk[0] >= 2]

        def measured(s: Source) -> dict | None:
            try:
                return suitability.survey(video(s), detector, contract or {})
            except ClientError:
                return None  # reported when the review reaches it

        if ok_items:
            ok_measures = [measured(s) for s in ok_items]
            ok_order = sorted(suitability.rank(ok_measures), key=lambda i: suitability_tier(ok_measures[i]))
            ok_ranked = [ok_items[i] for i in ok_order]
        else:
            ok_ranked = []
        sk_map = {s.video_id: sk for s, sk in screened_pool}
        best = sorted(ok_ranked + bad_items, key=lambda s: sk_map[s.video_id]) + ranked[SUITABILITY_POOL:]
        order[:] = [s.video_id for s in best]
        return best

    def score(s: Source, w: Window):
        samples, width, height = detector.samples(video(s), w)
        try:
            from exercise_motion_v2.discovery.screen import allow_cropped_legs
            cropped_ok = allow_cropped_legs(contract)
        except ModuleNotFoundError:
            cropped_ok = False
        return score_window(samples, width, height, needs_motion,
                            cropped_legs_ok=cropped_ok, allow_micro_rom=is_micro_rom(contract))

    def windows(s: Source) -> Iterator[Window]:
        result = screen(video(s))
        if result is not None and not result.ok:  # before any review or reconstruction
            raise ClientError(f"screened out: {'; '.join(result.reasons)}")
        times, scores = edge.motion_scores(video(s))
        picks = candidate_windows(motion_intervals(times, scores, s.duration_s), s.duration_s, budget.window_attempts * 2)
        scored = [(score(s, w), w) for w in picks]
        kept_wins = sorted((row for row in scored if not row[0].blocking), key=lambda row: -row[0].score)
        if not kept_wins and scored:
            reasons = sorted({r for res, _ in scored for r in res.blocking})
            raise ClientError(f"no_candidate_windows: {', '.join(reasons)}")
        for _, w in kept_wins:
            yield w

    kept: str | None = None
    try:
        outcome = search_sources(candidates, exercise_key, client, windows,
                                 lambda s, w: edge.review_frames(video(s), w), budget, excluded=excluded,
                                 prefer=prefer, contract=contract)
        kept = outcome.source.video_id if getattr(outcome, "source", None) is not None else None
        return outcome
    finally:
        for vid, path in paths.items():
            if vid != kept:
                path.unlink(missing_ok=True)
        ahead.shutdown(wait=False, cancel_futures=True)
