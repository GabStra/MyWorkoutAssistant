"""Operator utilities over v2 outputs and source videos.

``revalidate-library`` checks sealed libraries for integrity only; it does not re-run quality gates.
``audit-selected`` checks emitted files, not source camera cuts. ``reselect-baked`` re-ranks candidates
already emitted by ``run`` and never re-reviews them. ``select-trim`` writes a static picker page that
prints the matching ``trim-video`` command.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
from html import escape
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from .. import physics
from ..publish import store
from .emit import SELECTION_MANIFEST, ground_metadata, slugify
from .policy import EXIT_OK, EXIT_REJECTED, EXIT_USAGE

CHECKPOINT = "generation_checkpoint.json"
EMITTED = ("wear/skeleton.preview.json", "cleaned/motion.cleaned.json", "cleaned/ground.metadata.json",
           "raw/cache_manifest.json")
PATH_KEYS = {"cleanedMotionJsonPath": EMITTED[1], "wearSkeletonJsonPath": EMITTED[0],
             "groundMetadataPath": EMITTED[2]}
STATIC_MOTION_M = 1e-3  # a skeleton whose joints never move further than this renders as a still pose


def _read(path: Path):
    return json.loads(Path(path).read_text())


def _write_json(path: Path, doc) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(doc, indent=2) + "\n").encode()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest()}


def revalidate_library(a) -> int:
    root = Path(a.workspace_root)
    contract = _read(a.contract) if a.contract else None
    rows = []
    for bundle in sorted(root.rglob("bundle.json")):
        directory = bundle.parent
        name = directory.parent.name if directory.name == "library" else directory.name
        if a.exercise and name not in {slugify(e) for e in a.exercise}:
            continue
        try:
            store.read_library(directory, contract)
            rows.append({"exercise": name, "directory": str(directory), "valid": True})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            rows.append({"exercise": name, "directory": str(directory), "valid": False, "problem": str(exc)})
    _write_json(Path(a.out_json), {"scope": "integrity_only", "libraries": rows})
    return EXIT_OK if rows and all(r["valid"] for r in rows) else EXIT_REJECTED


def _skeleton_problems(path: Path) -> list[str]:
    doc = _read(path)
    names, frames = doc["jointNames"], doc["frames"]
    if not frames:
        return ["blank skeleton: no frames"]
    joints = np.asarray([[f["joints"][n] for n in names] for f in frames], dtype=float)
    if not np.isfinite(joints).all():
        return ["skeleton has non-finite joints"]
    return [] if np.ptp(joints, axis=0).max() > STATIC_MOTION_M else ["blank skeleton: no movement"]


def _directory_problems(directory: Path) -> list[str]:
    problems = []
    try:
        recorded = {Path(o["path"]).resolve(): o["sha256"] for o in _read(directory / CHECKPOINT)["outputs"]}
        for rel in ("manifest.json", *EMITTED):
            path = (directory / rel).resolve()
            if not path.is_file():
                problems.append(f"missing {rel}")
            elif recorded.get(path) != hashlib.sha256(path.read_bytes()).hexdigest():
                problems.append(f"{rel} differs from checkpoint")
        problems += _skeleton_problems(directory / EMITTED[0])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        problems.append(f"unreadable output: {exc}")
    return problems


def _winners(selection: dict) -> dict[str, dict]:
    if "winners" in selection:
        return {k: v for k, v in selection["winners"].items() if v}
    winner = selection.get("winner")
    return {winner["exerciseKey"]: winner} if winner else {}


def audit_selected(a) -> int:
    workspace = Path(a.workspace)
    winners = _winners(_read(workspace / SELECTION_MANIFEST))
    if a.exercise:
        winners = {k: v for k, v in winners.items() if slugify(k) == slugify(a.exercise)}
    rows = [{"exercise": key, "problems": _directory_problems(workspace / slugify(key))} for key in winners]
    report = {"audited": rows, "notChecked": ["source camera cuts", "preview pages"]}
    print(json.dumps(report, indent=2))
    if a.write_report:
        _write_json(workspace / "audit_report.json", report)
    return EXIT_OK if rows and not any(r["problems"] for r in rows) else EXIT_REJECTED


def _adopt(source: Path, target: Path) -> None:
    """Copy one candidate directory over a winner directory; the checkpoint is written last."""
    if target.exists() and not (target / CHECKPOINT).exists():
        raise ValueError(f"{target} is not a v2 output directory")
    checkpoint = _read(source / CHECKPOINT)
    (target / CHECKPOINT).unlink(missing_ok=True)
    for rel in EMITTED:
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, target / rel)
    paths = {key: str(target / rel) for key, rel in PATH_KEYS.items()}
    manifest = {**_read(source / "manifest.json"), **paths, "exerciseSlug": target.name}
    manifest["nextStage"] = {**manifest["nextStage"], "cleanedMotionJsonPath": paths["cleanedMotionJsonPath"],
                             "wearSkeletonJsonPath": paths["wearSkeletonJsonPath"]}
    outputs = [_write_json(target / "manifest.json", manifest)]
    outputs += [{"path": str(target / rel), "sha256": hashlib.sha256((target / rel).read_bytes()).hexdigest()}
                for rel in EMITTED]
    payload = {**checkpoint["payload"], "manifest_path": str(target / "manifest.json"),
               "wear_skeleton_json_path": paths["wearSkeletonJsonPath"],
               "cleaned_motion_json_path": paths["cleanedMotionJsonPath"],
               "ground_metadata_path": paths["groundMetadataPath"]}
    _write_json(target / CHECKPOINT, {"key": checkpoint["key"], "outputs": outputs, "payload": payload})


def reselect_baked(a) -> int:
    workspace = Path(a.workspace)
    selection = _read(workspace / SELECTION_MANIFEST)
    chosen: dict[str, dict | None] = {}
    for key in dict.fromkeys(row["exerciseKey"] for row in selection["candidates"]):
        eligible = [r for r in selection["candidates"]
                    if r["exerciseKey"] == key and r["accepted"] and r["directory"] and r["label"] not in a.exclude
                    and (a.min_selected_score is None or r["score"] >= a.min_selected_score)
                    and not _directory_problems(Path(r["directory"]))]
        chosen[key] = max(eligible, key=lambda r: r["score"], default=None)
    for key, row in chosen.items():
        if row:
            _adopt(Path(row["directory"]), workspace / slugify(key))
            row["directory"] = str(workspace / slugify(key))
    # An exercise with no eligible candidate keeps its previous winner and its files.
    previous = _winners(selection)
    winners = {key: row or previous.get(key) for key, row in chosen.items()}
    if len(winners) == 1:
        selection["winner"] = next(iter(winners.values()))
    else:
        selection.update(winner=None, winners=winners)
    _write_json(workspace / SELECTION_MANIFEST, selection)
    return EXIT_OK if chosen and all(chosen.values()) else EXIT_REJECTED


def _ffmpeg(video: str, out: str, before: list[str], after: list[str]) -> int:
    if not Path(video).is_file() or Path(video).resolve() == Path(out).resolve():
        raise ValueError("input video must exist and differ from the output")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(["ffmpeg", "-v", "error", "-y", *before, "-i", video, *after, out])
    return EXIT_OK if done.returncode == 0 else EXIT_REJECTED


def convert_webm(a) -> int:
    return _ffmpeg(a.video_path, a.out_video, [], ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-an"])


def trim_video(a) -> int:
    start, end = a.start_seconds, a.end_seconds
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
        raise ValueError("need 0 <= start < end")
    return _ffmpeg(a.video_path, a.out_video, ["-ss", f"{start}"],
                   ["-t", f"{end - start}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-an"])


def select_trim(a) -> int:
    video = Path(a.video_path).resolve()
    if not video.is_file():
        raise ValueError(f"no such video: {video}")
    directory = Path(a.workspace) / slugify(a.exercise_slug)
    directory.mkdir(parents=True, exist_ok=True)
    command = (f"python -m exercise_motion_v2.orchestrate trim-video --video-path {json.dumps(str(video))} "
               f"--out-video {json.dumps(str(directory.resolve() / 'trimmed.mp4'))}")
    script = json.dumps(command).replace("<", "\\u003c")
    page = f"""<!doctype html><meta charset="utf-8"><title>Trim {escape(a.exercise_slug)}</title>
