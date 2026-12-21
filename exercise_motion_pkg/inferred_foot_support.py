"""Fit-only floor contact hypotheses, never visual contact observations."""

import hashlib
import json
from pathlib import Path

import numpy as np

from .source_frame_clock import (
    load_verified_source_frame_clock, source_frame_clock_path_for_video,
    verified_review_frame_rows,
)


def _exposure_lineage_sha256(exposures):
    return hashlib.sha256(json.dumps(
        list(exposures), separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _selected_local_exposure_lineage(rows, fps):
    """Use the same clip-relative frame clock as sourceTimelineMapping."""
    return [(row['outputFrameOrdinal'], row['outputFrameOrdinal'] / fps,
             row['parentFrameIndex'], row['parentTimeSec']) for row in rows]


def selected_exposure_representatives(raw_frames, raw_clock, selected_clock):
    """Map each selected source exposure to one reconstruction frame, or None.

    Reconstruction runs on a constant-rate video, so a 29.97 fps cut can repeat one native
    exposure in consecutive prepared frames. Those repeats are the same exposure, not extra
    evidence: the first frame represents it and timing stays on the selected clock. Every
    other mismatch (gap, reorder, missing exposure, other source) still fails.
    """
    raw_rows = raw_clock.get('frames')
    selected_rows = selected_clock.get('frames')
    if (not isinstance(raw_rows, list) or not isinstance(selected_rows, list)
            or not selected_rows or len(raw_frames) < len(selected_rows)
            or len(raw_rows) != raw_clock.get('outputFrameCount')
            or len(selected_rows) != selected_clock.get('outputFrameCount')
            or raw_clock.get('sourceVideoSha256') != selected_clock.get('sourceVideoSha256')):
        return None
    representatives = []
    previous = None
    try:
        for position, frame in enumerate(raw_frames):
            index = frame.inference_frame_index
            if (type(index) is not int or not 0 <= index < len(raw_rows)
                    or (previous is not None and index != previous + 1)):
                return None
            row = raw_rows[index]
            if (row.get('outputFrameIndex') != index
                    or frame.source_frame_index != row.get('sourceFrameIndex')
                    or not np.isclose(frame.source_time_sec, row['sourceTimeSec'], atol=1e-6, rtol=0)):
                return None
            ordinal = len(representatives)
            selected = selected_rows[ordinal] if ordinal < len(selected_rows) else None
            if (selected is not None and selected.get('outputFrameIndex') == ordinal
                    and frame.source_frame_index == selected.get('sourceFrameIndex')
                    and np.isclose(frame.source_time_sec, selected['sourceTimeSec'], atol=1e-6, rtol=0)):
                representatives.append(position)
            elif not (representatives
                      and frame.source_frame_index == raw_frames[representatives[-1]].source_frame_index
                      and np.isclose(frame.source_time_sec,
                                     raw_frames[representatives[-1]].source_time_sec, atol=1e-6, rtol=0)):
                return None
            previous = index
    except (KeyError, TypeError, ValueError):
        return None
    return representatives if len(representatives) == len(selected_rows) else None


def raw_clock_matches_selected_exposures(raw_frames, raw_clock, selected_clock):
    """Verify a selected cut against contiguous, possibly offset, raw exposure rows."""
    return selected_exposure_representatives(raw_frames, raw_clock, selected_clock) is not None


_VOLATILE_RECEIPT_KEYS = (
    "sourceManifestSha256",
    "clockSha256",
    "selectedClockReceiptSha256",
)


def _strip_volatile_receipt_keys(value):
    if isinstance(value, dict):
        return {
            k: _strip_volatile_receipt_keys(v)
            for k, v in value.items()
            if k not in _VOLATILE_RECEIPT_KEYS
        }
    if isinstance(value, list):
        return [_strip_volatile_receipt_keys(item) for item in value]
    return value


def same_foot_inference_semantics(left, right) -> bool:
    """Compare hypothesis/inference payloads ignoring rewritten receipt SHA bookkeeping keys."""
    return _strip_volatile_receipt_keys(left) == _strip_volatile_receipt_keys(right)


def infer_foot_material_support(workspace, video, contract, evidence, plan, raw_path, *, fit_only=False):
    from .motion_io import load_motion_json
    from .pipeline import canonicalize_camera_motion_clip
    from .source_support_stage import source_foot_reconstruction_hypotheses
    from .shoe_geometry import foot_scale_from_pose, shoe_vertices
    from .native_foot_geometry import native_foot_geometry_from_prior

    def unavailable(reason):
        return {"status": "unavailable", "reason": reason}

    fresh_plan = source_foot_reconstruction_hypotheses(
        workspace, video, contract, evidence, fit_only=fit_only)
    if not plan or fresh_plan is None or not same_foot_inference_semantics(plan, fresh_plan):
        return unavailable("source_hypothesis_provenance_mismatch")
    try:
        raw = load_motion_json(raw_path)
        reconstruction = raw.metadata["reconstruction"]
        if raw.source.get("extractor") != "GVHMR" or reconstruction["coordinateSpace"] != "world":
            return unavailable("gravity_world_reconstruction_required")
        raw_clock = reconstruction["sourceFrameClock"]
        prepared = Path(raw_clock["outputVideoPath"])
        clock = load_verified_source_frame_clock(
            source_frame_clock_path_for_video(prepared), expected_video_path=prepared)
        selected = load_verified_source_frame_clock(
            source_frame_clock_path_for_video(video), expected_video_path=video)
        representatives = selected_exposure_representatives(raw.frames, clock, selected)
        if (clock["outputVideoSha256"] != raw_clock["outputVideoSha256"]
                or clock["sourceVideoSha256"] != plan["parentVideoSha256"]
                or representatives is None):
            return unavailable("raw_source_clock_mismatch")
        count = len(representatives)
        rows = verified_review_frame_rows(
            selected, expected_video_path=video, frame_ordinals=list(range(count)))
        selected_fps = float(selected['outputFps'])
        if not np.isfinite(selected_fps) or selected_fps <= 0:
            return unavailable('selected_frame_rate_invalid')
        local_lineage = _selected_local_exposure_lineage(rows, selected_fps)
        for frame, row in zip((raw.frames[i] for i in representatives), rows, strict=True):
            if (frame.source_frame_index != row["parentFrameIndex"]
                    or not np.isclose(frame.source_time_sec, row["parentTimeSec"], atol=1e-6, rtol=0)):
                return unavailable("raw_source_exposure_mismatch")
        motion = canonicalize_camera_motion_clip(raw, source_basis="gvhmr_gravity_world")
        geometry = native_foot_geometry_from_prior(reconstruction["footMarkerPrior"])
        if geometry is None:
            return unavailable("native_shoe_geometry_unavailable")
        names = motion.joint_names
        motion_frames = [motion.frames[i] for i in representatives]
        points = np.asarray([[f.joints[name] for name in names] for f in motion_frames])
        scale = foot_scale_from_pose(points[0], names)
        vertices = {}
        for side in ("left", "right"):
            ankle, foot = f"{side}_ankle", f"{side}_foot"
            vertices[side] = np.asarray([
                shoe_vertices(p[names.index(ankle)], p[names.index(foot)],
                              np.asarray(f.bone_sides[f"{ankle}->{foot}"]), None,
                              scale, native_geometry=geometry["sides"][side])
                for p, f in zip(points, motion_frames, strict=True)
            ])
        if not all(np.isfinite(v).all() for v in vertices.values()):
            return unavailable("nonfinite_native_shoe_trajectory")
        times = np.asarray([row["outputPtsSec"] for row in rows])
        patch = evidence["footPatchEvidence"]["feet"]
        heights = {side: v[:, :, 1].min(axis=1) for side, v in vertices.items()}
        lower = np.minimum(heights["left"], heights["right"])
        floor_band = float(np.quantile(lower, .1))
        samples = {}
        regional = plan.get("connectedRegionalFootReview")
        for side, foot in plan["feet"].items():
            rays = {r["sourceFrameIndex"]: r for r in patch[side]["rayObservations"]}
            allowed = np.zeros(count, dtype=bool)
            state = patch[side]["states"]
            side_samples = []
            for window in foot["windows"]:
                if window["hypothesis"] == ("inferred_forefoot" if regional else "stance_unresolved"):
                    start = window["firstExposure"]["outputFrameOrdinal"]
                    end = window["lastExposure"]["outputFrameOrdinal"]
                    allowed[start:end + 1] = True
            for index in np.flatnonzero(allowed):
                samples_key = rows[index]
                if regional:
                    # The review infers loading, not stationarity. Constrain only
                    # forefoot height and leave pitch and horizontal motion free.
                    score = float(rays[index]["confidence"])
                    if not np.isfinite(score) or score < .65 or state[index] in {"moving", "sliding"}:
                        continue
                    side_samples.append({
                        "selectedFrameIndex": int(index),
                        "selectedTimeSec": local_lineage[index][1],
                        "parentFrameIndex": samples_key["parentFrameIndex"],
                        "parentTimeSec": samples_key["parentTimeSec"],
                        "confidence": .5 * min(1., score),
                        "regionRole": "forefoot",
                    })
                    continue
                # Require temporal support on both sides where the cut permits it.
                window = np.flatnonzero(abs(times - times[index]) <= .101)
                if (len(window) < 4 or times[window[-1]] - times[window[0]] < .099
                        or not np.all(allowed[window])
                        or any(state[i] in {"airborne", "no_contact", "moving", "sliding"}
                               for i in window)):
                    continue
                score = min(float(rays[i]["confidence"]) for i in window)
                image = np.asarray([[rays[i][key] for key in
                                    ("sourceAnkleImagePoint", "sourceToeImagePoint")] for i in window])
                # Gate the same material vertex across the window, not a series
                # of changing lowest vertices (which can hide a moving shoe).
                vertex = int(vertices[side][index, :, 1].argmin())
                material = vertices[side][window, vertex]
                if (not np.isfinite(score) or score < .65 or not np.isfinite(image).all()
                        or np.max(np.linalg.norm(np.ptp(image, axis=0), axis=-1)) > .025
                        or np.linalg.norm(np.ptp(material[:, [0, 2]], axis=0)) > .035
                        or np.ptp(material[:, 1]) > .025
                        or np.any(heights[side][window] > lower[window] + .025)
                        or np.any(heights[side][window] > floor_band + .05)):
                    continue
                side_samples.append({
                    "selectedFrameIndex": int(index),
                    "selectedTimeSec": local_lineage[index][1],
                    "parentFrameIndex": samples_key["parentFrameIndex"],
                    "parentTimeSec": samples_key["parentTimeSec"],
                    # The landmark score is not a calibrated contact probability.
                    "confidence": .65 * min(1., score),
                })
            samples[side] = side_samples
    except (OSError, KeyError, TypeError, ValueError, IndexError, FloatingPointError):
        return unavailable("raw_native_support_inputs_unusable")
    return {
        "status": "inferred" if any(samples.values()) else "unavailable",
        "reason": (("reviewed_unilateral_forefoot_prior" if regional else "stationary_low_native_shoe")
                   if any(samples.values()) else "no_corroborated_support_window"),
        "geometryProvenance": "inferred", "surface": "floor_gauge",
        "rawMotionSha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
        "sourceApproval": False, "geometryApproval": False, "acceptanceEligible": False,
        **{key: fresh_plan[key] for key in (
            "sourceVideoSha256", "sourcePoseReferenceSha256", "clockSha256", "parentVideoSha256",
            "sourceManifestSha256")},
        "samples": samples,
        **({"independentPendingSupport": plan["independentPendingSupport"],
            "exerciseMotionContractSha256": plan["exerciseMotionContractSha256"],
            "selectedExposureLineageSha256": _exposure_lineage_sha256(local_lineage),
            "unresolvedFeet": [side for side, samples_on_side in samples.items() if not samples_on_side]}
           if plan.get("independentPendingSupport") else {}),
        **({"connectedRegionalFootReview": regional,
            "exerciseMotionContractSha256": plan["exerciseMotionContractSha256"],
            "selectedExposureLineageSha256": _exposure_lineage_sha256(local_lineage),
            "unresolvedFoot": "right" if regional["side"] == "left" else "left"}
           if regional else {}),
    }


def fit_inferred_foot_support(payload, evidence):
    """Resolve source exposure pairs to native fit keys, without interpolation."""
    from .contact_exposures import _validated_selected_frame_lineage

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
            from .discovery_contract import exercise_motion_contract_prompt_sha256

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
    from .body_surface_geometry import native_shoe_region_candidates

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
    from .foot_geometry import _sampled_shoe_vertices
    from .shoe_geometry import foot_scale_from_pose
    from .shoe_regions import shoe_triangles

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
    from .contact_exposures import _validated_selected_frame_lineage
    from .foot_geometry import sample_projected_shoe_geometry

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
    from .shoe_geometry import foot_scale_from_pose, shoe_vertices
    from .shoe_regions import shoe_triangles
    from .native_foot_geometry import validated_native_foot_geometry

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
