from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.artifact_state import (
    CYCLIC_REBAKE,
    CYCLE_SELECTION,
    baked_payload_identity,
    build_artifact_state,
    build_packaged_artifact_state,
    cycle_selection_evidence,
    validate_artifact_state,
)

_FPS = 30.0


def _frame(index: int) -> dict:
    return {
        "timeSec": index / _FPS,
        "sourceTimeSec": index / _FPS,
        "sourceFrameIndex": index,
        "joints": {"pelvis": [0.0, 0.0, 0.0]},
    }


def _parent_payload() -> dict:
    frames = [_frame(index) for index in range(12)]
    return {
        "kind": "wearPreviewSkeleton",
        "fps": _FPS,
        "frameCount": len(frames),
        "jointNames": ["pelvis"],
        "rootJoint": "pelvis",
        "loop": {"enabled": False},
        "frames": frames,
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
    shift = source_start_frame - start_frame
    for frame in frames:
        frame["sourceFrameIndex"] += shift
        frame["sourceTimeSec"] += shift / _FPS
    return {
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


def _package_payload() -> tuple[dict, dict, dict]:
    parent = _parent_payload()
    interval = _interval(2, 6)
    child = _child_payload(
        parent,
        start_frame=2,
        end_frame=6,
        source_start_frame=2,
        source_end_frame=6,
    )
    state = _cyclic_state(
        {
            **cycle_selection_evidence(parent, interval),
            "cyclicRebake": baked_payload_identity(child),
        }
    )
    return parent, child, state


def _write_package(
    tmp_path: Path,
    *,
    child: dict,
    state: dict,
    selected_subdir: str = "selected",
) -> dict:
    workspace = tmp_path / "candidate"
    selected_dir = workspace / selected_subdir if selected_subdir else workspace
    selected_dir.mkdir(parents=True, exist_ok=True)
    skeleton_path = selected_dir / "candidate_wear_skeleton.json"
    payload = {**child, "artifactState": state}
    skeleton_path.write_text(json.dumps(payload), encoding="utf-8")

    skeleton_identity = bake.selected_skeleton_file_identity(skeleton_path)
    package_state = build_packaged_artifact_state(
        state,
        package_class=bake.PACKAGED_MOVEMENT,
    )
    review_window, _ = bake.build_final_output_review_window_evidence(
        payload,
        requested_frame_count=bake.FINAL_OUTPUT_VALIDATION_FRAME_COUNT,
    )
    input_path = selected_dir / "candidate_selected_input.mp4"
    preview_path = selected_dir / "candidate_selected_preview.webm"
    html_path = selected_dir / "candidate_selected_preview.html"
    input_path.write_bytes(b"input")
    preview_path.write_bytes(b"preview")
    html_path.write_text("<html></html>", encoding="utf-8")
    entry = {
        "exerciseName": "candidate",
        "artifactClass": CYCLIC_REBAKE,
        "artifactState": state,
        "packagedArtifactClass": bake.PACKAGED_MOVEMENT,
        "packagedArtifactState": package_state,
        "packagedWearSkeletonPath": str(skeleton_path),
        "selectedWearSkeletonPath": str(skeleton_path),
        "selectedInputVideoPath": str(input_path),
        "selectedReviewVideoPath": str(preview_path),
        "selectedPreviewHtmlPath": str(html_path),
        "packagedSkeletonReviewParity": {
            "verified": True,
            "artifactClass": CYCLIC_REBAKE,
            "artifactHistory": state["history"],
            **skeleton_identity,
        },
        "ranking": {
            "payload": {
                "finalOutputValidation": {
                    "artifactClassGate": {
                        "passed": True,
                        "artifactClass": CYCLIC_REBAKE,
                    },
                    "renderEvidence": {
                        "skeletonIdentity": skeleton_identity,
                        "reviewWindow": review_window,
                    },
                }
            }
        },
    }
    manifest_path = selected_dir / "selection_manifest.json"
    manifest_path.write_text(
        json.dumps({"selectedResults": [entry], "selectionStatus": "selected"}),
        encoding="utf-8",
    )
    return {
        "workspace": workspace,
        "selected_dir": selected_dir,
        "skeleton_path": skeleton_path,
        "entry": entry,
        "manifest_path": manifest_path,
    }


@pytest.fixture
def package_metrics(monkeypatch):
    monkeypatch.setattr(
        bake,
        "video_visual_jump_metrics",
        lambda _path: {"passed": True, "visualJumpCount": 0},
    )
    monkeypatch.setattr(
        bake,
        "review_video_render_quality_metrics",
        lambda _path: {"passed": True},
    )
    monkeypatch.setattr(
        bake,
        "selected_skeleton_audit_metrics",
        lambda *_args, **_kwargs: {"passed": True, "severeLoopMismatch": False},
    )
    monkeypatch.setattr(
        bake,
        "selected_preview_html_link_metrics",
        lambda _path: {"passed": True},
    )


def _retained_parent_path(workspace: Path, parent: dict) -> Path:
    return bake.retained_full_clip_bake_payload_path(
        workspace,
        baked_payload_identity(parent),
    )


def test_manifest_audit_loads_retained_parent_from_selected_layout(
    tmp_path, package_metrics
):
    parent, child, state = _package_payload()
    package = _write_package(tmp_path, child=child, state=state)
    bake.retain_full_clip_bake_payload(package["workspace"], parent)

    report = bake.audit_selected_output_manifest(package["manifest_path"])

    assert report["passed"] is True
    option = report["options"][0]
    assert option["artifactPackageState"]["passed"] is True
    assert option["artifactPackageState"]["retainedSourceParentError"] is None


def test_manifest_audit_loads_retained_parent_from_root_manifest(
    tmp_path, package_metrics
):
    parent, child, state = _package_payload()
    package = _write_package(
        tmp_path / "root", child=child, state=state, selected_subdir=""
    )
    bake.retain_full_clip_bake_payload(package["workspace"], parent)

    assert package["manifest_path"].parent == package["workspace"]
    report = bake.audit_selected_output_manifest(package["manifest_path"])

    assert report["passed"] is True


def test_manifest_audit_rejects_malformed_retained_parent(
    tmp_path, package_metrics
):
    parent, child, state = _package_payload()
    package = _write_package(tmp_path, child=child, state=state)
    retained_path = _retained_parent_path(package["workspace"], parent)
    retained_path.parent.mkdir(parents=True)
    retained_path.write_text("{not-json", encoding="utf-8")

    report = bake.audit_selected_output_manifest(package["manifest_path"])

    assert report["passed"] is False
    package_state = report["options"][0]["artifactPackageState"]
    assert "retained_source_parent_payload_invalid" in package_state["rejectionReasons"]
    assert "unreadable" in package_state["retainedSourceParentError"]


def test_manifest_audit_rejects_retained_parent_content_conflict(
    tmp_path, package_metrics
):
    parent, child, state = _package_payload()
    package = _write_package(tmp_path, child=child, state=state)
    retained_path = _retained_parent_path(package["workspace"], parent)
    retained_path.parent.mkdir(parents=True)
    conflicting = copy.deepcopy(parent)
    conflicting["frames"][4]["joints"]["pelvis"][0] += 0.5
    retained_path.write_text(json.dumps(conflicting), encoding="utf-8")

    report = bake.audit_selected_output_manifest(package["manifest_path"])

    assert report["passed"] is False
    package_state = report["options"][0]["artifactPackageState"]
    assert "retained_source_parent_payload_invalid" in package_state["rejectionReasons"]
    assert "conflicts" in package_state["retainedSourceParentError"]


def test_manifest_audit_rejects_state_contradicting_retained_parent(
    tmp_path, package_metrics
):
    parent = _parent_payload()
    local_interval = _interval(5, 8)
    # The child clock and its recorded source interval agree with each other,
    # but the source interval does not map back to the retained parent's frames.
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
    state = _cyclic_state(
        {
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
    )
    # Without the retained parent the forged state is self-consistent.
    validate_artifact_state(state, movement_payload=child)

    package = _write_package(tmp_path, child=child, state=state)
    bake.retain_full_clip_bake_payload(package["workspace"], parent)

    report = bake.audit_selected_output_manifest(package["manifest_path"])

    assert report["passed"] is False
    package_state = report["options"][0]["artifactPackageState"]
    assert "selected_artifact_state_invalid" in package_state["rejectionReasons"]
    assert "source interval does not match its parent" in package_state[
        "artifactStateError"
    ]
    assert package_state["retainedSourceParentError"] is None


def test_manifest_audit_preserves_legacy_parent_absence(
    tmp_path, package_metrics
):
    parent, child, state = _package_payload()
    package = _write_package(tmp_path, child=child, state=state)
    assert not _retained_parent_path(package["workspace"], parent).exists()

    report = bake.audit_selected_output_manifest(package["manifest_path"])

    assert report["passed"] is True
    assert (
        "retained_source_parent_payload_invalid"
        not in report["options"][0]["artifactPackageState"]["rejectionReasons"]
    )


def test_audit_package_state_only_loads_parent_when_workspace_is_supplied(
    tmp_path,
):
    parent, child, state = _package_payload()
    package = _write_package(tmp_path, child=child, state=state)
    retained_path = _retained_parent_path(package["workspace"], parent)
    retained_path.parent.mkdir(parents=True)
    retained_path.write_text("{not-json", encoding="utf-8")

    legacy_report = bake.audit_artifact_package_state(
        package["entry"],
        skeleton_path=package["skeleton_path"],
    )
    workspace_report = bake.audit_artifact_package_state(
        package["entry"],
        skeleton_path=package["skeleton_path"],
        candidate_workspace=package["workspace"],
    )

    assert legacy_report["passed"] is True
    assert legacy_report["retainedSourceParentError"] is None
    assert workspace_report["passed"] is False
    assert (
        "retained_source_parent_payload_invalid"
        in workspace_report["rejectionReasons"]
    )


def test_selected_output_candidate_workspace_derivation(tmp_path):
    workspace = tmp_path / "candidate"

    assert bake.selected_output_candidate_workspace(workspace) == workspace
    assert (
        bake.selected_output_candidate_workspace(workspace / "selected")
        == workspace
    )
    assert (
        bake.selected_output_candidate_workspace(workspace / "manual-review")
        == workspace
    )
