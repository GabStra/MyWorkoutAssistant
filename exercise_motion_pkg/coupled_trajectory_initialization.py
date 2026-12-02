"""One encoded trajectory owns supported and released material frames.

Numerical restoration is not an infeasibility certificate. All acceptance is
through production playback, with immutable contact identities and source time.
"""
from time import monotonic
from copy import deepcopy
import json

import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import lil_matrix
from scipy.spatial.transform import Rotation


def source_region_observations(payload):
    """Carry measured image regions, never a proposal's inferred world targets."""
    from .pose_fidelity import materialized_camera_placement_transform

    evidence = payload.get("sourceFootSupportEvidence") or {}
    regions = []
    seen = set()
    for key in ("sourceRegionMaterialStationarityEvidence",
                "sourceMaterialStationarityEvidence"):
        for episode in (evidence.get(key) or {}).get("episodes", []):
            region = episode.get("regionMotionTrajectory")
            if not region:
                continue
            # Only exact duplicate receipts may be coalesced. Different
            # patches/regions on the same side and clock remain independent.
            identity = json.dumps(region, sort_keys=True)
            if identity in seen:
                continue
            if (region.get("sourceVideoSha256") != evidence.get("sourceVideoSha256")
                    or not region.get("sourceVideoSha256")
                    or region.get("reference") != "registered_scene"):
                raise ValueError("region observation source identity/registration mismatch")
            seen.add(identity)
            regions.append(deepcopy(region))
    if not regions:
        return None
    clock = np.asarray([frame["sourceTimeSec"] for frame in payload["frames"]], float)
    if not np.isfinite(clock).all() or np.any(np.diff(clock) <= 0):
        raise ValueError("region observations require an ordered source clock")
    camera = payload["sourcePoseCameraReference"]["camera"]
    placement = materialized_camera_placement_transform(payload["sourcePoseReference"], payload)
    if not placement.get("available"):
        raise ValueError("region observation camera placement unavailable")
    rotation = (np.asarray(camera["cameraRotation"]) @ placement["orientation"]
                / placement["scale"])
    a, b, *_ = camera["cameraImageTransform"]
    patch = evidence["footPatchEvidence"]
    projection = np.asarray([a*rotation[0]-b*rotation[1],
                             b*rotation[0]+a*rotation[1]])
    projection *= np.asarray([patch["imageWidth"], patch["imageHeight"]])[:, None]
    if not np.isfinite(projection).all() or np.linalg.matrix_rank(projection) != 2:
        raise ValueError("region observation camera projection invalid")
    for region in regions:
        times = np.asarray(region["sourceTimesSec"], float)
        positions = np.asarray(region["positionsPixels"], float)
        radius = np.asarray(region["uncertaintyRadiusPixels"], float)
        if (len(times) < 2 or positions.shape != (len(times), 2)
                or radius.shape != times.shape or np.any(radius < 0)
                or not all(np.isfinite(v).all() for v in (times, positions, radius))
                or np.any(np.diff(times) <= 0)
                or times[0] < clock[0]-1e-8 or times[-1] > clock[-1]+1e-8
                or region["side"] not in ("left", "right")):
            raise ValueError("invalid region observation clock/uncertainty")
        region["cursors"] = np.interp(times, clock, np.arange(len(clock)))
    return dict(regions=regions, projection=projection, sourceTimesSec=clock,
                inferredGeometryIntent=deepcopy(payload.get("inferredGeometryIntent")))


def _physical_acceleration(values, times, *, cyclic, period):
    """Centered velocity differences on interval-midpoint times."""
    values, times = np.asarray(values), np.asarray(times)
    dt = np.diff(np.r_[times, times[0]+period])
    shape = (-1,) + (1,)*(values.ndim-1)
    velocity = (np.roll(values, -1, axis=0)-values)/dt.reshape(shape)
    acceleration = ((velocity-np.roll(velocity, 1, axis=0))
                    / ((dt+np.roll(dt, 1))/2).reshape(shape))
    if not cyclic:
        acceleration[[0, -1]] = 0.
    return acceleration


def _ground_material_velocity(vertices, times, floor_y, *, cyclic, period,
                              contact_tolerance):
    """Tangential speed of fixed material, not of a switching lowest-point track.

    Select support *after* differentiating every vertex trajectory. Differencing
    the minimum-height point instead fabricates velocity whenever a rolling shoe
    changes contact vertex. This is a soft no-slip preference, never a contact
    observation or an instruction to flatten/freeze a shoe.
    """
    vertices = np.asarray(vertices, dtype=float)
    times = np.asarray(times, dtype=float)
    dt = np.diff(np.r_[times, times[0] + period])
    forward = (np.roll(vertices, -1, axis=0) - vertices) / dt[:, None, None]
    velocity = (forward + np.roll(forward, 1, axis=0)) / 2.
    if not cyclic:
        velocity[0], velocity[-1] = forward[0], forward[-2]
    lowest = np.argmin(vertices[..., 1], axis=1)
    rows = np.arange(len(vertices))
    clearance = vertices[rows, lowest, 1] - floor_y
    # A released shoe receives no friction merely because it has a lowest point.
    grounded = np.clip(1. - np.maximum(clearance, 0.) / contact_tolerance, 0., 1.)
    return velocity[rows, lowest][:, [0, 2]] * grounded[:, None]


