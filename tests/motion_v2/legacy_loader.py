"""Test support: read a retained legacy artifact + its evidence files into plain values."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from exercise_motion_v2.contracts import Artifact, Evidence


def _stack(frames: list[dict], field: str, names: list[str]) -> np.ndarray:
    return np.asarray([[f[field][n] for n in names] for f in frames], dtype=float)


def load_baked(path: Path) -> tuple[Artifact, dict[str, Any]]:
    """Retained legacy baked payload -> (Artifact, recorded fit report with its checks and pose digest)."""
    raw = Path(path).read_bytes()
    payload = json.loads(raw)
    names, frames = payload["jointNames"], payload["frames"]
    art = Artifact(
        names=tuple(names), parents=tuple(payload["fixedRig"]["parents"]),
        root=names.index(payload.get("rootJoint", "pelvis")), fps=float(payload["fps"]),
        cyclic=bool((payload.get("loop") or {}).get("enabled")),
        joints=_stack(frames, "joints", names), reference=_stack(frames, "temporalReferenceJoints", names),
        floor_y=float(payload.get("renderFloorY") or 0.0))
    fit = payload["controlledMotionFit"]
    recorded = {"checks": fit["checks"], "poseDigest": fit["outputPoseDigest"],
                "sha256": hashlib.sha256(raw).hexdigest()}
    return art, recorded


def load_raw_motion(path: Path) -> tuple[np.ndarray, tuple[str, ...], float]:
    payload = json.loads(Path(path).read_text())
    names = payload["jointNames"]
    return _stack(payload["frames"], "joints", names), tuple(names), float(payload["fps"])


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text())


def load_legacy_evidence(art: Artifact, recorded: dict[str, Any], directory: Path, name: str) -> Evidence:
    """Terminal gate from legacy files, bound to ``art`` only if the legacy pose digest matches the receipt.

    Legacy dense playback arrays were never stored, so no dense samples or measures come from here.
    """
    quality = load_json(directory / "quality.json")
    bound = art.digest if quality["pose"] == recorded["poseDigest"] else None
    return Evidence(bound_to=bound, terminal_gate=load_json(directory / f"{name}-gate.json"))
