"""Resolve the current or historical location of a retained reconstruction."""
from __future__ import annotations

from pathlib import Path


def retained_reconstruction_path(path: Path) -> Path:
    """Prefer a current artifact, then its historical WHAM-named counterpart."""
    if path.exists():
        return path
    legacy = Path(*(
        part.replace("reconstruction", "wham", 1)
        if part in {"reconstruction", "reconstruction-cache", "reconstruction_spinepose"}
        or part.startswith(("reconstruction.", "reconstruction_output.", "reconstruction_inference_"))
        else part
        for part in path.parts
    ))
    return legacy if legacy.exists() else path
