"""Fit-only floor contact hypotheses, never visual contact observations."""

import hashlib
import json
from pathlib import Path

import numpy as np

from exercise_motion_pkg.infrastructure.verified_frame_clock import (
    load_verified_source_frame_clock, source_frame_clock_path_for_video,
    verified_review_frame_rows,
)


from exercise_motion_pkg.fitting.contacts.foot_material import _exposure_lineage_sha256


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
    from exercise_motion_pkg.motion_io import load_motion_json
    from exercise_motion_pkg.pipeline import canonicalize_camera_motion_clip
    from exercise_motion_pkg.source_support_stage import source_foot_reconstruction_hypotheses
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.native_foot_geometry import native_foot_geometry_from_prior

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


from exercise_motion_pkg.fitting.contacts.foot_material import (
    fit_inferred_foot_support,
    native_support_region_height,
    tapered_regional_forefoot_rows,
    regional_heel_clearance_gate,
    inferred_floor_payload,
)