def _sample_playback_domain(payload, cursors, *, cyclic):
    """Keep useful reach derivatives for invalid probes without admitting them.

    Production playback raises outside its two-bone reach domain. Sample the
    valid subset unchanged; pre-IK geometry on invalid rows is diagnostic only,
    and an explicit negative reach margin makes every such proposal inadmissible.
    """
    from .contact_interpolation import ContactFootIKUnreachable
    from .rig_playback import sample_rig

    try:
        points, axes = sample_rig(payload, cursors, wrap=cyclic, return_side_axes=True)
        return points, axes, np.ones(len(cursors))
    except ContactFootIKUnreachable:
        raw = {key: value for key, value in payload.items() if key != "contactFootTracks"}
        points, axes = sample_rig(raw, cursors, wrap=cyclic, return_side_axes=True)
    remaining = np.arange(len(cursors))
    reach = np.ones(len(cursors))
    while len(remaining):
        try:
            valid, valid_axes = sample_rig(
                payload, cursors[remaining], wrap=cyclic, return_side_axes=True)
            points[remaining] = valid
            for side in axes:
                axes[side][remaining] = valid_axes[side]
            break
        except ContactFootIKUnreachable as error:
            if error.query_indexes is None:
                raise
            failed = error.query_indexes[error.samples]
            if not len(failed):
                raise
            deficits = np.maximum(
                error.minimum[error.samples]-error.distance[error.samples],
                error.distance[error.samples]-error.maximum[error.samples])
            reach[remaining[failed]] = -np.maximum(deficits, 1e-8)
            remaining = np.delete(remaining, failed)
    return points, axes, reach


def _local_sparsity(count, subdivisions, rows_per_sample, width, radius=2):
    """Conservative Hermite/contact stencil, including the cyclic boundary.

    Both end-point tangents and refreshed material axes use neighboring keys.
    Wrapping the stencil on nonloops only adds dependencies; it cannot omit one.
    """
    result = lil_matrix((count * subdivisions * rows_per_sample, count * width),
                        dtype=int)
    for frame in range(count):
        rows = slice(frame * subdivisions * rows_per_sample,
                     (frame + 1) * subdivisions * rows_per_sample)
        for neighbor in range(frame - radius, frame + radius + 1):
            column = neighbor % count
            result[rows, column * width:(column + 1) * width] = 1
    return result.tocsr()


def _region_sparsity(sparse, problem, subdivisions, row_width):
    """Image displacement owns two poses, not two dense temporal neighborhoods.

    At exact keys production playback uses the key pose directly. Fractional
    queries retain the conservative Hermite/contact stencil. Multiple measured
    times scattered into one constraint row must union their dependencies.
    """
    def frames(cursor):
        first = int(np.floor(cursor))
        return ([first] if float(cursor).is_integer()
                else range(first-2, first+3))

    for index, region in enumerate(problem.regions):
        image_column = problem.labels.index(f"region_image:{index}")
        reach_column = problem.labels.index(f"region_reach:{index}")
        for sample in range(problem.count*subdivisions):
            for column in (image_column, reach_column):
                row = sample*row_width+column
                sparse.rows[row], sparse.data[row] = [], []
        for cursor in region["cursors"]:
            sample = min(round(float(cursor)*subdivisions), problem.count*subdivisions-1)
            for column, queries in (
                    (image_column, (cursor, region["cursors"][0])),
                    (reach_column, (cursor,))):
                for query in queries:
                    for frame in frames(query):
                        key = frame % problem.count
                        sparse[sample*row_width+column,
                               key*problem.width:(key+1)*problem.width] = 1
    return sparse


def _inferred_anchor_groups(tracks):
    """Only explicitly inferred identities may acquire a new world placement."""
    groups = {}
    for side in ("left", "right"):
        for index, episode in enumerate(tracks.get(side, {}).get("episodes", [])):
            anchor = str(episode.get("anchorId", ""))
            if (episode.get("mode") != "stationary"
                    or not anchor.startswith("inferred-")
                    or episode.get("worldXyzObserved") is True):
                continue
            groups.setdefault((side, anchor), []).append(index)
    return list(groups.items())


def _material_frames(points, axes, names):
    frames = []
    for side in ("left", "right"):
        forward = points[:, names.index(side+"_foot")]-points[:, names.index(side+"_ankle")]
        forward /= np.linalg.norm(forward, axis=1, keepdims=True)
        lateral = axes[side]-forward*np.sum(axes[side]*forward, axis=1, keepdims=True)
        lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
        frames.append(np.stack((forward, np.cross(lateral, forward), lateral), axis=-1))
    return np.stack(frames, axis=1)


def _trajectory_objective(state, source_points, source_frames, names, *, cyclic, subdivisions):
    """Source fidelity and actual joint/mesh/SO(3) variation, after feasibility.

    Time is measured in original source-frame units; no key is retimed.
    Source positions/rotations are uncertain preferences, never observed pins.
    """
    _, _, positions, meshes, axes, _ = state
    frames = _material_frames(positions, axes, names)
    relative = frames @ np.swapaxes(source_frames, -1, -2)
    rotation_change = Rotation.from_matrix(relative.reshape(-1, 3, 3)).as_rotvec()
    total = float(np.mean(((positions-source_points)/.02)**2)
                  + np.mean((rotation_change/.35)**2))
    for array in (positions, *meshes):
        second = (np.roll(array, -1, axis=0)-2*array
                  + np.roll(array, 1, axis=0))*subdivisions**2
        if not cyclic:
            second = second[1:-subdivisions]
        if second.size:
            total += float(np.mean((second/.02)**2))
    relative_steps = np.roll(frames, -1, axis=0) @ np.swapaxes(frames, -1, -2)
    velocity = Rotation.from_matrix(relative_steps.reshape(-1, 3, 3)).as_rotvec()
    velocity = velocity.reshape(len(frames), 2, 3)*subdivisions
    acceleration = (velocity-np.roll(velocity, 1, axis=0))*subdivisions
    if not cyclic:
        acceleration = acceleration[1:-subdivisions]
    if acceleration.size:
        total += float(np.mean((acceleration/.35)**2))
    return total


