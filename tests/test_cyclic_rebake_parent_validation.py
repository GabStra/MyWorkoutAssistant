from __future__ import annotations

import copy
import hashlib
import json

import pytest

from exercise_motion_pkg.artifact_state import (
    CYCLIC_REBAKE,
    CYCLE_SELECTION,
    FULL_CLIP_BAKE,
    baked_payload_identity,
    build_artifact_state,
    cycle_selection_evidence,
    validate_artifact_state,
)

_FRAME_COUNT = 12
_FPS = 30.0


def _frame(index: int) -> dict:
    time_sec = index / _FPS
    return {
        "timeSec": time_sec,
        "sourceTimeSec": time_sec,
        "sourceFrameIndex": index,
        "joints": {"pelvis": [0.0, 1.0, 0.0]},
        "sourceJoints": {"pelvis": [0.0, 1.0, 0.0]},
    }


def _parent_payload() -> dict:
    return {
        "kind": "wearPreviewSkeleton",
        "fps": _FPS,
        "frameCount": _FRAME_COUNT,
        "jointNames": ["pelvis"],
        "rootJoint": "pelvis",
        "loop": {"enabled": False},
        "frames": [_frame(index) for index in range(_FRAME_COUNT)],
    }


def _interval(start_frame: int, end_frame: int) -> dict:
    return {
        "type": "detected_cycle",
        "startFrame": start_frame,
        "endFrame": end_frame,
        "startTimeSec": start_frame / _FPS,
        "endTimeSec": end_frame / _FPS,
        "durationSec": (end_frame - start_frame) / _FPS,
    }


def _child_payload(
    parent: dict,
    *,
    start_frame: int,
    end_frame: int,
    source_start_frame: int,
    source_end_frame: int,
) -> dict:
    frames = [copy.deepcopy(frame) for frame in parent["frames"][start_frame:end_frame + 1]]
    for frame in frames:
        frame["sourceFrameIndex"] += source_start_frame - start_frame
        frame["sourceTimeSec"] += (source_start_frame - start_frame) / _FPS
    child = {
        "kind": "wearPreviewSkeleton",
        "fps": _FPS,
        "frameCount": len(frames),
        "jointNames": ["pelvis"],
        "rootJoint": "pelvis",
        "loop": {
            "enabled": True,
            "sourceStartFrame": source_start_frame,
            "sourceEndFrame": source_end_frame,
            "sourceStartTimeSec": source_start_frame / _FPS,
            "sourceEndTimeSec": source_end_frame / _FPS,
        },
        "frames": frames,
    }
    return child


