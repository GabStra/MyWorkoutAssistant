"""Pipeline driver: source -> fit -> physics -> validate -> render -> select over injected stages.

Stages are plain callables wrapped in ``Stage`` so the content-addressed ``StageRunner`` owns caching.
Conventions (what real v2 stages must satisfy):
  source(clip)                          -> PoseTrack
  support(pose)                         -> SupportPlan   (optional pre-fit stage; fit then gets it as 2nd arg)
  fit(pose[, plan], attempt=, budget_s=)-> FitResult     (must honour budget_s; never lowered here)
  physics(pose, fit)                    -> opaque measurement report (stored in candidate.meta["physics"])
  validate(pose, fit, report, clip=, meta=) -> Verdict
  render(candidate)                     -> JSON-able dict (stored in candidate.meta["render"])
  select(candidates)                    -> Candidate     (owner of ranking/score)
"""
from __future__ import annotations

import dataclasses
import resource
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..contracts import Candidate, Check, SourceClip, Verdict, digest
from ..stages import Stage, StageRunner
from .policy import Policy, RetryableError, StageError
from .resources import CPU, GPU, ResourceGate


@dataclass(frozen=True)
class StageSet:
    """Injected stage callables with their resource class. ``version`` bumps invalidate caches."""
    source: Callable[..., Any]
    fit: Callable[..., Any]
    physics: Callable[..., Any]
    validate: Callable[..., Any]
    render: Callable[..., Any]
    select: Callable[..., Any]
    gpu: frozenset[str] = frozenset({"source", "fit", "render"})
    versions: dict[str, str] = field(default_factory=dict)
    support: Callable[..., Any] | None = None   # pre-fit support planning (physics)
    meta: Callable[..., dict] | None = None     # per-clip candidate meta (source clock, start frame)
    score: Callable[[Verdict], float] | None = None
    initialize: Callable[..., Any] | None = None
    target: Callable[..., Any] | None = None


@dataclass
class StageRecord:
    candidate: str
    stage: str
    attempt: int
    hit: bool
    key: str
    seconds: float
    admission_wait_s: float
    peak_rss_kib: int
    status: str = "ok"
    error: str = ""
    failed_checks: tuple[Check, ...] = ()


@dataclass
class RunResult:
    winner: Candidate | None
    candidates: list[Candidate]
    failures: list[StageError]
    records: list[StageRecord]
    notes: list[str] = field(default_factory=list)


class Pipeline:
    def __init__(self, stages: StageSet, cache_dir: Path, policy: Policy = Policy()):
        self.stages, self.policy = stages, policy
        self.runner = StageRunner(Path(cache_dir) / "stages")
        self.gate = ResourceGate(Path(cache_dir) / "locks", policy.cpu_slots, policy.gpu_wait_s)
        self.records: list[StageRecord] = []
        names = ("source", "fit", "physics", "validate", "render", "select") + (("support",) if stages.support else ())
        names += tuple(n for n in ("target", "initialize") if getattr(stages, n))
        self._stage = {n: Stage(n, getattr(stages, n), stages.versions.get(n, "1")) for n in names}

    def _call(self, name: str, label: str, tries: int, *inputs: Any, **settings: Any) -> Any:
        stage = self._stage[name]
        kind = GPU if name in self.stages.gpu else CPU
        claim = digest(name, list(inputs), settings, stage.code_id())
        last: BaseException | None = None
        for _ in range(self.policy.max_transient_retries + 1):
            t0 = time.perf_counter()
            try:
                with self.gate.admit(kind, claim) as wait:
                    out = self.runner.run(stage, *inputs, **settings)
            except RetryableError as exc:
                last = exc
                self._record(label, name, tries, t0, 0.0, "retry", str(exc))
                continue
            except Exception as exc:
                self._record(label, name, tries, t0, 0.0, "failed", f"{type(exc).__name__}: {exc}")
                raise StageError(name, label, exc) from exc
            r = self.runner.receipts[-1]
            self.records.append(StageRecord(label, name, tries, r.hit, r.key, r.seconds, wait,
                                            r.peak_rss_kib))
            return out
        raise StageError(name, label, last or RuntimeError("retries exhausted"))

    def _record(self, label, name, attempt, t0, wait, status, error):
        self.records.append(StageRecord(label, name, attempt, False, "", time.perf_counter() - t0, wait,
                                        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, status, error))

    def run_candidate(self, clip: SourceClip, label: str, notes: list[str]) -> Candidate:
        p = self.policy
        deadline = time.monotonic() + p.candidate_deadline_s
        pose = self._call("source", label, 0, clip)
        if self.stages.target:
            pose = self._call("target", label, 0, pose, clip)
        plan = (self._call("support", label, 0, pose),) if self.stages.support else ()
        extra = self.stages.meta(clip) if self.stages.meta else {}
        best: Candidate | None = None
        # A seed is a separate candidate for validation. Rejection leaves every LM retry available.
        first = -1 if self.stages.initialize else 0
        for attempt in range(first, p.max_fit_attempts):
            remaining = deadline - time.monotonic()
            if not p.can_start_fit(remaining):
                notes.append(f"{label}: attempt {attempt} skipped, {remaining:.0f}s left")
                break
            budget = p.effective_fit_budget(remaining)
            t0 = time.monotonic()
            if attempt < 0:
                try:
                    fit = self._call("initialize", label, attempt, pose, *plan)
                except StageError as exc:
                    if not isinstance(exc.cause, ValueError):
                        raise
                    notes.append(str(exc))
                    continue
                if fit is None:
                    continue
            else:
                fit = self._call("fit", label, attempt, pose, *plan, attempt=attempt, budget_s=budget)
            fit_s = time.monotonic() - t0
            report = self._call("physics", label, attempt, pose, fit)
            verdict = self._call("validate", label, attempt, pose, fit, report, clip=clip, meta=extra)
            self.records[-1].failed_checks = tuple(c for c in verdict.checks if not c.passed)
            score = self.stages.score(verdict) if verdict.accepted and self.stages.score else 0.0
            best = Candidate(clip, pose, fit, verdict, score,
                             {**extra, "attempt": attempt, "budget_s": budget, "label": label, "physics": report})
            if verdict.accepted:
                break
            if fit_s > budget + p.overrun_grace_s:
                notes.append(f"{label}: fit overran budget ({fit_s:.0f}s > {budget:.0f}s); no retry")
                break
        if best is None:
            raise StageError("fit", label, RuntimeError("no time budget to start a fit"))
        if best.verdict.accepted:
            art = self._call("render", label, int(best.meta["attempt"]), best)
            best = dataclasses.replace(best, meta={**best.meta, "render": art})
        return best

    def run(self, clips: list[SourceClip]) -> RunResult:
        cands: list[Candidate] = []
        failures: list[StageError] = []
        notes: list[str] = []
        for i, clip in enumerate(clips):
            label = f"{clip.exercise_key}#{i}"
            try:
                cands.append(self.run_candidate(clip, label, notes))
            except StageError as exc:  # one bad candidate must not stop the others
                failures.append(exc)
        accepted = [c for c in cands if c.verdict.accepted]
        winner = None
        if accepted:
            try:
                winner = self._call("select", "all", 0, accepted)
            except StageError as exc:
                failures.append(exc)
        return RunResult(winner, cands, failures, self.records, notes)