def _bounded_feasibility(initial, bounds, margins, sparsity, *, deadline,
                         max_evaluations=40):
    """Restore hard margins; never substitute solver convergence for admission."""
    best = None
    evaluations = 0

    def residual(value):
        nonlocal best, evaluations
        if monotonic() >= deadline:
            raise TimeoutError
        evaluated = np.asarray(margins(value), float).ravel()
        if not np.isfinite(evaluated).all():
            raise ValueError("nonfinite coupled trajectory constraint")
        violation = np.minimum(evaluated, 0.)
        score = float(violation @ violation)
        evaluations += 1
        if best is None or score < best[0]:
            best = score, value.copy(), evaluated.copy()
        return violation

    reason = "evaluation_budget"
    try:
        residual(initial)
        if np.min(best[2]) < -1e-8:
            fit = least_squares(
                residual, initial, bounds=(-bounds, bounds),
                jac_sparsity=sparsity, max_nfev=max_evaluations,
                ftol=1e-10, xtol=1e-10, gtol=1e-10)
            residual(fit.x)
            reason = str(fit.message)
    except TimeoutError:
        reason = "deadline"
    feasible = best is not None and np.min(best[2]) >= -1e-8
    return (None if best is None else best[1]), {
        "feasible": bool(feasible),
        "status": "feasible" if feasible else "bounded_solver_failure",
        "infeasibilityProven": False,
        "stopReason": reason, "constraintEvaluations": evaluations,
        "minimumScaledMargin": None if best is None else float(np.min(best[2])),
    }


