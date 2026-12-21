"""Explicit producer-side inference of unobserved material contact orientation.

This is not a playback correction or a source-observation generator. The caller
must establish applicability and validate the resulting clip before adoption.
Existing v2 directions/sideAxes encode the result without a renderer extension.
"""
from copy import deepcopy

import numpy as np
from scipy.optimize import minimize
from scipy.spatial.transform import Rotation


def nearest_supported_orientation(vertices, material_offset, marker_ray,
                                  normal, pivot_clearance, projection):
    """Locally minimize rotation while preserving height and projected heading.

    ``vertices`` and ``material_offset`` are relative to the ankle. Fixing the
    pivot then permits horizontal ankle movement, unlike ankle-fixed twist.
    All vertices must stay above the support plane; no gate tolerance is used.
    Failure returns None, never a partially feasible orientation.
    """
    vertices = np.asarray(vertices, dtype=float)
    offset, ray, normal = (np.asarray(value, dtype=float)
                           for value in (material_offset, marker_ray, normal))
    projection = np.asarray(projection, dtype=float)
    if (vertices.ndim != 2 or vertices.shape[1:] != (3,)
            or not len(vertices) or offset.shape != (3,) or ray.shape != (3,)
            or normal.shape != (3,) or projection.shape != (2, 3)
            or not all(np.isfinite(value).all() for value in
                       (vertices, offset, ray, normal, projection))
            or not np.isfinite(pivot_clearance)
            or not np.isclose(np.linalg.norm(normal), 1., atol=1e-8)):
        raise ValueError("supported orientation requires finite material geometry")
    target_ray = projection @ ray
    ray_length = np.linalg.norm(target_ray)
    if ray_length <= 1e-9:
        raise ValueError("supported orientation requires a nondegenerate projected marker")
    target_ray /= ray_length
    relative = vertices - offset
    if np.min(relative @ normal + pivot_clearance) >= -1e-10:
        return np.eye(3)

    def constraints(vector):
        rotation = Rotation.from_rotvec(vector).as_matrix()
        projected = projection @ rotation @ ray
        projected /= max(np.linalg.norm(projected), 1e-15)
        return (
            np.array([100. * (normal @ (rotation @ offset - offset)),
                      target_ray[0] * projected[1] - target_ray[1] * projected[0]]),
            100. * (relative @ rotation.T @ normal + pivot_clearance),
            float(projected @ target_ray),
        )

    result = minimize(
        lambda vector: float(vector @ vector), np.zeros(3), method="SLSQP",
        constraints=[
            {"type": "eq", "fun": lambda vector: constraints(vector)[0]},
            {"type": "ineq", "fun": lambda vector: constraints(vector)[1]},
            {"type": "ineq", "fun": lambda vector: constraints(vector)[2]},
        ], options={"maxiter": 150, "ftol": 1e-12})
    equality, clearance, alignment = constraints(result.x)
    if (not result.success or np.max(np.abs(equality)) > 1e-8
            or np.min(clearance) < -1e-8 or alignment <= 0.):
        return None
    return Rotation.from_rotvec(result.x).as_matrix()


def resolve_unobserved_contact_orientations(
        tracks, native_geometry, foot_scale, applicability, *,
        bone_lengths, projection, side_axis_provenance):
    """Produce v2 orientations without changing targets, bindings or evidence.

    Require affirmative unobserved heel provenance and an explicitly identified
    transported (not observed) side-axis producer. Missing provenance is not
    permission. Preserve each input orientation's ankle height and camera ray.
    Return an all-or-nothing proposal: one infeasible frame rejects the change.
    """
    from exercise_motion_pkg.contact_interpolation import _validated_native_side_track
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry

    if not isinstance(tracks, dict) or tracks.get("version") != 2:
        raise ValueError("supported orientation requires version 2 native tracks")
    geometry = validated_native_foot_geometry(native_geometry)
    if geometry is None or not np.isfinite(foot_scale) or foot_scale <= 0.:
        raise ValueError("supported orientation requires valid geometry and scale")
    result = deepcopy(tracks)
    receipt = {"method": "coupled_height_pivot_camera_orientation_v1", "sides": {},
               "acceptedProposal": False, "changesSourceObservations": False}
    failed = False
    for side in ("left", "right"):
        track = result.get(side)
        if track is None:
            continue
        _validated_native_side_track(track, len(track["active"]), side)
        provenance = deepcopy((applicability.get("bySide") or {}).get(side) or {})
        details = {"sourceDirectionApplicability": provenance,
                   "sideAxisProvenance": side_axis_provenance.get(side),
                   "correctedFrames": [], "infeasibleFrames": []}
        receipt["sides"][side] = details
        if (provenance.get("status") != "not_applicable"
                or provenance.get("reason") !=
                "heel_unobserved_toe_or_height_only_no_direction_obligation"
                or provenance.get("sourcePitchReference") != "heel_unobserved"
                or provenance.get("obligations")
                or side_axis_provenance.get(side) != "transported_material_axis"):
            details["reason"] = "orientation_not_affirmatively_unobserved"
            continue
        length = float(bone_lengths[side])
        if not np.isfinite(length) or length <= 0.:
            raise ValueError("supported orientation requires positive rig bone lengths")
        for episode in track["episodes"]:
            if (episode["mode"] != "stationary" or episode["regionRole"] == "full_sole"
                    or episode.get("soleNormalLocalMeters") is not None):
                continue
            normal = np.asarray(episode["surfaceNormal"], dtype=float)
            target = np.asarray(episode["targetWorld"], dtype=float)
            local = np.asarray(episode["materialOffsetLocalMeters"]) * (
                length / episode["referenceLengthMeters"])
            for frame in range(episode["startFrame"], episode["endFrame"] + 1):
                forward = np.asarray(track["directions"][frame], dtype=float)
                side_axis = np.asarray(track["sideAxes"][frame], dtype=float)
                side_axis -= forward * (side_axis @ forward)
                side_axis /= np.linalg.norm(side_axis)
                basis = np.stack((forward, side_axis, np.cross(side_axis, forward)), axis=1)
                offset = basis @ local
                vertices = shoe_vertices(
                    np.zeros(3), length * forward, side_axis, None, foot_scale,
                    native_geometry=geometry["sides"][side])
                ray = basis @ np.asarray(geometry["sides"][side]["toeFromAnkleLocalMeters"])
                rotation = nearest_supported_orientation(
                    vertices, offset, ray, normal,
                    float(target @ normal - episode["planeOffsetMeters"]), projection)
                if rotation is None:
                    details["infeasibleFrames"].append(frame)
                    failed = True
                    continue
                angle = float(np.linalg.norm(Rotation.from_matrix(rotation).as_rotvec()))
                if angle <= 1e-10:
                    continue
                track["directions"][frame] = (rotation @ forward).tolist()
                track["sideAxes"][frame] = (rotation @ side_axis).tolist()
                details["correctedFrames"].append(
                    {"frame": frame, "rotationRadians": angle,
                     "ankleDisplacementMeters": (offset - rotation @ offset).tolist()})
    receipt["acceptedProposal"] = not failed
    return (deepcopy(tracks) if failed else result), receipt