def _selection_id(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _cyclic_state(selection_evidence: dict) -> dict:
    return build_artifact_state(
        artifact_class=CYCLIC_REBAKE,
        selection_class=CYCLE_SELECTION,
        required_class=None,
        selection_evidence=selection_evidence,
    )


def test_valid_parent_validates_with_and_without_parent_payload():
    parent = _parent_payload()
    interval = _interval(2, 6)
    child = _child_payload(
        parent,
        start_frame=2,
        end_frame=6,
        source_start_frame=2,
        source_end_frame=6,
    )
    evidence = {
        **cycle_selection_evidence(parent, interval),
        "cyclicRebake": baked_payload_identity(child),
    }
    state = _cyclic_state(evidence)
    assert state["history"] == [FULL_CLIP_BAKE, CYCLE_SELECTION, CYCLIC_REBAKE]

    validate_artifact_state(
        state, movement_payload=child, source_parent_payload=parent
    )
    validate_artifact_state(state, movement_payload=child)


def test_unrelated_parent_payload_rejects_full_clip_identity():
    parent = _parent_payload()
    interval = _interval(2, 6)
    child = _child_payload(
        parent,
        start_frame=2,
        end_frame=6,
        source_start_frame=2,
        source_end_frame=6,
    )
    evidence = {
        **cycle_selection_evidence(parent, interval),
        "cyclicRebake": baked_payload_identity(child),
    }
    state = _cyclic_state(evidence)

    unrelated_parent = copy.deepcopy(parent)
    unrelated_parent["frames"][3]["joints"]["pelvis"][0] += 0.25

    with pytest.raises(ValueError, match="full-clip identity does not match"):
        validate_artifact_state(
            state,
            movement_payload=child,
            source_parent_payload=unrelated_parent,
        )


def test_fresh_full_clip_fit_binds_child_without_mutating_authenticated_parent():
    from exercise_motion_pkg.controlled_motion import bind_derived_fit_artifact_state

    parent = _parent_payload()
    parent_identity = baked_payload_identity(parent)
    parent["artifactState"] = build_artifact_state(
        artifact_class=FULL_CLIP_BAKE,
        selection_class=FULL_CLIP_BAKE,
        required_class=None,
        selection_evidence={"fullClipBake": parent_identity,
                            "conditioning": {"source": "retained"}},
    )
    untouched = copy.deepcopy(parent)
    child = copy.deepcopy(parent)
    child.pop("artifactState")
    child["frames"][-1]["joints"]["pelvis"][1] += 0.1
    provenance = bind_derived_fit_artifact_state(parent, child)

    assert parent == untouched
    assert provenance["verifiedParentIdentity"] == parent_identity
    assert child["artifactState"]["selectionEvidence"]["conditioning"] == {
        "source": "retained"
    }
    validate_artifact_state(child["artifactState"], movement_payload=child)

    tampered_child = copy.deepcopy(child)
    tampered_child["frames"][-1]["joints"]["pelvis"][1] += 0.01
    with pytest.raises(ValueError, match="Full-clip bake identity does not match"):
        validate_artifact_state(tampered_child["artifactState"],
                                movement_payload=tampered_child)

    stale_parent = copy.deepcopy(parent)
    stale_parent["frames"][0]["joints"]["pelvis"][0] += 0.01
    stale_child = copy.deepcopy(child)
    with pytest.raises(ValueError, match="Full-clip bake identity does not match"):
        bind_derived_fit_artifact_state(stale_parent, stale_child)


def test_derived_cyclic_fit_recovers_verified_selection_and_source_endpoints(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    parent = _parent_payload()
    for frame in parent["frames"]:
        frame["sourceFrameIndex"] += 162
        frame["sourceTimeSec"] += 5.4
    fit_input = copy.deepcopy(parent)
    choice = {"startFrame": 0, "stopFrameExclusive": _FRAME_COUNT}
    fit_input["observedCycleProposals"] = [choice]
    fit_input["loop"] = {"enabled": True}
    fit_input["artifactState"] = build_artifact_state(
        artifact_class=CYCLIC_REBAKE, selection_class=CYCLE_SELECTION,
        required_class=CYCLIC_REBAKE,
        selection_evidence={"fullClipBake": baked_payload_identity(parent),
                            "cyclicRebake": baked_payload_identity(fit_input)},
    )
    candidate = copy.deepcopy(fit_input)
    candidate["loopCycleSelection"] = {**choice, "inputPoseDigest": motion.pose_digest(fit_input)}
    original_frames = copy.deepcopy(candidate["frames"])
    from exercise_motion_pkg import fit_geometry
    monkeypatch.setattr(fit_geometry, "_verified_source_owned_cycle_choice",
                        lambda payload, selection: payload is fit_input and selection is choice)
    stale_parent = copy.deepcopy(parent)
    stale_parent["frames"][0]["joints"]["pelvis"][1] += .1
    with pytest.raises(ValueError, match="does not match the retained full-clip bake"):
        motion.bind_derived_fit_artifact_state(fit_input, candidate, lineage_parent_payload=stale_parent)
    assert not candidate["artifactState"]["terminal"]
    assert "sourceStartFrame" not in candidate["loop"]

    provenance = motion.bind_derived_fit_artifact_state(
        fit_input, candidate, lineage_parent_payload=parent)
    assert provenance["recoveredVerifiedCycleSelection"]
    assert candidate["loop"]["sourceStartFrame"] == 162
    assert candidate["loop"]["sourceEndFrame"] == 162 + _FRAME_COUNT - 1
    assert candidate["frames"] == original_frames
    assert candidate["artifactState"]["terminal"]
    validate_artifact_state(candidate["artifactState"], movement_payload=candidate,
                            source_parent_payload=parent)


def test_restamped_forgery_with_inconsistent_source_interval_is_rejected():
    parent = _parent_payload()
    local_interval = _interval(5, 8)
    # The child clock and its recorded source interval agree with each other,
    # but the source interval does not map back to the parent's frames.
    forged_source_interval = _interval(6, 9)
    forged_source_interval["type"] = local_interval["type"]
    child = _child_payload(
        parent,
        start_frame=5,
        end_frame=8,
        source_start_frame=6,
        source_end_frame=9,
    )
    parent_identity = baked_payload_identity(parent)
    selection_evidence = {
        "fullClipBake": parent_identity,
        "cycleSelection": {
            "selectionId": _selection_id(
                {
                    "fullClipContentSha256": parent_identity["contentSha256"],
                    "interval": local_interval,
                    "sourceInterval": forged_source_interval,
                }
            ),
            "interval": local_interval,
            "sourceInterval": forged_source_interval,
        },
        "cyclicRebake": baked_payload_identity(child),
    }
    state = _cyclic_state(selection_evidence)
    assert state["history"] == [FULL_CLIP_BAKE, CYCLE_SELECTION, CYCLIC_REBAKE]

    # The restamped child remains internally consistent without a parent.
    validate_artifact_state(state, movement_payload=child)

    with pytest.raises(ValueError, match="source interval does not match its parent"):
        validate_artifact_state(
            state,
            movement_payload=child,
            source_parent_payload=parent,
        )


def test_legacy_evidence_without_source_interval_remains_accepted():
    parent = _parent_payload()
    interval = _interval(2, 6)
    child = _child_payload(
        parent,
        start_frame=2,
        end_frame=6,
        source_start_frame=2,
        source_end_frame=6,
    )
    parent_identity = baked_payload_identity(parent)
    legacy_evidence = {
        "fullClipBake": parent_identity,
        "cycleSelection": {
            "selectionId": _selection_id(
                {
                    "fullClipContentSha256": parent_identity["contentSha256"],
                    "interval": interval,
                }
            ),
            "interval": interval,
        },
        "cyclicRebake": baked_payload_identity(child),
    }
    state = _cyclic_state(legacy_evidence)
    assert state["history"] == [FULL_CLIP_BAKE, CYCLE_SELECTION, CYCLIC_REBAKE]

    validate_artifact_state(
        state, movement_payload=child, source_parent_payload=parent
    )