class ProductionTrajectory:
    """Persistent root/local SO(3) variables and their actual admission map."""

    def __init__(self, rig, baseline, specs, pins, targets, *, project, tracks,
                 geometry, scale, floor_y, cyclic, height_episodes,
                 region_observations=None, fps=30.):
        from .controlled_motion import _sampling_payload
        from .joint_plant_initialization import _resolve_ankle_height_episodes

        self.rig, self.baseline, self.specs = rig, baseline.copy(), specs
        self.pins, self.targets = pins.copy(), targets.copy()
        self.project, self.tracks = project, tracks
        self.geometry, self.scale, self.floor = geometry, scale, floor_y
        self.cyclic, self.count = cyclic, len(baseline)
        self.reference = specs[0]["sourceHingeContext"][2].copy()
        # With contact retraction, knee/shin rotations are outputs of the
        # fixed-length IK, not three redundant ways to rotate the same shoe.
        # Released keys still require all leg articulation variables.
        self.joints = [rig.names.index(side + "_" + part)
                       for side in ("left", "right")
                       for part in ("knee", "ankle", "foot")]
        # A source-observed hybrid solve measures the complete body, so its
        # inferred orientation cannot remain frozen outside the legs. Retain
        # the leg prefix for explicit seed migration; fixed hip/collar sockets
        # still belong to their parent and never acquire independent offsets.
        if region_observations is not None:
            self.joints.extend(joint for joint in rig.active if joint not in self.joints)
        self.slots = [rig.slots[joint] for joint in self.joints]
        self.width = 3 + 3 * len(self.slots)
        self.anchor_groups = _inferred_anchor_groups(tracks)
        self.pose_size = self.count*self.width
        self.observations = region_observations
        self.fps = float(fps)
        self.anchor_end = self.pose_size + 2*len(self.anchor_groups)
        self.regions = [] if region_observations is None else region_observations["regions"]
        # A constant convex shoe correspondence is inferred independently of
        # the contact point. It is an optimistic whole-shoe region model, not
        # an observed vertex or an assertion of visible region membership.
        self.texture_vertex_count = 0
        if self.regions:
            from .foot_geometry import shoe_vertices
            from .support_geometry import _native_side_axes_for_coordinates
            points = rig.decode(baseline)
            axes = _native_side_axes_for_coordinates(rig, baseline, {})
            side = self.regions[0]["side"]
            self.texture_vertex_count = shoe_vertices(
                points[:1, rig.names.index(side+"_ankle")],
                points[:1, rig.names.index(side+"_foot")], axes[side][:1], None,
                scale, native_geometry=geometry["sides"][side]).shape[1]
        self.anchor_bases = []
        for (side, _), indices in self.anchor_groups:
            episode = tracks[side]["episodes"][indices[0]]
            normal = np.asarray(episode["surfaceNormal"], float)
            normal /= np.linalg.norm(normal)
            tangent = np.eye(3)[np.argmin(abs(normal))]
            tangent -= normal*np.dot(normal, tangent)
            tangent /= np.linalg.norm(tangent)
            self.anchor_bases.append(np.stack((tangent, np.cross(normal, tangent)), axis=1))
        self.rotations = [Rotation.from_rotvec(baseline[:, slot:slot+3])
                          for slot in self.slots]
        self.heights = _resolve_ankle_height_episodes(
            height_episodes, rig.decode(baseline))
        self.payload = _sampling_payload(rig, baseline)
        from .physical_validation import span_rigidity_violations
        self.span_targets = {label: target for label, (_, target) in
                             span_rigidity_violations(rig.decode(baseline), rig.names).items()}
        self.labels = []
        self.cache = None

    def pose_coordinates(self, value):
        change = np.asarray(value)[:self.pose_size].reshape(self.count, self.width)
        result = self.baseline.copy()
        result[:, :3] += change[:, :3]
        for index, (slot, original) in enumerate(zip(self.slots, self.rotations)):
            result[:, slot:slot+3] = (
                Rotation.from_rotvec(change[:, 3+3*index:6+3*index])
                * original).as_rotvec()
        return result

    def coordinates(self, value):
        result = self.pose_coordinates(value)
        # Do not project back onto the old pose-derived XYZ anchor. Native
        # contact and observed pins are simultaneous constraints below, on the
        # same persistent encoded state used for release and playback.
        tracks = self.contact_tracks(value)
        if self.regions:
            return self.retract_contacts(result, tracks)
        return self.project(result, tracks)

    def retract_contacts(self, coordinates, tracks):
        """Eliminate key contact translation without eliminating shoe rotation.

        Reuse production two-bone IK; observed joint pins retain their authority.
        Invalid reach probes remain unprojected and fail the contact constraints.
        """
        from .contact_interpolation import (
            _native_episode_by_frame, _native_material_points_at_poses, _solve_knee,
        )
        from .support_geometry import _native_side_axes_for_coordinates
        from .supported_contact_rig import _shortest_rotations

        result = coordinates.copy()
        points = self.rig.decode(coordinates)
        world = self.rig.global_rotations(coordinates)
        axes = _native_side_axes_for_coordinates(self.rig, coordinates, {})
        for side in ("left", "right"):
            hip, knee, ankle, foot = (self.rig.names.index(side+"_"+part)
                                      for part in ("hip", "knee", "ankle", "foot"))
            episodes = _native_episode_by_frame(tracks.get(side, {}))
            rows = np.array([frame for frame in episodes if not
                             self.pins[frame, [knee, ankle, foot]].any()], dtype=int)
            if not len(rows):
                continue
            material = _native_material_points_at_poses(
                points[rows, ankle], points[rows, foot], axes[side][rows],
                [episodes[frame] for frame in rows],
                self.geometry["sides"][side], self.scale)
            shift = np.zeros_like(material)
            for index, frame in enumerate(rows):
                episode = episodes[frame]
                if episode["mode"] == "stationary":
                    shift[index] = np.asarray(episode["targetWorld"])-material[index]
                else:
                    normal = np.asarray(episode["surfaceNormal"], float)
                    normal /= np.linalg.norm(normal)
                    shift[index] = normal*(episode["planeOffsetMeters"]-material[index]@normal)
            target = points[rows, ankle]+shift
            thigh = np.linalg.norm(points[rows, knee]-points[rows, hip], axis=1)
            shin = np.linalg.norm(points[rows, ankle]-points[rows, knee], axis=1)
            reach = np.linalg.norm(target-points[rows, hip], axis=1)
            valid = (reach > abs(thigh-shin)+1e-8) & (reach < thigh+shin-1e-8)
            rows, target, thigh, shin = rows[valid], target[valid], thigh[valid], shin[valid]
            if not len(rows):
                continue
            solved = _solve_knee(points[rows, hip], points[rows, knee],
                                 points[rows, ankle], target, thigh, shin, side)
            knee_world = (_shortest_rotations(
                solved-points[rows, hip], points[rows, knee]-points[rows, hip])
                          @ world[knee][rows])
            ankle_world = (_shortest_rotations(
                target-solved, points[rows, ankle]-points[rows, knee]) @ world[ankle][rows])
            for joint, parent, rotation in (
                    (knee, world[hip][rows], knee_world),
                    (ankle, knee_world, ankle_world),
                    (foot, ankle_world, world[foot][rows])):
                slot = self.rig.slots[joint]
                result[rows, slot:slot+3] = Rotation.from_matrix(
                    np.swapaxes(parent, -1, -2) @ rotation).as_rotvec()
        return result

    def contact_tracks(self, value):
        tracks = deepcopy(self.tracks)
        changes = np.asarray(value)[self.pose_size:self.anchor_end].reshape(-1, 2)
        for group, basis, change in zip(self.anchor_groups, self.anchor_bases, changes):
            (side, _), indices = group
            for index in indices:
                episode = tracks[side]["episodes"][index]
                normal = np.asarray(episode["surfaceNormal"], float)
                normal /= np.linalg.norm(normal)
                target = np.asarray(episode["targetWorld"], float)
                # The support plane is authoritative; reconstructed normal
                # placement was not an observed 3D pin.
                target += normal*(float(episode["planeOffsetMeters"])-np.dot(normal, target))
                episode["targetWorld"] = (target+basis@change).tolist()
        from .hybrid_geometry_intent import apply_pivot_tracks
        return apply_pivot_tracks(self, tracks)

    def region_margins(self, value, payload):
        from .foot_geometry import shoe_vertices

        margins = []
        for index, region in enumerate(self.regions):
            sampled, axes, reach = _sample_playback_domain(
                payload, region["cursors"], cyclic=self.cyclic)
            side = region["side"]
            vertices = shoe_vertices(
                sampled[:, self.rig.names.index(side+"_ankle")],
                sampled[:, self.rig.names.index(side+"_foot")], axes[side], None,
                self.scale, native_geometry=self.geometry["sides"][side])
            weights = self.texture_weights(value, index)
            point = np.einsum("fvi,v->fi", vertices, weights)
            displacement = (point-point[0]) @ self.observations["projection"].T
            measured = np.asarray(region["positionsPixels"], float)
            radius = np.asarray(region["uncertaintyRadiusPixels"], float)
            error = np.linalg.norm(displacement-(measured-measured[0]), axis=1)
            margins.append((radius+radius[0]-error, reach))
        return margins

    def texture_weights(self, value, index):
        start = self.anchor_end + index*self.texture_vertex_count
        logits = np.asarray(value)[start:start+self.texture_vertex_count]
        weights = np.exp(logits-np.max(logits))
        return weights/weights.sum()

    def evaluate(self, value, subdivisions):
        from .anatomical_repair import repair_residuals
        from .contact_heel_repair import _INTERIOR_MARGIN_DEGREES
        from .contact_interpolation import (
            native_material_playback_residuals, refresh_contact_foot_tracks,
        )
        from .controlled_motion import (
            hinge_coordinates,
            transported_hinge_dots,
        )
        from .foot_geometry import shoe_vertices
        from .joint_plant_initialization import _foot_pose_report
        from .physical_validation import ARTICULATIONS, angles, source_articulation_fit_bounds
        from .rig_playback import (
            PLAYBACK_CONTACT_LIMIT_METERS, PLAYBACK_FLOOR_LIMIT_METERS,
            playback_reference_samples, sample_contact_reach_margins,
        )
        from .sequence_stabilization import frame_basis
        from .support_geometry import _native_side_axes_for_coordinates
        from .temporal_quality import body_orientation_axes

        key = (subdivisions, np.asarray(value).tobytes())
        if self.cache is not None and self.cache[0] == key:
            return self.cache[1]
        q = self.coordinates(value)
        points = self.rig.decode(q)
        axes = _native_side_axes_for_coordinates(
            self.rig, q, {"_nativeFootMaterialTracks": self.tracks})
        refreshed = refresh_contact_foot_tracks(
            self.rig, points, self.contact_tracks(value), side_axes=axes)
        payload = {**self.payload, "coordinates": q,
                   "contactFootTracks": refreshed,
                   "_nativeFootGeometryForSampling": self.geometry,
                   "_nativeFootScaleForSampling": self.scale}
        cursors = (np.arange(self.count)[:, None]
                   + np.arange(subdivisions) / subdivisions).ravel()
        if not self.cyclic:
            cursors = np.minimum(cursors, self.count - 1)
        sampled, side_axes, reach = _sample_playback_domain(
            payload, cursors, cyclic=self.cyclic)
        first = np.floor(cursors).astype(int)
        last = ((first + 1) % self.count if self.cyclic
                else np.minimum(first + 1, self.count - 1))
        alpha = cursors - first
        source, anatomy_source = playback_reference_samples(
            self.reference, first, last, alpha, self.rig.names)
        rows, labels, units = [], [], []
        preferences = {}

        def add(label, values, unit="radians", scale=1.):
            if "_source_" in label:
                # Hybrid authority: reconstructed 3D articulation is a source
                # preference, not a measured world pose. Physical anatomy,
                # explicit pins, contact modes/planes and source time remain hard.
                preferences[label] = float(np.min(values))
                return
            rows.append(np.asarray(values) / scale)
            labels.append(label)
            units.append((unit, scale))

        add("production_playback_reach", reach, "meters", .1)
        raw_reach, reach_active = sample_contact_reach_margins(
            payload, cursors, wrap=self.cyclic)
        for side_index, side in enumerate(("left", "right")):
            for bound_index, bound in enumerate(("lower", "upper")):
                add(side + "_unrepaired_contact_reach_" + bound,
                    np.where(reach_active[:, side_index],
                             raw_reach[:, side_index, bound_index], 1.),
                    "meters", .1)
        # A soft interior preference, not a new physical limit. At full
        # extension h=sqrt(L1**2-along**2) has an unbounded derivative.
        # Let the joint owner adjust root, orientation and inferred anchors
        # before reaching that singularity. Never alter playback or pins here.
        self.reach_conditioning = np.where(
            reach_active[..., None],
            np.minimum(raw_reach / PLAYBACK_CONTACT_LIMIT_METERS - 1., 0.), 0.)
        meshes = []
        for side in ("left", "right"):
            ankle, foot = (self.rig.names.index(side + "_" + part)
                           for part in ("ankle", "foot"))
            vertices = shoe_vertices(
                sampled[:, ankle], sampled[:, foot], side_axes[side], None,
                self.scale, native_geometry=self.geometry["sides"][side])
            meshes.append(vertices)
            add(side + "_native_floor",
                vertices[..., 1].min(axis=1) - self.floor
                + PLAYBACK_FLOOR_LIMIT_METERS, "meters", .1)
        contact = native_material_playback_residuals(
            sampled, self.rig.names, self.rig.offsets, refreshed, cursors,
            wrap=self.cyclic, interpolation=payload["interpolation"],
            key_side_axes=side_axes, fractional_side_axes=side_axes,
            native_geometry=self.geometry, foot_scale=self.scale)
        limit = np.where(alpha == 0., 1e-5,
                         PLAYBACK_CONTACT_LIMIT_METERS)
        for index, side in enumerate(side for side in ("left", "right")
                                     if side in refreshed):
            add(side + "_material_contact",
                limit - np.linalg.norm(contact[:, index*3:index*3+3], axis=1),
                "meters", .1)
        anatomy, anatomy_labels = repair_residuals(
            sampled, self.rig.names, self.span_targets, reference=anatomy_source)
        for index, label in enumerate(anatomy_labels):
            add(label, -anatomy[:, index], "anatomy_residual")
        body_axes = body_orientation_axes(source, self.rig.names)
        basis = frame_basis(body_axes[:, 1], body_axes[:, 0])
        parent, bend, sine = hinge_coordinates(sampled, self.rig.names, basis_points=source)
        source_parent, source_bend, _ = hinge_coordinates(source, self.rig.names)
        dots = transported_hinge_dots(source_parent, source_bend, parent, bend)
        hinge_specs = [row for row in ARTICULATIONS if row[0].endswith(("_knee", "_elbow"))]
        reliable = self.specs[0]["sourceHingeContext"][-1]
        for spec in self.specs:
            side = spec["side"]
            hip, knee, ankle, toe = spec["indices"]
            interpolate = lambda array: (1-alpha)*array[first] + alpha*array[last]
            angle = angles(sampled[:, hip], sampled[:, knee], sampled[:, ankle])
            reference_angle = angles(source[:, hip], source[:, knee], source[:, ankle])
            low, high = source_articulation_fit_bounds(
                reference_angle[:, None],
                [(side+"_knee", (hip, knee, ankle), np.rad2deg(spec["kneeTolerance"]))],
                global_reference_angles=spec["referenceKneeAngle"][:, None])
            add(side + "_knee_source_envelope", np.minimum(
                angle - np.maximum(low[:, 0], interpolate(spec["kneeLower"])),
                np.minimum(high[:, 0], interpolate(spec["kneeUpper"])) - angle))
            angle = angles(sampled[:, knee], sampled[:, ankle], sampled[:, toe])
            add(side + "_ankle_source_envelope",
                spec["ankleTolerance"] - np.deg2rad(_INTERIOR_MARGIN_DEGREES)
                - abs(angle - interpolate(spec["referenceAnkleAngle"])))
            pose = _foot_pose_report(
                np.einsum("fji,fj->fi", basis, source[:, toe]-source[:, ankle]),
                np.einsum("fji,fj->fi", basis, sampled[:, toe]-sampled[:, ankle]))
            for kind in ("heading", "pitch"):
                add(side + "_foot_source_" + kind, spec["ankleTolerance"]
                    - np.deg2rad(abs(pose[kind + "DeltaDegrees"])))
            column = next(i for i, row in enumerate(hinge_specs) if row[0] == side + "_knee")
            active = ((reliable[first, column] | reliable[last, column])
                      & (sine[:, column] > np.sin(np.deg2rad(15.))))
            add(side + "_hinge_source_direction", np.where(
                active, np.deg2rad(hinge_specs[column][-1])
                - np.arccos(np.clip(dots[:, column], -1., 1.)), np.pi))
        # Exact observed pins are checked at keys. A released interval does not
        # acquire an interpolated world anchor merely because a neighbor has one.
        for joint in np.flatnonzero(self.pins.any(axis=0)):
            error = np.linalg.norm(sampled[:, joint]-self.targets[first, joint], axis=1)
            add("joint_pin:" + self.rig.names[joint],
                np.where((alpha == 0.) & self.pins[first, joint], 1e-5-error, 1.),
                "meters", .1)
        for index, episode in enumerate(self.heights):
            active = ((cursors >= episode["startFrame"]) & (cursors <= episode["endFrame"]))
            add("ankle_height:" + str(index), np.where(active, 1e-5-abs(
                sampled[:, episode["jointIndex"], 1]-episode["heightMeters"]), 1.),
                "meters", .1)
        for index, (region, (margin, region_reach)) in enumerate(zip(
                self.regions, self.region_margins(value, payload))):
            # Evaluate at the exact measured source times, not rounded keys.
            # Scatter only to retain the common dense constraint layout.
            locations = np.minimum(
                np.rint(region["cursors"]*subdivisions).astype(int), len(cursors)-1)
            image_rows, reach_rows = np.full(len(cursors), 1e3), np.ones(len(cursors))
            np.minimum.at(image_rows, locations, margin)
            np.minimum.at(reach_rows, locations, region_reach)
            add("region_image:" + str(index), image_rows, "pixels", 10.)
            add("region_reach:" + str(index), reach_rows, "meters", .1)
        margins = np.column_stack(rows)
        self.labels, self.units = labels, units
        self.source_preferences = preferences
        result = margins, q, sampled, meshes, side_axes, cursors
        self.cache = key, result
        return result

    def joint_residual(self, value, subdivisions):
        """Physical/image feasibility and temporal quality share one iterate."""
        state = self.evaluate(value, subdivisions)
        margins, coordinates, positions, meshes, axes, cursors = state
        key_clock = np.asarray(self.observations["sourceTimesSec"])
        period = key_clock[-1]-key_clock[0]+1/self.fps
        clock_cursors = np.arange(self.count*subdivisions)/subdivisions
        times = np.interp(clock_cursors, np.arange(self.count+1),
                         np.r_[key_clock, key_clock[0]+period])
        parts = [100.*np.minimum(margins, 0.)]
        parts.append(.01*self.reach_conditioning.reshape(len(cursors), -1))
        first = np.floor(cursors).astype(int)
        last = ((first+1) % self.count if self.cyclic
                else np.minimum(first+1, self.count-1))
        alpha = (cursors-first)[:, None, None]
        reference = ((1-alpha)*self.reference[first]+alpha*self.reference[last]).reshape(
            len(cursors), -1)
        parts.append(.01*(positions.reshape(len(cursors), -1)-reference)/.05)
        # Sample-local layout keeps physical and smoothness stencils sparse.
        for array in (positions, *meshes):
            acceleration = _physical_acceleration(
                array, times, cyclic=self.cyclic, period=period)
            parts.append(.01*acceleration.reshape(len(cursors), -1)/10.)
        # An authorized continuous-pivot preference must not stop at an inferred
        # stationarity episode boundary. Height-only contact allows arbitrary
        # tangential translation; acceleration alone makes a steady slide cheap.
        # Keep hard anchors/planes unchanged and allow the lowest material to
        # transfer during a genuine roll. No preference is added to ordinary
        # inputs or sides for which the user did not request pivot preservation.
        from .rig_playback import PLAYBACK_CONTACT_LIMIT_METERS
        pivot_sides = {side for side, _, _ in
                       getattr(self, "continuous_pivot_groups", [])}
        for side, mesh in zip(("left", "right"), meshes):
            if side in pivot_sides:
                parts.append(.01 * _ground_material_velocity(
                    mesh, times, self.floor, cyclic=self.cyclic, period=period,
                    contact_tolerance=PLAYBACK_CONTACT_LIMIT_METERS) / .05)
        # Contact IK changes knee/shin directions independently of shoe
        # orientation. Scoring shoes alone leaves those angular impulses
        # invisible until the final whole-body production audit.
        from .main_path_cleanup import sampled_orientation_frames
        _, frames = sampled_orientation_frames(
            {**self.payload, "coordinates": coordinates}, cursors,
            positions, axes, wrap=self.cyclic)
        dt = np.diff(np.r_[times, times[0]+period])
        relative = np.roll(frames, -1, axis=0) @ np.swapaxes(frames, -1, -2)
        velocity = Rotation.from_matrix(relative.reshape(-1, 3, 3)).as_rotvec()
        velocity = velocity.reshape(len(times), frames.shape[1], 3)/dt[:, None, None]
        acceleration = ((velocity-np.roll(velocity, 1, axis=0))
                        / ((dt+np.roll(dt, 1))/2)[:, None, None])
        if not self.cyclic:
            acceleration[[0, -1]] = 0.
        parts.append(.001*acceleration.reshape(len(cursors), -1)/10.)
        from .hybrid_geometry_intent import heading_preference_rows
        parts.extend(heading_preference_rows(self, positions, axes, cursors))
        return np.column_stack(parts)

    def diagnostics(self, value, subdivisions):
        margins, _, _, _, _, cursors = self.evaluate(value, subdivisions)
        current_tracks = self.contact_tracks(value)
        failures = []
        for column, label in enumerate(self.labels):
            sample = int(np.argmin(margins[:, column]))
            if margins[sample, column] >= -1e-8:
                continue
            unit, scale = self.units[column]
            side = next((s for s in ("left", "right") if label.startswith(s)), None)
            episodes = [] if side is None else current_tracks.get(side, {}).get("episodes", [])
            failures.append({
                "constraint": label, "cursor": float(cursors[sample]),
                "margin": float(margins[sample, column]*scale), "unit": unit,
                "authority": ("source_reference_policy" if "_source_" in label
                              else "physical_or_contact_requirement"),
                "episodes": episodes,
            })
        return failures


