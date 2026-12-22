"""Clip manifest -> SourceClips + {evidence sha: path}. Candidate multiplicity comes from here.

Each entry: SourceClip fields (or ``video_path`` with ``--backend``; ``video_sha`` is replaced by the sha256 of the raw reconstruction file,
the evidence identity that keys every cache) plus ``raw_motion_path``. ``end_s <= start_s`` means the
full input. ``cycles=K`` adds the source stage's top-K repetition windows as extra candidates.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Callable, Mapping

from ..contracts import Execution, SourceClip
from ..source import build_source


def reconstruct_with(backend_spec: str, work_dir: Path) -> Callable[[Path, float], Path]:
    """Optional ``--from-video`` path: ``backend_spec`` = ``module:factory`` returning ``(backend, body_model_root)``.
    The returned callable maps a video to its content-addressed ``raw/motion.raw.json`` (GPU/Docker work is the backend's)."""
    import importlib
    from ..reconstruct.edge import reconstruct
    module, _, name = backend_spec.partition(":")
    backend, body_model_root = getattr(importlib.import_module(module), name)()
    return lambda video, fps: reconstruct(video, backend, work_dir, body_model_root=Path(body_model_root),
                                          fps=fps).raw_path


def source_paths(clip: SourceClip, inputs: Mapping[str, str]) -> tuple[str, str | None, str | None]:
    return (inputs[clip.video_sha], inputs[clip.registration_sha] if clip.registration_sha else None,
            inputs[clip.contact_sha] if clip.contact_sha else None)


def load_clips(manifest: Path, cycles: int = 0,
               reconstruct: Callable[[Path, float], Path] | None = None) -> tuple[list[SourceClip], dict[str, str]]:
    clips: list[SourceClip] = []
    inputs: dict[str, str] = {}

    def register(path: Path) -> str:
        key = hashlib.sha256(path.read_bytes()).hexdigest()
        inputs[key] = str(path)
        return key

    for entry in json.loads(Path(manifest).read_text()):
        video = entry.pop("video_path", None)
        if video is not None and reconstruct is None:
            raise ValueError("video_path entries need --backend (reconstruction is opt-in)")
        raw = Path(entry.pop("raw_motion_path")) if video is None else reconstruct(Path(video), entry["fps"])
        registration = entry.pop("registration_path", None)
        contacts = entry.pop("contact_path", None)
        if contacts and not registration:
            raise ValueError("contact_path requires registration_path")
        entry["execution"] = Execution(**entry.get("execution", {}))
        entry["equipment"] = tuple(entry.get("equipment", ()))
        clip = replace(SourceClip(**entry), video_sha=register(raw),
                       registration_sha=register(Path(registration)) if registration else None,
                       contact_sha=register(Path(contacts)) if contacts else None)
        clips.append(clip)
        if cycles > 0:
            result = build_source(*source_paths(clip, inputs))
            fps = result.raw.fps
            clips += [replace(clip, start_s=c.start / fps, end_s=c.stop / fps) for c in result.cycles[:cycles]]
    return clips, inputs
