"""Explicit user-authorized priors for uncertain geometry, never source timing."""
from copy import deepcopy

import numpy as np
from scipy.spatial.transform import Rotation


def torso_forward(points, names):
    from exercise_motion_pkg.fitting.anatomy.motion_geometry import body_orientation_axes

    axes = body_orientation_axes(points, names)
    forward = np.cross(axes[:, 1], axes[:, 0])
    forward[:, 1] = 0.
    return forward / np.maximum(np.linalg.norm(forward, axis=1, keepdims=True), 1e-12)


def prepare_geometry_intent(problem, value, bounds):
    """Seed the same owner with an explicit qualitative geometry request.

    A continuous pivot fixes one material point, not the ankle or shoe pose.
    Heading is a soft relationship during the source's turn excursion. Root
    initialization solves the existing fidelity/acceleration objective globally
    on the cyclic clock; it neither duplicates endpoints nor retimes samples.
    """
    intent = (problem.observations or {}).get("inferredGeometryIntent")
    if not intent:
        return value, {"applied": False}
    if intent.get("authority") != "user_inferred_geometry_preference":
        raise ValueError("hybrid geometry intent requires explicit user authority")
    from exercise_motion_pkg.coupled_playback import _physical_acceleration
    from exercise_motion_pkg.native_foot_geometry import native_foot_marker_world
    from exercise_motion_pkg.surface_binding import _native_side_axes_for_coordinates

    q = problem.coordinates(value)
    points = problem.rig.decode(q)
    axes = _native_side_axes_for_coordinates(problem.rig, q, {})
    world = problem.rig.global_rotations(problem.pose_coordinates(value))
    forward = torso_forward(points, problem.rig.names)
    source_forward = torso_forward(problem.reference, problem.rig.names)
    angle = np.arctan2(np.cross(source_forward[0], source_forward)[:, 1],
                      source_forward @ source_forward[0])
    excursion = abs(angle)
    excursion /= max(float(excursion.max()), 1e-12)
    result = value.copy()
    changes = result[:problem.pose_size].reshape(problem.count, problem.width)
    problem.heading_preferences = []
    problem.continuous_pivot_groups = []
    for side in intent.get("alignFootHeadingDuringSourceTurn", []):
        if side not in ("left", "right"):
            raise ValueError("invalid heading preference side")
        ankle, foot = (problem.rig.names.index(side+"_"+part) for part in ("ankle", "foot"))
        heel, toe = native_foot_marker_world(
            points[:, ankle], points[:, foot], axes[side], problem.geometry["sides"][side])
        direction = toe-heel
        direction[:, 1] = 0.
        direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-12)
        yaw = np.arctan2(np.cross(direction, forward)[:, 1], np.sum(direction*forward, axis=1))
        turn = Rotation.from_rotvec(np.column_stack((yaw*0., yaw*excursion, yaw*0.))).as_matrix()
        local = np.swapaxes(world[ankle], -1, -2) @ turn @ world[foot]
        index = problem.joints.index(foot)
        changes[:, 3+3*index:6+3*index] = (
            Rotation.from_matrix(local) * problem.rotations[index].inv()).as_rotvec()
        problem.heading_preferences.append((side, excursion.copy()))
    for side in intent.get("preserveObservedMaterialPivot", []):
        if side not in ("left", "right"):
            raise ValueError("invalid pivot preference side")
        regions = [r for r in problem.regions if r["side"] == side
                   and r.get("supportStates")
                   and all(s == "toe_only" for s in r["supportStates"])]
        if not regions:
            raise ValueError("continuous pivot request lacks matching source support evidence")
        episodes = problem.tracks[side]["episodes"]
        for region in regions:
            start, end = min(region["cursors"]), max(region["cursors"])
            indices = [i for i,e in enumerate(episodes)
                       if e["startFrame"] <= end and e["endFrame"] >= start]
            masters = [i for i in indices if episodes[i]["mode"] == "stationary"
                       and str(episodes[i].get("anchorId","")).startswith("inferred-")
                       and episodes[i].get("worldXyzObserved") is not True]
            if len(masters) < 2:
                continue
            master = masters[0]
            identity = episodes[master]
            for index in indices:
                episode = episodes[index]
                if (episode.get("worldXyzObserved") is True
                        or (episode["mode"] == "stationary" and index not in masters)
                        or not np.allclose(episode["materialOffsetLocalMeters"],
                                           identity["materialOffsetLocalMeters"], atol=1e-8, rtol=0.)
                        or not np.allclose(episode["surfaceNormal"], identity["surfaceNormal"],
                                           atol=1e-8, rtol=0.)
                        or abs(episode["planeOffsetMeters"]-identity["planeOffsetMeters"]) > 1e-8):
                    raise ValueError("continuous pivot request conflicts with material/plane authority")
            problem.continuous_pivot_groups.append((side, master, indices))
    if intent.get("cyclicRootFidelity") and problem.cyclic:
        times = np.asarray(problem.observations["sourceTimesSec"])
        period = times[-1]-times[0]+1/problem.fps
        acceleration = _physical_acceleration(np.eye(problem.count), times,
                                              cyclic=True, period=period)
        # Exact ratio of the owner's existing root fidelity and acceleration
        # residual scales (.05 m and 10 m/s²); no new temporal weight.
        smoothed = np.linalg.solve(
            np.eye(problem.count)+(.05/10.)**2*acceleration.T@acceleration, q[:, :3])
        changes[:, :3] = smoothed-problem.baseline[:, :3]
    np.clip(result, -bounds, bounds, out=result)
    if problem.continuous_pivot_groups:
        result = _seed_reachable_root(problem, result, bounds)
    problem.cache = None
    return result, dict(applied=True, sourceClockChanged=False,
                        headingSides=[s for s,_ in problem.heading_preferences],
                        continuousPivots=[dict(side=s,master=m,episodes=indices)
                                          for s,m,indices in problem.continuous_pivot_groups],
                        cyclicRootFidelity=bool(intent.get("cyclicRootFidelity") and problem.cyclic))


