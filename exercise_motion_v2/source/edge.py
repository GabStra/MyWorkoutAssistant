"""I/O edge of the source stage: the only place paths are turned into a result."""
from __future__ import annotations

from pathlib import Path

from .. import guard, leg_symmetry
from ..stages import Stage, StageRunner
from .build import SourceResult, analyze, with_contacts
from .projection import SourceEvidence
from .evidence import load_evidence
from .load import load_raw_clip


def build_source(raw_path: str | Path, cleaned_path: str | Path | None = None,
                 baked_path: str | Path | None = None, clock_path: str | Path | None = None, *,
                 input_is_one_repetition: bool = False, cache: StageRunner | None = None) -> SourceResult:
    """Reconstruction -> result. ``cleaned_path`` supplies detector observations or retained registration; ``baked_path`` contacts."""
    raw = load_raw_clip(raw_path)
    evidence = None
    if cleaned_path is not None:
        evidence = load_evidence(cleaned_path, baked_path, raw=raw, clock_path=clock_path)
    elif baked_path or clock_path:
        raise ValueError("source observations require a registration input")
    if cache is None:
        return analyze(raw, evidence, input_is_one_repetition=input_is_one_repetition)
    # Pose and camera drive refinement. Foot patches, chosen window and
    # execution affect later stages and must not trigger another 2D solve.
    evidence = evidence or SourceEvidence()
    geometry = SourceEvidence(evidence.pose, evidence.camera)
    # these steps live outside this package, so their source versions the stage
    stage = Stage("refinement", analyze,
                  "".join(Path(module.__file__).read_text() for module in (guard, leg_symmetry)))
    result = cache.run(stage, raw, geometry,
                       input_is_one_repetition=input_is_one_repetition)
    return with_contacts(result, evidence)
