"""Diagnostic full-key reconstruction; never substitutes inferred data for evidence.

Unlike source-relative excess cleanup, temporal authority is a robust local
prediction, not the acceleration of a potentially corrupted reconstruction.
All root/rotation keys participate in one fixed-length FK solve. Admission is
deliberately external: solver convergence is not a physical/render acceptance.
"""
from copy import deepcopy
from time import perf_counter

import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import lil_matrix
from scipy.spatial.transform import Rotation

from .rig_coordinates import decode_rig
from .rig_sampling import sample_rig, sample_rig_pose_coordinates
from .material_axes import material_axes
from .anatomy_constraints import anatomical_structure_residuals, angles
from .contact_interpolation import (
    _native_material_points_at_poses, refresh_contact_foot_tracks,
)
from .shoe_geometry import shoe_vertices
from .pose_fidelity import materialized_camera_placement_transform, source_pose_reference_for_motion


def sampled_orientation_frames(rig, cursors, points, side_axes, *, wrap):
    """Transport FK bone frames onto final IK directions; use native shoe axes.

    These frames are geometric playback diagnostics, not observed source
    orientations. Non-foot frames retain FK twist through minimal transport.
    """
    from .material_axes import world_rotations
    from .render_geometry import transport_sides

    rotations = world_rotations(
        rig, sample_rig_pose_coordinates(rig, cursors, wrap=wrap))
    frames, names = [], []
    for joint, parent in enumerate(rig["parents"]):
        offset = np.asarray(rig["offsets"][joint])
        length = np.linalg.norm(offset)
        if parent < 0 or length < 1e-9:
            continue
        axis = offset/length
        lateral = np.eye(3)[np.argmin(abs(axis))]
        lateral -= axis*np.dot(axis, lateral)
        lateral /= np.linalg.norm(lateral)
        old_axis = np.einsum("fij,j->fi", rotations[joint], axis)
        old_side = np.einsum("fij,j->fi", rotations[joint], lateral)
        forward = points[:, joint]-points[:, parent]
        forward /= np.linalg.norm(forward, axis=1, keepdims=True)
        side = transport_sides(old_side, old_axis, forward, old_side)
        name = rig["jointNames"][joint]
        if name in ("left_foot", "right_foot"):
            side = side_axes[name.split("_")[0]]
        side = side-forward*np.sum(side*forward, axis=1, keepdims=True)
        side /= np.linalg.norm(side, axis=1, keepdims=True)
        frames.append(np.stack([forward, np.cross(side, forward), side], axis=-1))
        names.append(name)
    return names, np.stack(frames, axis=1)


def angular_acceleration(orientations, fps, *, wrap):
    """World-space SO(3) differences; constant-rate turns have zero penalty."""
    orientations = np.asarray(orientations, float)
    following = np.roll(orientations, -1, axis=0)
    relative = following @ np.swapaxes(orientations, -1, -2)
    velocity = Rotation.from_matrix(relative.reshape(-1, 3, 3)).as_rotvec()
    velocity = velocity.reshape(orientations.shape[:2]+(3,))*fps
    acceleration = (velocity-np.roll(velocity, 1, axis=0))*fps
    if not wrap:
        acceleration[[0, -1]] = 0.
    return acceleration