def _seed_reachable_root(problem, value, bounds):
    """Reconcile changed pivots with both leg reach balls before contact IK.

    The IK retraction cannot supply a useful derivative when a newly inferred
    ankle target is outside the leg's reach. Solve root translations against
    those raw target balls first, retaining the cyclic acceleration objective.
    No playback reach clamp or anatomical length changes are involved.
    """
    from scipy.optimize import least_squares
    from exercise_motion_pkg.contact_sampling import _native_episode_by_frame
    from exercise_motion_pkg.contact_interpolation import _native_material_points_at_poses
    from exercise_motion_pkg.surface_binding import _native_side_axes_for_coordinates
    from exercise_motion_pkg.coupled_playback import _physical_acceleration
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS

    q = problem.pose_coordinates(value)
    points = problem.rig.decode(q)
    axes = _native_side_axes_for_coordinates(problem.rig, q, {})
    tracks = problem.contact_tracks(value)
    constraints = []
    for side in ("left", "right"):
        episodes = _native_episode_by_frame(tracks.get(side, {"episodes": []}))
        if not episodes:
            continue
        rows = np.array(sorted(episodes), dtype=int)
        hip, knee, ankle, foot = (problem.rig.names.index(side+"_"+part)
                                  for part in ("hip", "knee", "ankle", "foot"))
        material = _native_material_points_at_poses(
            points[rows, ankle], points[rows, foot], axes[side][rows],
            [episodes[f] for f in rows], problem.geometry["sides"][side], problem.scale)
        for i, frame in enumerate(rows):
            e = episodes[frame]
            normal = np.asarray(e["surfaceNormal"])
            projection = (np.eye(3) if e["mode"] == "stationary"
                          else np.outer(normal, normal))
            shift = (np.asarray(e["targetWorld"])-material[i] if e["mode"] == "stationary"
                     else normal*(e["planeOffsetMeters"]-material[i]@normal))
            delta = points[frame, ankle]+shift-points[frame, hip]
            thigh = np.linalg.norm(points[frame, knee]-points[frame, hip])
            shin = np.linalg.norm(points[frame, ankle]-points[frame, knee])
            constraints.append((frame, projection, delta, abs(thigh-shin), thigh+shin))
    frames = np.array([c[0] for c in constraints])
    projection = np.array([c[1] for c in constraints])
    delta = np.array([c[2] for c in constraints])
    low, high = np.array([c[3:] for c in constraints]).T
    times = np.asarray(problem.observations["sourceTimesSec"])
    period = times[-1]-times[0]+1/problem.fps
    acceleration = _physical_acceleration(
        np.eye(problem.count), times, cyclic=problem.cyclic, period=period)
    def residual(flat):
        root = flat.reshape(problem.count, 3)
        reach = np.linalg.norm(delta-np.einsum("fij,fj->fi", projection, root[frames]), axis=1)
        return np.r_[1000.*np.minimum(reach-low-PLAYBACK_CONTACT_LIMIT_METERS, 0.),
                     1000.*np.minimum(high-reach-PLAYBACK_CONTACT_LIMIT_METERS, 0.),
                     (.2*root).ravel(), (.001*acceleration@(q[:, :3]+root)).ravel()]
    current = value[:problem.pose_size].reshape(problem.count, problem.width)[:, :3]
    limits = bounds[:problem.pose_size].reshape(problem.count, problem.width)[:, :3]
    fit = least_squares(residual, np.zeros(problem.count*3),
                        bounds=((-limits-current).ravel(), (limits-current).ravel()),
                        max_nfev=30)
    result = value.copy()
    result[:problem.pose_size].reshape(problem.count, problem.width)[:, :3] += (
        fit.x.reshape(problem.count, 3))
    return result


def apply_pivot_tracks(problem, tracks):
    for side, master, indices in getattr(problem, "continuous_pivot_groups", []):
        source = tracks[side]["episodes"][master]
        target = deepcopy(source["targetWorld"])
        for index in indices:
            episode = tracks[side]["episodes"][index]
            episode["mode"] = "stationary"
            episode.pop("supportIntervalId", None)
            episode["targetWorld"] = deepcopy(target)
            episode["anchorId"] = source["anchorId"]
            for frame in range(episode["startFrame"], episode["endFrame"]+1):
                tracks[side]["anchorIds"][frame] = source["anchorId"]
    return tracks


def heading_preference_rows(problem, positions, axes, cursors):
    from exercise_motion_pkg.native_foot_geometry import native_foot_marker_world

    rows = []
    for side, excursion in getattr(problem, "heading_preferences", []):
        ankle, foot = (problem.rig.names.index(side+"_"+part) for part in ("ankle","foot"))
        heel,toe = native_foot_marker_world(
            positions[:,ankle],positions[:,foot],axes[side],problem.geometry["sides"][side])
        direction = toe-heel
        direction[:,1] = 0.
        direction /= np.maximum(np.linalg.norm(direction,axis=1,keepdims=True),1e-12)
        weight = np.interp(cursors,np.arange(problem.count+1),np.r_[excursion,excursion[0]])
        rows.append(.01*weight[:,None]*(direction-torso_forward(positions,problem.rig.names))/.35)
    return rows
