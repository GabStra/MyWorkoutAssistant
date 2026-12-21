"""Validation of serialized selection identities and bounded movement lineage."""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any


BOUNDED_MOVEMENT_SELECTION = "bounded_movement_selection"
BOUNDED_MOVEMENT_REBAKE = "bounded_movement_rebake"


def _is_valid_selection_interval(interval: Any) -> bool:
    if not isinstance(interval, dict):
        return False
    if not isinstance(interval.get("type"), str) or not interval["type"].strip():
        return False
    start_frame = interval.get("startFrame")
    end_frame = interval.get("endFrame")
    start_time = interval.get("startTimeSec")
    end_time = interval.get("endTimeSec")
    duration = interval.get("durationSec")
    if (
        type(start_frame) is not int
        or type(end_frame) is not int
        or start_frame < 0
        or end_frame <= start_frame
    ):
        return False
    if any(
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(float(value))
        for value in (start_time, end_time, duration)
    ):
        return False
    return (
        float(start_time) >= 0.0
        and float(end_time) > float(start_time)
        and float(duration) > 0.0
        and math.isclose(
            float(duration),
            float(end_time) - float(start_time),
            rel_tol=0.0,
            abs_tol=1e-6,
        )
    )


def _selection_id(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _has_valid_payload_identity(identity: Any) -> bool:
    if (
        not isinstance(identity, dict)
        or identity.get("algorithm") != "sha256"
        or type(identity.get("identityVersion")) is not int
        or identity["identityVersion"] != 2
    ):
        return False
    digest = identity.get("contentSha256")
    frame_count = identity.get("frameCount")
    fps = identity.get("fps")
    return (
        isinstance(digest, str)
        and bool(re.fullmatch(r"[0-9a-f]{64}", digest))
        and type(frame_count) is int
        and frame_count > 0
        and isinstance(fps, (int, float))
        and not isinstance(fps, bool)
        and math.isfinite(float(fps))
        and float(fps) > 0
    )


def _has_complete_bounded_lineage(history: Any, evidence: Any) -> bool:
    if history != [BOUNDED_MOVEMENT_SELECTION, BOUNDED_MOVEMENT_REBAKE]:
        return False
    if not isinstance(evidence, dict):
        return False
    # A bounded selection must preserve its distinct start and end states.
    # A cyclic payload cannot be terminal for this artifact class.
    if evidence.get("loopEnabled") is not False:
        return False
    selection = evidence.get("boundedMovementSelection")
    rebake = evidence.get("boundedMovementRebake")
    if not isinstance(selection, dict) or not isinstance(rebake, dict):
        return False
    interval = selection.get("interval")
    selection_id = selection.get("selectionId")
    if not _is_valid_selection_interval(interval) or not _has_valid_payload_identity(rebake):
        return False
    source_parent = selection.get("sourceParent")
    if "sourceInterval" in selection and not _is_valid_selection_interval(
        selection.get("sourceInterval")
    ):
        return False
    source_interval = selection.get("sourceInterval")
    if source_interval is not None and source_parent is None:
        return False
    if source_parent is None:
        # Schema-v1 artifacts written before parent binding remain readable.
        selection_identity = {"interval": interval}
    else:
        if not _has_valid_payload_identity(source_parent):
            return False
        selection_identity = {
            "sourceParentContentSha256": source_parent["contentSha256"],
            "interval": interval,
        }
    if source_interval is not None:
        selection_identity["sourceInterval"] = source_interval
    expected_selection_id = _selection_id(selection_identity)
    return isinstance(selection_id, str) and selection_id == expected_selection_id
