"""I/O edge of the source stage: the only place paths are turned into a result."""
from __future__ import annotations

from pathlib import Path

from .build import SourceResult, analyze
from .evidence import load_evidence
from .load import load_raw_clip


def build_source(raw_path: str | Path, cleaned_path: str | Path | None = None,
                 baked_path: str | Path | None = None, *, input_is_one_repetition: bool = False) -> SourceResult:
    """Reconstruction -> result. ``cleaned_path`` supplies detector observations or retained registration; ``baked_path`` contacts."""
    raw = load_raw_clip(raw_path)
    evidence = load_evidence(cleaned_path, baked_path, raw=raw) if cleaned_path is not None else None
    return analyze(raw, evidence, input_is_one_repetition=input_is_one_repetition)