def sampled_path_rows(rig, points, axes, tracks, *, geometry, scale, floor, fps, wrap,
                      material_objective=False, reference_samples=None,
                      reference_hinges=None):
    """Collocate the unchanged production path, not an alternative interpolator.

    Four samples per original interval are an optimization grid only; admission
    must use a finer independent grid. The last nonloop row is padding, not a
    fabricated transition or an extra frame of motion.
    """
    from .contact_interpolation import native_material_playback_residuals

    count = len(points)
    cursors = (np.arange(count)[:, None] + np.arange(4)/4).ravel()
    if not wrap:
        cursors = np.minimum(cursors, count - 1)
    current = {
        **rig,
        "contactFootTracks": refresh_contact_foot_tracks(
            rig, points, tracks, side_axes=axes),
        "_nativeFootGeometryForSampling": geometry,
        "_nativeFootScaleForSampling": scale,
    }
    sampled, sampled_axes = sample_rig(current, cursors, wrap=wrap, return_side_axes=True)
    names = rig["jointNames"]
    contact = native_material_playback_residuals(
        sampled, names, rig["offsets"], current["contactFootTracks"], cursors,
        wrap=wrap, key_side_axes=sampled_axes, fractional_side_axes=sampled_axes,
        native_geometry=geometry, foot_scale=scale)
    floor_rows = []
    material_rows = []
    for side in ("left", "right"):
        vertices = shoe_vertices(
            sampled[:, names.index(side+"_ankle")],
            sampled[:, names.index(side+"_foot")], sampled_axes[side], None,
            scale, native_geometry=geometry["sides"][side])
        floor_rows.append(np.minimum(vertices[..., 1].min(axis=1)-floor, 0.))
        if material_objective:
            acceleration = (np.roll(vertices, -1, axis=0)-2*vertices
                            + np.roll(vertices, 1, axis=0))*(4*fps)**2
            if not wrap:
                acceleration[0] = 0.
                acceleration[4*(count-1):] = 0.
            # Joint centers cannot see axial shoe roll. Use the actual mesh,
            # normalized by vertex count so tessellation does not set authority.
            material_rows.append(
                acceleration.reshape(len(cursors), -1)*.025/np.sqrt(vertices.shape[1]))
    acceleration = (np.roll(sampled, -1, axis=0)-2*sampled
                    + np.roll(sampled, 1, axis=0))*(4*fps)**2
    if not wrap:
        acceleration[0] = 0.
        acceleration[4*(count-1):] = 0.
    # Penalize acceleration itself, never excess relative to a corrupted raw
    # track. Source fidelity, articulation and contact remain separate terms.
    rows = np.c_[acceleration.reshape(len(cursors), -1)*.025,
                 contact*1200, np.asarray(floor_rows).T*1800]
    if material_objective:
        from .kinematic_policy import ANATOMY_FIT_MARGIN
        anatomy, _ = anatomical_structure_residuals(
            sampled, names, reference=reference_samples, margin=ANATOMY_FIT_MARGIN)
        rows = np.c_[rows, anatomy*100]
        if reference_hinges is not None:
            from .fit_projection import reliable_knee_hinge_residuals
            rows = np.c_[rows, reliable_knee_hinge_residuals(
                sampled, names, *reference_hinges, basis_points=reference_samples)]
        _, orientations = sampled_orientation_frames(
            current, cursors, sampled, sampled_axes, wrap=wrap)
        angular = angular_acceleration(orientations, 4*fps, wrap=wrap)
        if not wrap:
            angular[4*(count-1):] = 0.
        rows = np.c_[rows, angular.reshape(len(cursors), -1)*.002/np.sqrt(orientations.shape[1])]
    return np.column_stack([rows, *material_rows]).reshape(count, -1)


def temporal_outliers(points, times, *, minimum_error=.006):
    """Conservative leave-one-out cubic prediction with a local MAD noise floor.

    Endpoints are not inferred from a fabricated cyclic source. Smooth fast
    motion and sustained asymmetry are not outliers merely because they move.
    Returns candidate outliers, not claims about what the video actually shows.
    """
    points, times = np.asarray(points, float), np.asarray(times, float)
    if (points.ndim != 3 or points.shape[-1] != 3 or times.shape != (len(points),)
            or not np.isfinite(points).all() or not np.isfinite(times).all()
            or np.any(np.diff(times) <= 0)):
        raise ValueError("finite joint tracks and a strictly increasing clock required")
    prediction = points.copy()
    errors = np.zeros(points.shape[:2])
    for frame in range(3, len(points) - 3):
        neighbors = np.r_[frame-3:frame, frame+1:frame+4]
        t = times[neighbors] - times[frame]
        design = np.column_stack([t**power for power in range(4)])
        prediction[frame] = np.linalg.lstsq(
            design, points[neighbors].reshape(6, -1), rcond=None)[0][0].reshape(-1, 3)
        errors[frame] = np.linalg.norm(points[frame] - prediction[frame], axis=-1)
    median = np.median(errors, axis=0)
    mad = np.median(np.abs(errors-median), axis=0)
    threshold = np.maximum(minimum_error, median + 6*1.4826*mad)
    mask = errors > threshold
    # A spike also contaminates its neighbors' predictions. Keep only local
    # maxima, rather than flattening the entire neighborhood around a bad key.
    mask[1:-1] &= ((errors[1:-1] >= errors[:-2]) & (errors[1:-1] >= errors[2:]))
    return mask, prediction, errors