<video id="v" controls src="{escape(video.as_uri())}" style="max-width:100%"></video>
<p><button onclick="set(0)">Set start</button> <button onclick="set(1)">Set end</button></p><pre id="c"></pre>
<script>const t=[0,0];function set(i){{t[i]=v.currentTime.toFixed(3);
c.textContent={script}+' --start-seconds '+t[0]+' --end-seconds '+t[1]}}</script>
"""
    (directory / "select_trim.html").write_text(page)
    print(directory / "select_trim.html")
    return EXIT_OK


def ground_command(a) -> int:
    doc = _read(a.motion_json)
    names, frames = doc["jointNames"], doc["frames"]
    joints = np.asarray([[f["joints"][n] for n in names] for f in frames], dtype=float)
    times = np.asarray([f["timeSec"] for f in frames], dtype=float)
    report = physics.evaluate(joints, tuple(names), float(doc["fps"]), times_s=times, loop=False, dense=False)
    metadata = ground_metadata(SimpleNamespace(meta={"physics": report}))
    _write_json(Path(a.out_json), metadata)
    return EXIT_OK


def _common(sub, name: str, handler, *options, aliases=()):
    parser = sub.add_parser(name, aliases=list(aliases))
    for flag, kwargs in options:
        parser.add_argument(flag, **kwargs)
    parser.set_defaults(utility=handler)


def register_parser(subparsers: argparse._SubParsersAction) -> None:
    need = {"required": True}
    videos = (("--video-path", need), ("--out-video", need))
    _common(subparsers, "revalidate-library", revalidate_library, ("--workspace-root", need), ("--out-json", need),
            ("--contract", {}), ("--exercise", {"action": "append"}), aliases=["revalidate-library-workspace"])
    _common(subparsers, "audit-selected", audit_selected, ("--workspace", need), ("--exercise", {}),
            ("--write-report", {"action": "store_true"}))
    _common(subparsers, "reselect-baked", reselect_baked, ("--workspace", need),
            ("--min-selected-score", {"type": float}), ("--exclude", {"action": "append", "default": []}))
    _common(subparsers, "convert-video-webm", convert_webm, *videos)
    _common(subparsers, "trim-video", trim_video, *videos, ("--start-seconds", {"type": float, **need}),
            ("--end-seconds", {"type": float, **need}))
    _common(subparsers, "select-trim", select_trim, ("--video-path", need), ("--exercise-slug", {"default": "manual-trim"}),
            ("--workspace", {"default": "build/exercise_motion_trim_selector"}))
    _common(subparsers, "ground-metadata", ground_command, ("--motion-json", need), ("--out-json", need))


def command(args: argparse.Namespace) -> int:
    try:
        return args.utility(args)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"{args.cmd} failed: {exc}")
        return EXIT_USAGE
