"""``python -m exercise_motion_v2.orchestrate`` -- the default generator behind the two motion launchers.

  run    --clips-json F --stages pkg.mod:factory --cache-dir D --out-dir O [--legacy-fallback -- <legacy args>]
  review --payload P --three-module T --out-dir O
  legacy -- <legacy cli args>        (LEGACY DEPENDENCY: forwards to exercise_motion_pkg.cli, exit code unchanged)
Exit codes: 0 ok, 1 any exercise without a winner, 2 usage, 75 insufficient storage, 130 interrupted.
Outputs in --out-dir: v2_manifest.json (winner identity, verdicts, receipts, failures, fallback status).
"""
from __future__ import annotations

import argparse
import dataclasses
import importlib
import json
import shutil
import sys
from pathlib import Path

from . import bake_adapter, utilities
from .definitions import command as definition_command, register_parser as register_definition
from .plan import command as plan_command, register_parser as register_plan
from .generate import command as generate_command, register_parser as register_generate
from ..contracts import SourceClip, digest
from ..stages import StageRunner
from ..publish.library import ROLES
from .clips import NoUsableLoop, load_clips, reconstruct_with
from .emit import emit_run, slugify, winner_fields
from .package import package_winner
from .generate import REVIEW_SKIPPED, add_motion_argument, current_review
from .legacy import run_legacy
from ..resources import add_time
from .pipeline import Pipeline, RunResult, StageSet
from .policy import (EXIT_INSUFFICIENT_STORAGE, EXIT_INTERRUPTED, EXIT_OK, EXIT_REJECTED, EXIT_USAGE, Policy)

MANIFEST = "v2_manifest.json"


DEFAULT_STAGES = "exercise_motion_v2.orchestrate.stagefactory:build_stages"


def load_stages(spec: str, inputs: dict[str, str], cache: StageRunner | None = None,
                motion: str = "physics") -> StageSet:
    mod, _, fn = spec.partition(":")
    factory = getattr(importlib.import_module(mod), fn or "build_stages")
    out = factory(inputs, cache=cache, motion=motion) if spec == DEFAULT_STAGES else factory(inputs)
    if not isinstance(out, StageSet):
        raise TypeError(f"{spec} must return StageSet")
    return out


def manifest(results: dict[str, RunResult], clips: list[SourceClip], exit_code: int,
             fallback: str, emitted: dict) -> dict:
    winners = {key: result.winner for key, result in results.items()}
    multi = len(results) > 1
    return {
        "schema": 1, "exitCode": exit_code, "fallback": fallback, "emitted": emitted,
        "clipsDigest": digest(clips),
        **winner_fields(winners, lambda c: {
            "exerciseKey": c.clip.exercise_key, "videoSha": c.clip.video_sha, "score": c.score,
            "meta": {k: c.meta[k] for k in ("label", "attempt", "budget_s", "sourceStartFrame", "sourceVideoSha256") if k in c.meta},
            "fit": {"objective": c.fit.objective, "evaluations": c.fit.evaluations, "budget": c.fit.budget},
            "contractSha256": c.clip.contract_sha, "movement": c.verdict.diagnostics,
            "checks": [dataclasses.asdict(check) for check in c.verdict.checks],
            "knownGaps": list(c.verdict.known_gaps)}),
        "candidates": [{"exerciseKey": c.clip.exercise_key, "accepted": c.verdict.accepted,
                        "knownGaps": list(c.verdict.known_gaps)} for run in results.values() for c in run.candidates],
        "failures": [str(f) for run in results.values() for f in run.failures],
        "notes": [note for run in results.values() for note in run.notes],
        "receipts": [{**dataclasses.asdict(r), **({"exerciseKey": key} if multi else {})}
                     for key, run in results.items() for r in run.records]}


