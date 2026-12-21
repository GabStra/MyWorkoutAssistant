"""Derive selection evidence from the exact retained parent and child source samples."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any

from .artifact_lineage import (
    BOUNDED_MOVEMENT_SELECTION, CYCLE_SELECTION, FULL_CLIP_BAKE, baked_payload_identity,
    bounded_movement_selection_evidence,
)


def _materialized_source_interval(
    movement_payload: dict[str, Any],
    *,
    interval_type: str,
) -> dict[str, Any] | None:
    loop = movement_payload.get("loop")
    frames = movement_payload.get("frames")
    if not isinstance(loop, dict) or not isinstance(frames, list) or not frames:
        return None
    source_frames = [
        frame
        for frame in frames
        if isinstance(frame, dict) and not bool(frame.get("syntheticLoopBridge"))
    ]
    if not source_frames:
        return None
    first = source_frames[0]
    last = source_frames[-1]
    start_frame = loop.get("sourceStartFrame", first.get("sourceFrameIndex"))
    end_frame = loop.get("sourceEndFrame", last.get("sourceFrameIndex"))
    start_time = loop.get("sourceStartTimeSec", first.get("sourceTimeSec"))
    end_time = loop.get("sourceEndTimeSec", last.get("sourceTimeSec"))
    if (
        type(start_frame) is not int
        or type(end_frame) is not int
        or not isinstance(start_time, (int, float))
        or isinstance(start_time, bool)
        or not isinstance(end_time, (int, float))
        or isinstance(end_time, bool)
        or not math.isfinite(float(start_time))
        or not math.isfinite(float(end_time))
        or end_frame <= start_frame
        or float(end_time) <= float(start_time)
    ):
        return None
    return {
        "type": interval_type,
        "startFrame": start_frame,
        "endFrame": end_frame,
        "startTimeSec": float(start_time),
        "endTimeSec": float(end_time),
        "durationSec": float(end_time) - float(start_time),
    }


def _interval_is_within_parent(
    interval: dict[str, Any],
    parent_interval: dict[str, Any],
) -> bool:
    return (
        type(interval.get("startFrame")) is int
        and type(interval.get("endFrame")) is int
        and type(parent_interval.get("startFrame")) is int
        and type(parent_interval.get("endFrame")) is int
        and interval["startFrame"] >= parent_interval["startFrame"]
        and interval["endFrame"] <= parent_interval["endFrame"]
        and float(interval["startTimeSec"]) >= float(parent_interval["startTimeSec"]) - 1e-6
        and float(interval["endTimeSec"]) <= float(parent_interval["endTimeSec"]) + 1e-6
    )


def selection_evidence_for_materialized_interval(
    *,
    parent_selection_evidence: dict[str, Any],
    movement_payload: dict[str, Any],
    selection_class: str,
    parent_interval: dict[str, Any] | None = None,
    source_parent_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rebind fitted frame provenance to its validated source selection."""
    if selection_class not in {
        FULL_CLIP_BAKE,
        CYCLE_SELECTION,
        BOUNDED_MOVEMENT_SELECTION,
    }:
        return {}
    if selection_class in {FULL_CLIP_BAKE, CYCLE_SELECTION}:
        parent_selection = parent_selection_evidence.get("cycleSelection")
        full_clip_identity = parent_selection_evidence.get("fullClipBake")
        if not isinstance(full_clip_identity, dict):
            return {}
        if selection_class == FULL_CLIP_BAKE:
            if not isinstance(source_parent_payload, dict):
                return {}
            if baked_payload_identity(source_parent_payload) != full_clip_identity:
                return {}
            parent_interval = parent_interval or _materialized_source_interval(
                source_parent_payload,
                interval_type="full_clip_bake",
            )
        else:
            parent_interval = parent_interval or (
                parent_selection.get("interval")
                if isinstance(parent_selection, dict)
                else None
            )
        loop = movement_payload.get("loop")
        if not isinstance(loop, dict) or loop.get("enabled") is not True:
            return {}
    else:
        parent_selection = parent_selection_evidence.get("boundedMovementSelection")
        parent_interval = parent_interval or (
            parent_selection.get("interval")
            if isinstance(parent_selection, dict)
            else None
        )
        loop = movement_payload.get("loop")
        if not isinstance(loop, dict) or loop.get("enabled") is not False:
            return {}

    if not isinstance(parent_interval, dict):
        return {}
    if (selection_class in {FULL_CLIP_BAKE, CYCLE_SELECTION}
            and isinstance(source_parent_payload, dict)):
        from .artifact_lineage import cycle_selection_evidence
        if baked_payload_identity(source_parent_payload) != full_clip_identity:
            return {}
        parent_frames = [frame for frame in source_parent_payload.get("frames", [])
                         if not frame.get("syntheticLoopBridge")]
        child_frames = [frame for frame in movement_payload.get("frames", [])
                        if not frame.get("syntheticLoopBridge")]
        if not parent_frames or not child_frames:
            return {}
        native_interval = _materialized_source_interval(
            movement_payload, interval_type="selected_source_interval")
        def same_source_sample(parent, child):
            return (
                type(parent.get("sourceFrameIndex")) is int
                and type(child.get("sourceFrameIndex")) is int
                and parent.get("sourceFrameIndex") == child.get("sourceFrameIndex")
                and isinstance(parent.get("sourceTimeSec"), (int, float))
                and isinstance(child.get("sourceTimeSec"), (int, float))
                and abs(parent["sourceTimeSec"] - child["sourceTimeSec"]) <= 1e-6
                and (child.get("inferenceFrameIndex") is None
                     or parent.get("inferenceFrameIndex") == child["inferenceFrameIndex"]))

        matches = [start for start in range(len(parent_frames) - len(child_frames) + 1)
                   if all(same_source_sample(parent, child) for parent, child in zip(
                       parent_frames[start:start + len(child_frames)], child_frames))]
        if len(matches) != 1:
            return {}
        first, last = matches[0], matches[0] + len(child_frames) - 1
        if last <= first:
            return {}
        if (native_interval is None
                or native_interval["startFrame"] != child_frames[0].get("sourceFrameIndex")
                or native_interval["endFrame"] != child_frames[-1].get("sourceFrameIndex")
                or abs(native_interval["startTimeSec"] - child_frames[0].get("sourceTimeSec", float('inf'))) > 1e-6
                or abs(native_interval["endTimeSec"] - child_frames[-1].get("sourceTimeSec", float('inf'))) > 1e-6):
            return {}

        local_interval = {
            "type": "controlled_fit_cycle" if selection_class == FULL_CLIP_BAKE
                    else str(parent_interval.get("type") or "selected_source_interval"),
            "startFrame": first, "endFrame": last,
            "startTimeSec": float(parent_frames[first]["timeSec"]),
            "endTimeSec": float(parent_frames[last]["timeSec"]),
            "durationSec": float(parent_frames[last]["timeSec"] - parent_frames[first]["timeSec"]),
        }
        if (selection_class == CYCLE_SELECTION
                and not _interval_is_within_parent(local_interval, parent_interval)):
            return {}
        return cycle_selection_evidence(source_parent_payload, local_interval)
    selected_interval = _materialized_source_interval(
        movement_payload,
        interval_type=(
            "controlled_fit_cycle"
            if selection_class == FULL_CLIP_BAKE
            else str(parent_interval.get("type") or "selected_source_interval")
        ),
    )
    if selected_interval is None or not _interval_is_within_parent(
        selected_interval,
        parent_interval,
    ):
        return {}

    if selection_class in {FULL_CLIP_BAKE, CYCLE_SELECTION}:
        selection_payload = {
            "fullClipContentSha256": full_clip_identity.get("contentSha256"),
            "interval": selected_interval,
        }
        selection_id = hashlib.sha256(
            json.dumps(
                selection_payload,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()
        return {
            "fullClipBake": copy.deepcopy(full_clip_identity),
            "cycleSelection": {
                "selectionId": selection_id,
                "interval": selected_interval,
            },
        }

    if not isinstance(source_parent_payload, dict):
        return {}
    return {
        "boundedMovementSelection": bounded_movement_selection_evidence(
            selected_interval,
            source_parent_payload=source_parent_payload,
        )
    }
