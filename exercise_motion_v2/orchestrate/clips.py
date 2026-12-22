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
from ..discovery.contract import is_trusted_definition
from ..implements import equipment_kinds
from ..publish.library import sha
from ..source import build_source
from ..stages import StageRunner


def reconstruct_with(backend_spec: str, work_dir: Path) -> Callable[..., Path]:
    """Optional ``--from-video`` path: ``backend_spec`` = ``module:factory`` returning ``(backend, body_model_root)``.
    The returned callable maps a video to its content-addressed ``raw/motion.raw.json`` (GPU/Docker work is the backend's)."""
    import importlib
    from ..reconstruct.edge import reconstruct
    module, _, name = backend_spec.partition(":")
    backend, body_model_root = getattr(importlib.import_module(module), name)()

    def run(video, fps, **clocks):
        return reconstruct(video, backend, work_dir, body_model_root=Path(body_model_root),
                           fps=fps, **clocks).raw_path

    return run


def source_paths(clip: SourceClip, inputs: Mapping[str, str]) -> tuple[str | None, ...]:
    paths = (inputs[clip.video_sha], inputs[clip.registration_sha] if clip.registration_sha else None,
             inputs[clip.contact_sha] if clip.contact_sha else None)
    return (*paths, inputs[clip.clock_sha]) if clip.clock_sha else paths


def _bind_contract(entry: dict) -> None:
    """Resolve the approved loop definition before spending work on reconstruction.

    Generic accessory names do not establish geometry. Bind each to a kind by
    equipment id, keeping the contract and manifest independently checkable.
    """
    path = entry.pop("contract_path", None)
    if "contract_sha" in entry:
        raise ValueError("contract identity is derived from contract_path")
    if path:
        contract = json.loads(Path(path).read_text())
        context = contract["motionContext"]
        definition = context["exerciseDefinition"]
        if (not is_trusted_definition(definition) or not definition.get("review")
                or contract["enabled"] is not True or contract["requiresReturnToStart"] is not True
                or definition["completionMode"] != "return_to_start"
                or contract["completionMode"] != definition["completionMode"]
                or contract["definingAction"] != definition["definingAction"]):
            raise ValueError("expected an approved, consistent loop definition")
        policy = Execution(**definition["bilateralExecution"])
        if (Execution(**contract["bilateralExecution"]) != policy
                or ("execution" in entry and Execution(**entry["execution"]) != policy)):
            raise ValueError("execution conflicts with approved definition")
        entry["execution"] = definition["bilateralExecution"]
        primary = context.get("primaryEquipment")
        kinds = [primary["type"]] if primary else []
        if primary and primary["id"] != context.get("equipmentId", primary["id"]):
            raise ValueError("primary equipment identity mismatch")
        accessories = context.get("requiredAccessories", [])
        ids = [a["id"] for a in accessories]
        mapping = entry.pop("accessory_kinds", {})
        if (len(set(ids)) != len(ids) or set(ids) != set(context.get("requiredAccessoryEquipmentIds", ids))
                or set(mapping) != {a["id"] for a in accessories if a["type"] == "ACCESSORY"}):
            raise ValueError("unresolved accessory identity or geometry")
        kinds.extend(mapping.get(a["id"], a["type"]) for a in accessories)
        if "equipment" in entry and sorted(entry["equipment"]) != sorted(kinds):
            raise ValueError("equipment conflicts with approved definition")
        entry["equipment"] = kinds
        entry["contract_sha"] = sha(contract)
    entry["execution"] = Execution(**entry.get("execution", {}))
    entry["equipment"] = tuple(entry.get("equipment", ()))
    kinds = equipment_kinds(entry["equipment"])
    if "DUMBBELL" in kinds and entry.get("acting_side") not in ("left", "right"):
        raise ValueError("a single dumbbell requires an acting side")


def load_clips(manifest: Path, cycles: int = 0,
               reconstruct: Callable[..., Path] | None = None, cache: StageRunner | None = None) -> tuple[list[SourceClip], dict[str, str]]:
    clips: list[SourceClip] = []
    inputs: dict[str, str] = {}

    def register(path: Path) -> str:
        key = hashlib.sha256(path.read_bytes()).hexdigest()
        inputs[key] = str(path)
        return key

    entries = json.loads(Path(manifest).read_text())
    contracts = {}
    for entry in entries:
        _bind_contract(entry)
        key, identity = entry["exercise_key"], entry.get("contract_sha")
        if contracts.setdefault(key, identity) != identity:
            raise ValueError("one exercise cannot rank candidates from different contracts")
    for entry in entries:
        video = entry.pop("video_path", None)
        if (video is None) == ("raw_motion_path" not in entry):
            raise ValueError("provide exactly one raw_motion_path or video_path")
        if video is not None and reconstruct is None:
            raise ValueError("video_path entries need --backend (reconstruction is opt-in)")
        registration = entry.pop("registration_path", None)
        selected = entry.pop("selected_clock_path", None)
        inference = entry.pop("inference_clock_path", None)
        contacts = entry.pop("contact_path", None)
        if contacts and not registration:
            raise ValueError("contact_path requires registration_path")
        if selected and not registration:
            raise ValueError("selected_clock_path requires registration_path")
        if inference and not video:
            raise ValueError("inference_clock_path requires video_path")
        if video is None:
            raw = Path(entry.pop("raw_motion_path"))
        else:
            clocks = {}
            if inference:
                clocks["source_frame_clock"] = json.loads(Path(inference).read_text())
            if selected:
                clock = json.loads(Path(selected).read_text())
                clocks["selected_clock" if inference else "source_frame_clock"] = clock
            raw = reconstruct(Path(video), entry["fps"], **clocks)
        clip = replace(SourceClip(**entry), video_sha=register(raw),
                       clock_sha=register(Path(selected)) if selected else None,
                       registration_sha=register(Path(registration)) if registration else None,
                       contact_sha=register(Path(contacts)) if contacts else None)
        clips.append(clip)
        if cycles > 0:
            result = build_source(*source_paths(clip, inputs), cache=cache)
            fps = result.raw.fps
            clips += [replace(clip, start_s=c.start / fps, end_s=c.stop / fps) for c in result.cycles[:cycles]]
    return clips, inputs
