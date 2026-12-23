"""Optional packaging of the winner into a sealed publish library (``--package contract.json --role NAME``)."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from ..contracts import Candidate
from ..publish import library, store
from .emit import slugify


def package_winner(winner: Candidate, out_dir: Path, contract_path: Path, role: str, playback: str = "loop",
                   reconstruction_dir: Path | None = None, gaps: tuple[str, ...] = ()) -> Path:
    """Receipt-backed one-member library under ``<out>/library``. Rejected candidates are refused by publish."""
    contract = json.loads(Path(contract_path).read_text())
    slug = slugify(winner.clip.exercise_key)
    if gaps:  # sealed with the member, so the library itself says which check was skipped
        verdict = winner.verdict
        winner = replace(winner, verdict=replace(verdict, known_gaps=(*verdict.known_gaps, *gaps)))
    member = library.member(winner, winner.meta["render"], id=slug, label=winner.clip.exercise_key,
                            role=role, playback=playback, contract=contract)
    return store.write_library(Path(out_dir) / "library", library.bundle(contract, [role], [member]),
                               reconstruction_dir=reconstruction_dir, contract=contract)
