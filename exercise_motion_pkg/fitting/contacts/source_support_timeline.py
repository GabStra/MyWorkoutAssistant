"""Source-identity-bound qualitative support, without invented no-slip anchors.

An unobserved exposure is unknown. Equal reviewed states may bracket an inferred
episode; differing states leave an unknown transition. Neither kind establishes
a stationary material point or a metric floor.
"""
from copy import deepcopy

import numpy as np


def build_support_timeline(frames, observations, *, source_binding):
    identities = [(f["sourceFrameIndex"], f["sourceTimeSec"]) for f in frames]
    if (not identities or len(set(i for i, _ in identities)) != len(identities)
            or not np.isfinite([t for _, t in identities]).all()
            or np.any(np.diff([t for _, t in identities]) <= 0)):
        raise ValueError("support requires unique identities and an ordered source clock")
    index = {identity: i for i, identity in enumerate(identities)}
    rows = [{"sourceFrameIndex": i, "sourceTimeSec": t,
             "screenLeft": "unknown", "screenRight": "unknown",
             "provenance": "unknown"} for i, t in identities]
    observed = {}
    for observation in observations:
        identity = observation["sourceFrameIndex"], observation["sourceTimeSec"]
        if observation.get("sourceBinding") != source_binding or identity not in index:
            raise ValueError("support observation identity mismatch")
        key = index[identity]
        if key in observed:
            raise ValueError("duplicate support observation")
        if observation.get("provenance") != "reviewed_pixels":
            # Deferred/model conclusions must not become visual observations.
            raise ValueError("support observation requires reviewed pixels")
        if not observation.get("frameSha256"):
            raise ValueError("support observation requires a pixel digest")
        for side in ("screenLeft", "screenRight"):
            if observation[side] not in ("heel_raised", "not_heel_raised", "unknown"):
                raise ValueError("unsupported qualitative support state")
            rows[key][side] = observation[side]
        rows[key]["provenance"] = "reviewed_pixels"
        observed[key] = deepcopy(observation)
    keys = sorted(observed)
    for left, right in zip(keys, keys[1:]):
        for i in range(left + 1, right):
            for side in ("screenLeft", "screenRight"):
                state = rows[left][side]
                if state != "unknown" and state == rows[right][side]:
                    rows[i][side] = state
            if any(rows[i][side] != "unknown" for side in ("screenLeft", "screenRight")):
                rows[i]["provenance"] = "inferred_between_reviewed_exposures"
    return {"sourceBinding": deepcopy(source_binding), "frames": rows,
            "observations": list(observed.values()), "stationarityEstablished": False,
            "metricFloorEstablished": False, "anatomicalSideMapping": "unresolved"}


def support_height_margins(timeline, material_feet, anatomical_mapping, *, frames,
                           source_binding, include_inferred=False):
    """Actual material heel/toe ordering; unknown rows impose no constraint.

    The supplied anatomical mapping is an explicit hypothesis, not a relabeling
    of the visual observations. No height threshold or fixed sole is invented.
    """
    if source_binding != timeline["sourceBinding"]:
        raise ValueError("support consumer source identity mismatch")
    if [(f["sourceFrameIndex"], f["sourceTimeSec"]) for f in frames] != [
            (f["sourceFrameIndex"], f["sourceTimeSec"]) for f in timeline["frames"]]:
        raise ValueError("support consumer clock mismatch")
    if set(anatomical_mapping) != {"screenLeft", "screenRight"} or set(
            anatomical_mapping.values()) != {"left", "right"}:
        raise ValueError("support mapping must be a bilateral bijection")
    margins = []
    for i, row in enumerate(timeline["frames"]):
        if row["provenance"] != "reviewed_pixels" and not include_inferred:
            continue
        for screen, side in anatomical_mapping.items():
            if row[screen] != "heel_raised":
                # "Not raised" in a single view is not proof of a flat sole.
                continue
            heel = np.asarray(material_feet[side]["heel"], float)
            toe = np.asarray(material_feet[side]["toe"], float)
            if (heel.shape != (len(frames), 3) or toe.shape != heel.shape
                    or not np.isfinite(heel).all() or not np.isfinite(toe).all()):
                raise ValueError("invalid production material support samples")
            margins.append(heel[i, 1] - toe[i, 1])
    return np.asarray(margins)


def inferred_support_samples(payload, cursors, *, _key_feet=None, _dense_feet=None,
                             dense_margins_out=None, contact_limit=None):
    """Return only supported samples; never bridge an unknown interval."""
    from exercise_motion_pkg.foot_geometry import sample_material_foot_points

    timeline = payload["inferredSupportTimeline"]
    model = payload.get("inferredSupportModel") or {}
    if model.get("contactHypothesis") != "raised_heel_toe_on_horizontal_plane":
        raise ValueError("inferred support contact hypothesis missing")
    mapping = payload["inferredSupportMapping"]
    frames = payload["frames"]
    feet = (sample_material_foot_points(payload, np.arange(len(frames)))
            if _key_feet is None else _key_feet)
    support_height_margins(
        timeline, feet, mapping, frames=frames,
        source_binding=payload.get("sourceObjectBinding"))
    floor = float(payload["renderFloorY"])
    if not np.isfinite(floor):
        raise ValueError("inferred support plane unavailable")
    dense = (sample_material_foot_points(payload, cursors)
             if _dense_feet is None else _dense_feet)
    cursor = np.asarray(cursors) % len(frames)
    first = np.floor(cursor).astype(int)
    last = (first + 1) % len(frames)
    exact = cursor == first
    errors, rises = [], []
    for screen, side in mapping.items():
        states = np.asarray([row[screen] == "heel_raised" for row in timeline["frames"]])
        active = states[first] & (exact | states[last])
        toe_height = dense[side]["toe"][:, 1]
        error = toe_height - floor
        rise = dense[side]["heel"][:, 1] - toe_height
        errors.extend(error[active].tolist())
        rises.extend(rise[active].tolist())
        if dense_margins_out is not None:
            dense_margins_out[f"inferredToePlane:{side}"] = np.where(
                active, contact_limit - np.abs(error), np.nan)
            dense_margins_out[f"inferredHeelRise:{side}"] = np.where(active, rise, np.nan)
    return np.asarray(errors), np.asarray(rises)


def validate_inferred_support(payload, cursors, *, contact_limit, dense_margins_out=None):
    """Validate inferred product geometry without manufacturing source evidence."""
    timeline = payload.get("inferredSupportTimeline")
    if timeline is None:
        return {"required": False, "passed": True}
    try:
        errors, rises = inferred_support_samples(
            payload, cursors, contact_limit=contact_limit, dense_margins_out=dense_margins_out)
        maximum = max(abs(errors), default=0.)
        minimum = min(rises, default=0.)
        return {
            "required": True, "passed": bool(errors.size and maximum <= contact_limit and minimum >= 0),
            "evaluatedMaterialSamples": len(errors),
            "maximumInferredToePlaneErrorMeters": maximum,
            "minimumInferredHeelRiseMeters": minimum,
            "contactLimitMeters": float(contact_limit),
            "geometryProvenance": "inferred", "sourceAdmissionEstablished": False,
            "stationarityEstablished": False,
            "unknownExposureCount": sum(row["provenance"] == "unknown"
                                        for row in timeline["frames"]),
        }
    except (ValueError, KeyError, TypeError) as error:
        return {"required": True, "passed": False, "reason": str(error),
                "sourceAdmissionEstablished": False}