def solve_coupled_trajectory(rig, baseline, specs, pins, targets, *, project,
                             tracks, geometry, scale, floor_y, cyclic, deadline,
                             height_episodes=None, region_observations=None, fps=30.):
    from .contact_heel_repair import _ROOT_LIMIT_METERS

    problem = ProductionTrajectory(
        rig, baseline, specs, pins, targets, project=project, tracks=tracks,
        geometry=geometry, scale=scale, floor_y=floor_y, cyclic=cyclic,
        height_episodes=height_episodes, region_observations=region_observations, fps=fps)
    initial = np.zeros((problem.count, problem.width))
    initial[:, :3] = np.clip(specs[0]["rootSeed"], -_ROOT_LIMIT_METERS, _ROOT_LIMIT_METERS)
    # Full SO(3) search coordinates, not a .35-radian anatomical restriction.
    bounds = np.r_[np.tile(np.r_[np.full(3, _ROOT_LIMIT_METERS),
                                np.full(problem.width-3, np.pi)], problem.count),
                   np.full(2*len(problem.anchor_groups), _ROOT_LIMIT_METERS),
                   np.full(len(problem.regions)*problem.texture_vertex_count, 8.)]
    initial = np.r_[initial.ravel(), np.zeros(len(bounds)-problem.pose_size)]
    if problem.regions:
        return _solve_observed_trajectory(problem, initial, bounds, deadline)
    initial_margins = problem.evaluate(initial, 4)[0]
    sparsity = _local_sparsity(problem.count, 4, initial_margins.shape[1], problem.width)
    if problem.anchor_groups:
        from scipy.sparse import hstack, csr_matrix
        # Episode-global placement variables affect their contact playback.
        # A dense tail of a few columns is conservative and keeps pose columns sparse.
        sparsity = hstack((sparsity, csr_matrix(np.ones((
            sparsity.shape[0], 2*len(problem.anchor_groups)), dtype=int))), format="csr")
    value, report = _bounded_feasibility(
        initial, bounds, lambda x: problem.evaluate(x, 4)[0],
        sparsity, deadline=deadline)
    report.update(singleTrajectoryOwner=True, persistentMaterialRotations=True,
                  loopEnabled=bool(cyclic), sourceClockChanged=False,
                  searchRotationComponentLimitRadians=float(np.pi),
                  optimizationSubdivisions=4, admissionSubdivisions=16)
    report["sourceAuthorityPolicy"] = "hybrid_inferred_3d_preferences_observed_contacts_hard"
    report["inferredAnchorVariables"] = [
        {"side": side, "anchorId": anchor, "episodeIndices": indices}
        for (side, anchor), indices in problem.anchor_groups]
    if value is None:
        return None, None, report
    report["constraintDiagnostics"] = problem.diagnostics(value, 16)
    report["sourcePreferenceMarginsRadians"] = problem.source_preferences
    if report["constraintDiagnostics"]:
        report.update(feasible=False, status="bounded_solver_failure",
                      admission="dense_playback_admission_failed")
        return None, None, report
    # No objective is optimized until both sparse restoration and independent
    # dense admission succeed. Select only complete, feasible trajectories.
    accepted = 0
    current = problem.evaluate(value, 16)

    from .rig_playback import sample_rig
    source_points, source_axes = sample_rig(
        {**problem.payload, "_nativeFootGeometryForSampling": geometry,
         "_nativeFootScaleForSampling": scale},
        current[-1], wrap=cyclic, return_side_axes=True)
    source_frames = _material_frames(source_points, source_axes, rig.names)

    def objective(state):
        return _trajectory_objective(
            state, source_points, source_frames, rig.names,
            cyclic=cyclic, subdivisions=16)

    before = cost = objective(current)
    proposal = value[:problem.pose_size].reshape(problem.count, problem.width).copy()
    proposal = (np.roll(proposal, 1, axis=0)+2*proposal+np.roll(proposal, -1, axis=0))/4
    if not cyclic:
        proposal[[0, -1]] = value[:problem.pose_size].reshape(problem.count, problem.width)[[0, -1]]
    proposed_values = np.r_[proposal.ravel(), value[problem.pose_size:]]
    for fraction in (1., .5, .25, .125):
        if monotonic() >= deadline:
            break
        trial = value + fraction*(proposed_values-value)
        state = problem.evaluate(trial, 16)
        trial_cost = objective(state)
        if np.min(state[0]) >= -1e-8 and trial_cost < cost:
            value, current, cost, accepted = trial, state, trial_cost, 1
            break
    report.update(feasible=True, status="feasible", feasibleObjectiveSteps=accepted,
                  objectiveBefore=before, objectiveAfter=cost)
    q = current[1]
    report["trajectoryContactTracks"] = problem.contact_tracks(value)
    return q, q[:, :3]-baseline[:, :3], report


