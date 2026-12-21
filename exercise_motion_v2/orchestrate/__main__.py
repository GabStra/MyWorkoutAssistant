"""``python -m exercise_motion_v2.orchestrate`` -- opt-in; legacy launchers/defaults are untouched.

  run    --clips-json F --stages pkg.mod:factory --cache-dir D --out-dir O [--legacy-fallback -- <legacy args>]
  legacy -- <legacy cli args>        (LEGACY DEPENDENCY: forwards to exercise_motion_pkg.cli, exit code unchanged)
Exit codes: 0 ok, 1 no accepted candidate / stage failure, 2 usage, 75 insufficient storage, 130 interrupted.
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

from ..contracts import SourceClip, digest
from .clips import load_clips, reconstruct_with
from .emit import emit_run
from .package import package_winner
from .legacy import run_legacy
from .pipeline import Pipeline, RunResult, StageSet
from .policy import (EXIT_INSUFFICIENT_STORAGE, EXIT_INTERRUPTED, EXIT_OK, EXIT_REJECTED, EXIT_USAGE, Policy)

MANIFEST = "v2_manifest.json"


DEFAULT_STAGES = "exercise_motion_v2.orchestrate.stagefactory:build_stages"


def load_stages(spec: str, inputs: dict[str, str]) -> StageSet:
    mod, _, fn = spec.partition(":")
    out = getattr(importlib.import_module(mod), fn or "build_stages")(inputs)
    if not isinstance(out, StageSet):
        raise TypeError(f"{spec} must return StageSet")
    return out


def manifest(result: RunResult, clips: list[SourceClip], exit_code: int, fallback: str, emitted: dict) -> dict:
    return {
        "schema": 1, "exitCode": exit_code, "fallback": fallback, "emitted": emitted,
        "clipsDigest": digest(clips),
        "winner": None if result.winner is None else {
            "exerciseKey": result.winner.clip.exercise_key, "videoSha": result.winner.clip.video_sha,
            "meta": result.winner.meta,
            "checks": [dataclasses.asdict(c) for c in result.winner.verdict.checks],
            "knownGaps": list(result.winner.verdict.known_gaps)},
        "candidates": [{"exerciseKey": c.clip.exercise_key, "accepted": c.verdict.accepted,
                        "knownGaps": list(c.verdict.known_gaps)} for c in result.candidates],
        "failures": [str(f) for f in result.failures], "notes": result.notes,
        "receipts": [dataclasses.asdict(r) for r in result.records]}


def run_command(a: argparse.Namespace, legacy_args: list[str]) -> int:
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    policy = Policy()
    if shutil.disk_usage(out).free < policy.min_free_bytes:
        return EXIT_INSUFFICIENT_STORAGE
    try:
        recon = reconstruct_with(a.backend, Path(a.work_dir or out / 'reconstruction')) if a.backend else None
        clips, inputs = load_clips(Path(a.clips_json), a.cycles, recon)
        pipe = Pipeline(load_stages(a.stages, inputs), Path(a.cache_dir), policy)
    except (OSError, ValueError, TypeError, KeyError, ImportError, AttributeError) as exc:
        print(f"usage/config error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    result = pipe.run(clips)
    code = EXIT_OK if result.winner is not None else EXIT_REJECTED
    emitted = emit_run(result.candidates, result.winner, out, inputs)
    if a.package and result.winner is not None:
        emitted["library"] = str(package_winner(result.winner, out, Path(a.package), a.role))
    fallback = "not-requested"
    if code != EXIT_OK and a.legacy_fallback:
        fallback = f"legacy exit {run_legacy(legacy_args)}"
        code = EXIT_OK if fallback.endswith(" 0") else code
    (out / MANIFEST).write_text(json.dumps(manifest(result, clips, code, fallback, emitted), indent=2, default=repr))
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
    run.add_argument("--clips-json", required=True)
    run.add_argument("--stages", default=DEFAULT_STAGES, help="module:factory(inputs) returning StageSet")
    run.add_argument("--backend", help="module:factory -> (backend, body_model_root); enables video_path entries")
    run.add_argument("--work-dir", help="reconstruction work dir (default <out>/reconstruction)")
    run.add_argument("--package", help="contract.json: also package the winner as a sealed library")
    run.add_argument("--role", default="loop", help="library role for --package")
    run.add_argument("--cycles", type=int, default=0, help="also try the top-K detected repetition windows")
    run.add_argument("--cache-dir", required=True)
    run.add_argument("--out-dir", required=True)
    run.add_argument("--legacy-fallback", action="store_true",
                     help="on failure run legacy CLI with the args after '--' (LEGACY DEPENDENCY)")
    sub.add_parser("legacy")
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        return EXIT_USAGE if exc.code else EXIT_OK
    try:
        return run_legacy(legacy_args) if a.cmd == "legacy" else run_command(a, legacy_args)
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    raise SystemExit(main())
