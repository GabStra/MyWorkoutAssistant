"""Source-first body contact review, independent of reconstruction availability.

Visible image patches are not complete world footprints. This adapter retains
them without inventing depth, camera calibration, or material stationarity.
"""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path

import numpy as np

from exercise_motion_pkg.body_surface_evidence import _source_frame_png, review_body_surface_contact_samples
from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock
from exercise_motion_pkg.video_utils import read_basic_video_metadata


def source_surface_stage_evidence(bound_reviews, video, pose_reference):
    """Adapt retained reviews to the production source-stage envelope.

    Reopen receipts before assigning observed status. This admits reconstruction
    only; it supplies neither geometry nor material stationarity.
    """
    from exercise_motion_pkg.body_surface_evidence import verify_body_surface_contact_evidence

    video = Path(video).resolve()
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    rows = []
    for review in bound_reviews:
        record = review["record"]
        verified = verify_body_surface_contact_evidence(
            record, video, pose_reference,
            review_receipt_path=review["receiptPath"],
            review_receipt_sha256=review["receiptSha256"])
        coverage = verified.get("coverage") or {}
        samples = verified.get("samples") or []
        complete = (
            coverage.get("allCanonicalPoseFramesObserved") is True
            and len(samples) == coverage.get("canonicalPoseFrameCount")
            and all(row.get("contactState") != "unknown"
                    and row.get("visible") is True for row in samples)
        )
        rows.append({
            **review, "contactId": record["contactId"],
            "status": "observed" if complete else "unresolved",
            "coverage": coverage,
        })
    return {
        "sourceVideoSha256": digest,
        "bodySurfaceContactEvidence": {
            "sourceVideoSha256": digest,
            "status": ("observed" if rows and all(
                row["status"] == "observed" for row in rows) else "insufficient_evidence"),
            "reviews": rows, "sourceApproval": False, "geometryApproval": False,
        },
    }


def build_source_surface_review(video, clock_path, *, body_region, surface_id,
                                samples, review_identity, limitations):
    """Bind explicit visual judgments and pixel polygons to reopened exposures.

    Call only after reviewing these frames. Confidence is a reviewer's qualitative
    judgment, not a detector probability. No unreviewed interval is authorized.
    """
    video, clock_path = Path(video).resolve(), Path(clock_path).resolve()
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=video)
    metadata = read_basic_video_metadata(video)
    if not samples or not review_identity or not limitations:
        raise ValueError("review requires samples, identity and explicit limitations")
    rows = []
    seen = set()
    with tempfile.TemporaryDirectory(prefix="source-surface-review-") as directory:
        for sample in samples:
            index = sample["sourceFrameIndex"]
            if (isinstance(index, bool) or not isinstance(index, int)
                    or not 0 <= index < len(clock["frames"]) or index in seen):
                raise ValueError("review frame must be unique and inside the verified clock")
            seen.add(index)
            choice = sample["contactState"]
            if choice not in {"direct_contact", "no_contact", "unknown"}:
                raise ValueError("invalid contact state")
            if sample["confidence"] not in {"low", "moderate", "high"} or not sample["basis"]:
                raise ValueError("review needs confidence and visible basis")
            polygon = np.asarray(sample["visibleSurfacePolygonPixels"], dtype=float)
            if (polygon.ndim != 2 or polygon.shape[1] != 2 or len(polygon) < 3
                    or not np.isfinite(polygon).all()
                    or (polygon < 0).any()
                    or (polygon > [metadata.width, metadata.height]).any()):
                raise ValueError("invalid visible surface polygon")
            edges = np.roll(polygon, -1, axis=0) - polygon
            following = np.roll(edges, -1, axis=0)
            cross = edges[:, 0] * following[:, 1] - edges[:, 1] * following[:, 0]
            if not (np.all(cross > 0) or np.all(cross < 0)):
                raise ValueError("visible surface polygon must be strictly convex")
            uncertainty = float(sample["uncertaintyPixels"])
            if not np.isfinite(uncertainty) or uncertainty < 0:
                raise ValueError("pixel uncertainty must be finite and nonnegative")
            image_sha = _source_frame_png(video, index, Path(directory) / "frame.png")
            rows.append({
                "sourceFrameIndex": index, "sourceTimeSec": index / clock["outputFps"],
                "sourceFps": clock["outputFps"], "imageSha256": image_sha,
                "contactState": choice, "confidence": sample["confidence"],
                "basis": sample["basis"], "phase": sample["phase"],
                "sourceImageRegion": {
                    "polygonNormalizedXY": (polygon / [metadata.width, metadata.height]).tolist(),
                    "uncertaintyPixels": uncertainty,
                    "extent": "visible_surface_subset_not_full_footprint",
                },
            })
    return {
        "schemaVersion": 1, "sourceVideoSha256": clock["outputVideoSha256"],
        "sourceVideoPath": str(video), "sourceClock": "video_frame_zero_seconds",
        "sourceFrameClockReceiptPath": str(clock_path),
        "sourceFrameClockReceiptSha256": hashlib.sha256(clock_path.read_bytes()).hexdigest(),
        "bodyRegion": body_region, "surfaceId": surface_id,
        "reviewIdentity": review_identity, "samples": rows, "limitations": limitations,
        "cameraCalibration": None, "surfaceEstimate": None, "patchBinding": None,
        "contactMode": "unresolved", "geometryApproval": False,
        "intervalApproval": False,
    }


