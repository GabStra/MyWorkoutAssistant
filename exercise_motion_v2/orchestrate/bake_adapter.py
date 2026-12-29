"""``bake-and-rank`` front door: legacy arguments in, v2 when fully supported, legacy otherwise.

v2 is the default. ``--engine legacy`` or ``MWA_MOTION_ENGINE=legacy`` restores legacy behaviour with no
file changes. Anything v2 cannot honour forwards the untouched
argument list to the legacy CLI. A candidate with a ``v2Clip`` object (a ``clips.load_clips`` entry
without the definition fields) is used as is, paths relative to the candidates file. A legacy candidate
(video id or path plus its source window) is prepared here through ``generate.prepare``: cut, review,
detect, reconstruct and observe.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Sequence

from ..discovery import edge
from ..discovery.llama_server import default_url, serving
from .generate import (REVIEW_SKIPPED, add_review_arguments, close_backends, prepare, record_gap,
                       register_parser as register_generate, review_winner)
from .legacy import run_legacy
from .plan import _accessories
from .policy import EXIT_INSUFFICIENT_STORAGE, EXIT_INTERRUPTED, EXIT_OK, EXIT_USAGE

ENGINE_ENV = "MWA_MOTION_ENGINE"
ADAPTER_RECEIPT = "v2_adapter.json"
SELECTION = "selection_manifest.json"
LEGACY_BACKUP = "selection_manifest.before-v2.json"
PATH_FIELDS = ("raw_motion_path", "video_path", "registration_path", "contact_path",
               "selected_clock_path", "inference_clock_path")

HONORED = {"--candidates-json", "--workspace", "--min-selected-score", "--max-selected-results",
           "--skip-final-output-validation", "--final-output-validation", "--exercise-plan-json",
           "--youtube-source-cache-dir", "--body-model-root", "--max-reconstruction-candidate-attempts",
           "--llama-cpp-base-url"}
# Tuning of legacy stages that prepared v2 inputs have already passed, or of legacy's own search and
# resource handling. Ignored by v2 and listed in the adapter receipt.
INERT_PREFIXES = ("--llama-cpp-", "--no-llama-cpp-", "--segment-", "--review-", "--reconstruction-",
                  "--gvhmr-", "--spinepose-", "--youtube-", "--text-llama-cpp-", "--exercise-contract-llama-cpp-")
INERT = {"--keep-llama-cpp-server", "--shared-llama-server", "--shared-llama-server-session-dir",
         "--fallback-candidates", "--max-source-window-attempts", "--max-final-output-rejections",
         "--candidate-workers", "--artifact-retention", "--max-llm-review-items",
         "--max-review-windows", "--final-output-validation-min-score",
         "--exercise-motion-contract-cache-dir", "--pre-reconstruction-source-validation", "--source-outcome-index",
         "--candidate-timeout-seconds", "--exercise-timeout-seconds", "--final-review-timeout-seconds",
         "--source-review-timeout-seconds", "--motion-reconstructor", "--use-reconstruction-docker",
         "--warm-gvhmr-worker", "--skip-spinepose", "--no-spinepose-cache",
         # Sent by the launcher by default; they tune legacy's preview and support stages only.
         "--adaptive-preview-settings", "--max-adaptive-preview-settings", "--no-classify-support-dominance"}
# Everything else (wave manifests, variants, resume, SMPL preview export, SpinePose
# enablement, unknown flags) changes what is asked for, so it goes to legacy.


class Unsupported(ValueError):
    """v2 cannot honour this request; the reason is recorded and legacy runs instead."""


def parse_flags(argv: Sequence[str]) -> dict[str, str | None]:
    """``--flag value``, ``--flag=value`` and switches. A repeated flag keeps its last value, like argparse."""
    flags: dict[str, str | None] = {}
    tokens = list(argv[1:] if argv[:1] == ["bake-and-rank"] else argv)
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if not token.startswith("--"):
            raise Unsupported(f"unexpected argument {token!r}")
        name, joined, value = token.partition("=")
        if not joined:
            value = None
            if i + 1 < len(tokens) and not tokens[i + 1].startswith("--"):
                i += 1
                value = tokens[i]
        flags[name] = value
        i += 1
    return flags


def check_flags(flags: dict[str, str | None]) -> list[str]:
    """Return the ignored flags; raise for any flag whose meaning v2 cannot keep."""
    ignored = []
    for name in flags:
        if name in HONORED:
            continue
        if name in INERT or name.startswith(INERT_PREFIXES):
            ignored.append(name)
            continue
        raise Unsupported(f"{name} has no v2 equivalent")
    if not flags.get("--candidates-json"):
        raise Unsupported("--candidates-json is required")
    if flags.get("--max-selected-results") not in (None, "1"):
        raise Unsupported("v2 selects a single result")
    return sorted(ignored)


def _check_plan(plan_path: Path, exercise: dict) -> None:
    """The launcher's plan may override the definition; accept it only when it says the same thing."""
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    ident = exercise.get("exerciseId")
    rows = [row for row in plan.get("exercises", []) if ident and row.get("id") == ident]
    definition = (exercise.get("motionContext") or {}).get("exerciseDefinition") or {}
    for row in rows:
        planned = (row.get("motionContext") or {}).get("exerciseDefinition") or {}
        if any(planned.get(k) != definition.get(k) for k in ("definingAction", "completionMode", "bilateralExecution")):
            break
    else:
        if rows:
            return
    raise Unsupported("--exercise-plan-json definition differs from the candidates manifest")


