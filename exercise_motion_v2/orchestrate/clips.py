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

import numpy as np

from ..contacts import CONTACT_FIELDS
from ..contracts import BODY_LINES, Execution, SourceClip
from ..discovery.contract import is_trusted_definition
from ..discovery.definition import BAR_POSITIONS, NO_BAR_POSITION
from ..implements import equipment_kinds, primary_kind
from ..publish.library import sha
from ..source import build_source, closest_repetition, covering_cycles, find_clean_side, matched_repetition, propose_alternating_cycles, propose_cycles
from ..source.stepping import settled_step
from ..stages import StageRunner


LOOP_MODES = ("return_to_start", "alternating_pair", "stable_hold")


class NoUsableLoop(ValueError):
    """The footage holds no loop to fit: a rejected source, not a configuration error."""


def _alternating_windows(clip: SourceClip, inputs: Mapping[str, str], count: int,
                         cache: StageRunner | None) -> list[SourceClip]:
    """Replace an alternating clip by its left+right loops; the given window only bounds the search."""
    result = build_source(*source_paths(clip, inputs), cache=cache)
    fps, frames = result.raw.fps, len(result.track.times_s)
    first, stop = (0, frames) if clip.end_s <= clip.start_s else (
        max(0, round(clip.start_s * fps)), min(frames, round(clip.end_s * fps)))
    loops = propose_alternating_cycles(result.track.joints[first:stop], result.track.joint_names, fps,
                                       max_candidates=max(1, count))
    if not loops:  # the camera may have measured one side only; the other is then mirrored, and says so
        found = find_clean_side(result.track.joints[first:stop], result.track.joint_names, fps)
        if found:
            start, end, held = found
            return [replace(clip, start_s=(first + start) / fps, end_s=(first + end) / fps, held_limbs=held)]
        raise NoUsableLoop(f"{clip.exercise_key}: no loop with one repetition of each side starting and ending at rest")
    return [replace(clip, start_s=(first + c.start) / fps, end_s=(first + c.stop) / fps) for c in loops]


def _cycles(clip: SourceClip, result, count: int):
    """Full repetition windows. With planted feet, reconstruction drift is removed first so one can close."""
    names, points, fps = tuple(result.track.joint_names), result.track.joints, result.raw.fps
    if result.track.stepping:  # only propose a complete replant, never a partial loop over stationary feet
        step = settled_step(result.track, fps) if clip.end_s <= clip.start_s else None
        return [step] if step else []
    cycles = result.cycles
    if clip.execution.stance == "stationary_bilateral":
        ankles = points[:, [names.index("left_ankle"), names.index("right_ankle")]].mean(axis=1)
        points = points - (ankles - np.median(ankles, axis=0))[:, None]
        cycles = propose_cycles(points, names, fps, phase=result.phase)
    found = covering_cycles(points, names, fps, cycles, phase=result.phase)[:count]
    if not found:
        closest = closest_repetition(points, names, fps, phase=result.phase)
        found = [closest] if closest else []
    # Also offer the cut whose ends agree in pose and velocity; the gates and the score choose between them.
    matched = matched_repetition(points, names, fps, phase=result.phase)
    if matched and (matched.start, matched.stop) not in [(0, len(points)), *((c.start, c.stop) for c in found)]:
        found.append(matched)
    return found


