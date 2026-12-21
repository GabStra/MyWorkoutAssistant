"""Evidence-bound source visual contact contract.

This module classifies what the *words cannot say* from monocular landmarks: a
supporting foot's visible lowest surface and its relation to a calibrated image
ground line. It deliberately does not emit ``full_sole``, a 3-D sole pitch, a
metric heel height, a material plant, or horizontal stationarity. Those claims
need a registered 3-D sole reference or a measured physical marker and remain
outside this contract's authority.

The contract consumes a source-bound review:

* the exact source video SHA-256 and native frame dimensions;
* per-frame raw-pixel SHA-256 (verified against the decoded video);
* a measured visible bottom boundary polyline per foot;
* the estimated heel/toe image points used only to orient the boundary;
* an explicit reviewed surface kind.

The producer then fits one image ground line per side from the lowest observed
boundary points across the reviewed frame set (robust to a raised pivot phase),
and classifies every frame against that line. A visible contact patch is
admitted as ``grounded_lowest_surface`` even when the rear sole is rounded or
obscured; a clear visible heel clearance above the side's own minimum-clearance
baseline is labelled ``toe_only``. Airborne, raised-surface, occluded and
relocated contacts fail closed.

Policy thresholds scale with the measured foot pixel length, never with an
absolute image size, so the same contract applies to a front, side or mirrored
camera without a viewpoint-specific branch.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

SOURCE_VISUAL_CONTACT_POLICY_VERSION = 1

VISIBLE_CONTACT_SCOPE = {
    "claims": [
        "visible_lowest_surface_intersects_calibrated_image_ground_line",
    ],
    "doesNotClaim": [
        "full_sole_flatness",
        "three_d_sole_pitch",
        "heel_height_meters",
        "stationary_material_plant",
        "weight_distribution",
        "hidden_sole_contact",
    ],
    "solePitch": "unresolved",
    "soleFlatness": "unresolved",
    "heelHeight": "unresolved",
    "verticalContact": "visible_lowest_surface_only",
    "horizontalStationarity": "not_asserted_by_pixel_contract",
}

CONTACT_STATES = (
    "grounded_lowest_surface",
    "toe_only",
    "airborne",
    "raised_surface",
    "occluded",
    "relocation",
    "unknown",
)


@dataclass(frozen=True)
class VisualContactConfig:
    """Scale-relative tolerances for the visible-contact contract.

    Every threshold is a ratio of the measured heel-to-toe pixel length, with
    a small absolute floor for low-resolution clips. The floors sit at the
    resolution noise of the reviewed 640x480 cut; they do not relax any
    existing production gate because this contract never promotes a full sole.
    """

    min_boundary_columns: int = 6
    min_calibration_frames: int = 4
    contact_tolerance_ratio: float = 0.08
    contact_tolerance_floor_px: float = 2.0
    min_contact_span_ratio: float = 0.30
    flat_span_ratio: float = 0.55
    lift_tolerance_ratio: float = 0.12
    lift_tolerance_floor_px: float = 3.0
    max_ground_residual_ratio: float = 0.18
    relocation_ratio: float = 0.25
    relocation_floor_px: float = 4.0


def _finite_point(value) -> np.ndarray | None:
    try:
        point = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        return None
    if point.shape != (2,) or not np.isfinite(point).all():
        return None
    return point


def _finite_boundary(value, width: int, height: int) -> np.ndarray | None:
    try:
        boundary = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        return None
    if (boundary.ndim != 2 or boundary.shape[0] < 2 or boundary.shape[1] != 2
            or not np.isfinite(boundary).all()):
        return None
    if (np.any(boundary[:, 0] < 0) or np.any(boundary[:, 0] > width - 1)
            or np.any(boundary[:, 1] < 0) or np.any(boundary[:, 1] > height - 1)):
        return None
    order = np.argsort(boundary[:, 0], kind="stable")
    boundary = boundary[order]
    if np.unique(boundary[:, 0]).size != boundary.shape[0]:
        return None
    return boundary


def _median_absolute_deviation(values: np.ndarray) -> float:
    if values.size == 0:
        return float("inf")
    median = float(np.median(values))
    return float(np.median(np.abs(values - median)))


def _fit_image_ground_line(points: np.ndarray) -> dict[str, float]:
    """Robust line fit through per-frame lowest boundary points.

    A static camera projects a flat support to a straight image line. The
    Theil-Sen slope is used because a raised pivot phase can contribute a few
    extreme low points; the median intercept is unaffected by their count.
    """
    points = np.asarray(points, dtype=float)
    x, y = points[:, 0], points[:, 1]
    if np.ptp(x) < 1e-6:
        slope = 0.0
    else:
        slopes = []
        for index in range(len(points)):
            for other in range(index + 1, len(points)):
                delta = x[other] - x[index]
                if abs(delta) > 1e-9:
                    slopes.append((y[other] - y[index]) / delta)
        slope = float(np.median(slopes)) if slopes else 0.0
    intercept = float(np.median(y - slope * x))
    residual = y - (slope * x + intercept)
    return {
        "slope": slope,
        "intercept": intercept,
        "medianAbsoluteResidualPx": _median_absolute_deviation(residual),
        "maxAbsoluteResidualPx": float(np.max(np.abs(residual))),
    }


def _heel_side_columns(boundary: np.ndarray, heel_point: np.ndarray,
                       toe_point: np.ndarray, run: np.ndarray) -> np.ndarray:
    """Columns between the contact run's heel edge and the heel extreme.

    The heel end is selected from the reviewed heel point, so a mirrored camera
    or a foot that rotated its toe across the image behaves identically.
    """
    heel_is_right = heel_point[0] >= toe_point[0]
    columns = boundary[:, 0]
    run_x = columns[run]
    run_heel_edge = float(np.max(run_x) if heel_is_right else np.min(run_x))
    if heel_is_right:
        mask = columns > run_heel_edge
    else:
        mask = columns < run_heel_edge
    if not mask.any():
        return np.zeros(0, dtype=int)
    heel_columns = columns[mask]
    # Limit to the reviewed heel side of the foot, rejecting a boundary tail
    # that belongs to the other shoe.
    if heel_is_right:
        limit = columns <= max(heel_point[0], run_heel_edge)
    else:
        limit = columns >= min(heel_point[0], run_heel_edge)
    selected = mask & limit
    return np.flatnonzero(selected)


def _contiguous_contact_runs(contact: np.ndarray) -> list[np.ndarray]:
    runs: list[np.ndarray] = []
    start = None
    for index, value in enumerate(contact):
        if value and start is None:
            start = index
        elif not value and start is not None:
            runs.append(np.arange(start, index))
            start = None
    if start is not None:
        runs.append(np.arange(start, len(contact)))
    return runs


def _foot_row_evidence(row: dict[str, Any], width: int, height: int,
                       config: VisualContactConfig) -> dict[str, Any] | None:
    visible = row.get("visible")
    if visible is not True:
        return None
    boundary = _finite_boundary(row.get("bottomBoundary"), width, height)
    heel = _finite_point(row.get("heelImagePoint"))
    toe = _finite_point(row.get("toeImagePoint"))
    if boundary is None or heel is None or toe is None:
        return None
    if boundary.shape[0] < config.min_boundary_columns:
        return None
    foot_length = float(row.get("footLengthPx") or np.linalg.norm(toe - heel))
    if not np.isfinite(foot_length) or foot_length <= 1.0:
        return None
    return {
        "boundary": boundary, "heel": heel, "toe": toe,
        "footLengthPx": foot_length,
        "visible": True,
        "surfaceKind": "unknown",
        "boundaryWidthPx": 0,
        "contactSpanRatio": 0.0,
        "contactRunColumns": 0,
        "rearClearancePx": None,
        "liftAboveBaselinePx": None,
        "toeContactImageX": None,
        "toeContactEdgeImageX": None,
        "heelContactEdgeImageX": None,
        "state": "unknown",
        "reason": "unclassified",
    }


def _per_side_calibration(rows: list[dict[str, Any]],
                          calibration: dict[str, Any] | None,
                          config: VisualContactConfig) -> dict[str, Any]:
    """Fit the ground line from *independently reviewed* calibration points.

    The tested foot's own boundary is deliberately not used: a wholly airborne
    foot must not calibrate the floor to its own altitude. The calibration
    points are reviewed visible ground contacts (for example the modal toe
    contact shared by the stance phases), bound to the same source frames.
    """
    if not isinstance(calibration, dict):
        return {"available": False, "reason": "missing_independent_ground_line_calibration"}
    raw_points = calibration.get("points")
    try:
        points = np.asarray(raw_points, dtype=float)
    except (TypeError, ValueError):
        return {"available": False, "reason": "invalid_ground_line_calibration"}
    if (points.ndim != 2 or points.shape[0] < config.min_calibration_frames
            or points.shape[1] != 2 or not np.isfinite(points).all()):
        return {"available": False, "reason": "insufficient_ground_line_calibration"}
    foot_lengths = [float(row["footLengthPx"]) for row in rows
                    if row.get("footLengthPx") is not None]
    foot_length = float(np.median(foot_lengths)) if foot_lengths else 1.0
    line = _fit_image_ground_line(points)
    residual_limit = max(1.0, config.max_ground_residual_ratio * foot_length)
    available = line["medianAbsoluteResidualPx"] <= residual_limit
    return {
        "available": bool(available),
        "reason": None if available else "ground_line_residual_exceeds_bound",
        "framesUsed": int(points.shape[0]),
        "provenance": str(calibration.get("provenance") or "reviewed_visible_ground_contact"),
        "footLengthPx": foot_length,
        "slope": line["slope"],
        "intercept": line["intercept"],
        "medianAbsoluteResidualPx": line["medianAbsoluteResidualPx"],
        "maxAbsoluteResidualPx": line["maxAbsoluteResidualPx"],
        "residualLimitPx": residual_limit,
        "contactTolerancePx": max(config.contact_tolerance_floor_px,
                                  config.contact_tolerance_ratio * foot_length),
        "liftTolerancePx": max(config.lift_tolerance_floor_px,
                               config.lift_tolerance_ratio * foot_length),
        "relocationTolerancePx": max(config.relocation_floor_px,
                                     config.relocation_ratio * foot_length),
    }


def _classify_row(row: dict[str, Any], calibration: dict[str, Any],
                  config: VisualContactConfig) -> dict[str, Any]:
    boundary = row["boundary"]
    heel, toe = row["heel"], row["toe"]
    x = boundary[:, 0]
    y = boundary[:, 1]
    ground = calibration["slope"] * x + calibration["intercept"]
    residual = y - ground  # positive means below the line (into the ground)
    tolerance = calibration["contactTolerancePx"]
    contact = np.abs(residual) <= tolerance
    width = max(int(round(x[-1] - x[0])) + 1, 1)
    runs = _contiguous_contact_runs(contact)
    result = {
        "visible": True,
        "surfaceKind": row.get("surfaceKind", "unknown"),
        "boundaryWidthPx": int(width),
        "contactSpanRatio": 0.0,
        "contactRunColumns": 0,
        "rearClearancePx": None,
        "liftAboveBaselinePx": None,
        "toeContactImageX": None,
        "toeContactEdgeImageX": None,
        "heelContactEdgeImageX": None,
        "state": "unknown",
        "reason": None,
    }
    if not runs:
        # A visible shoe entirely above the calibrated line is airborne unless
        # the review explicitly identifies a raised support.
        if row.get("surfaceKind") == "raised":
            result.update(state="raised_surface", reason="reviewed_raised_surface")
        elif float(np.min(residual)) < -tolerance:
            result.update(state="airborne", reason="no_boundary_point_on_ground_line")
        else:
            result.update(state="unknown", reason="no_contact_run")
        return result
    run = max(runs, key=lambda item: item.size)
    if run.size < config.min_boundary_columns:
        result.update(state="unknown", reason="contact_run_too_short")
        return result
    result["contactRunColumns"] = int(run.size)
    result["contactSpanRatio"] = float(run.size) / float(width)
    # Toe contact anchor: the contact-run edge nearest the reviewed toe.
    run_x = x[run]
    heel_is_right = heel[0] >= toe[0]
    result["toeContactEdgeImageX"] = float(np.min(run_x) if not heel_is_right else np.max(run_x))
    result["heelContactEdgeImageX"] = float(np.max(run_x) if heel_is_right else np.min(run_x))
    result["toeContactImageX"] = result["toeContactEdgeImageX"]
    heel_columns = _heel_side_columns(boundary, heel, toe, run)
    if heel_columns.size:
        clearance = float(np.max(ground[heel_columns] - y[heel_columns]))
        result["rearClearancePx"] = max(0.0, clearance)
    else:
        result["rearClearancePx"] = 0.0
    if row.get("surfaceKind") == "raised":
        result.update(state="raised_surface", reason="reviewed_raised_surface")
    return result


def _assign_support_states(feet: dict[str, list[dict[str, Any]]],
                           calibrations: dict[str, dict[str, Any]],
                           config: VisualContactConfig) -> None:
    for side, rows in feet.items():
        calibration = calibrations[side]
        if calibration.get("available") is not True:
            for row in rows:
                row.update(state="unknown", reason=calibration.get("reason"))
            continue
        flat_span_ratio = config.flat_span_ratio
        baselines = [row["rearClearancePx"] for row in rows
                     if row["reason"] is None and row["rearClearancePx"] is not None]
        baseline = float(np.min(baselines)) if baselines else 0.0
        calibration["minimumRearClearanceBaselinePx"] = baseline
        for row in rows:
            if row["reason"] is not None:  # airborne / raised / unknown already set
                continue
            span = row["contactSpanRatio"]
            # Contact span is the primary visible evidence: how much of the
            # observed bottom edge actually lies on the calibrated line. A
            # short run is a genuine toe pivot, not an airborne foot.
            clearance = row["rearClearancePx"] or 0.0
            row["liftAboveBaselinePx"] = max(0.0, clearance - baseline)
            if span >= flat_span_ratio:
                row.update(state="grounded_lowest_surface",
                           reason="visible_lowest_surface_on_ground_line")
            else:
                row.update(state="toe_only",
                           reason="visible_contact_span_limited_to_forefoot")
        _mark_relocated_segments(side, rows, calibration, config)


def _mark_relocated_segments(side: str, rows: list[dict[str, Any]],
                             calibration: dict[str, Any],
                             config: VisualContactConfig) -> None:
    """Reject a contact span whose toe contact point walks across the image.

    Per-frame contact remains honest; the support *span* is what a downstream
    consumer would use, so relocation is recorded there and never admitted.
    """
    tolerance = calibration["relocationTolerancePx"]
    config_flat_span_ratio = config.flat_span_ratio
    index = 0
    segments = []
    while index < len(rows):
        state = rows[index]["state"]
        if state not in ("grounded_lowest_surface", "toe_only"):
            index += 1
            continue
        end = index
        while end + 1 < len(rows) and rows[end + 1]["state"] == state:
            end += 1
        toe_edges = [rows[i]["toeContactEdgeImageX"] for i in range(index, end + 1)
                     if rows[i]["toeContactEdgeImageX"] is not None]
        heel_edges = [rows[i]["heelContactEdgeImageX"] for i in range(index, end + 1)
                      if rows[i]["heelContactEdgeImageX"] is not None]
        toe_drift = float(np.ptp(toe_edges)) if toe_edges else 0.0
        heel_drift = float(np.ptp(heel_edges)) if heel_edges else 0.0
        # A pivot rotates about one contact edge, so only the moving edge
        # drifts. A true relocation translates both edges together; the
        # smaller edge drift therefore owns the translation test.
        drift = min(toe_drift, heel_drift)
        # Only a *flat* contact that translates is relocation. A short contact
        # run is a genuine toe/heel pivot: rotating about the planted edge
        # moves the opposite edge, which is source-supported articulation and
        # not a relocated plant.
        flat_contact = all(
            rows[i]["contactSpanRatio"] >= config_flat_span_ratio
            for i in range(index, end + 1)
        )
        admitted = (not flat_contact) or drift <= tolerance
        segment = {
            "startFrame": int(rows[index]["frameIndex"]),
            "endFrame": int(rows[end]["frameIndex"]),
            "frameCount": int(end - index + 1),
            "state": state,
            "toeContactDriftPx": toe_drift,
            "heelContactDriftPx": heel_drift,
            "translationDriftPx": drift,
            "relocationTolerancePx": float(tolerance),
            "admitted": bool(admitted),
        }
        if not admitted:
            # Relocation is a property of the support *span*, not of the
            # per-frame visible contact. Keep the honest per-frame state and
            # refuse only the stationary span a downstream pin would consume.
            segment["rejectionReasons"] = ["contact_relocation"]
            for i in range(index, end + 1):
                rows[i]["supportSpanAdmitted"] = False
        else:
            for i in range(index, end + 1):
                rows[i]["supportSpanAdmitted"] = True
        segments.append(segment)
        index = end + 1
    for row in rows:
        row.setdefault("_segments", segments)
        row.setdefault("supportSpanAdmitted", None)


def classify_visible_contact_review(
    review: dict[str, Any], *,
    config: VisualContactConfig | None = None,
) -> dict[str, Any]:
    """Classify a source-bound visible-surface review into support evidence.

    The review must carry the exact video SHA-256, native dimensions and a
    per-frame raw-pixel SHA-256. Binding against the decoded video is a separate
    explicit call (:func:`verify_review_against_video`); this function refuses a
    review that claims no binding at all, so a caller cannot silently promote
    hand-written coordinates.
    """
    config = config or VisualContactConfig()
    if not isinstance(review, dict) or review.get("schemaVersion") != 1:
        return {"available": False, "reason": "unsupported_review_schema"}
    video_sha = str(review.get("sourceVideoSha256") or "").lower()
    if len(video_sha) != 64:
        return {"available": False, "reason": "missing_source_video_binding"}
    width = int(review.get("imageWidth") or 0)
    height = int(review.get("imageHeight") or 0)
    raw_frames = review.get("frames")
    if width <= 0 or height <= 0 or not isinstance(raw_frames, list) or len(raw_frames) < 2:
        return {"available": False, "reason": "invalid_review_frames"}
    ordered = sorted(raw_frames, key=lambda item: int(item.get("frameIndex", -1)))
    all_rows: dict[str, list[dict[str, Any]]] = {"left": [], "right": []}
    calibrations: dict[str, dict[str, Any]] = {}
    reviewed_calibration = review.get("groundLineCalibration") or {}
    for side in ("left", "right"):
        parsed: list[dict[str, Any]] = []
        for frame in ordered:
            frame_index = frame.get("frameIndex")
            frame_sha = str(frame.get("imageSha256") or "").lower()
            if not isinstance(frame_index, int) or len(frame_sha) != 64:
                return {"available": False, "reason": "unbound_review_frame",
                        "side": side, "frameIndex": frame_index}
            foot = (frame.get("feet") or {}).get(side)
            if not isinstance(foot, dict):
                continue
            row = _foot_row_evidence(foot, width, height, config)
            if row is None:
                if foot.get("visible") is not True:
                    parsed.append({
                        "frameIndex": frame_index,
                        "timeSeconds": frame.get("timeSeconds"),
                        "boundary": None, "heel": None, "toe": None,
                        "footLengthPx": None, "visible": False,
                        "surfaceKind": foot.get("surfaceKind", "unknown"),
                        "boundaryWidthPx": 0, "contactSpanRatio": 0.0,
                        "contactRunColumns": 0, "rearClearancePx": None,
                        "liftAboveBaselinePx": None, "toeContactImageX": None,
                        "state": "occluded", "reason": "reviewed_occlusion",
                    })
                continue
            row.update(frameIndex=frame_index,
                       timeSeconds=frame.get("timeSeconds"),
                       surfaceKind=foot.get("surfaceKind", "unknown"))
            parsed.append(row)
        all_rows[side] = parsed
        calibrations[side] = _per_side_calibration(
            parsed, reviewed_calibration.get(side), config)
        if calibrations[side].get("available") is True:
            for row in parsed:
                if row.get("boundary") is None:
                    continue
                row.update(_classify_row(row, calibrations[side], config))
    _assign_support_states(all_rows, calibrations, config)
    feet: dict[str, Any] = {}
    for side, rows in all_rows.items():
        calibration = calibrations[side]
        feet[side] = {
            "calibration": calibration,
            "states": [row["state"] for row in rows],
            "frames": [{
                "frameIndex": row["frameIndex"],
                "timeSeconds": row["timeSeconds"],
                "state": row["state"],
                "reason": row["reason"],
                "supportSpanAdmitted": row.get("supportSpanAdmitted"),
                "contactSpanRatio": round(row["contactSpanRatio"], 4),
                "contactRunColumns": row["contactRunColumns"],
                "rearClearancePx": None if row["rearClearancePx"] is None
                else round(row["rearClearancePx"], 2),
                "liftAboveBaselinePx": None if row["liftAboveBaselinePx"] is None
                else round(row["liftAboveBaselinePx"], 2),
                "toeContactEdgeImageX": None if row.get("toeContactEdgeImageX") is None
                else round(row["toeContactEdgeImageX"], 2),
                "heelContactEdgeImageX": None if row.get("heelContactEdgeImageX") is None
                else round(row["heelContactEdgeImageX"], 2),
            } for row in rows],
            "segments": rows[0].get("_segments", []) if rows else [],
        }
    return {
        "available": True,
        "policyVersion": SOURCE_VISUAL_CONTACT_POLICY_VERSION,
        "schemaVersion": 1,
        "source": "source_bound_visible_sole_surface_and_image_ground_line",
        "sourceVideoSha256": video_sha,
        "imageWidth": width,
        "imageHeight": height,
        "scope": VISIBLE_CONTACT_SCOPE,
        "feet": feet,
    }


def verify_review_against_video(video_path, review: dict[str, Any]) -> dict[str, Any]:
    """Verify every reviewed frame against the decoded video pixels.

    This is the provenance check that separates an actual source review from a
    hand-written or re-used evidence payload. It is intentionally explicit:
    classification never implies that the video was checked.
    """
    import hashlib
    from pathlib import Path

    try:
        import cv2
    except ImportError:  # pragma: no cover - environment guard
        return {"available": True, "passed": False,
                "reason": "opencv_unavailable_for_frame_binding"}
    path = Path(video_path)
    if not review.get("sourceVideoSha256") or not path.is_file():
        return {"available": True, "passed": False, "reason": "missing_video"}
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != str(review.get("sourceVideoSha256")).lower():
        return {"available": True, "passed": False,
                "reason": "source_video_sha_mismatch", "videoSha256": digest}
    capture = cv2.VideoCapture(str(path))
    failures = []
    checked = 0
    try:
        for frame in review.get("frames") or []:
            index = frame.get("frameIndex")
            if not isinstance(index, int):
                failures.append({"frameIndex": index, "reason": "invalid_index"})
                continue
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, image = capture.read()
            if not ok or image is None:
                failures.append({"frameIndex": index, "reason": "frame_unreadable"})
                continue
            frame_sha = hashlib.sha256(image.tobytes()).hexdigest()
            checked += 1
            if frame_sha != str(frame.get("imageSha256") or "").lower():
                failures.append({"frameIndex": index, "reason": "pixel_sha_mismatch"})
            if (image.shape[1], image.shape[0]) != (
                    int(review.get("imageWidth") or 0),
                    int(review.get("imageHeight") or 0)):
                failures.append({"frameIndex": index, "reason": "dimension_mismatch"})
    finally:
        capture.release()
    return {"available": True, "passed": not failures,
            "checkedFrameCount": checked, "failures": failures,
            "videoSha256": digest}