def usable_candidates(exercise: dict) -> list[dict]:
    """Candidates legacy would bake: discovery output only when recommended, never a rejected one."""
    candidates = exercise.get("candidates") or []
    if "queries" in exercise:
        return [c for c in candidates if c.get("status") == "recommended"
                and ((c.get("visionPayload") or {}).get("semanticGate") or {}).get("passed", True)]
    return [c for c in candidates if c.get("status") not in ("rejected", "disabled")]


def source_window(candidate: dict) -> tuple[float, float]:
    """(start, end) seconds of the legacy source window; (0, 0) means the whole video."""
    payload = candidate.get("visionPayload") or {}
    pose = payload.get("posePrefilter") or {}
    for record, start, end in ((candidate.get("sourceWindowHint") or {}, "startSeconds", "endSeconds"),
                               (payload, "bestChunkStartSeconds", "bestChunkEndSeconds"),
                               (pose, "bestChunkStartSeconds", "bestChunkEndSeconds")):
        first, last = record.get(start), record.get(end)
        if first is not None and last is not None and float(last) > float(first):
            return max(0.0, float(first)), float(last)
    return 0.0, 0.0


def _source_video(candidate: dict, candidates_path: Path, cache: Path | None, work: Path) -> Path:
    local = candidate.get("videoPath") or candidate.get("sourceVideoPath")
    if local:
        return (candidates_path.parent / local).resolve()
    video_id = str(candidate.get("videoId") or "")
    if not video_id or Path(video_id).name != video_id:
        raise ValueError("candidate has neither a video path nor a video id")
    if cache and (cache / f"{video_id}.mp4").is_file():
        return (cache / f"{video_id}.mp4").resolve()
    return edge.download(video_id, work / "videos").resolve()


def _prefetch(candidates: list[dict], cache: Path | None) -> None:
    """Download the first candidates side by side; each failure is reported by ``_source_video`` later."""
    ids = [str(c.get("videoId") or "") for c in candidates
           if not (c.get("videoPath") or c.get("sourceVideoPath"))]
    with ThreadPoolExecutor(edge.PARALLEL_DOWNLOADS) as pool:
        for video_id in dict.fromkeys(ids):
            if video_id and Path(video_id).name == video_id and not (cache and (cache / f"{video_id}.mp4").is_file()):
                pool.submit(edge.fetch, video_id)


def _generate_arguments(argv: list[str]) -> argparse.Namespace:
    """``generate``'s own parser, so every default stays owned there."""
    parser = argparse.ArgumentParser()
    register_generate(parser.add_subparsers())
    return parser.parse_args(["generate", *argv])