def _condition_contact_reach_translation(problem, initial, bounds, subdivisions, deadline):
    """Condition the shared root/contact state before differentiating IK motion.

    A constant 3-D root displacement preserves the source root path and clock.
    Contact retraction jointly recomputes both legs; no vertical/camera direction
    or exercise identity is assumed. This is only an initializer: floor, source
    images, pins and all other hard constraints remain in the final joint solve.
    """
    from .rig_playback import PLAYBACK_CONTACT_LIMIT_METERS

    changes = initial[:problem.pose_size].reshape(problem.count, problem.width)
    limits = bounds[:problem.pose_size].reshape(problem.count, problem.width)
    lower = np.max(-limits[:, :3] - changes[:, :3], axis=0)
    upper = np.min(limits[:, :3] - changes[:, :3], axis=0)
    movable = (lower < -1e-12) & (upper > 1e-12)
    report = dict(applied=False, evaluations=0, sourceClockChanged=False,
                  rootPathChange="constant_translation_only")
    if not movable.any():
        return initial, report
    best = None
    seed_deadline = min(deadline, monotonic() + 15.)
    # Domain restoration must not be dominated by a pre-existing, unrelated
    # floor/image violation. Penalize *worsening* those rows in this seed only;
    # absolute hard margins are unchanged in joint optimization and admission.
    initial_deficits = np.minimum(problem.evaluate(initial, subdivisions)[0], 0.)

    def residual(reduced):
        nonlocal best
        if monotonic() >= seed_deadline:
            raise TimeoutError
        displacement = np.zeros(3)
        displacement[movable] = reduced
        value = initial.copy()
        value[:problem.pose_size].reshape(problem.count, problem.width)[:, :3] += displacement
        margins = problem.evaluate(value, subdivisions)[0]
        # Do not differentiate the singular temporal objective during domain
        # restoration. All physical/source margins still participate together.
        rows = np.r_[100.*np.minimum(margins - initial_deficits, 0.).ravel(),
                     .01*problem.reach_conditioning.ravel(),
                     .001*displacement/PLAYBACK_CONTACT_LIMIT_METERS]
        cost = float(rows @ rows)
        report["evaluations"] += 1
        if best is None or cost < best[0]:
            best = cost, value, displacement.copy()
        return rows

    try:
        start = np.zeros(np.count_nonzero(movable))
        initial_rows = residual(start)
        report["objectiveBefore"] = float(initial_rows @ initial_rows)
        fit = least_squares(
            residual, start, bounds=(lower[movable], upper[movable]),
            x_scale=PLAYBACK_CONTACT_LIMIT_METERS, diff_step=None,
            max_nfev=20, ftol=1e-8, xtol=1e-9, gtol=1e-8)
        residual(fit.x)
    except TimeoutError:
        report["deadlineReached"] = True
    if best is None:
        return initial, report
    report.update(applied=bool(np.any(best[2])),
                  translationMeters=best[2].tolist(), objectiveAfter=best[0])
    return best[1], report