def reconstruct_with(backend_spec: str, work_dir: Path) -> Callable[..., Path]:
    """Optional ``--from-video`` path: ``backend_spec`` = ``module:factory`` returning ``(backend, body_model_root)``.
    The returned callable maps a video to its content-addressed ``raw/motion.raw.json`` (GPU/Docker work is the backend's)."""
    import importlib
    from ..reconstruct.edge import SpinePose, reconstruct
    module, _, name = backend_spec.partition(":")
    backend, body_model_root = getattr(importlib.import_module(module), name)()

    def run(video, fps, **clocks):
        return reconstruct(video, backend, work_dir, body_model_root=Path(body_model_root),
                           fps=fps, spine=SpinePose(), **clocks).raw_path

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
    two_handed = False
    if "contract_sha" in entry:
        raise ValueError("contract identity is derived from contract_path")
    if path:
        contract = json.loads(Path(path).read_text())
        two_handed = contract.get("handRelationship") == "rigid_pair"
        context = contract["motionContext"]
        definition = context["exerciseDefinition"]
        mode = definition["completionMode"]
        if (not is_trusted_definition(definition) or not definition.get("review")
                or contract["enabled"] is not True or mode not in LOOP_MODES
                or contract["requiresReturnToStart"] is not (mode == "return_to_start")
                or contract["completionMode"] != mode
                or contract["definingAction"] != definition["definingAction"]):
            raise ValueError("expected an approved, consistent loop definition")
        policy = Execution(**definition["bilateralExecution"])
        if (Execution(**contract["bilateralExecution"]) != policy
                or ("execution" in entry and Execution(**entry["execution"]) != policy)):
            raise ValueError("execution conflicts with approved definition")
        ex_label = f"{entry.get('exercise_key') or ''} {contract.get('exerciseName') or ''}".lower()
        exec_cfg = dict(definition["bilateralExecution"])
        if any(tok in ex_label for tok in ("single-arm", "single arm", "single_arm", "one-arm", "one arm", "one_arm")) \
                and exec_cfg.get("arms") == "mirrored":
            exec_cfg["arms"] = "unconstrained"
        declared = list(definition.get("contacts") or [])
        start_pose = contract.get("startPoseConstraints") or {}
        end_pose = contract.get("endPoseConstraints") or {}
        # A lying/hanging exercise with no floor foot contact cannot require a standing stationary stance.
        if (any(p.get("supportMode") in ("lying", "hanging") for p in (start_pose, end_pose))
                and exec_cfg.get("stance") == "stationary_bilateral"
                and not any(c.get("part") == "foot" and c.get("on") == "floor" for c in declared)):
            exec_cfg["stance"] = "unconstrained"
        entry["execution"] = exec_cfg
        supine_flexed = any(p.get("supportMode") == "lying" and p.get("kneeState") == "flexed" for p in (start_pose, end_pose))
        if supine_flexed and any(c.get("part") == "foot" and c.get("on") == "floor" and c.get("role") == "bears" for c in declared):
            declared = [c for c in declared if not (c.get("part") == "knee" and c.get("on") == "floor" and c.get("role") == "bears")]
        if definition.get("feetSupport") == "planted_on_floor":  # approved before contacts were listed
            declared = [*declared, {"part": "foot", "count": "both", "on": "floor", "onBodyPart": "none",
                                    "role": "bears", "when": "throughout"}]
        entry["contacts"] = tuple(tuple(row[key] for key in CONTACT_FIELDS) for row in declared)
        primary = context.get("primaryEquipment")
        kinds = [primary_kind(primary)] if primary else []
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
        entry["ground_contact"] = contract.get("groundContactMode")
        entry["required_supports"] = tuple(
            (row["region"], row["side"], row["surface"])
            for row in (contract.get("bodySupportDiscoveryHints") or {}).get("required", ()))
        entry["moving_regions"] = tuple(contract.get("primaryMovingRegions") or ())
        entry["required_phases"] = tuple(contract.get("requiredPhases") or ())
        entry["motion_pattern"] = (contract.get("observableMotionSpec") or {}).get("motionPattern")
        for key, stated, field in (("anchorSide", "cableFrom", "anchor_side"),
                                   ("anchorLevel", "cableHeight", "anchor_level"),
                                   ("grip", "grip", "grip"), ("cableHandle", "cableHandle", "cable_handle"),
                                   ("bodyLine", "bodyLine", "body_line")):
            if value := contract.get(key) or context.get(key) or definition.get(stated):
                entry[field] = value
        if entry.get("body_line") not in (None, *BODY_LINES):
            raise ValueError(f"{entry['exercise_key']}: unsupported bodyLine {entry['body_line']!r}")
        if "BARBELL" in kinds:
            position = definition.get("barPosition")
            if position not in BAR_POSITIONS:
                raise ValueError(f"{entry['exercise_key']}: {NO_BAR_POSITION}")
            posture = (definition.get("posture")
                       or (contract.get("startPoseConstraints") or {}).get("supportMode")
                       or (contract.get("endPoseConstraints") or {}).get("supportMode"))
            lying_contact = any(
                c.get("part") in ("upper_back", "back") and c.get("on") in ("floor", "bench_or_box")
                for c in (definition.get("contacts") or [])
            )
            if position == "other" and (posture in ("lying_on_back", "lying_inclined") or lying_contact):
                position = "in_hands"  # matches definition.py: stale contracts written before normalization
            if position == "other":
                raise ValueError(f"{entry['exercise_key']}: barPosition 'other' is not supported")
            # A resting place holds the bar for the whole clip: arms that move carry it away (an overhead press).
            entry["bar_position"] = "in_hands" if "upper_limb" in entry["moving_regions"] else position
        if mode != "return_to_start":
            # Fail closed: without this field validation cannot require that the sides take turns.
            if "completion_mode" not in SourceClip.__dataclass_fields__:
                raise ValueError(f"{mode} needs SourceClip.completion_mode before it can be generated")
            entry["completion_mode"] = mode
    entry["execution"] = Execution(**entry.get("execution", {}))
    entry["equipment"] = tuple(entry.get("equipment", ()))
    kinds = equipment_kinds(entry["equipment"])
    if "DUMBBELL" in kinds and two_handed:
        entry["acting_side"] = "both"  # the approved definition's grip, not a choice per run
    elif "DUMBBELL" in kinds and entry.get("acting_side") not in ("left", "right", "auto"):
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
        if getattr(clip, "completion_mode", "return_to_start") == "alternating_pair":
            clips += _alternating_windows(clip, inputs, cycles, cache)
            continue
        clips.append(clip)
        if cycles > 0 and clip.completion_mode != "stable_hold":  # a hold is its whole window
            result = build_source(*source_paths(clip, inputs), cache=cache)
            fps = result.raw.fps
            clips += [replace(clip, start_s=c.start / fps, end_s=c.stop / fps) for c in _cycles(clip, result, cycles)]
    return clips, inputs