def _prepare_legacy(candidates: list[dict], candidates_path: Path, work: Path, key: str, contract: dict,
                    flags: dict, review, notes: list[str]) -> list[dict]:
    """``run`` clips entries for legacy candidates, in manifest order, up to the attempt limit."""
    kinds, missing = _accessories(contract, {})
    if missing:
        raise Unsupported("accessory geometry is unknown: " + ", ".join(missing))
    limit = int(flags.get("--max-reconstruction-candidate-attempts") or 3)
    skip = review.accept_no_visual_review
    url = flags.get("--llama-cpp-base-url") or review.llama_url
    common = ["--exercise-key", key, "--contract", str(work / "contract.json"), "--llama-url", url]
    for item, kind in kinds.items():
        common += ["--accessory-kind", f"{item}={kind}"]
    if contract.get("actingSide") in ("left", "right"):
        common += ["--acting-side", contract["actingSide"]]
    if flags.get("--body-model-root"):
        common += ["--body-model-root", str(Path(flags["--body-model-root"]).resolve())]
    if skip:
        common.append("--accept-no-visual-review")
    cache = flags.get("--youtube-source-cache-dir")
    clips: list[dict] = []
    backends: dict = {}
    _prefetch(candidates[:limit], Path(cache) if cache else None)
    try:
        with contextlib.nullcontext() if skip else serving(url):
            for index, candidate in enumerate(candidates):
                if len(clips) >= limit:
                    notes.append(f"{len(candidates) - index} further candidates not attempted (limit {limit})")
                    break
                try:
                    video = _source_video(candidate, candidates_path, Path(cache) if cache else None, work)
                    start, end = source_window(candidate)
                    name = f"{candidate.get('videoId') or video.stem}-{start:.3f}-{end:.3f}"
                    a = _generate_arguments(common + [
                        "--video", str(video), "--start-s", str(start), "--end-s", str(end),
                        "--out-dir", str(work / "prepared" / Path(name).name)])
                    clips += prepare(a, backends)[1]
                except Exception as error:  # one bad source must not hide the others
                    notes.append(f"candidate {index}: {type(error).__name__}: {error}")
    finally:
        close_backends(backends)
    return clips


def build_clips(candidates_path: Path, work: Path, flags: dict | None = None, review=None,
                notes: list[str] | None = None) -> list[dict]:
    """Translate the manifest, or raise. No definition is inferred; skipped candidates are noted."""
    flags, notes = flags or {}, [] if notes is None else notes
    exercises = json.loads(candidates_path.read_text(encoding="utf-8-sig")).get("exercises")
    if not isinstance(exercises, list) or len(exercises) != 1:
        raise Unsupported("v2 adapter handles exactly one exercise per run")
    exercise = exercises[0]
    contract, context = exercise.get("exerciseMotionContract"), exercise.get("motionContext")
    candidates = exercise.get("candidates")
    if not candidates or not isinstance(contract, dict) or not isinstance(context, dict):
        raise Unsupported("needs candidates, an approved exerciseMotionContract and a motionContext")
    key = str(exercise.get("slug") or exercise.get("exerciseId") or "")
    if not key:
        raise Unsupported("exercise has no slug or id")
    if flags.get("--exercise-plan-json"):
        _check_plan(Path(flags["--exercise-plan-json"]), exercise)
    contract = {**contract, "motionContext": context}
    contract_path = work / "contract.json"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    clips = []
    for candidate in candidates:
        prepared = candidate.get("v2Clip")
        if not isinstance(prepared, dict):
            continue
        entry = {"video_sha": "", "start_s": 0.0, "end_s": 0.0, "fps": 30.0, **prepared,
                 "exercise_key": key, "contract_path": str(contract_path)}
        for name in (*PATH_FIELDS, "review_video"):
            if name in entry:
                entry[name] = str((candidates_path.parent / entry[name]).resolve())
        clips.append(entry)
    legacy = [c for c in usable_candidates(exercise) if not isinstance(c.get("v2Clip"), dict)
              and any(c.get(name) for name in ("videoPath", "sourceVideoPath", "videoId"))]
    if legacy and review is not None:
        for entry in _prepare_legacy(legacy, candidates_path, work, key, contract, flags, review, notes):
            # The cut video sits beside its detector record.
            cut = sorted(Path(entry["registration_path"]).parent.glob("*.mp4"))
            clips.append({**entry, "exercise_key": key, "contract_path": str(contract_path),
                          **({"review_video": str(cut[0])} if cut else {})})
    if not clips:
        raise Unsupported("no candidate could be prepared: " + (
            "; ".join(notes) or "no prepared v2Clip and no recommended video path or id"))
    return clips


def publish_selection(workspace: Path, out: Path, min_score: float) -> None:
    """Write the ``selected`` block launchers read, keeping any earlier legacy manifest beside it."""
    document = json.loads((out / SELECTION).read_text(encoding="utf-8"))
    winner = document.get("winner")
    if not winner or winner["score"] < min_score or not winner["directory"]:
        raise Unsupported("v2 produced no winner at or above --min-selected-score")
    skeleton = Path(winner["directory"]) / "wear" / "skeleton.preview.json"
    if "bakedPreviewConfiguration" not in json.loads(skeleton.read_text(encoding="utf-8")):
        raise Unsupported("v2 skeleton lacks the baked preview settings Wear requires")
    selected = {"selectedWearSkeletonPath": str(skeleton.resolve()), "wearSkeletonSettingsBaked": True,
                "score": winner["score"], "knownGaps": winner["knownGaps"]}
    document.update(selected=selected, selectedResults=[selected], engine="exercise_motion_v2")
    target, backup = workspace / SELECTION, workspace / LEGACY_BACKUP
    if target.exists() and not backup.exists():
        previous = json.loads(target.read_text(encoding="utf-8-sig"))
        if previous.get("engine") != "exercise_motion_v2":
            backup.write_bytes(target.read_bytes())
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(document, indent=2), encoding="utf-8")
    temporary.replace(target)


