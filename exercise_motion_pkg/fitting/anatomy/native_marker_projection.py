"""Projected native heel-to-toe marker residual, independent of contact claims."""
from __future__ import annotations

import numpy as np

from exercise_motion_pkg.native_foot_geometry import _normalized_side, native_foot_marker_world


def _finite_rows(value, width, name):
    try:
        rows = np.asarray(value, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite (N, {width}) array") from exc
    if rows.ndim != 2 or rows.shape[1] != width or not np.isfinite(rows).all():
        raise ValueError(f"{name} must be a finite (N, {width}) array")
    return rows


def _finite_array(value, shape, name):
    try:
        array = np.asarray(value, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite {shape} array") from exc
    if array.shape != shape or not np.isfinite(array).all():
        raise ValueError(f"{name} must be a finite {shape} array")
    return array


def native_heel_toe_image_residual(ankles, balls, side_axes, native_geometry,
                                   projection, observed_vectors):
    """Compare projected native heel-to-toe markers with observed image vectors.

    The caller supplies the current FK side axes, so axial foot rotation stays
    observable even when the ankle and ball joint positions are unchanged.
    ``projection`` is the image projection without offset; any offset or camera
    translation cancels because only the heel-minus-toe difference is used.
    ``observed_vectors`` are already height-normalized square-pixel coordinates.
    """
    ankles = _finite_rows(ankles, 3, "ankles")
    balls = _finite_rows(balls, 3, "balls")
    side_axes = _finite_rows(side_axes, 3, "side_axes")
    if not (len(ankles) == len(balls) == len(side_axes)):
        raise ValueError("ankles, balls and side_axes must share a frame count")
    projection = _finite_array(projection, (2, 3), "projection")
    observed_vectors = _finite_rows(observed_vectors, 2, "observed_vectors")
    if len(observed_vectors) != len(ankles):
        raise ValueError("observed_vectors must match the frame count")
    side_geometry = _normalized_side(native_geometry)
    if side_geometry is None:
        raise ValueError("native foot geometry side is invalid")
    heel, toe = native_foot_marker_world(
        ankles, balls, side_axes, side_geometry)
    return (heel - toe) @ projection.T - observed_vectors


def estimate_observed_foot_span_scale(projected_vectors, observed_vectors,
                                      projection_fractions, confidence):
    """Estimate one span scale only from visible, direction-consistent samples."""
    projected = _finite_rows(projected_vectors, 2, "projected_vectors")
    observed = _finite_rows(observed_vectors, 2, "observed_vectors")
    count = len(projected)
    fractions = _finite_array(projection_fractions, (count,), "projection_fractions")
    confidence = _finite_array(confidence, (count,), "confidence")
    if len(observed) != count:
        raise ValueError("observed_vectors must match the frame count")
    predicted_length = np.linalg.norm(projected, axis=1)
    observed_length = np.linalg.norm(observed, axis=1)
    denominator = predicted_length * observed_length
    cosine = np.divide(np.sum(projected * observed, axis=1), denominator,
                       out=np.zeros(count), where=denominator > 1e-12)
    usable = ((fractions >= .5) & (confidence >= .5) & (cosine >= np.cos(np.pi / 6))
              & (predicted_length > 1e-8) & (observed_length > 1e-8))
    if np.count_nonzero(usable) < 8:
        return None
    ratios = observed_length[usable] / predicted_length[usable]
    center = float(np.median(ratios))
    if np.median(np.abs(ratios - center)) > .15 * center:
        return None
    return float(np.clip(center, .8, 1.2))


def source_foot_span_estimate(payload, geometry):
    """Estimate mirrored foot span from verified source exposures before fitting."""
    from exercise_motion_pkg.contracts.exposure_clock import (
        _foot_patch_times_in_parent_clock, _source_timeline_mapping_for_payload,
    )
    from exercise_motion_pkg.fitting.anatomy.foot_side_axes import resolved_foot_side_axes
    from exercise_motion_pkg.native_foot_geometry import native_foot_marker_world
    from exercise_motion_pkg.fitting.anatomy.pose_projection import materialized_camera_placement_transform

    reference = payload.get("sourcePoseCameraReference") or {}
    camera = reference.get("camera") or {}
    source = reference.get("sourcePose") or {}
    mapping = _source_timeline_mapping_for_payload(payload)
    evidence = payload.get("sourceFootSupportEvidence") or {}
    patch = evidence.get("footPatchEvidence") or {}
    prior = payload.get("sourceFootMarkerPrior") or {}
    if ((payload.get("canonicalExecution") or {}).get("legs") != "mirrored"
            or camera.get("bilateralAssignment") != "identity"
            or not isinstance(mapping, dict) or patch.get("available") is not True
            or evidence.get("sourceVideoSha256") != mapping.get("selectedSegmentSha256")
            or patch.get("sourceVideoSha256") != evidence.get("sourceVideoSha256")
            or source.get("sourceVideoSha256") != evidence.get("sourceVideoSha256")
            or prior.get("sourceVideoSha256") != mapping.get("parentSourceSha256")
            or prior.get("modelInputVideoSha256") != mapping.get("parentClockOutputSha256")):
        return None
    try:
        frames = payload["frames"]
        names = payload["jointNames"]
        points = np.asarray([[frame["joints"][name] for name in names] for frame in frames], dtype=float)
        times = np.asarray([frame["sourceTimeSec"] for frame in frames], dtype=float)
        axes = resolved_foot_side_axes(points, names, frames)
        placement = materialized_camera_placement_transform(source, payload)
        if not placement.get("available"):
            return None
        rotation = np.asarray(camera["cameraRotation"], dtype=float) @ placement["orientation"] / placement["scale"]
        a, b, *_ = camera["cameraImageTransform"]
        estimates = []
        for side in ("left", "right"):
            rows = ((patch.get("feet") or {}).get(side) or {}).get("heelImageObservations") or []
            mapped = _foot_patch_times_in_parent_clock(evidence, mapping, [row["sourceTimeSec"] for row in rows])
            if mapped is None or not len(mapped):
                continue
            indexes = np.asarray([np.argmin(np.abs(mapped - time)) for time in times])
            valid = np.abs(mapped[indexes] - times) <= 1e-6
            frame_indexes = np.flatnonzero(valid)
            indexes = indexes[valid]
            # Several prepared frames can refer to the same source exposure.
            _, unique_positions = np.unique(mapped[indexes], return_index=True)
            unique_positions.sort()
            frame_indexes = frame_indexes[unique_positions]
            indexes = indexes[unique_positions]
            if len(indexes) < 8:
                continue
            heel, toe = native_foot_marker_world(
                points[frame_indexes, names.index(side + "_ankle")],
                points[frame_indexes, names.index(side + "_foot")],
                axes[side][frame_indexes], geometry["sides"][side])
            vector = (toe - heel) @ rotation.T
            projected = np.stack([a * vector[:, 0] + b * vector[:, 1],
                                  b * vector[:, 0] - a * vector[:, 1]], axis=1)
            observed = np.asarray([np.asarray(rows[i]["toeImagePoint"]) - rows[i]["heelImagePoint"] for i in indexes])
            confidence = np.asarray([min(rows[i]["heelConfidence"], rows[i]["toeConfidence"]) for i in indexes])
            lengths = np.linalg.norm(vector, axis=1)
            fractions = np.divide(np.linalg.norm(vector[:, :2], axis=1), lengths,
                                  out=np.zeros_like(lengths), where=lengths > 1e-12)
            estimate = estimate_observed_foot_span_scale(projected, observed, fractions, confidence)
            if estimate is not None:
                estimates.append(estimate)
        if not estimates or max(estimates) - min(estimates) > .1:
            return None
        return {"spanScale": float(np.median(estimates)), "sourceVideoSha256": evidence["sourceVideoSha256"]}
    except (KeyError, TypeError, ValueError, IndexError, np.linalg.LinAlgError):
        return None


__all__ = ["native_heel_toe_image_residual", "estimate_observed_foot_span_scale"]