def bind_source_surface_review(review, record, video, pose_reference, *,
                             receipt_directory, **pose_receipt):
    """Replay already-reviewed exact exposures through the existing verifier.

    Missing pose/camera is not filled from a reconstruction. The caller must
    supply a genuine canonical pose receipt. Unsampled frames remain unknown.
    """
    video = Path(video).resolve()
    if hashlib.sha256(video.read_bytes()).hexdigest() != review["sourceVideoSha256"]:
        raise ValueError("source review belongs to different video bytes")
    if (record["bodyRegion"] != review["bodyRegion"]
            or any(row["surfaceId"] != review["surfaceId"]
                   for row in record["sourceEvidence"]["observations"])):
        raise ValueError("source review belongs to different body region or surface")
    by_frame = {row["sourceFrameIndex"]: row for row in review["samples"]}
    with tempfile.TemporaryDirectory(prefix="source-review-replay-") as directory:
        for index, row in by_frame.items():
            if _source_frame_png(video, index, Path(directory) / "frame.png") != row["imageSha256"]:
                raise ValueError("reviewed source image bytes changed")
    clock_path = Path(review["sourceFrameClockReceiptPath"])
    if (hashlib.sha256(clock_path.read_bytes()).hexdigest()
            != review["sourceFrameClockReceiptSha256"]
            or record["sourceEvidence"]["sourceFrameClockReceiptSha256"]
            != review["sourceFrameClockReceiptSha256"]):
        raise ValueError("review frame clock changed")
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=video)
    if len(by_frame) != len(review["samples"]):
        raise ValueError("duplicate reviewed exposure")
    for index, row in by_frame.items():
        if (row["sourceFps"] != clock["outputFps"]
                or row["sourceTimeSec"] != index / clock["outputFps"]):
            raise ValueError("review time differs from exact exposure")
    by_time = {f'{row["sourceTimeSec"]:.6f}': row for row in review["samples"]}

    def replay(**request):
        answers = {}
        panel_times = dict(re.findall(
            r"^([A-D]): exact source time ([0-9.]+)s\.$", request["prompt"], re.MULTILINE))
        for alias in request["response_schema"]["required"]:
            if alias not in panel_times:
                raise ValueError("review prompt has no exact exposure binding")
            row = by_time.get(panel_times[alias])
            state = row["contactState"] if row else "unknown"
            answers[alias] = "unresolved" if state == "unknown" else state
        return json.dumps(answers)

    # Bind the complete source-first receipt into cache identity. A changed
    # visual judgment must never reuse an older enum-response cache.
    digest = hashlib.sha256(json.dumps(
        review, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return review_body_surface_contact_samples(
        record, video, pose_reference, caption_images=replay,
        receipt_directory=receipt_directory,
        review_identity={**review["reviewIdentity"], "kind": "retained_direct_visual_review",
                         "sourceReviewSha256": digest},
        **pose_receipt,
    )