def run_v2(flags: dict[str, str | None], backend: str | None, review, notes: list[str] | None = None) -> int:
    """``review`` is the parsed v2 arguments: the opt-out, the three.js module and the model URL."""
    from .__main__ import main

    workspace = Path(flags.get("--workspace") or "build/exercise_motion")
    work = (workspace / "v2").resolve()
    work.mkdir(parents=True, exist_ok=True)
    clips = build_clips(Path(flags["--candidates-json"]), work, flags, review, notes)
    url = flags.get("--llama-cpp-base-url") or review.llama_url
    prepared_here = (work / "prepared").is_dir()
    # The clip each entry was made from; only the output review needs it, so it is not a clips field.
    videos = [path for c in clips for path in (c.pop("review_video", None), c.get("video_path")) if path]
    skip = review.accept_no_visual_review or "--skip-final-output-validation" in flags
    if not skip and not videos:
        raise Unsupported("v2 output review needs review_video or video_path; "
                          "--accept-no-visual-review opts out")
    if backend is None and any("video_path" in c for c in clips):
        raise Unsupported("video_path candidates need --v2-backend")
    clips_path = work / "clips.json"
    clips_path.write_text(json.dumps(clips, indent=2), encoding="utf-8")
    argv = ["run", "--clips-json", str(clips_path), "--cache-dir", str(work / "cache"),
            "--out-dir", str(work / "output"), "--cycles", str(review.cycles)]
    code = main(argv + (["--backend", backend] if backend else []))
    if code in (EXIT_INSUFFICIENT_STORAGE, EXIT_INTERRUPTED):
        return code
    if code != EXIT_OK:
        raise Unsupported(f"v2 run exited {code}")
    if skip:
        record_gap(work / "output", REVIEW_SKIPPED)
    else:
        contract = json.loads((work / "contract.json").read_text(encoding="utf-8"))
        with serving(url) if prepared_here else contextlib.nullcontext():
            reason = review_winner(work / "output", videos, contract, review.three_module, url)
        if reason:
            raise Unsupported(reason)
    publish_selection(workspace, work / "output", float(flags.get("--min-selected-score") or 0.55))
    return EXIT_OK


def _record(flags: dict[str, str | None], receipt: dict) -> None:
    workspace = Path(flags.get("--workspace") or "build/exercise_motion")
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / ADAPTER_RECEIPT).write_text(json.dumps(receipt, indent=2), encoding="utf-8")


def register_parser(subparsers) -> None:
    """Legacy arguments go after ``--`` so the legacy list is forwarded byte for byte."""
    parser = subparsers.add_parser("bake-and-rank", help="v2 bake-and-rank with legacy fallback")
    parser.add_argument("--engine", choices=("legacy", "v2"), default=None)
    parser.add_argument("--v2-backend", help="module:factory for video_path candidates")
    parser.add_argument("--llama-url", default=default_url())
    parser.add_argument("--cycles", type=int, default=2, help="also try the top repetition windows")
    add_review_arguments(parser)


def command(args) -> int:
    """``args.legacy_args`` holds everything after ``--``, with or without the ``bake-and-rank`` word."""
    argv = list(args.legacy_args)
    if argv[:1] != ["bake-and-rank"]:
        argv.insert(0, "bake-and-rank")
    engine = args.engine or os.environ.get(ENGINE_ENV) or "v2"
    if engine == "legacy":
        return run_legacy(argv)
    if engine != "v2":
        print(f"unknown {ENGINE_ENV} value: {engine}")
        return EXIT_USAGE
    flags: dict[str, str | None] = {}
    ignored: list[str] = []
    notes: list[str] = []
    try:
        flags = parse_flags(argv)
        ignored = check_flags(flags)
        code = run_v2(flags, args.v2_backend, args, notes)
        _record(flags, {"engine": "v2", "exitCode": code, "ignoredFlags": ignored, "notes": notes})
        return code
    except Exception as error:  # any v2 failure must leave the legacy path available
        reason = f"{type(error).__name__}: {error}"
        print(f"v2 not used, running legacy: {reason}")
        _record(flags, {"engine": "legacy", "fallbackReason": reason, "ignoredFlags": ignored, "notes": notes})
        return run_legacy(argv)
