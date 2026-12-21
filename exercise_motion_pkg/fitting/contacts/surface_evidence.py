"""Reopen and verify exact video, pose, clock and surface sample evidence."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import tempfile
from typing import Any


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _canonical_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _source_frame_png(video: Path, frame_index: int, output: Path) -> str:
    import cv2

    capture = cv2.VideoCapture(str(video))
    try:
        capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        ok, frame = capture.read()
    finally:
        capture.release()
    if not ok or frame is None or not cv2.imwrite(str(output), frame):
        raise ValueError("review frame cannot be decoded and written from selected video")
    return _sha256(output)


def _reopen_source_identity(
    record, video, source_pose_reference, *,
    source_pose_reference_path=None, source_pose_reference_sha256=None,
):
    from ...contracts.body_surface_contacts import normalize_body_surface_contact
    from ..anatomy.pose_reference import load_verified_source_pose_reference
    from ...contracts.source_pose_digest import _canonical_source_pose_sha256
    from ...infrastructure.verified_frame_clock import load_verified_source_frame_clock, source_frame_clock_path_for_video

    contact = normalize_body_surface_contact(record)
    video = Path(video).expanduser().resolve()
    video_sha = _sha256(video)
    source = contact["sourceEvidence"]
    if source["sourceVideoSha256"] != video_sha:
        raise ValueError("body surface contact belongs to different video bytes")
    if source_pose_reference_path is not None or source_pose_reference_sha256 is not None:
        if source_pose_reference_path is None or not source_pose_reference_sha256:
            raise ValueError("explicit canonical source pose receipt requires both path and SHA256")
        pose_path = Path(source_pose_reference_path).expanduser().resolve()
        if not pose_path.is_file() or _sha256(pose_path) != source_pose_reference_sha256:
            raise ValueError("explicit canonical source pose receipt SHA256 mismatch")
    else:
        # Legacy fixed-layout callers may still resolve the canonical receipt
        # relative to a workspace-root video. Nested materialized source cuts
        # must supply their exact phase-bound receipt explicitly.
        pose_path = video.parent.parent / "segment_detection" / "exact_source_pose_reference.json"
    verified_pose = load_verified_source_pose_reference(pose_path, video)
    if not isinstance(verified_pose, dict) or verified_pose.get("sourceVideoSha256") != video_sha:
        raise ValueError("canonical source pose receipt is missing or does not match video")
    pose_sha = _canonical_source_pose_sha256(verified_pose)
    supplied_pose = (source_pose_reference.get("pose")
                     if isinstance(source_pose_reference, dict)
                     and isinstance(source_pose_reference.get("pose"), dict)
                     else source_pose_reference)
    if (source["sourcePosePayloadSha256"] != pose_sha
            or not isinstance(source_pose_reference, dict)
            or source_pose_reference.get("sourceVideoSha256") != video_sha
            or _canonical_source_pose_sha256(supplied_pose) != pose_sha):
        raise ValueError("contact record or supplied pose differs from canonical source pose")
    clock_path = source_frame_clock_path_for_video(video)
    clock_sha = _sha256(clock_path)
    if source["sourceFrameClockReceiptSha256"] != clock_sha:
        raise ValueError("body surface contact belongs to different frame-clock receipt")
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=video)
    frames, clock_frames = verified_pose.get("frames") or [], clock.get("frames") or []
    fps = float(clock.get("outputFps", 0.0))
    if (not frames or len(clock_frames) != int(clock.get("outputFrameCount", -1))
            or not math.isfinite(fps) or fps <= 0.0 or clock.get("outputVideoSha256") != video_sha):
        raise ValueError("verified source pose or selected-video frame clock is incomplete")
    for row in source["observations"]:
        pi, fi = row["sourcePoseFrameIndex"], row["sourceFrameIndex"]
        if pi >= len(frames) or fi >= len(clock_frames):
            raise ValueError("body surface contact sample is outside verified source frames")
        source_time = float(row["sourceTimeSec"])
        pose_time = float(frames[pi].get("sourceTimeSec", float("nan")))
        if (not math.isfinite(source_time) or not math.isfinite(pose_time)
                or abs(float(row["sourceFps"]) - fps) > .02
                or clock_frames[fi].get("outputFrameIndex") != fi
                or abs(source_time - pose_time) > 1e-6
                or abs(source_time - fi / fps) > 1e-6):
            raise ValueError("body surface contact sample does not match exact source frame clock")
    return contact, video, video_sha, pose_sha, clock_sha, verified_pose, clock, fps


def verify_body_surface_contact_evidence(
    record: dict[str, Any], selected_video: str | Path,
    source_pose_reference: dict[str, Any], *,
    review_receipt_path: str | Path | None = None,
    review_receipt_sha256: str | None = None,
    source_pose_reference_path: str | Path | None = None,
    source_pose_reference_sha256: str | None = None,
) -> dict[str, Any]:
    """Reopen source and visual receipts; report samples without inferring intervals or geometry."""
    from ...contracts.body_surface_contacts import normalize_body_surface_contact

    contact, video, video_sha, pose_sha, clock_sha, pose, clock, fps = _reopen_source_identity(
        record, selected_video, source_pose_reference,
        source_pose_reference_path=source_pose_reference_path,
        source_pose_reference_sha256=source_pose_reference_sha256)
    source = contact["sourceEvidence"]
    if review_receipt_path is None or review_receipt_sha256 is None:
        raise ValueError("persisted body-surface contact review receipt is required")
    receipt_path = Path(review_receipt_path).expanduser().resolve()
    receipt_sha = _sha256(receipt_path)
    if receipt_sha != review_receipt_sha256:
        raise ValueError("body-surface review receipt bytes do not match expected SHA256")
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        raw_responses = receipt["rawResponses"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("persisted body-surface review receipt is malformed") from exc
    bindings = receipt.get("requestBinding")
    if not isinstance(bindings, dict) or not isinstance(raw_responses, dict):
        raise ValueError("body-surface review receipt is malformed")
    samples = bindings.get("samples")
    if (receipt.get("schemaVersion") != 1
            or receipt.get("reviewIdentity") != bindings.get("reviewIdentity")
            or not receipt.get("reviewIdentity")
            or receipt.get("promptPolicyVersion") != bindings.get("policyVersion")
            or bindings.get("contactId") != contact["contactId"]
            or bindings.get("bodyRegion") != contact["bodyRegion"]
            or bindings.get("contactMode") != contact["contactMode"]
            or bindings.get("sourceVideoSha256") != video_sha
            or bindings.get("sourcePosePayloadSha256") != pose_sha
            or bindings.get("sourceFrameClockReceiptSha256") != clock_sha
            or receipt.get("requestSha256") != _canonical_sha256(bindings)):
        raise ValueError("body-surface review receipt is not bound to this pre-call request")
    adjudicated_samples: dict[str, dict[str, Any]] = {}
    adjudication_ref = contact.get("visibilityAdjudication")
    if adjudication_ref is not None:
        adjudication_path = Path(adjudication_ref["receiptPath"]).expanduser().resolve()
        if (not adjudication_path.is_file()
                or _sha256(adjudication_path) != adjudication_ref["receiptSha256"]):
            raise ValueError("root visual visibility receipt bytes do not match expected SHA256")
        try:
            adjudication = json.loads(adjudication_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("root visual visibility receipt is malformed") from exc
        if (not isinstance(adjudication, dict)
                or adjudication.get("schemaVersion") != 1
                or adjudication.get("authority") != "ROOT_VISUAL_REVIEW"
                or adjudication.get("interfaceVisibility") not in {
                    "visible", "occluded_or_ambiguous"}
                or adjudication.get("effectiveVisibility")
                != adjudication.get("interfaceVisibility")
                or adjudication.get("sourceApproval") is not False
                or adjudication.get("contactId") != contact["contactId"]
                or adjudication.get("bodyRegion") != contact["bodyRegion"]
                or adjudication.get("contactMode") != contact["contactMode"]
                or adjudication.get("sourceVideoSha256") != video_sha
                or adjudication.get("sourcePosePayloadSha256") != pose_sha
                or adjudication.get("sourceFrameClockReceiptSha256") != clock_sha
                or adjudication.get("originalReviewReceiptSha256") != receipt_sha):
            raise ValueError("root visual visibility receipt is not bound to this source review")
        adjudication_rows = adjudication.get("samples")
        if not isinstance(adjudication_rows, list) or not adjudication_rows:
            raise ValueError("root visual visibility receipt has no adjudicated samples")
        for item in adjudication_rows:
            if not isinstance(item, dict):
                raise ValueError("root visual visibility sample is malformed")
            sample_id = item.get("sampleId")
            expected_effective_state = (
                "unknown" if adjudication.get("interfaceVisibility") != "visible"
                else ("unknown" if item.get("originalContactState") == "unknown"
                      else item.get("originalContactState"))
            )
            if (not isinstance(sample_id, str) or sample_id in adjudicated_samples
                    or item.get("effectiveContactState") != expected_effective_state):
                raise ValueError("root visual visibility sample decision is invalid")
            adjudicated_samples[sample_id] = item
        if adjudication.get("sampleIds") != list(adjudicated_samples):
            raise ValueError("root visual visibility sample inventory is inconsistent")
        atlas_rows = adjudication.get("atlases")
        if not isinstance(atlas_rows, list) or not atlas_rows:
            raise ValueError("root visual visibility receipt lacks reviewed atlas references")
        atlas_sample_ids: set[str] = set()
        for atlas_index, atlas in enumerate(atlas_rows):
            if (not isinstance(atlas, dict) or atlas.get("batchIndex") != atlas_index
                    or not isinstance(atlas.get("path"), str)
                    or not isinstance(atlas.get("sha256"), str)):
                raise ValueError("root visual visibility atlas reference is malformed")
            atlas_path = Path(atlas["path"]).expanduser().resolve()
            if not atlas_path.is_file() or _sha256(atlas_path) != atlas["sha256"]:
                raise ValueError("root visual visibility atlas bytes changed")
            atlas_samples = atlas.get("samples")
            expected_batch = samples[atlas_index * 4:(atlas_index + 1) * 4]
            if not isinstance(atlas_samples, list) or len(atlas_samples) != len(expected_batch):
                raise ValueError("root visual visibility atlas sample count is invalid")
            for panel_index, (panel, bound) in enumerate(zip(atlas_samples, expected_batch)):
                if (not isinstance(panel, dict)
                        or panel.get("alias") != chr(ord("A") + panel_index)
                        or panel.get("sampleId") != bound.get("sampleId")
                        or panel.get("imageSha256") != bound.get("imageSha256")
                        or panel.get("sourceFrameIndex") != bound.get("sourceFrameIndex")
                        or panel.get("sourcePoseFrameIndex") != bound.get("sourcePoseFrameIndex")
                        or panel.get("sourceTimeSec") != bound.get("sourceTimeSec")):
                    raise ValueError("root visual visibility atlas mapping differs from reviewed images")
                sample_id = panel["sampleId"]
                if sample_id in atlas_sample_ids:
                    raise ValueError("root visual visibility sample appears in multiple atlas panels")
                atlas_sample_ids.add(sample_id)
        if atlas_sample_ids != set(adjudicated_samples):
            raise ValueError("root visual visibility atlas sample set differs from adjudication")
    rows = source["observations"]
    if not isinstance(samples, list) or len(samples) != len(rows) or set(raw_responses) != {r["sampleId"] for r in rows}:
        raise ValueError("body-surface review receipt sample set differs from requested samples")
    result_rows = []
    for row, binding in zip(rows, samples):
        expected_binding = {key: row[key] for key in (
            "sampleId", "sourceTimeSec", "sourcePoseFrameIndex", "sourceFrameIndex",
            "sourceFps", "surfaceId")}
        if any(binding.get(key) != value for key, value in expected_binding.items()):
            raise ValueError("body-surface review receipt sample metadata mismatch")
        raw = raw_responses[row["sampleId"]]
        try:
            answer = json.loads(raw)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("raw contact review response is malformed") from exc
        if not isinstance(answer, dict) or set(answer) != {"choice"}:
            raise ValueError("raw contact review must contain only the code-owned choice field")
        choice = answer["choice"]
        if choice not in {"direct_contact", "no_contact", "unresolved"}:
            raise ValueError("raw contact review choice is outside the allowed enum")
        raw_state = "unknown" if choice == "unresolved" else choice
        derived_state = raw_state
        # Contact classification and interface visibility are separate
        # evidence dimensions. Only the source-bound root visual review can
        # establish visibility; contact labels alone never establish it.
        derived_visible = False
        adjudication_item = adjudicated_samples.get(row["sampleId"])
        if adjudication_item is not None:
            if (adjudication_item.get("sourceTimeSec") != row["sourceTimeSec"]
                    or adjudication_item.get("sourcePoseFrameIndex") != row["sourcePoseFrameIndex"]
                    or adjudication_item.get("sourceFrameIndex") != row["sourceFrameIndex"]
                    or adjudication_item.get("originalContactState") != derived_state):
                raise ValueError("root visual visibility sample differs from original model receipt")
            derived_visible = adjudication.get("interfaceVisibility") == "visible"
            if not derived_visible:
                derived_state = "unknown"
            else:
                derived_state = adjudication_item["effectiveContactState"]
        # The stored record keeps the enum-derived raw state. Root review
        # changes only the verified effective view; legacy visible=True is
        # tolerated as an untrusted claim, never as independent visibility.
        legacy_visible_claim = adjudication_item is None and row["visible"] is True
        if (row["contactState"] != raw_state
                or (row["visible"] is not False and not legacy_visible_claim)):
            raise ValueError("contact observation differs from code-derived raw review choice")
        expected_image_sha = binding.get("imageSha256")
        with tempfile.TemporaryDirectory(prefix="body-surface-verify-") as temp_dir:
            actual_image_sha = _source_frame_png(video, row["sourceFrameIndex"], Path(temp_dir) / "frame.png")
        if expected_image_sha != actual_image_sha:
            raise ValueError("reviewed full-frame PNG differs from exact selected-video frame")
        result_rows.append({
            "sampleId": row["sampleId"], "bodyRegion": dict(contact["bodyRegion"]),
            "contactMode": contact["contactMode"], "sourceTimeSec": row["sourceTimeSec"],
            "sourcePoseFrameIndex": row["sourcePoseFrameIndex"],
            "sourceFrameIndex": row["sourceFrameIndex"], "sourceFps": row["sourceFps"],
            "contactState": derived_state, "visible": derived_visible,
            "rawContactState": choice,
            "effectiveVisibility": (
                adjudication.get("interfaceVisibility")
                if adjudication_item is not None else "unknown"
            ),
            "surfaceId": row["surfaceId"],
        })
    observed = sorted({row["sourcePoseFrameIndex"] for row in result_rows})
    frame_count = len(pose.get("frames") or [])
    return {
        "status": "verified_samples", "contactId": contact["contactId"],
        "sourceVideoSha256": video_sha, "sourcePosePayloadSha256": pose_sha,
        "sourceFrameClockReceiptSha256": clock_sha, "reviewReceiptSha256": receipt_sha,
        "samples": result_rows,
        "coverage": {"domain": "canonical_source_pose_frames",
                     "canonicalPoseFrameCount": frame_count,
                     "observedPoseFrameCount": len(observed),
                     "unobservedPoseFrameCount": frame_count - len(observed),
                     "allCanonicalPoseFramesObserved": observed == list(range(frame_count)),
                     "intervalContactInferred": False, "xyzPinsCreated": False},
        "sourceApproval": False,
        "visibilityAdjudication": ({
            "authority": "ROOT_VISUAL_REVIEW",
            "interfaceVisibility": adjudication["interfaceVisibility"],
            "receiptSha256": contact["visibilityAdjudication"]["receiptSha256"],
            "sampleIds": list(adjudicated_samples),
        } if adjudicated_samples else None),
    }


__all__ = [
    "adjudicate_root_visual_interface_visibility",
    "review_body_surface_contact_samples",
    "verify_body_surface_contact_evidence",
]
