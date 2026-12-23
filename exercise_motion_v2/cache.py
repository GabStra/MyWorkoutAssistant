"""Content-keyed store shared by every run: frame cuts, 2D detections and reconstructions.

Keys hold the input bytes' digest, the settings and the producing code, never an output folder, so any
run of the same video reuses the work. Override the location with ``MWA_MOTION_CACHE``.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "build" / "exercise_motion" / "v2-cache"


def root() -> Path:
    return Path(os.environ.get("MWA_MOTION_CACHE") or DEFAULT)


def entry(kind: str, name: str, *identity) -> Path:
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return root() / kind / key[:32] / name


def copy(source: Path, target: Path) -> Path:
    """Atomic copy, so parallel runs never read a half-written file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.{uuid.uuid4().hex}.part")
    shutil.copyfile(source, partial)
    partial.replace(target)
    return target
