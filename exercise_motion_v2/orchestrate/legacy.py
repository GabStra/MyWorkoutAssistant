"""LEGACY DEPENDENCY: opt-in fallback that runs the unmodified legacy CLI in a subprocess.

Invoked only on explicit request. It is never imported by the v2 stage chain, so no legacy module
is loaded into a v2 run; it still counts as a remaining legacy dependency (the whole legacy package).
"""
from __future__ import annotations

import subprocess
import sys
from typing import Sequence

LEGACY_MODULE = "exercise_motion_pkg.cli"
BRIDGE_PACKAGE = "exercise_motion_pkg"  # holds the GVHMR container scripts the generate command mounts


def legacy_command(args: Sequence[str], python: str | None = None) -> list[str]:
    return [python or sys.executable, "-m", LEGACY_MODULE, *args]


def run_legacy(args: Sequence[str], python: str | None = None, cwd: str | None = None) -> int:
    """Run legacy ``python -m exercise_motion_pkg.cli <args>``; returns its exit code unchanged."""
    return subprocess.call(legacy_command(args, python), cwd=cwd)


def retained_fit(skeleton_json: str):
    """LEGACY DEPENDENCY (data only): a fit callable that replays a retained legacy winner's joints.

    ``skeleton_json`` is a legacy ``wear/skeleton.preview.json``. The result lets the v2 physics,
    validation, render and emit stages run on the legacy fit for parity comparison. The frame count and
    joint order must match the pose it is given; a mismatch raises instead of resampling.
    """
    import json
    from pathlib import Path

    import numpy as np

    from ..contracts import FitResult

    def fit(pose, plan=None, attempt: int = 0, budget_s: float = 0.0) -> FitResult:
        doc = json.loads(Path(skeleton_json).read_text())
        names = tuple(doc["jointNames"])
        if names != tuple(pose.joint_names) or len(doc["frames"]) != len(pose.times_s):
            raise ValueError(f"retained fit has {len(doc['frames'])} frames/{len(names)} joints; pose differs")
        joints = np.asarray([[f["joints"][n] for n in names] for f in doc["frames"]], dtype=float)
        return FitResult(joints, np.zeros((len(joints), 0)), (), 0.0, 0, 0)

    return fit