def _solve_observed_trajectory(problem, initial, bounds, deadline, *, subdivisions=16):
    """Sparse joint solve on one production candidate; dense admission is final."""
    from scipy.sparse import hstack, csr_matrix

    if not isinstance(subdivisions, int) or not 2 <= subdivisions <= 16:
        raise ValueError("optimization subdivisions must be an integer from 2 to 16")
    from .hybrid_geometry_intent import prepare_geometry_intent
    initial, geometry_intent = prepare_geometry_intent(problem, initial, bounds)
    initial, reach_initialization = _condition_contact_reach_translation(
        problem, initial, bounds, subdivisions, deadline)
    initial_rows = problem.joint_residual(initial, subdivisions)
    width = initial_rows.shape[1]
    sparse = _local_sparsity(
        problem.count, subdivisions, width, problem.width, radius=3).tolil()
    sparse = _region_sparsity(sparse, problem, subdivisions, width)
    tail = len(initial)-problem.pose_size
    sparse = hstack((sparse.tocsr(), csr_matrix(
        np.ones((sparse.shape[0], tail), dtype=int))), format="csr")
    from .contact_interpolation import _native_episode_by_frame
    active = np.ones(len(initial), dtype=bool)
    for side in ("left", "right"):
        joints = [problem.rig.names.index(side+"_"+part)
                  for part in ("knee", "ankle", "foot")]
        for frame in _native_episode_by_frame(problem.tracks.get(side, {})):
            if problem.pins[frame, joints].any():
                continue
            # Retain knee variables for the transported bend pole, including
            # their effect on anatomical/temporal constraints.
            for joint in joints[1:2]:
                start = frame*problem.width+3+3*problem.joints.index(joint)
                active[start:start+3] = False
    # Keep one full state for playback/admission; remove contact-retracted
    # redundant directions only from the numerical optimization.
    sparse = sparse[:, active]
    best = None
    evaluations = 0

    def residual(reduced):
        nonlocal best, evaluations
        if monotonic() >= deadline:
            raise TimeoutError
        value = initial.copy()
        value[active] = reduced
        rows = problem.joint_residual(value, subdivisions).ravel()
        if not np.isfinite(rows).all():
            raise ValueError("nonfinite joint image/physical trajectory residual")
        cost = float(rows @ rows)
        evaluations += 1
        if best is None or cost < best[0]:
            best = cost, value.copy()
        return rows

    reason = "deadline"
    try:
        fit = least_squares(residual, initial[active], bounds=(-bounds[active], bounds[active]),
                            jac_sparsity=sparse, max_nfev=60,
                            ftol=1e-8, xtol=1e-9, gtol=1e-8)
        residual(fit.x)
        reason = str(fit.message)
    except TimeoutError:
        pass
    value = initial if best is None else best[1]
    # Independent dense production playback, including loop seam. Diagnostic
    # optimization grids may be coarser; they never reduce this admission grid.
    failures = problem.diagnostics(value, 32)
    report = dict(
        feasible=not failures, status="feasible" if not failures else "bounded_solver_failure",
        infeasibilityProven=False, singleTrajectoryOwner=True,
        persistentMaterialRotations=True, sourceClockChanged=False,
        jointTemporalOptimization=True, optimizationSubdivisions=subdivisions,
        optimizedRotationJoints=[problem.rig.names[joint] for joint in problem.joints],
        reachConditioningInitialization=reach_initialization,
        inferredGeometryIntent=geometry_intent,
        admissionSubdivisions=32, constraintEvaluations=evaluations,
        stopReason=reason, constraintDiagnostics=failures,
        textureCorrespondence="inferred_constant_convex_whole_shoe_not_observed",
        textureRegionMembershipVerified=False,
        sourceVideoSha256=[r["sourceVideoSha256"] for r in problem.regions],
        objectiveAfter=None if best is None else best[0],
        trajectoryContactTracks=problem.contact_tracks(value))
    report["inferredTextureCorrespondences"] = [
        dict(side=region["side"], regionRole=region.get("regionRole"),
             sourceVideoSha256=region["sourceVideoSha256"],
             sourceTimesSec=list(region["sourceTimesSec"]),
             shoeVertexWeights=problem.texture_weights(value, index).tolist(),
             worldXyzObserved=False, meshPointCorrespondenceObserved=False)
        for index, region in enumerate(problem.regions)]
    if failures:
        return None, None, report
    q = problem.evaluate(value, 32)[1]
    return q, q[:, :3]-problem.baseline[:, :3], report
