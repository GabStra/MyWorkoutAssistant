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
  generate(winner)                      -> Candidate     (optional: the delivered motion; its verdict adds its checks)
"""
from __future__ import annotations

import dataclasses
import multiprocessing
import pickle
import os
import resource
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..contracts import Candidate, Check, SourceClip, Verdict, digest
from ..stages import Stage, StageRunner
from .policy import Policy, RetryableError, StageError
from .resources import CPU, GPU, ResourceGate

# Failures fixed by the rendered support geometry rather than the fit iteration: retrying burns CPU identically.
INVARIANT_FAILURES = frozenset({"physics_bench_tip_margin_m", "physics_bench_wrench"})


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
    restart: Callable[..., Any] | None = None   # a smoother loop restart of an accepted fit
    generate: Callable[..., Any] | None = None  # motion generator run on the winner (dynamics)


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


SMOOTH_RESTART_SCORE_SLACK = 0.005  # source fidelity moves this much when the two ends are eased together
# Seeds this close in kinematic score are not told apart by it: each is generated and the results are compared.
NEAR_TIED_SCORE_MARGIN = 0.005
NEAR_TIED_GENERATIONS = 2  # extra generations at most, 1-5 CPU-minutes each
# Known gaps that name a fault of the generated motion. The kinematic gates compare with the seed, and assumptions
# and source notes say nothing about which result is better.
GENERATED_FAULTS = ("video_mismatch:", "end_snag:", "support_gap:", "support_part_off_pad:", "shin_lean_added:",
                    "wrist_bent:", "implement_in_pad:", "above_realistic_strength:")
MAX_WORKERS = 8  # each fit is one core; more mainly adds memory pressure
_FORKED: tuple | None = None  # (pipeline, clips) inherited by forked workers; stage closures cannot be pickled


def default_workers() -> int:
    return int(os.environ.get("MWA_MOTION_WORKERS") or min(MAX_WORKERS, max(1, (os.cpu_count() or 2) // 2)))


def _portable(cause: BaseException) -> BaseException:
    """The original exception when a worker can send it back, else its type and message."""
    try:
        pickle.loads(pickle.dumps(cause))
        return cause
    except Exception:
        return RuntimeError(f"{type(cause).__name__}: {cause}")


def _run_group(indices: list[int]) -> list[tuple]:
    pipeline, clips = _FORKED
    return [pipeline._run_one(i, clips[i]) for i in indices]


def _faults(made: Candidate) -> int:
    return sum(gap.startswith(GENERATED_FAULTS) for gap in made.verdict.known_gaps)


class Pipeline:
    def __init__(self, stages: StageSet, cache_dir: Path, policy: Policy = Policy(), workers: int | None = None):
        self.stages, self.policy = stages, policy
        self.workers = workers or default_workers()
        self.runner = StageRunner(Path(cache_dir) / "stages")
        self.gate = ResourceGate(Path(cache_dir) / "locks", policy.cpu_slots, policy.gpu_wait_s)
        self.records: list[StageRecord] = []
        names = ("source", "fit", "physics", "validate", "render", "select") + (("support",) if stages.support else ())
        names += tuple(n for n in ("target", "initialize", "restart", "generate") if getattr(stages, n))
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
            failed_names = {c.name for c in verdict.checks if not c.passed}
            if failed_names and failed_names <= INVARIANT_FAILURES:
                notes.append(f"{label}: stopped retries on invariant failure ({', '.join(sorted(failed_names))})")
                break
            if fit_s > budget + p.overrun_grace_s:
                notes.append(f"{label}: fit overran budget ({fit_s:.0f}s > {budget:.0f}s); no retry")
                break
        if best is None:
            raise StageError("fit", label, RuntimeError("no time budget to start a fit"))
        if best.verdict.accepted and self.stages.restart:
            best = self._smoother_restart(best, label, extra)
        if best.verdict.accepted:
            art = self._call("render", label, int(best.meta["attempt"]), best)
            best = dataclasses.replace(best, meta={**best.meta, "render": art})
        return best

    def _smoother_restart(self, best: Candidate, label: str, extra: dict) -> Candidate:
        """Take the smoother restart only if it passes the same gates and scores no worse."""
        attempt = int(best.meta["attempt"])
        fit = self._call("restart", label, attempt, best.pose, best.fit)
        if fit is None:
            return best
        report = self._call("physics", label, attempt, best.pose, fit)
        verdict = self._call("validate", label, attempt, best.pose, fit, report, clip=best.clip, meta=extra)
        score = self.stages.score(verdict) if verdict.accepted and self.stages.score else 0.0
        if not verdict.accepted or score < best.score - SMOOTH_RESTART_SCORE_SLACK:
            return best
        return dataclasses.replace(best, fit=fit, verdict=verdict, score=score,
                                   meta={**best.meta, "physics": report})

    def _run_one(self, index: int, clip: SourceClip) -> tuple:
        """One candidate with its own records and notes. Failures travel as plain values."""
        start, notes = len(self.records), []
        try:
            outcome, failed = self.run_candidate(clip, f"{clip.exercise_key}#{index}", notes), None
        except StageError as exc:  # one bad candidate must not stop the others
            outcome, failed = None, (exc.stage, exc.candidate, _portable(exc.cause))
        return index, outcome, failed, self.records[start:], notes

    def _run_all(self, clips: list[SourceClip]) -> list[tuple]:
        """Candidates in clip order, run in parallel processes. When videos alone cannot fill the workers, the
        windows of one video run in parallel too, after the parent has computed their shared source analysis
        once for the forks to inherit. The GPU lock still serializes GPU stages."""
        global _FORKED
        groups: dict[tuple, list[int]] = {}
        for i, clip in enumerate(clips):
            groups.setdefault((clip.video_sha, clip.registration_sha), []).append(i)
        split = len(groups) < self.workers
        workers = min(self.workers, len(clips) if split else len(groups))
        if workers <= 1 or "fork" not in multiprocessing.get_all_start_methods():
            return [self._run_one(i, clip) for i, clip in enumerate(clips)]
        if split:
            start = len(self.records)
            for indices in (g for g in groups.values() if len(g) > 1):
                clip = clips[indices[0]]
                try:
                    self._call("source", f"{clip.exercise_key}#{indices[0]}", 0, clip)
                except StageError:
                    pass  # the worker repeats the call and reports the failure for its candidate
            del self.records[start:]
        tasks = [[i] for i in range(len(clips))] if split else list(groups.values())
        _FORKED = (self, clips)
        try:
            with multiprocessing.get_context("fork").Pool(workers) as pool:
                rows = [row for group in pool.map(_run_group, tasks, chunksize=1) for row in group]
        finally:
            _FORKED = None
        for row in rows:
            self.records.extend(row[3])
        return sorted(rows, key=lambda row: row[0])

    def _seeds(self, winner: Candidate | None, cands: list[Candidate]) -> list[Candidate]:
        """The order a generator tries candidates in: the selected winner and the other accepted ones, or, when the
        kinematic gates reject them all, every candidate with the fewest failed checks first. The generated motion
        is judged on its own, so one that fails leaves the next to try."""
        accepted = [c for c in cands if c.verdict.accepted]
        if accepted and winner is None:  # selection itself failed
            return []
        score = self.stages.score or (lambda verdict: 0.0)
        return sorted(accepted or cands, key=lambda c: (
            c is not winner, sum(not k.passed for k in c.verdict.checks), -score(c.verdict)))

    def _generate(self, winner: Candidate, cands: list[Candidate], failures: list[StageError]) -> Candidate | None:
        """Replace one candidate with its generated motion. A generator that fails or whose motion fails its checks
        yields None: the kinematic motion is never delivered in its place."""
        label = winner.meta["label"]
        try:
            if "render" not in winner.meta:  # a rejected seed has not been rendered yet
                art = self._call("render", label, int(winner.meta["attempt"]), winner)
                winner = dataclasses.replace(winner, meta={**winner.meta, "render": art})
            made = self._call("generate", label, 0, winner)
        except StageError as exc:
            failures.append(exc)
            return None
        cands[next(i for i, c in enumerate(cands) if c.meta["label"] == label)] = made
        if made.verdict.accepted:
            return made
        failed = tuple(c for c in made.verdict.checks if not c.passed)
        self.records[-1].failed_checks = failed
        failures.append(StageError("generate", label, RuntimeError(
            "motion failed " + ", ".join(f"{c.name}={c.value:g}" for c in failed))))
        return None

    def _best_generated(self, winner: Candidate | None, cands: list[Candidate], failures: list[StageError],
                        notes: list[str]) -> Candidate | None:
        """The first seed whose generated motion passes, unless a near-tied accepted seed generates one with fewer
        fault notes. Equal results keep the seed order; a result without faults cannot be bettered."""
        seeds = self._seeds(winner, cands)
        hopeless_videos: set[tuple[str, str]] = set()
        for i, seed in enumerate(seeds):
            vkey = (seed.clip.video_sha, seed.clip.registration_sha)
            if vkey in hopeless_videos:
                notes.append(f"{seed.meta['label']}: skipped duplicate video after fatal generation failure")
                continue
            before = len(failures)
            if first := self._generate(seed, cands, failures):
                break
            if len(failures) > before:
                err = str(failures[-1].cause)
                if (not seed.verdict.accepted
                        or "bench lies above support joints" in err
                        or "bench requires anchoring" in err
                        or "source shows a foot leaving the ground" in err):
                    hopeless_videos.add(vkey)
        else:
            return None
        if not seed.verdict.accepted or not _faults(first):
            return first
        near = [s for s in seeds[i + 1:]
                if s.verdict.accepted and s.score >= seed.score - NEAR_TIED_SCORE_MARGIN][:NEAR_TIED_GENERATIONS]
        passed = [first, *filter(None, (self._generate(s, cands, failures) for s in near))]
        best = min(passed, key=_faults)
        if len(passed) > 1:
            notes.append("generated fault notes " +
                         ", ".join(f"{c.meta['label']}={_faults(c)}" for c in passed) + f": {best.meta['label']} ships")
        return best

    def run(self, clips: list[SourceClip]) -> RunResult:
        cands: list[Candidate] = []
        failures: list[StageError] = []
        notes: list[str] = []
        for _, candidate, failed, _, said in self._run_all(clips):
            notes.extend(said)
            if failed:
                stage, label, cause = failed
                failures.append(StageError(stage, label, cause))
            else:
                cands.append(candidate)
        accepted = [c for c in cands if c.verdict.accepted]
        winner = None
        if accepted:
            try:
                winner = self._call("select", "all", 0, accepted)
            except StageError as exc:
                failures.append(exc)
        if self.stages.generate:
            winner = self._best_generated(winner, cands, failures, notes)
        return RunResult(winner, cands, failures, self.records, notes)
