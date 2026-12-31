"""Review decision logic and bounded search. No I/O: client, window/frame providers and clock are injected."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from exercise_motion_v2.discovery import equipment
from exercise_motion_v2.discovery.model import (
    Accepted, Budget, ClientError, ModelClient, Outcome, Source, Window, prefilter)
from exercise_motion_v2.discovery.reply import ReplyError, parse_reply

TIME_UP = "time_budget_exhausted"
TRANSIENT_REVIEW_ERROR = "transient_review_error"
TRANSIENT_TOKENS = (
    TRANSIENT_REVIEW_ERROR,
    "equipment check unavailable:",
    "not a bot",
    "too many requests",
    "http error 429",
    "rate limit",
)
Windows = Callable[[Source], Iterable[Window]]  # candidate windows, best first (may raise ClientError)
Frames = Callable[[Source, Window], Sequence[bytes]]


@dataclass(frozen=True)
class Context:
    exercise_key: str
    client: ModelClient
    windows: Windows
    frames: Frames
    budget: Budget
    deadline: float
    now: Callable[[], float]
    contract: dict = field(default_factory=dict)


_NAMED_POSTURE_TERMS = (
    "standing", "seated", "sitting", "half-kneeling", "half kneeling", "kneeling",
    "side-lying", "side lying", "lying", "floor", "incline", "decline",
    "chest-supported", "chest supported", "prone", "supine", "bent-over", "bent over",
)


def posture_is_named(exercise_key: str, contract: dict | None = None) -> bool:
    """True when the exercise title/key explicitly names a required body posture or bench angle."""
    label = f"{exercise_key.replace('_', ' ')} {(contract or {}).get('exerciseName') or ''}".lower()
    return any(term in label for term in _NAMED_POSTURE_TERMS)


def build_prompt(exercise_key: str, source: Source, window: Window, movement: str = "",
                 cropped_legs_ok: bool = False, posture_strict: bool = True) -> str:
    framing = "upper body and hips in frame" if cropped_legs_ok else "full body in frame"
    posture_note = (
        "" if posture_strict else
        "Setup posture note: the target exercise name does not lock a specific setup posture "
        "(e.g. standing vs kneeling, or toes vs knees). Accept a different setup posture as long as "
        "the primary movement, equipment, and single/two-arm execution match.\n"
    )
    return (f"Frames come from '{source.title}' between {window.start_s:.1f}s and {window.end_s:.1f}s.\n"
            f"Target exercise: {exercise_key.replace('_', ' ')}.\n"
            + (f"The movement: {movement}\nThese frames themselves must show that movement being carried out: "
               "frames that only show standing, setting up, talking or another movement are next_window.\n"
               if movement else "")
            + posture_note +
            "Reply with JSON {\"decision\", \"reason\"}. decision is one of:\n"
            f"accept: one visible person performs the target exercise, {framing}, steady camera.\n"
            "next_window: this window is unusable (cut, occlusion, rest) but the video may still fit.\n"
            "reject: wrong exercise, wrong person count, heavy edits or unusable camera for the whole video.")


def review_source(source: Source, ctx: Context) -> tuple[Accepted | None, str, list]:
    """Review up to ``window_attempts`` windows. Client/parse errors consume an attempt (bounded retry)."""
    log = []
    windows = None
    for _ in range(ctx.budget.window_attempts):
        if ctx.now() >= ctx.deadline:
            return None, TIME_UP, log
        try:
            if windows is None:
                windows = iter(ctx.windows(source))
            w = next(windows, None)
        except ClientError as exc:
            return None, f"source_unavailable: {exc}", log
        if w is None:
            break
        try:
            images = ctx.frames(source, w)
            left = ctx.deadline - ctx.now()
            if left <= 0:
                return None, TIME_UP, log
            try:
                from exercise_motion_v2.discovery.screen import allow_cropped_legs
                cropped_ok = allow_cropped_legs(ctx.contract)
            except ModuleNotFoundError:
                cropped_ok = False
            raw = ctx.client.ask(
                build_prompt(ctx.exercise_key, source, w, ctx.contract.get("definingAction", ""),
                             cropped_legs_ok=cropped_ok,
                             posture_strict=posture_is_named(ctx.exercise_key, ctx.contract)),
                images, min(ctx.budget.request_timeout_s, left))
            reply = parse_reply(raw)
        except (ClientError, ReplyError) as exc:
            log.append((source.video_id, w, f"error: {exc}"))
            continue
        wrong = []
        if reply.decision == "accept" and ctx.contract.get("motionContext"):
            try:
                wrong = equipment.mismatch(ctx.contract, equipment.observe(ctx.client, images))
            except ClientError as exc:
                return None, f"equipment check unavailable: {exc}", log
        log.append((source.video_id, w, "reject" if wrong else reply.decision))
        if wrong:  # the equipment does not change within a video
            return None, f"equipment mismatch: {'; '.join(wrong)}", log
        if reply.decision == "accept":
            return Accepted(source, w, reply.reason), "", log
        if reply.decision == "reject":
            return None, reply.reason or "rejected", log
    if not log:
        return None, "no_candidate_windows", log
    if all(str(item[2]).startswith("error:") for item in log):
        return None, TRANSIENT_REVIEW_ERROR, log
    return None, "window_attempts_exhausted", log


def search_sources(sources: Sequence[Source], exercise_key: str, client: ModelClient, windows: Windows,
                   frames: Frames, budget: Budget = Budget(), now: Callable[[], float] = time.monotonic,
                   excluded: dict[str, str] | None = None,
                   prefer: Callable[[list[Source]], list[Source]] = list,
                   contract: dict | None = None) -> Outcome:
    """Review ranked sources until one is accepted or the exercise budget ends."""
    ranked, new = prefilter(sources, exercise_key, budget, excluded or {})
    exclusions = {**(excluded or {}), **new}
    ranked = prefer(ranked)  # reorders only, before the review budget starts
    ctx = Context(exercise_key, client, windows, frames, budget, now() + budget.exercise_budget_s, now,
                  contract or {})
    attempts: list = []
    for s in ranked:
        accepted, reason, log = review_source(s, ctx)
        attempts += log
        if accepted:
            return Outcome(accepted, exclusions, tuple(attempts))
        if reason == TIME_UP:
            return Outcome(None, exclusions, tuple(attempts), TIME_UP)
        low = reason.lower()
        if any(tok in low for tok in TRANSIENT_TOKENS):
            continue  # transient failure or remote gate: do not permanently poison valid video IDs
        exclusions[s.video_id] = reason
    return Outcome(None, exclusions, tuple(attempts), "sources_exhausted")
