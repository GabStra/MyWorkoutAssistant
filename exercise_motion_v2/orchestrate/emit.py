"""Emit the legacy-compatible workspace files from a v2 Candidate (launcher/consumer contract).

Per exercise directory: manifest.json, generation_checkpoint.json (written last = completion marker),
cleaned/motion.cleaned.json, cleaned/ground.metadata.json, wear/skeleton.preview.json, raw/cache_manifest.json.
Run level: selection_manifest.json. Key names follow retained legacy examples (/var/tmp/motion7.*, motion9.*);
Raw motion JSON does not establish a reconstruction pickle path or a measured plane error.
Resume: a directory whose checkpoint key and output hashes still match is left untouched.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

import numpy as np

from ..contracts import Candidate, digest

SCHEMA = 1
SELECTION_MANIFEST = "selection_manifest.json"
NEXT_STAGE = {"status": "wear_preview_skeleton_ready", "description": "Wear preview skeleton emitted by exercise_motion_v2."}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "candidate"


def _camel(snake: str) -> str:
    head, *rest = snake.split("_")
    return head + "".join(w.title() for w in rest)


def candidate_key(c: Candidate) -> str:
    return digest(c.clip, c.pose, c.fit, c.verdict, *c.source_clock(), c.meta.get("render"), c.meta.get("label"))


def _write(path: Path, doc: Any) -> dict:
    return _write_bytes(path, (json.dumps(doc, indent=2, default=_plain) + "\n").encode())


def _write_bytes(path: Path, data: bytes) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest()}


def _plain(v: Any):
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    return repr(v)


def is_complete(directory: Path, key: str, expected: set[Path]) -> bool:
    """Checkpoint resume test: same candidate key and every recorded output still has its hash."""
    try:
        cp = json.loads((directory / "generation_checkpoint.json").read_text())
        if len(cp["outputs"]) != len(expected) or {Path(o["path"]) for o in cp["outputs"]} != expected:
            return False
        return cp["key"] == key and all(
            hashlib.sha256(Path(o["path"]).read_bytes()).hexdigest() == o["sha256"] for o in cp["outputs"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def cleaned_motion(c: Candidate) -> dict:
    p, names = c.pose, c.pose.joint_names
    observed = p.joints if p.observed_joints is None else p.observed_joints
    indices, seconds, inference = c.source_clock()
    frames = [{"timeSec": float(t - p.times_s[0]), "sourceTimeSec": float(seconds[i]), "sourceFrameIndex": int(indices[i]),
               "inferenceFrameIndex": int(inference[i]), "joints": {n: observed[i, k].tolist() for k, n in enumerate(names)}}
              for i, t in enumerate(p.times_s)]
    fps = float((len(frames) - 1) / (p.times_s[-1] - p.times_s[0]))
    return {"schemaVersion": SCHEMA, "fps": fps, "jointNames": list(names), "frames": frames,
            "source": {"extractor": "exercise_motion_v2", "coordinateSpace": "world",
                       "reconstructionSha256": c.clip.video_sha},
            "metadata": {"exerciseKey": c.clip.exercise_key, "candidateLabel": c.meta.get("label")}}


def ground_metadata(c: Candidate) -> dict:
    floor = float(c.meta["physics"].floor_y)
    return {"motionGroundPlane": {"space": "motion", "normal": [0.0, 1.0, 0.0], "offset": -floor, "rmsError": None},
            "motionGroundOrigin": {"space": "motion", "point": [0.0, floor, 0.0]},
            "renderSource": "motion_bounds_only",
            "unidepth": {"modelName": None, "framesUsed": 0, "sampleFrameSeconds": [], "alignmentStatus": "motion_space_only"},
            "notes": ["Floor inferred by exercise_motion_v2.physics from the fitted joints."]}


def _root_height(joints: np.ndarray, names) -> float:
    return float(joints[:, list(names).index("pelvis"), 1].mean()) if "pelvis" in names else 0.0


def emit_candidate(c: Candidate, directory: Path, raw_path: str) -> dict:
    """Write one exercise directory; returns {key, resumed, paths}. Safe to call again (resume)."""
    d, key = Path(directory), candidate_key(c)
    paths = {"manifest": d / "manifest.json", "cleaned": d / "cleaned/motion.cleaned.json",
             "ground": d / "cleaned/ground.metadata.json", "wear": d / "wear/skeleton.preview.json",
             "cache": d / "raw/cache_manifest.json", "checkpoint": d / "generation_checkpoint.json"}
    expected = set(paths.values()) - {paths["checkpoint"]}
    if (motion := c.meta.get("motion")) and motion.replay:
        paths["simulation"] = d / "simulation_input.pkl"
        expected.add(paths["simulation"])
    if is_complete(d, key, expected):
        return {"key": key, "resumed": True, "paths": {k: str(v) for k, v in paths.items()}}
    if "render" not in c.meta:
        raise ValueError("only rendered (accepted) candidates can be exported to the wear skeleton")
    outs = [_write(paths["wear"], c.meta["render"]), _write(paths["cleaned"], cleaned_motion(c)),
            _write(paths["ground"], ground_metadata(c)),
            _write(paths["cache"], {"schemaVersion": SCHEMA, "cacheKey": c.clip.video_sha,
                                    "sourceInputVideo": None, "rawMotionJsonPath": raw_path, "resultsPkl": None})]
    if "simulation" in paths:
        outs.append(_write_bytes(paths["simulation"], c.meta["motion"].replay))
    stats = {"input_frames": len(c.pose.times_s), "output_frames": len(c.pose.times_s),
             "trimmed_start_frames": 0, "trimmed_end_frames": 0,
             "average_root_height_before": _root_height(c.pose.joints, c.pose.joint_names),
             "average_root_height_after": _root_height(np.asarray(c.fit.joints), c.pose.joint_names)}
    str_paths = {k: str(v) for k, v in paths.items()}
    manifest = {"exerciseSlug": d.name, "rawMotionJsonPath": raw_path, "cleanedMotionJsonPath": str_paths["cleaned"],
                "wearSkeletonJsonPath": str_paths["wear"], "groundMetadataPath": str_paths["ground"],
                "cleanupStats": {_camel(k): v for k, v in stats.items()},
                "reconstructionResultsPkl": None, "reconstructionCacheStatus": "raw_motion_only", "groundMetadata": ground_metadata(c), "nextStage": {**NEXT_STAGE, "cleanedMotionJsonPath": str_paths["cleaned"],
                              "wearSkeletonJsonPath": str_paths["wear"]},
                "movement": c.verdict.diagnostics, "knownGaps": list(c.verdict.known_gaps)}
    outs.insert(0, _write(paths["manifest"], manifest))
    payload = {"manifest_path": str_paths["manifest"], "wear_skeleton_json_path": str_paths["wear"],
               "cleaned_motion_json_path": str_paths["cleaned"], "raw_motion_json_path": raw_path,
               "ground_metadata_path": str_paths["ground"], "cleanup_stats": stats,
               "reconstruction_results_pkl": None, "reconstruction_cache_status": "raw_motion_only"}
    _write(paths["checkpoint"], {"key": key, "outputs": outs, "payload": payload})
    return {"key": key, "resumed": False, "paths": str_paths}


Winners = dict[str, Candidate | None]


def _by_exercise(winner: Winners | Candidate | None) -> Winners:
    if isinstance(winner, dict):
        return winner
    return {winner.clip.exercise_key: winner} if winner else {}


def winner_fields(winners: Winners, row: Callable[[Candidate], dict]) -> dict:
    """Retain the singular schema for one exercise. A batch has no overall winner."""
    rows = {key: row(c) if c is not None else None for key, c in winners.items()}
    if len(rows) <= 1:
        return {"winner": next(iter(rows.values()), None)}
    return {"winner": None, "winners": rows}


def selection_doc(candidates: list[Candidate], winner: Winners | Candidate | None, dirs: dict[str, str]) -> dict:
    def row(c: Candidate) -> dict:
        label = c.meta.get("label", "")
        return {"label": label, "exerciseKey": c.clip.exercise_key, "accepted": c.verdict.accepted,
                "score": c.score, "directory": dirs.get(label),
                "failedChecks": [k.name for k in c.verdict.checks if not k.passed],
                "knownGaps": list(c.verdict.known_gaps)}
    return {"schemaVersion": SCHEMA, **winner_fields(_by_exercise(winner), row),
            "candidates": [row(c) for c in candidates]}


def emit_run(candidates: list[Candidate], winner: Winners | Candidate | None,
             out_dir: Path, raw_paths: dict[str, str]) -> dict:
    """Emit every rendered candidate under candidates/<label>, each winner under <exercise-slug>/, plus the
    selection manifest. Rejected candidates are listed (with failed checks) but have no wear skeleton."""
    winners = _by_exercise(winner)
    out, dirs, resumed = Path(out_dir), {}, {}
    for c in candidates:
        label = c.meta["label"]
        if "render" in c.meta:
            d = out / "candidates" / slugify(label)
            dirs[label] = str(d)
            resumed[label] = emit_candidate(c, d, raw_paths[c.clip.video_sha])["resumed"]
    for key, winner in winners.items():
        if winner is None:
            continue
        d = out / slugify(key)
        dirs[winner.meta["label"]] = str(d)
        resume_key = "winner" if len(winners) == 1 else f"winner:{key}"
        resumed[resume_key] = emit_candidate(winner, d, raw_paths[winner.clip.video_sha])["resumed"]
    sel = _write(out / SELECTION_MANIFEST, selection_doc(candidates, winners, dirs))
    return {"selection": sel["path"], "resumed": resumed}