def run_command(a: argparse.Namespace, legacy_args: list[str]) -> int:
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    policy = Policy()
    if shutil.disk_usage(out).free < policy.min_free_bytes:
        return EXIT_INSUFFICIENT_STORAGE
    try:
        recon = reconstruct_with(a.backend, Path(a.work_dir or out / 'reconstruction')) if a.backend else None
        analysis_dir = Path(a.cache_dir) / "analysis"
        cache = StageRunner(analysis_dir) if a.cycles > 0 else None
        clips, inputs = load_clips(Path(a.clips_json), a.cycles, recon, cache)
        groups: dict[str, list[SourceClip]] = {}
        for clip in clips:
            groups.setdefault(clip.exercise_key, []).append(clip)
        if len(set(map(slugify, groups))) != len(groups):
            raise ValueError("exercise keys must use distinct output slugs")
        if a.package and len(groups) > 1:
            raise ValueError("--package requires a single exercise per contract")
        if a.package and clips and clips[0].contract_sha:
            from ..publish.library import sha
            if sha(json.loads(Path(a.package).read_text())) != clips[0].contract_sha:
                raise ValueError("packaging contract differs from generation contract")
        cache = cache or StageRunner(analysis_dir)
        stages = load_stages(a.stages, inputs, cache, **({} if a.motion == "physics" else {"motion": a.motion}))
    except NoUsableLoop as exc:
        print(f"rejected: {exc}", file=sys.stderr)
        return EXIT_REJECTED
    except (OSError, ValueError, TypeError, KeyError, ImportError, AttributeError) as exc:
        print(f"usage/config error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    results = {key: Pipeline(stages, Path(a.cache_dir), policy).run(group) for key, group in groups.items()}
    winners = {key: run.winner for key, run in results.items()}
    for record in (r for run in results.values() for r in run.records if not r.hit):
        add_time(f"stage_{record.stage}", record.seconds)
    code = EXIT_OK if winners and all(winners.values()) else EXIT_REJECTED
    candidates = [c for run in results.values() for c in run.candidates]
    emitted = emit_run(candidates, winners, out, inputs)
    refusal = ""
    if a.package and code == EXIT_OK and not a.accept_no_visual_review:
        if not current_review(out, a.review_video, json.loads(Path(a.package).read_text())):
            refusal = ("not packaged: no current passing visual review (use generate, or pass "
                       "--accept-no-visual-review to record the opt-out)")
    if refusal:
        emitted["packageError"] = refusal
        print(refusal, file=sys.stderr)
        code = EXIT_REJECTED
    elif a.package and code == EXIT_OK:
        winner = next(iter(winners.values()))
        try:
            gaps = tuple(a.known_gap) + ((REVIEW_SKIPPED,) if a.accept_no_visual_review else ())
            emitted["library"] = str(package_winner(winner, out, Path(a.package), a.role, gaps=gaps))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            emitted["packageError"] = str(exc)
            print(f"packaging failed: {exc}", file=sys.stderr)
            code = EXIT_USAGE
    fallback = "not-requested"
    if code == EXIT_REJECTED and not refusal and a.legacy_fallback:
        legacy_exit = run_legacy(legacy_args)
        fallback = f"legacy exit {legacy_exit}"
        code = legacy_exit
    document = manifest(results, clips, code, fallback, emitted)
    document["analysisReceipts"] = [dataclasses.asdict(r) for r in cache.receipts]
    (out / MANIFEST).write_text(json.dumps(document, indent=2, default=repr))
    return code


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    legacy_args: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, legacy_args = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(prog="exercise_motion_v2.orchestrate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--known-gap", action="append", default=[], help="recorded with the packaged member")
    run.add_argument("--clips-json", required=True)
    add_motion_argument(run)
    run.add_argument("--stages", default=DEFAULT_STAGES, help="module:factory(inputs) returning StageSet")
    run.add_argument("--backend", help="module:factory -> (backend, body_model_root); enables video_path entries")
    run.add_argument("--work-dir", help="reconstruction work dir (default <out>/reconstruction)")
    run.add_argument("--package", help="contract.json: package a single exercise winner as a sealed library")
    run.add_argument("--role", choices=sorted(ROLES), default="primary", help="library role for --package")
    run.add_argument("--review-video", action="append", default=[], type=Path,
                     help="source clip the stored output review was made against (for --package)")
    run.add_argument("--accept-no-visual-review", action="store_true",
                     help="package without a visual review; recorded inside the sealed library")
    run.add_argument("--cycles", type=int, default=0, help="also try the top-K detected repetition windows")
    run.add_argument("--cache-dir", required=True)
    run.add_argument("--out-dir", required=True)
    run.add_argument("--legacy-fallback", action="store_true",
                     help="on failure run legacy CLI with the args after '--' (LEGACY DEPENDENCY)")
    review = sub.add_parser("review", help="capture every key and wrap in all three production views")
    review.add_argument("--payload", type=Path, required=True)
    review.add_argument("--three-module", type=Path, required=True)
    review.add_argument("--out-dir", type=Path, required=True)
    sub.add_parser("legacy")
    bake_adapter.register_parser(sub)
    register_generate(sub)
    register_definition(sub)
    register_plan(sub)
    utilities.register_parser(sub)
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        return EXIT_USAGE if exc.code else EXIT_OK
    try:
        if a.cmd == "review":
            from ..render.capture import capture
            from ..render.review import write_review
            try:
                payload = json.loads(a.payload.read_text())
                capture(payload, a.out_dir, a.three_module, all_frames=True)
                print(write_review(a.out_dir, payload))
                return EXIT_OK
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                print(f"review failed: {exc}", file=sys.stderr)
                return EXIT_REJECTED
        if a.cmd == "bake-and-rank":
            a.legacy_args = legacy_args
            return bake_adapter.command(a)
        if a.cmd == "definition":
            return definition_command(a)
        if a.cmd == "generate-plan":
            return plan_command(a)
        if hasattr(a, "utility"):
            return utilities.command(a)
        if a.cmd == "generate":
            return generate_command(a)
        return run_legacy(legacy_args) if a.cmd == "legacy" else run_command(a, legacy_args)
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    raise SystemExit(main())
