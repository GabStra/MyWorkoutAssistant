"""Run FECO on a source video when it is installed; return a source- and pose-bound receipt.

On by default whenever ``MWA_FECO_HOME`` or ``models/feco-home.txt`` names a checkout (an empty variable
disables it). Without it the receipt says why, so missing contact stays unknown rather than negative.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from ..contracts import digest
from .edge import sha256_file

HOME_FILE = Path(__file__).resolve().parents[2] / "models" / "feco-home.txt"
RUNNER = Path(__file__).with_name("feco_runner.py")
CHECKPOINT = "2849ee70fb7bfbe1748080dfff92f6140ece7e78ca44451d724460e03366e84c"
SEGMENTS = "e03f73cc0b67c1a37aa2fc8426ac5996063317de32daf150b801d35e6e4d8d98"
LICENSE = "FECO CC BY-NC 4.0; checkpoints and data CC BY-NC-SA 4.0; noncommercial use only"


def home() -> Path | None:
    value = os.environ.get("MWA_FECO_HOME")
    if value is None:
        value = HOME_FILE.read_text(encoding="utf-8-sig") if HOME_FILE.is_file() else ""
    return Path(value.strip()).resolve() if value.strip() else None


def _unavailable(reason: str) -> dict:
    return {"version": 1, "unavailable": reason}


def measure(video: Path, pose: dict, *, timeout_s: float = 900.0) -> dict:
    """``pose`` is the detector record. Never raises for a missing or failing runtime; the receipt says so."""
    root = home()
    if root is None:
        return _unavailable("FECO is not configured (MWA_FECO_HOME or models/feco-home.txt)")
    python = root / ("env/Scripts/python.exe" if os.name == "nt" else "env/bin/python")
    layout = root / "data/base_data/foot_data/foot_vert_segmentation.json"
    missing = [str(p) for p in (python, root / "b.ckpt", layout) if not p.is_file()]
    if missing:
        return _unavailable("FECO files missing: " + ", ".join(missing))
    if sha256_file(layout) != SEGMENTS:
        return _unavailable("FECO foot segmentation does not match the supported release")
    video_sha = sha256_file(video)
    if pose.get("sourceVideoSha256") != video_sha:
        return _unavailable("pose record belongs to another video")
    identity = {"sourceVideoSha256": video_sha, "poseSha256": digest(pose), "checkpoint": CHECKPOINT,
                "segments": SEGMENTS, "runner": sha256_file(RUNNER)}
    cache = root / "review-cache"
    path = cache / f"v2-{digest(identity)}.json"
    if path.is_file():
        kept = json.loads(path.read_text())
        if kept["identity"] == identity and kept["resultSha256"] == digest(kept["result"]):
            return kept
    cache.mkdir(exist_ok=True)
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        request, output = Path(temp) / "request.json", Path(temp) / "result.json"
        request.write_text(json.dumps({"video": str(Path(video).resolve()), "pose": pose,
                                       "checkpoint": CHECKPOINT}))
        command = [str(python), "-I", str(RUNNER), str(request), str(output)]
        error = ""
        for extra in ({}, {"CUDA_VISIBLE_DEVICES": ""}):  # CPU once when the GPU run fails
            try:
                subprocess.run(command, cwd=root, env={**env, **extra}, check=True, capture_output=True,
                               timeout=timeout_s)
                break
            except (OSError, subprocess.SubprocessError) as exc:
                error = f"{type(exc).__name__}: {(getattr(exc, 'stderr', None) or b'').decode(errors='replace')[-500:]}"
        if not output.is_file():
            return _unavailable("FECO inference failed: " + error)
        result = json.loads(output.read_text())
    receipt = {"version": 1, "identity": identity, "license": LICENSE, "result": result,
               "resultSha256": digest(result)}
    partial = path.with_suffix(".part")
    partial.write_text(json.dumps(receipt))
    partial.replace(path)
    return receipt