def reconstruct_main_path(payload, *, moving_support, native_geometry, foot_scale,
                          max_evaluations=12, timeout_seconds=180.,
                          geometry_precision=1., initial_coordinates=None,
                          sampled_objective=False, material_objective=False):
    """One bounded diagnostic solve with all stored keys, native soles and anatomy.

    moving_support contains an explicitly inferred trajectory and immutable
    native material binding. Its depth/height uncertainty remains a limitation.
    Only pose-derived stationary gauges overlapping that trajectory are shifted;
    the caller must explicitly authorize these exact episode indices.
    No symmetry is assumed and no source observations are rewritten.
    """
    started = perf_counter()
    if material_objective and not sampled_objective:
        raise ValueError("material objective requires the sampled production path")
    output = deepcopy(payload)
    rig = output["fixedRig"]
    sampling_context = {}
    if sampled_objective:
        from .rig_sampling import _native_sampling_rig
        sampling_context = _native_sampling_rig({**output, "nativeFootGeometry": native_geometry})
    q0 = np.asarray(rig["coordinates"], float)
    if not np.isfinite(geometry_precision) or geometry_precision <= 0:
        raise ValueError("positive geometry precision required")
    names = rig["jointNames"]
    n, width = q0.shape
    times = np.asarray([frame["sourceTimeSec"] for frame in payload["frames"]])
    mask, prediction, errors = temporal_outliers(decode_rig(rig, q0), times)
    baseline = decode_rig(rig, q0)
    reference_samples = None
    reference_hinges = None
    if material_objective:
        wrap = payload.get("loop", {}).get("enabled") is True
        clock = (np.arange(n)[:, None]+np.arange(4)/4).ravel()
        if not wrap:
            clock = np.minimum(clock, n-1)
        reference_samples = sample_rig(sampling_context, clock, wrap=wrap)
        from .fit_observations import hinge_coordinates
        from .fit_projection import source_hinge_reliability
        parent, bend, strength = hinge_coordinates(reference_samples, names)
        reference_hinges = (parent, bend, source_hinge_reliability(
            parent, bend, strength, 4*float(payload["fps"])))
    target = np.where(mask[..., None], prediction, baseline)
    weights = np.where(mask, .2, 1.)
    placement = materialized_camera_placement_transform(payload["sourcePoseReference"], payload)
    if not placement["available"]:
        raise ValueError("retained source camera placement unavailable")
    camera = payload["sourcePoseCameraReference"]["camera"]
    a, b, sx, sy, tx, ty = camera["cameraImageTransform"]
    rotation = np.asarray(camera["cameraRotation"]) @ placement["orientation"] / placement["scale"]
    projection = np.asarray([a*rotation[0]-b*rotation[1],
                             b*rotation[0]+a*rotation[1]])
    image_offset = np.asarray([tx-a*sx+b*sy, ty-b*sx-a*sy])-projection@placement["origin"]
    observations = np.zeros((n, len(names), 2))
    observed = np.zeros((n, len(names)), dtype=bool)
    aligned_source = source_pose_reference_for_motion(payload["sourcePoseReference"], payload)
    for frame in aligned_source["frames"]:
        index = int(np.argmin(np.abs(times-frame["sourceTimeSec"])))
        # Do not stretch sparse observations or label interpolated points observed.
        if abs(times[index]-frame["sourceTimeSec"]) > 1e-4:
            continue
        for joint, point in frame["joints"].items():
            mapped = joint
            if camera.get("bilateralAssignment") == "swapped":
                mapped = joint.replace("left_", "TEMP_").replace("right_", "left_").replace("TEMP_", "right_")
            if mapped in names:
                j = names.index(mapped)
                observations[index, j] = point[:2]
                observed[index, j] = True
    if not observed.any():
        raise ValueError("no exact synchronized source pose samples")
    image_offset += np.median((observations-(baseline@projection.T+image_offset))[observed], axis=0)
    # Third differences in per-key units are calibrated to the actual retained
    # cadence; reject nonuniform sampling rather than silently changing speed.
    dt = np.diff(times)
    if not np.allclose(dt, np.median(dt), rtol=.01, atol=1e-6):
        raise ValueError("nonuniform retained clock requires explicit resampling")
    third = np.diff(target, n=3, axis=0)
    jerk_allowance = np.maximum(.001, 2*np.median(np.linalg.norm(third, axis=-1), axis=0))
    tracks = deepcopy(rig["contactFootTracks"])
    side = moving_support["side"]
    trajectory = moving_support["trajectory"]
    if trajectory.get("worldXyzObserved") is not False:
        raise ValueError("moving support must retain inferred provenance")
    if trajectory["sourceVideoSha256"] != payload["sourceFootSupportEvidence"]["sourceVideoSha256"]:
        raise ValueError("source identity mismatch")
    trajectory_times = np.asarray(trajectory["sourceTimesSec"])
    media_times = np.asarray(payload["sourceFootSupportEvidence"]["footPatchEvidence"]["sourceTimesSec"])
    if media_times.shape != times.shape or np.any(np.diff(media_times) <= 0):
        raise ValueError("exact retained foot/media clock missing")
    moving_rows = (media_times >= trajectory_times[0]-1e-8) & (media_times <= trajectory_times[-1]+1e-8)
    moving_target = np.column_stack([
        np.interp(media_times, trajectory_times, np.asarray(trajectory["targetWorld"])[:, axis])
        for axis in range(3)])
    base_axes = material_axes(rig, np.arange(n), coordinates=q0)
    binding = moving_support["binding"]
    def material(points, axes, foot_side, episodes):
        return _native_material_points_at_poses(
            points[:, names.index(foot_side+"_ankle")],
            points[:, names.index(foot_side+"_foot")], axes[foot_side],
            episodes, native_geometry["sides"][foot_side], foot_scale)
    prior_material = material(baseline, base_axes, side, [binding]*n)
    gauge_changes = []
    for index in moving_support.get("poseDerivedGaugeEpisodeIndices", []):
        entry = tracks[side]["episodes"][index]
        if entry["mode"] != "stationary":
            raise ValueError("only audited pose-derived stationary gauges may move")
        rows = moving_rows & (np.arange(n) >= entry["startFrame"]) & (np.arange(n) <= entry["endFrame"])
        if not rows.any():
            continue
        normal = np.asarray(entry["surfaceNormal"], float)
        normal /= np.linalg.norm(normal)
        delta = np.mean((moving_target-prior_material)[rows], axis=0)
        delta -= normal*np.dot(delta, normal)
        before = entry["targetWorld"]
        entry["targetWorld"] = (np.asarray(before)+delta).tolist()
        gauge_changes.append({"side": side, "episodeIndex": index, "before": before,
                              "after": entry["targetWorld"], "observed": False})
    episode_rows = []
    for foot_side in ("left", "right"):
        for entry in tracks[foot_side]["episodes"]:
            rows = np.arange(entry["startFrame"], entry["endFrame"]+1)
            episode_rows.append((foot_side, entry, rows))
    # Lie increments avoid discontinuities at the +/-pi rotvec branch.
    original_rotations = Rotation.from_rotvec(q0[:, 3:].reshape(-1, 3))
    scales = np.r_[np.full(3, .04), np.full(width-3, .15)]
    axial_slots = []
    if material_objective:
        for side in ("left", "right"):
            joint = names.index(side+"_foot")
            if joint in rig["parents"]:
                raise ValueError("axial material refinement requires a leaf foot")
            slot = rig["rotationJointNames"].index(side+"_foot")
            columns = slice(3+3*slot, 6+3*slot)
            offset = np.asarray(rig["offsets"][joint])
            axis = Rotation.from_rotvec(q0[:, columns]).apply(offset/np.linalg.norm(offset))
            axial_slots.append((columns, axis))
    best = [np.inf, np.zeros_like(q0)]
    calls = 0
    def coordinates(value):
        normalized = value.reshape(n, width)
        delta = normalized*scales
        for columns, axis in axial_slots:
            delta[:, columns] += .85*np.sum(normalized[:, columns]*axis, axis=1)[:, None]*axis
        rotations = Rotation.from_rotvec(delta[:, 3:].reshape(-1, 3))*original_rotations
        return np.c_[q0[:, :3]+delta[:, :3], rotations.as_rotvec().reshape(n, -1)]

    def residual(value):
        nonlocal calls
        calls += 1
        if perf_counter()-started > timeout_seconds:
            raise TimeoutError("bounded full-key solve deadline")
        q = coordinates(value)
        points = decode_rig(rig, q)
        axes = material_axes(rig, np.arange(n), coordinates=q)
        fidelity = ((points-target)*weights[..., None]*30).reshape(n, -1)
        image_delta = points@projection.T+image_offset-observations
        image_delta = np.sign(image_delta)*np.maximum(abs(image_delta)-.008, 0)
        image_delta[~observed] = 0
        contact = np.zeros((n, 6))
        for foot_side, entry, rows in episode_rows:
            actual = material(points, axes, foot_side, [entry]*n)
            if entry["mode"] == "stationary":
                delta = actual-np.asarray(entry["targetWorld"])
            else:
                normal = np.asarray(entry["surfaceNormal"], float)
                normal /= np.linalg.norm(normal)
                delta = (actual@normal-float(entry["planeOffsetMeters"]))[:, None]*normal
            offset = 0 if foot_side == "left" else 3
            contact[rows, offset:offset+3] = delta[rows]*1200*geometry_precision
        moving = material(points, axes, side, [binding]*n)-moving_target
        moving[~moving_rows] = 0
        # Source-image uncertainty is not fictitious exact world evidence.
        moving *= 100
        floor = []
        for foot_side in ("left", "right"):
            vertices = shoe_vertices(
                points[:, names.index(foot_side+"_ankle")],
                points[:, names.index(foot_side+"_foot")], axes[foot_side], None,
                foot_scale, native_geometry=native_geometry["sides"][foot_side])
            floor.append(np.minimum(vertices[:, :, 1].min(axis=1)-payload["renderFloorY"], 0)*1800*geometry_precision)
        anatomy, _ = anatomical_structure_residuals(points, names, reference=baseline)
        hinges = []
        for foot_side in ("left", "right"):
            indices = [names.index(foot_side+"_"+joint) for joint in ("hip", "knee", "ankle")]
            current_angle = angles(*(points[:, j] for j in indices))
            base_angle = angles(*(baseline[:, j] for j in indices))
            hinges.append(np.maximum(np.abs(current_angle-base_angle)-12., 0.)*2)
        jerk = np.zeros_like(points)
        value_jerk = np.diff(points, n=3, axis=0)
        magnitude = np.linalg.norm(value_jerk, axis=-1)
        jerk[1:-2] = value_jerk*np.maximum(
            0, 1-jerk_allowance/np.maximum(magnitude, 1e-12))[..., None]*180
        # Explicit seam value/velocity preservation, not invented cyclic source.
        seam = np.zeros((n, len(names)*3))
        seam[0] = ((points[-1]-points[0])-(baseline[-1]-baseline[0])).ravel()*60
        rows = np.c_[fidelity, image_delta.reshape(n, -1)*60, contact, moving, np.asarray(floor).T,
                     anatomy*100*geometry_precision, np.asarray(hinges).T, jerk.reshape(n, -1),
                     value.reshape(n, width)*.08, seam]
        if sampled_objective:
            current_rig = {**sampling_context, **rig, "coordinates": q.tolist()}
            rows = np.c_[rows, sampled_path_rows(
                current_rig, points, axes, tracks, geometry=native_geometry,
                scale=foot_scale, floor=payload["renderFloorY"],
                fps=float(payload["fps"]), wrap=payload.get("loop", {}).get("enabled") is True,
                material_objective=material_objective, reference_samples=reference_samples,
                reference_hinges=reference_hinges)]
        cost = float(np.sum(rows**2))
        if cost < best[0]:
            best[:] = cost, value.reshape(n, width).copy()
        return rows.ravel()
    initial = np.zeros(n*width)
    if initial_coordinates is not None:
        warm = np.asarray(initial_coordinates, float)
        if warm.shape != q0.shape or not np.isfinite(warm).all():
            raise ValueError("initial coordinates must match the complete retained rig")
        increment = (Rotation.from_rotvec(warm[:, 3:].reshape(-1, 3))
                     * original_rotations.inv()).as_rotvec().reshape(n, -1)
        delta = np.c_[warm[:, :3]-q0[:, :3], increment]
        normalized = delta/scales
        for columns, axis in axial_slots:
            normalized[:, columns] -= (1/.15-1)*np.sum(delta[:, columns]*axis, axis=1)[:, None]*axis
        initial = normalized.ravel()
        if np.max(abs(initial)) > 2.:
            raise ValueError("warm start outside original movement bounds")
    initial_rows = residual(initial)
    per_frame = len(initial_rows)//n
    pattern = lil_matrix((len(initial_rows), len(initial)), dtype=int)
    for frame in range(n):
        dependencies = set(range(max(0, frame-1), min(n, frame+3)))
        if sampled_objective:
            # Centered acceleration spans the preceding interval; each Hermite
            # endpoint tangent depends on both neighboring keys.
            dependencies.update(
                (frame+offset) % n if payload.get("loop", {}).get("enabled") is True
                else min(n-1, max(0, frame+offset))
                for offset in range(-2, 3))
        if frame == 0:
            dependencies.add(n-1)
        for neighbor in dependencies:
            pattern[frame*per_frame:(frame+1)*per_frame,
                    neighbor*width:(neighbor+1)*width] = 1
    stop = "deadline"
    evaluations = None
    try:
        fit = least_squares(residual, initial, jac_sparsity=pattern.tocsr(),
                            bounds=(-2., 2.), max_nfev=max_evaluations,
                            tr_options={"maxiter": 60}, ftol=1e-4)
        stop, evaluations = fit.message, fit.nfev
    except TimeoutError:
        pass
    q = coordinates(best[1])
    rig["coordinates"] = q.tolist()
    points = decode_rig(rig, q)
    rig["contactFootTracks"] = refresh_contact_foot_tracks(
        rig, points, tracks, side_axes=material_axes(rig, np.arange(n), coordinates=q))
    for frame, positions in zip(output["frames"], points):
        frame["joints"] = dict(zip(names, positions.tolist()))
    # Frame-based validators and renderer metadata must see the same material
    # orientations as fixed-rig playback. Never invent a bilateral calibration.
    from .native_material_frames import publish_material_frames
    publish_material_frames(output, canonicalize_reference=False)
    report = {
        "diagnosticOnly": True, "accepted": False, "seconds": perf_counter()-started,
        "stop": str(stop), "evaluations": evaluations, "residualCalls": calls,
        "initialCost": float(initial_rows@initial_rows), "finalCost": best[0],
        "geometryPrecisionMultiplier": geometry_precision,
        "sampledProductionObjective": sampled_objective,
        "nativeMaterialTemporalObjective": material_objective,
        "sampledAnatomyObjective": material_objective,
        "sampledBoneAngularObjective": material_objective,
        "sampledReliableKneePlaneObjective": material_objective,
        "publishedDerivedMaterialFrames": True,
        "leafFootAxialIncrementScaleRadians": 1. if material_objective else .15,
        "outliers": [{"frame": int(f), "joint": names[j], "predictionErrorMeters": errors[f, j]}
                     for f, j in np.argwhere(mask)],
        "inferredGaugeChanges": gauge_changes, "sourceEvidenceChanged": False,
        "exactSourcePoseJointSamples": int(observed.sum()),
        "limitations": ["Fixed camera and uncertain reconstructed depth retained.",
                        ("Quarter-frame production objective; independent dense admission required."
                         if sampled_objective else
                         "Key-space objective; dense playback admission still required."),
                        "No bilateral symmetry inferred without independent authority.",
                        "Rolling interpolation is inferred, never observed world XYZ."],
    }
    return output, report
