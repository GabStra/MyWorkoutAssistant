"""Evaluate inferred material tracks without acquiring source evidence."""
import numpy as np
import hashlib
import json


def _exposure_lineage_sha256(exposures):
    return hashlib.sha256(json.dumps(
        list(exposures), separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def fit_inferred_foot_support(payload, evidence):
    """Resolve source exposure pairs to native fit keys, without interpolation."""
    from exercise_motion_pkg.contact_exposures import _validated_selected_frame_lineage

    plan = evidence.get("inferredFootMaterialSupport")
    camera = payload.get("sourcePoseCameraReference") or {}
    mapping = camera.get("sourceTimelineMapping") or {}
    if (not isinstance(plan, dict) or plan.get("status") != "inferred"
            or plan.get("geometryProvenance") != "inferred" or plan.get("surface") != "floor_gauge"
            or any(plan.get(key) is not False for key in
                   ("sourceApproval", "geometryApproval", "acceptanceEligible"))
            or (camera.get("camera") or {}).get("bilateralAssignment") == "swapped"
            or evidence.get("elevatedSupportSurfaces")
            or plan.get("sourceVideoSha256") != evidence.get("sourceVideoSha256")
            or any(not plan.get(key) or plan[key] != mapping.get(mapped) for key, mapped in (
                ("sourceVideoSha256", "selectedSegmentSha256"),
                ("parentVideoSha256", "parentSourceSha256"),
                ("sourceManifestSha256", "selectionReceiptSha256"),
                ("sourcePoseReferenceSha256", "sourcePoseReferenceSha256")))):
        return {}
    lineage = _validated_selected_frame_lineage(mapping)
    if not lineage:
        return {}
    result = {}
    try:
        regional = plan.get("connectedRegionalFootReview")
        if regional or plan.get("independentPendingSupport"):
            from exercise_motion_pkg.contracts.exercise_definition import exercise_motion_contract_prompt_sha256

            if (plan["exerciseMotionContractSha256"] != exercise_motion_contract_prompt_sha256(
                    payload.get("exerciseMotionContract"))
                    or plan["selectedExposureLineageSha256"] != _exposure_lineage_sha256(lineage)):
                return {}
        if regional:
            if (regional != evidence.get("connectedRegionalFootReview")
                    or regional.get("supportRegion") != "forefoot"
                    or regional.get("side") not in {"left", "right"}
                    or plan["unresolvedFoot"] == regional["side"]
                    or plan["samples"][plan["unresolvedFoot"]]):
                return {}
        for side in ("left", "right"):
            rows = {}
            for row in plan["samples"][side]:
                ordinal = row["selectedFrameIndex"]
                parent = row["parentFrameIndex"]
                if type(ordinal) is not int or not 0 <= ordinal < len(lineage) or parent in rows:
                    return {}
                if regional and (side != regional["side"] or row.get("regionRole") != "forefoot"
                                 or not regional["firstFrame"] <= ordinal <= regional["lastFrame"]):
                    return {}
                _, local_time, parent_index, parent_time = lineage[ordinal]
                if (parent != parent_index
                        or not np.isclose(local_time, row["selectedTimeSec"], atol=1e-6, rtol=0)
                        or not np.isclose(parent_time, row["parentTimeSec"], atol=1e-6, rtol=0)):
                    return {}
                rows[parent] = row
            for index, frame in enumerate(payload["frames"]):
                row = rows.get(frame.get("sourceFrameIndex"))
                if (row is not None and not frame.get("syntheticLoopBridge")
                        and np.isclose(row["parentTimeSec"], frame.get("sourceTimeSec"), atol=1e-6, rtol=0)
                        and 0 < row["confidence"] <= .65):
                    result.setdefault(side, {})[index] = row if regional else row["confidence"]
    except (KeyError, ValueError, TypeError):
        return {}
    return result


def native_support_region_height(vertices, triangles, ankles, feet, axes, frame, region):
    """Lowest point in the clipped material region, not under the whole shoe."""
    from exercise_motion_pkg.body_surface_geometry import native_shoe_region_candidates

    if region == "full_sole":
        return float(vertices[frame, :, 1].min())
    eligible = native_shoe_region_candidates(
        vertices, triangles, ankles, feet, axes, [frame], region)
    return min(float(np.dot(weights, vertices[frame, triangles[index], 1]))
               for index, weights in eligible)


def tapered_regional_forefoot_rows(payload, cursors, points, feet):
    """Diagnostic height-only objective on production-sampled shoe material.

    The verified review bounds the interval; a missing interior ray does not
    split it into independent plants. No constraint is added to the far foot.
    """
    from exercise_motion_pkg.foot_geometry import _sampled_shoe_vertices
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose
    from exercise_motion_pkg.shoe_regions import shoe_triangles

    evidence = payload["sourceFootSupportEvidence"]
    review = evidence["connectedRegionalFootReview"]
    side = review["side"]
    keys = fit_inferred_foot_support(payload, evidence).get(side)
    if not keys or review["supportRegion"] != "forefoot":
        raise ValueError("verified regional forefoot interval required")
    first, last = sorted(regional_heel_clearance_gate(payload)["fitFrameIndices"])
    cursors = np.asarray(cursors)
    ramp = np.clip(np.minimum(cursors - first, last - cursors) / 2., 0., 1.)
    weights = ramp * ramp * (3. - 2. * ramp)
    names = payload["jointNames"]
    ankle, foot = (names.index(f"{side}_{part}") for part in ("ankle", "foot"))
    vertices = _sampled_shoe_vertices(
        points, names, side, feet[side], payload.get("footRestPitchRadians") or {},
        foot_scale_from_pose(points[0], names))
    triangles = shoe_triangles()
    indices = np.flatnonzero(weights)
    heights = np.array([
        native_support_region_height(
            vertices, triangles, points[:, ankle], points[:, foot],
            feet[side]["lateral"], index, "forefoot")
        for index in indices])
    return weights[indices] * (heights - float(payload["renderFloorY"]))


def regional_heel_clearance_gate(payload):
    """Check the separately reviewed heel exposures on actual rig playback."""
    from exercise_motion_pkg.contact_exposures import _validated_selected_frame_lineage
    from exercise_motion_pkg.foot_geometry import sample_projected_shoe_geometry

    evidence = payload.get("sourceFootSupportEvidence") or {}
    review = evidence.get("connectedRegionalFootReview")
    if review is None:
        return {"required": False, "rejectionReasons": []}
    unavailable = {"required": True, "rejectionReasons": ["regional_heel_clearance_unverified"]}
    try:
        keys = fit_inferred_foot_support(payload, evidence)
        side = review["side"]
        if not keys.get(side):
            return unavailable
        mapping = (payload["sourcePoseCameraReference"])["sourceTimelineMapping"]
        lineage = _validated_selected_frame_lineage(mapping)
        endpoints = {lineage[i][2]: lineage[i][3] for i in review["heelClearanceFrames"]}
        cursors = [index for index, frame in enumerate(payload["frames"])
                   if not frame.get("syntheticLoopBridge")
                   and frame.get("sourceFrameIndex") in endpoints
                   and np.isclose(frame["sourceTimeSec"], endpoints[frame["sourceFrameIndex"]],
                                  atol=1e-6, rtol=0)]
        if not cursors:
            return unavailable
        _, _, feet = sample_projected_shoe_geometry(payload, cursors)
        heel = feet[side]["heel"][:, 1]
        toe = feet[side]["toe"][:, 1]
        floor = float(payload["renderFloorY"])
        clearance = np.minimum(heel - floor, heel - toe)
        return {
            "required": True, "side": side, "fitFrameIndices": cursors,
            "heelClearanceMeters": clearance.tolist(),
            "rejectionReasons": ([] if np.isfinite(clearance).all() and np.all(clearance > .005)
                                 else ["regional_visible_heel_not_clear_on_playback"]),
        }
    except (KeyError, TypeError, ValueError, IndexError):
        return unavailable


def inferred_floor_payload(payload, points, names, side_axes, keys):
    """Estimate a fit scene gauge, not a measured physical floor height."""
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry

    if payload.get("renderFloorY") is not None:
        return payload
    geometry = validated_native_foot_geometry(payload.get("nativeFootGeometry"))
    if geometry is None:
        return payload
    scale = foot_scale_from_pose(points[0], names)
    samples = []
    for side, frames in keys.items():
        ankle, foot = (names.index(f"{side}_{joint}") for joint in ("ankle", "foot"))
        vertices = np.asarray([
            shoe_vertices(
                points[index, ankle], points[index, foot], side_axes[side][index],
                (payload.get("footRestPitchRadians") or {}).get(side), scale,
                native_geometry=geometry["sides"][side],
            ) for index in range(len(points))
        ])
        for index, key in frames.items():
            samples.append(native_support_region_height(
                vertices, shoe_triangles(), points[:, ankle], points[:, foot],
                side_axes[side], index, key["regionRole"] if isinstance(key, dict) else "full_sole"))
    if len(samples) < 4 or not np.isfinite(samples).all():
        return payload
    floor = float(np.quantile(samples, .25))
    return {
        **payload, "renderFloorY": floor,
        "renderFloorSource": "inferred_ground_contact_material_scene_gauge",
        "renderFloorProvenance": {
            "authority": "inferred_scene_placement", "observedFloorHeight": False,
            "basis": "source_bound_low_native_shoe_windows", "sampleCount": len(samples),
        },
    }
