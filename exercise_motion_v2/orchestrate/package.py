"""Optional packaging of the winner into a sealed publish library (``--package contract.json --role NAME``)."""
from __future__ import annotations

import json
from pathlib import Path

from ..contracts import Candidate
from ..publish import library, store
from .emit import slugify


def package_winner(winner: Candidate, out_dir: Path, contract_path: Path, role: str, playback: str = "loop",
                   reconstruction_dir: Path | None = None) -> Path:
    """Receipt-backed one-member library under ``<out>/library``. Rejected candidates are refused by publish."""
    contract = json.loads(Path(contract_path).read_text())
    slug = slugify(winner.clip.exercise_key)
    member = library.member(winner, winner.meta["render"], id=slug, label=winner.clip.exercise_key,
                            role=role, playback=playback, contract=contract)
    return store.write_library(Path(out_dir) / "library", library.bundle(contract, [role], [member]),
                               reconstruction_dir=reconstruction_dir, contract=contract)
