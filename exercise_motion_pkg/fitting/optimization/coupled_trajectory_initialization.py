"""One encoded trajectory owns supported and released material frames.

Numerical restoration is not an infeasibility certificate. All acceptance is
through production playback, with immutable contact identities and source time.
"""
import hashlib
import json
import os
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from itertools import zip_longest
from time import monotonic

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.coupled_playback import _physical_acceleration, _sample_playback_domain

DEFAULT_MATERIAL_REPAIR_POSE_TRUST_METERS = .01


@dataclass(frozen=True)
class _RetainedMaterialReplay:
    """Authority-preserving geometry probe; deliberately has no admission API."""

    problem: object
    payload: dict
    clock: np.ndarray
    source_clock: np.ndarray
    playback_clock: np.ndarray


@dataclass(frozen=True)
class HardMarginRowPlan:
    """Ordered selection of canonical hard-margin family/sample pairs."""

    rows: tuple

    def __post_init__(self):
        normalized = []
        for label, sample in self.rows:
            if not isinstance(label, str) or not label:
                raise ValueError("hard-margin family labels must be nonempty strings")
            if isinstance(sample, (bool, np.bool_)) or not isinstance(
                    sample, (int, np.integer)):
                raise TypeError("hard-margin sample indices must be integers")
            normalized.append((label, int(sample)))
        object.__setattr__(self, "rows", tuple(normalized))


@dataclass(frozen=True)
class SelectedHardMargins:
    """Copied signed values and stable provenance for selected hard rows."""

    values: np.ndarray
    identities: tuple


def source_region_observations(payload):
    """Carry measured image regions, never a proposal's inferred world targets."""
    from exercise_motion_pkg.support_contacts import _foot_patch_times_in_parent_clock
    from exercise_motion_pkg.fitting.anatomy.pose_projection import materialized_camera_placement_transform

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
    frames = payload["frames"]
    clock = np.asarray([frame["sourceTimeSec"] for frame in frames], float)
    if not np.isfinite(clock).all() or np.any(np.diff(clock) < 0):
        raise ValueError("region observations require an ordered source clock")
    camera_reference = payload["sourcePoseCameraReference"]
    mapping = camera_reference.get("sourceTimelineMapping")
    # Multiple inference samples can represent one verified source exposure.
    # Select its first playback cursor; never renumber subsequent frames.
    knots = np.arange(len(clock))
    if np.any(np.diff(clock) == 0):
        from exercise_motion_pkg.contact_exposures import _validated_selected_frame_lineage
        lineage = _validated_selected_frame_lineage(mapping) or ()
        exposures = {(index, time) for _, _, index, time in lineage}
        indices = [frame.get("sourceFrameIndex") for frame in frames]
        if (any(type(i) is not int or (i, t) not in exposures
                for i, t in zip(indices, clock))
                or np.any(np.diff(indices) < 0)
                or np.any((np.diff(indices) == 0) != (np.diff(clock) == 0))):
            raise ValueError("duplicate source exposures require verified frame lineage")
        knots = np.flatnonzero(np.r_[True, np.diff(clock) > 0])
    camera = camera_reference["camera"]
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
    retained_regions = []
    for region in regions:
        times = np.asarray(region["sourceTimesSec"], float)
        positions = np.asarray(region["positionsPixels"], float)
        radius = np.asarray(region["uncertaintyRadiusPixels"], float)
        if (len(times) < 2 or positions.shape != (len(times), 2)
                or radius.shape != times.shape or np.any(radius < 0)
                or not all(np.isfinite(v).all() for v in (times, positions, radius))
                or np.any(np.diff(times) <= 0)
                or region["side"] not in ("left", "right")):
            raise ValueError("invalid region observation clock/uncertainty")
        fit_times = _foot_patch_times_in_parent_clock(evidence, mapping, times)
        if fit_times is None:
            raise ValueError("region observation source clock binding unavailable")
        inside = (fit_times >= clock[0]-1e-8) & (fit_times <= clock[-1]+1e-8)
        if mapping is None and not np.all(inside):
            raise ValueError("region observation outside unbound source clock")
        if np.count_nonzero(inside) < 2:
            continue  # Displacement requires two measured exposures in this interval.
        if np.any(np.diff(fit_times[inside]) <= 0):
            raise ValueError("region observations alias a parent exposure")
        for field in ("sourceTimesSec", "positionsPixels", "uncertaintyRadiusPixels",
                      "supportStates"):
            if field in region:
                if len(region[field]) != len(times):
                    raise ValueError("region observation row coverage mismatch")
                region[field] = [row for row, keep in zip(region[field], inside, strict=True)
                                 if keep]
        region["cursors"] = np.interp(fit_times[inside], clock[knots], knots)
        retained_regions.append(region)
    if not retained_regions:
        return None
    from exercise_motion_pkg.anatomy_constraints import immutable_articulation_context
    names = payload.get("jointNames") or list(payload["frames"][0]["joints"])
    playback = [frame.get("timeSec") for frame in frames]
    if all(t is None for t in playback):
        playback = clock
    return dict(regions=retained_regions, projection=projection, sourceTimesSec=clock,
                playbackTimesSec=np.asarray(playback, dtype=float),
                admissionContext=immutable_articulation_context(payload, names),
                admissionJointNames=list(names),
                inferredGeometryIntent=deepcopy(payload.get("inferredGeometryIntent")))


def _trajectory_playback_clock(problem):
    """Derivatives use elapsed playback time, not camera exposure identities."""
    observations = problem.observations
    clock = np.asarray(observations.get("playbackTimesSec", observations["sourceTimesSec"]),
                       dtype=float)
    if (clock.shape != (problem.count,) or not np.isfinite(clock).all()
            or np.any(np.diff(clock) <= 0.)):
        raise ValueError("trajectory requires strictly increasing playback times")
    return clock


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


def _injected_samples(payload, key):
    """Samples an accelerator already produced for this probe's payload (``coupled_gpu_probes``)."""
    return (payload.get("_injectedSamples") or {}).get(key)


class _LocalPlaybackReplay:
    """Reuse unchanged native playback samples, never reduced margin rows.

    Compare the *produced* rig and refreshed tracks, not the requested control
    edits: retraction can move additional keys. Episode metadata is global
    here, including common anchors and contact ownership. A change to it
    deliberately invalidates the entire clock.
    """

    def __init__(self, *, serialized=False):
        self.seed = None
        self.serialized = serialized

    def sample(self, payload, cursors, *, cyclic, contact_reach_out=None):
        from exercise_motion_pkg.contact_sampling import _unwrapped_track_yaw
        from exercise_motion_pkg.fitting.contacts.reach_sampling import sample_contact_reach_margins
        from exercise_motion_pkg.rig_sampling import sample_rig

        def replay(clock, reach_out):
            if self.serialized:
                # Never substitute the raw owner's invalid-reach surrogate.
                points, axes = sample_rig(payload, clock, wrap=cyclic, return_side_axes=True)
                return points, axes, np.ones(len(clock))
            result = _sample_playback_domain(
                payload, clock, cyclic=cyclic, contact_reach_out=reach_out)
            if reach_out is not None and not reach_out:
                margins, active = sample_contact_reach_margins(payload, clock, wrap=cyclic)
                reach_out.update(margins=margins, active=active)
            return result

        def full():
            return replay(cursors, contact_reach_out)

        tracks = payload.get("contactFootTracks") or {}
        if (tracks.get("version") != 2 or "materialFrames" not in payload
                or "materialPhaseTrack" in payload
                or (payload.get("_canonicalExecutionForSampling") or {}).get("legs") == "mirrored"):
            return (full() if self.serialized else _sample_playback_domain(
                payload, cursors, cyclic=cyclic, contact_reach_out=contact_reach_out))
        # ProductionTrajectory reuses the immutable sampler configuration
        # objects but produces fresh coordinates and contact tracks per probe.
        excluded = {"coordinates", "contactFootTracks"}
        if self.serialized:
            # materialFrames does not consult the legacy baseline. The
            # extracted geometry and frame-zero scale remain in the identity.
            excluded.add("_nativeMaterialPayloadForSampling")
        static = {k: v for k, v in payload.items() if k not in excluded}
        if self.serialized:
            try:
                static = json.dumps(static, sort_keys=True, allow_nan=False)
            except (TypeError, ValueError):
                return full()
        track_keys = ("directions", "sideAxes")
        metadata = {k: v for k, v in tracks.items() if k not in ("left", "right")}
        fields = [np.asarray(payload["coordinates"])]
        for side in ("left", "right"):
            if side in tracks:
                metadata[side] = {k: v for k, v in tracks[side].items()
                                  if k not in track_keys}
                direction, axes = (np.asarray(tracks[side][k]) for k in track_keys)
                fields.extend((direction, axes))
                # Yaw unwrapping owns a prefix dependency across the entire
                # clip, including the repeated copies used at the wrap.
                yaw = _unwrapped_track_yaw(direction, wrap=cyclic)
                fields.append(yaw.reshape(-1, len(direction)).T)

        if self.seed is None:
            result = full()
            self.seed = (static, metadata, tuple(field.copy() for field in fields),
                         cursors.copy(), cyclic, result,
                         None if contact_reach_out is None else contact_reach_out.copy())
            return result
        old_static, old_metadata, old_fields, clock, wrap, base, base_reach = self.seed
        same_static = (static == old_static if self.serialized else
                       static.keys() == old_static.keys()
                       and all(v is old_static[k] for k, v in static.items()))
        if (wrap != cyclic or not np.array_equal(cursors, clock)
                or not same_static
                or metadata != old_metadata
                or (contact_reach_out is None) != (base_reach is None)
                or len(fields) != len(old_fields)
                or any(a.shape != b.shape for a, b in zip(fields, old_fields))):
            return full()
        changed = np.logical_or.reduce([
            np.any(field != old, axis=1) for field, old in zip(fields, old_fields)])
        count = len(changed)
        normalized = cursors % count if cyclic else np.clip(cursors, 0, count - 1)
        first = np.floor(normalized).astype(int)
        # Native foot axes use Hermite even when FK uses linear interpolation.
        # Keep all four keys, at exact endpoints too, to preserve branch checks.
        stencil = first[:, None] + np.arange(-1, 3)
        stencil = stencil % count if cyclic else np.clip(stencil, 0, count - 1)
        dirty = np.any(changed[stencil], axis=1)
        if dirty.all():
            return full()
        if not dirty.any():
            if contact_reach_out is not None:
                contact_reach_out.update(base_reach)
            return base

        local_reach = {} if contact_reach_out is not None else None
        from exercise_motion_pkg.contact_sampling import ContactFootIKUnreachable

        try:
            points, axes, reach = replay(cursors[dirty], local_reach)
        except ContactFootIKUnreachable:
            # Retain failure indices relative to the original clock.
            return full()
        if axes.keys() != base[1].keys() or (
                local_reach is not None and local_reach.keys() != base_reach.keys()):
            return full()

        def merge(original, local):
            result = original.copy()
            result[dirty] = local
            return result

        merged_reach = merge(base[2], reach)
        if contact_reach_out is not None:
            baseline_failed = np.any(base[2] != 1.)
            if baseline_failed != np.any(merged_reach != 1.):
                return full()
            if baseline_failed and np.all(reach == 1.):
                margins, active = sample_contact_reach_margins(
                    payload, cursors[dirty], wrap=cyclic)
                local_reach.update(margins=margins, active=active)
            contact_reach_out.update({k: merge(v, local_reach[k]) for k, v in base_reach.items()})
        return (merge(base[0], points), {k: merge(v, axes[k]) for k, v in base[1].items()},
                merged_reach)


class _SerializedPlaybackReplay:
    """Cache only the pointwise FK/contact factor, never validator reductions.

    The producer first expands world controls and retracts contacts, then
    refreshes material tracks. Compare those actual outputs: a parameter's
    nominal episode does not bound retraction, and a shared anchor can affect
    multiple runs. Within an unchanged sampler context, interpolation, socket
    projection, FK and the contact IK active set are evaluated together on
    each dirty cursor, including rotated shoes and both leg chains.

    Use separate clocks for nominal, holdout, stored keys, velocity stencils
    and source exposures. The complete validators still calculate scale,
    temporal neighbors, five-point boundary velocities, loop reductions and
    source quantiles. Region image rows still use their first exposure and
    candidate exposure together, outside this strict replay cache. Nothing
    here establishes structural zeros for the complete residual.
    """

    def __init__(self):
        self.clocks = {}

    def __call__(self, rig, cursors, *, wrap=False, return_side_axes=False):
        cursors = np.asarray(cursors, dtype=float)
        key = (wrap, cursors.shape, cursors.tobytes())
        if key not in self.clocks:
            self.clocks[key] = _LocalPlaybackReplay(serialized=True)
        points, axes, _ = self.clocks[key].sample(rig, cursors, cyclic=wrap)
        return (points, axes) if return_side_axes else points


def _local_sparsity(count, subdivisions, rows_per_sample, width, radius=2,
                    excluded_columns=()):
    """Conservative Hermite/contact stencil, including the cyclic boundary.

    Both end-point tangents and refreshed material axes use neighboring keys.
    Wrapping the stencil on nonloops only adds dependencies; it cannot omit one.
    """
    from scipy.sparse import csr_matrix, kron

    frames = np.arange(count)
    offsets = np.arange(-radius, radius + 1)
    connected = csr_matrix(
        (np.ones(count * len(offsets), dtype=bool),
         (np.repeat(frames, len(offsets)), (frames[:, None] + offsets).ravel() % count)),
        shape=(count, count))
    block = np.ones((subdivisions * rows_per_sample, width), dtype=bool)
    if excluded_columns:
        block.reshape(subdivisions, rows_per_sample, width)[:, excluded_columns] = False
    return kron(connected, block, format="csr")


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


def _preserve_retained_contact_keys(coordinates, tracks):
    """Retained legacy keys are inputs, not an implicit projection request."""
    return coordinates


def _trajectory_difference_groups(count, width, tail_size):
    """Color the five-frame cyclic stencil, reserving distinct global variables."""
    # Equal colors must be separated by at least five pose widths, including
    # across the seam. Balance the remainder instead of wrapping a short block.
    blocks = np.array_split(np.arange(count * width), max(1, count // 5))
    colors = [np.arange(len(block)) for block in blocks]
    colors.append(len(blocks[0]) + np.arange(tail_size))
    return np.concatenate(colors)


def _trajectory_progress_key(problem, initial, bounds, projection_inputs):
    """Bind the whole search chart, including the projector's original pins and tracks."""
    import pickle
    from exercise_motion_pkg.infrastructure.fit_slots import current_fit_session
    from exercise_motion_pkg.solver_result_cache import SolverResultCache, request_key

    session = current_fit_session()
    if (session is None or not session.path or not SolverResultCache.enabled()
            or projection_inputs is None or any(x is None for x in projection_inputs)):
        return None
    # project is a closure. Its inputs are explicit above. projectEmittedPoints
    # belongs to the earlier per-key seed, never to ProductionTrajectory.evaluate.
    state = vars(problem).copy()
    del state["project"], state["cache"]
    state["specs"] = [{k: v for k, v in spec.items() if k != "projectEmittedPoints"}
                      for spec in problem.specs]
    try:
        return "root-restoration:" + request_key(
            session.cache_namespace, projection_inputs, state, initial, bounds)
    except (pickle.PicklingError, AttributeError, TypeError):
        return None  # An unbound callback cannot authorize a reusable seed.


def _bounded_feasibility(initial, bounds, margins, sparsity, *, deadline, groups=None,
                         max_evaluations=40, progress_key=None):
    """Restore hard margins; never substitute solver convergence for admission."""
    best = None
    initial_score = None
    evaluations = 0
    started = monotonic()
    margin_seconds = 0.
    progress = None
    if progress_key is not None:
        from exercise_motion_pkg.infrastructure.fit_slots import current_fit_session
        from exercise_motion_pkg.caching.fit_cache import fit_input_key
        session = current_fit_session()
        progress = dict(key=progress_key, loaded=False, used=False, saved=False)

    class FeasiblePointFound(Exception):
        pass

    def residual(value):
        nonlocal best, initial_score, evaluations, margin_seconds
        if monotonic() >= deadline:
            raise TimeoutError
        evaluation_started = monotonic()
        evaluated = np.asarray(margins(value), float).ravel()
        margin_seconds += monotonic() - evaluation_started
        if not np.isfinite(evaluated).all():
            raise ValueError("nonfinite coupled trajectory constraint")
        violation = np.minimum(evaluated, 0.)
        score = float(violation @ violation)
        if initial_score is None:
            initial_score = score
        evaluations += 1
        if best is None or score < best[0]:
            best = score, value.copy(), evaluated.copy()
        # A zero residual is already a global minimum. Building its numerical
        # Jacobian can exhaust the deadline before the independent dense check.
        if score == 0. and seed_score is not None:
            raise FeasiblePointFound
        return violation

    reason = "evaluation_budget"
    seed_score = None
    try:
        residual(initial)
        if progress is not None and np.min(best[2]) < -1e-8:
            record = session.trajectories.get(progress_key)
            if isinstance(record, dict):
                values = record.get("values")
                if (isinstance(values, list) and len(values) == initial.size
                        and all(type(x) is float for x in values)
                        and record.get("digest") == fit_input_key([progress_key, values])):
                    seed = np.asarray(values)
                    if np.isfinite(seed).all() and np.all(np.abs(seed) <= bounds):
                        progress["loaded"] = True
                        residual(seed)
                        progress["used"] = best[0] < initial_score
        seed_score = best[0]
        if np.min(best[2]) < -1e-8:
            def grouped_jacobian(value):
                from scipy.optimize._numdiff import approx_derivative
                return approx_derivative(
                    residual, value, method="2-point", bounds=(-bounds, bounds),
                    sparsity=(sparsity, groups))

            fit = least_squares(
                residual, best[1], bounds=(-bounds, bounds),
                jac=grouped_jacobian if groups is not None else "2-point",
                jac_sparsity=sparsity, max_nfev=max_evaluations,
                ftol=1e-10, xtol=1e-10, gtol=1e-10)
            residual(fit.x)
            reason = str(fit.message)
    except FeasiblePointFound:
        reason = "zero_violation"
    except TimeoutError:
        reason = "deadline"
    if progress is not None and seed_score is not None and best[0] < seed_score:
        # Even a converged sparse solve can fail dense admission. Keep the
        # coordinates as a rechecked starting point, never as an acceptance.
        values = best[1].tolist()
        session.trajectories[progress_key] = {
            "values": values, "digest": fit_input_key([progress_key, values])}
        session.save()
        progress["saved"] = True
    feasible = reason != "deadline" and best is not None and np.min(best[2]) >= -1e-8
    return (None if best is None else best[1]), {
        **({"warmStart": progress} if progress is not None else {}),
        "feasible": bool(feasible),
        "status": "feasible" if feasible else "bounded_solver_failure",
        "infeasibilityProven": False,
        "stopReason": reason, "constraintEvaluations": evaluations,
        "constraintEvaluationSeconds": margin_seconds,
        "restorationSeconds": monotonic() - started,
        "restorationBudgetSeconds": max(0., deadline - started),
        "initialDeficitSquared": initial_score,
        "bestEvaluatedDeficitSquared": None if best is None else best[0],
        "bestEvaluationIsFeasible": bool(feasible),
        "minimumScaledMargin": None if best is None else float(np.min(best[2])),
    }


class ProductionTrajectory:
    """Persistent root/local SO(3) variables and their actual admission map."""

    @classmethod
    def from_retained_payload(cls, payload, *, source_pose, material_replay_only=False):
        """Bind an exact encoded candidate, without refitting its rig or camera.

        Legacy contact keys remain legacy keys. In particular supplying source
        observations does not opt into continuous contact retraction.
        """
        from exercise_motion_pkg.fit_constraints import FixedRig
        from exercise_motion_pkg.anatomy_constraints import immutable_articulation_context
        from exercise_motion_pkg.rig_sampling import _native_sampling_rig

        if ("sourcePoseReference" in payload
                and payload["sourcePoseReference"] != source_pose):
            raise ValueError("retained episode source pose differs from source authority")
        if material_replay_only:
            camera_source = (payload.get("sourcePoseCameraReference") or {}).get("sourcePose") or {}
            identity = (source_pose or {}).get("sourceVideoSha256")
            if not identity or camera_source.get("sourceVideoSha256") != identity:
                raise ValueError("material replay requires matching source and camera identity")
        payload = {**payload, "sourcePoseReference": source_pose}
        native = deepcopy(_native_sampling_rig(payload))
        if native.get("supportJointTracks"):
            raise ValueError("retained episode adapter does not yet own supportJointTracks")
        if "materialPhaseTrack" in native:
            raise ValueError("retained episode adapter does not own materialPhaseTrack")
        rig = FixedRig.__new__(FixedRig)
        rig.names = list(native["jointNames"])
        rig.parents, rig.order = list(native["parents"]), list(native["order"])
        rig.root = rig.parents.index(-1)
        rig.active = [rig.names.index(name) for name in native["rotationJointNames"]]
        rig.slots = {joint: 3+3*i for i, joint in enumerate(rig.active)}
        rig.fixed = set(rig.order)-set(rig.active)
        rig.offsets = np.asarray(native["offsets"], float)
        rig.initial = np.asarray(native["coordinates"], float)
        rig.width = rig.initial.shape[1]
        rig.material_frames = deepcopy(native.get("materialFrames"))
        frames = payload["frames"]
        playback_clock = np.asarray([frame["timeSec"] for frame in frames], float)
        clock = np.asarray([frame["sourceTimeSec"] for frame in frames], float)
        source_indices = [frame.get("sourceFrameIndex") for frame in frames]
        mapping = (payload.get("sourcePoseCameraReference") or {}).get(
            "sourceTimelineMapping")
        lineage = (mapping or {}).get("selectedFrameLineage")
        mapped_exposures = set()
        if (isinstance(mapping, dict) and mapping.get("verified") is True
                and mapping.get("mappingKind") == "selected_segment_to_parent_source"
                and isinstance(lineage, list)):
            mapped_exposures = {
                (row.get("parentSourceFrameIndex"), row.get("parentSourceTimeSec"))
                for row in lineage if isinstance(row, dict)}
        valid_source_mapping = (
            bool(mapped_exposures)
            and all((index, float(time)) in mapped_exposures
                    for index, time in zip(source_indices, clock))
            if np.isfinite(clock).all() else False)
        if (clock.shape != (len(rig.initial),)
                or playback_clock.shape != (len(rig.initial),)
                or not np.isfinite(playback_clock).all()
                or np.any(np.diff(playback_clock) <= 0.)
                or not np.isfinite(clock).all()
                or np.any(np.diff(clock) < 0.)
                or (mapping is not None and not valid_source_mapping)
                or (np.any(np.diff(clock) == 0.) and not valid_source_mapping)
                or any(type(index) is not int for index in source_indices)
                or np.any(np.diff(source_indices) < 0.)
                or any(clock[i] == clock[i + 1]
                       and source_indices[i] != source_indices[i + 1]
                       for i in range(len(clock) - 1))):
            raise ValueError("retained trajectory requires exact ordered source clock")
        context = immutable_articulation_context(payload, rig.names)
        if context["sourceField"] == "joints":
            raise ValueError("retained rig requires an immutable articulation reference")
        observations = dict(sourceTimesSec=clock, playbackTimesSec=playback_clock,
                            admissionContext=context,
                            admissionJointNames=rig.names,
                            inferredGeometryIntent=deepcopy(payload.get("inferredGeometryIntent")))
        points = rig.decode(rig.initial)
        pins = np.zeros(points.shape[:2], dtype=bool)
        cyclic = bool((payload.get("loop") or {}).get("enabled", False))
        problem = cls(
            rig, rig.initial, [], pins, points, project=_preserve_retained_contact_keys,
            tracks=deepcopy(native["contactFootTracks"]),
            geometry=native["_nativeFootGeometryForSampling"],
            scale=native["_nativeFootScaleForSampling"], floor_y=float(payload["renderFloorY"]),
            cyclic=cyclic, height_episodes=None, source_observations=observations,
            region_observations=source_region_observations(payload),
            fps=float(payload["fps"]))
        # Preserve interpolation and all native sampling authorities verbatim.
        problem.payload = native
        if material_replay_only:
            return problem, _RetainedMaterialReplay(
                problem, deepcopy(payload), clock, clock, playback_clock)
        comparison = EpisodeSourceComparison(problem, payload, source_pose=source_pose)
        return problem, comparison

    def __init__(self, rig, baseline, specs, pins, targets, *, project, tracks,
                 geometry, scale, floor_y, cyclic, height_episodes,
                 region_observations=None, source_observations=None, fps=30.,
                 fullsole_orientations=None):
        from exercise_motion_pkg.fit_identity import _sampling_payload
        from exercise_motion_pkg.sole_orientation import _resolve_ankle_height_episodes

        self.rig, self.baseline, self.specs = rig, baseline.copy(), specs
        self.pins, self.targets = pins.copy(), targets.copy()
        self.project, self.tracks = project, tracks
        self.geometry, self.scale, self.floor = geometry, scale, floor_y
        self.fullsole_orientations = deepcopy(fullsole_orientations) if fullsole_orientations else None
        self.cyclic, self.count = cyclic, len(baseline)
        if specs:
            self.reference = specs[0]["sourceHingeContext"][2].copy()
        elif source_observations is not None:
            self.reference = np.asarray(
                source_observations["admissionContext"]["reference"], float).copy()
        else:
            raise ValueError("trajectory requires immutable source articulation context")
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
        if source_observations is not None or region_observations is not None:
            self.joints.extend(joint for joint in rig.active if joint not in self.joints)
        self.slots = [rig.slots[joint] for joint in self.joints]
        self.width = 3 + 3 * len(self.slots)
        self.anchor_groups = _inferred_anchor_groups(tracks)
        self.pose_size = self.count*self.width
        # Source/camera admission does not require tracked shoe image regions.
        # Keep region absence distinct from source absence; in particular this
        # must not silently select a leg-only chart for a whole-body comparison.
        self.observations = deepcopy(
            source_observations if source_observations is not None else region_observations)
        if source_observations is not None and region_observations is not None:
            if not np.array_equal(source_observations["sourceTimesSec"],
                                  region_observations["sourceTimesSec"]):
                raise ValueError("source and material-region clocks differ")
            if "playbackTimesSec" in region_observations:
                playback = region_observations["playbackTimesSec"]
                if not np.array_equal(self.observations.get("playbackTimesSec", playback), playback):
                    raise ValueError("playback and material-region clocks differ")
                self.observations["playbackTimesSec"] = deepcopy(playback)
            self.observations.update(
                regions=deepcopy(region_observations["regions"]),
                projection=deepcopy(region_observations["projection"]))
        self.admission_context = None
        if self.observations is not None and self.observations.get("admissionContext"):
            if list(self.observations["admissionJointNames"]) != list(rig.names):
                raise ValueError("admission reference joint ordering mismatch")
            self.admission_context = deepcopy(self.observations["admissionContext"])
        self.fps = float(fps)
        self.anchor_end = self.pose_size + 2*len(self.anchor_groups)
        self.shared_torso_slot = None
        self.regions = [] if region_observations is None else region_observations["regions"]
        self.foot_rays = (region_observations or {}).get("footRays")
        # Fit the stationary support once, before the planted chain can move
        # the torso. Its geometry travels with the worker request and scene.
        self.bench_pads = None
        if self.regions and region_observations.get("stationaryTorsoBench"):
            from exercise_motion_pkg.bench_contact import infer_bench
            self.bench_pads = infer_bench(rig.decode(baseline), rig.names)
        # A constant convex shoe correspondence is inferred independently of
        # the contact point. It is an optimistic whole-shoe region model, not
        # an observed vertex or an assertion of visible region membership.
        self.texture_vertex_count = 0
        if self.regions:
            from exercise_motion_pkg.shoe_geometry import shoe_vertices
            from exercise_motion_pkg.surface_binding import _native_side_axes_for_coordinates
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
        from exercise_motion_pkg.anatomy_constraints import span_rigidity_violations
        self.span_targets = {label: target for label, (_, target) in
                             span_rigidity_violations(rig.decode(baseline), rig.names).items()}
        self.labels = []
        self.cache = None

    def _bench_gaps(self, points):
        from exercise_motion_pkg.bench_contact import contact_errors

        pads = []
        for pad in self.bench_pads:
            pose = pad["poses"][0]
            pads.append((pad, np.asarray(pose["translation"])[None, :],
                         Rotation.from_quat(pose["quaternionXYZW"]).as_matrix()[None, :, :]))
        return contact_errors(points, self.rig.names, pads)

    def _bench_margins(self, points):
        from exercise_motion_pkg.equipment_scene import GRIP_LIMIT

        for pad, gap in zip(self.bench_pads, self._bench_gaps(points), strict=True):
            yield "bench_contact:" + pad["surfaceId"], GRIP_LIMIT - np.abs(gap)

    def bench_contact_seed(self, value, bounds):
        """Relieve root-induced pad error before restoring all original constraints."""
        from scipy.ndimage import gaussian_filter1d
        from exercise_motion_pkg.equipment_scene import GRIP_LIMIT

        points = self.rig.decode(self.coordinates(value))
        trial = value.copy()
        translation = trial[:self.pose_size].reshape(self.count, self.width)[:, :3]
        for pad, gap in zip(self.bench_pads, self._bench_gaps(points), strict=True):
            if not np.isfinite(gap).all() or np.max(np.abs(gap)) <= GRIP_LIMIT:
                continue
            # A small interior target protects adjacent interpolated samples.
            # Only the seed is smoothed. Admission measures the exact shell.
            interior = GRIP_LIMIT * .875
            correction = gaussian_filter1d(np.clip(gap, -interior, interior) - gap,
                                           .05 * self.fps, mode="wrap" if self.cyclic else "nearest")
            normal = Rotation.from_quat(pad["poses"][0]["quaternionXYZW"]).as_matrix()[:, 1]
            translation += correction[:, None] * normal
        return trial if np.all(np.abs(trial) <= bounds) else value

    def pose_coordinates(self, value):
        change = np.asarray(value)[:self.pose_size].reshape(self.count, self.width)
        result = self.baseline.copy()
        result[:, :3] += change[:, :3]
        for index, (slot, original) in enumerate(zip(self.slots, self.rotations)):
            increment = change[:, 3+3*index:6+3*index]
            rows = np.any(increment != 0., axis=1)
            if rows.any():
                result[rows, slot:slot+3] = (
                    Rotation.from_rotvec(increment[rows])
                    * original[rows]).as_rotvec()
        if self.shared_torso_slot is not None:
            slot = self.shared_torso_slot
            rotation = Rotation.from_rotvec(result[:, slot:slot+3])
            result[:, slot:slot+3] = (Rotation.from_rotvec(value[-3:]) * rotation).as_rotvec()
        return result

    def material_phase(self, comparison, knot_indices, *, whole_body=False):
        """Compile source-clock material controls into ordinary fixed-rig playback."""
        return MaterialPhaseTrajectory(self, comparison, knot_indices, whole_body=whole_body)

    def coordinates(self, value, *, reach_out=None):
        result = self.pose_coordinates(value)
        # Do not project back onto the old pose-derived XYZ anchor. Native
        # contact and observed pins are simultaneous constraints below, on the
        # same persistent encoded state used for release and playback.
        tracks = self.contact_tracks(value)
        if self.regions:
            result = self.retract_contacts(result, tracks, reach_out=reach_out)
        else:
            result = self.project(result, tracks)
        if self.fullsole_orientations:
            result = self.place_fullsole_orientations(result)
        return result

    def _fullsole_reach_margins(self, points):
        """Signed reach margin (meters) of each fullsole placement target.

        ``place_fullsole_orientations`` can solve a two-bone IK target only while
        the hip-to-target distance stays inside the leg's reachable annulus.  The
        same validity predicate is exposed as a hard row so the restoration LP
        cannot propose a step that would leave the IK's valid branch.  Roll-only
        rows preserve the solved endpoints and have no placement reach target.
        """
        result = {}
        orientations = getattr(self, "fullsole_orientations", None) or {}
        targets = np.asarray(self.targets, dtype=float)
        for side, orientation in orientations.items():
            try:
                frames = np.asarray(orientation["frames"], dtype=int)
            except (KeyError, TypeError, ValueError):
                continue
            roll_only = orientation.get("rollOnly")
            if roll_only is not None:
                roll_only = np.asarray(roll_only, dtype=bool)
                if roll_only.shape != frames.shape:
                    continue
                frames = frames[~roll_only]
            if (frames.ndim != 1 or frames.size == 0
                    or np.any(frames < 0) or np.any(frames >= len(points))):
                continue
            try:
                hip, knee, ankle = (self.rig.names.index(f"{side}_{part}")
                                    for part in ("hip", "knee", "ankle"))
            except ValueError:
                continue
            target = targets[frames, ankle]
            finite = np.isfinite(target).all(axis=1)
            if not np.any(finite):
                continue
            frames = frames[finite]
            target = target[finite]
            thigh = np.linalg.norm(points[frames, knee] - points[frames, hip], axis=1)
            shin = np.linalg.norm(points[frames, ankle] - points[frames, knee], axis=1)
            reach = np.linalg.norm(target - points[frames, hip], axis=1)
            margin = np.minimum(
                thigh + shin - 1e-8 - reach,
                reach - np.abs(thigh - shin) - 1e-8,
            )
            result[side] = (frames, margin)
        return result

    def place_fullsole_orientations(self, coordinates):
        """Place qualified full-sole keys on their exact rigid target frame.

        Native full-sole episodes own both foot endpoints and the rendered sole
        orientation. Solving that placement in ``coordinates`` keeps the
        contact/floor/anatomy rows evaluated on the emitted pose instead of
        turning a 1e-5m acceptance tolerance into a near-zero LP margin.  Rows
        marked ``rollOnly`` belong to stationary forefoot/heel sub-episodes:
        they preserve the solved endpoints and pitch and only rotate the foot
        about its forward axis onto the shared rigid-shoe lateral axis.
        """
        from exercise_motion_pkg.contact_sampling import _solve_knee
        from exercise_motion_pkg.native_material_frames import apply_foot_roll_targets
        from exercise_motion_pkg.supported_contact_rig import _shortest_rotations

        result = np.asarray(coordinates, dtype=float).copy()
        points = self.rig.decode(result)
        world = self.rig.global_rotations(result)
        targets = np.asarray(self.targets, dtype=float)
        for side, orientation in self.fullsole_orientations.items():
            try:
                frames = np.asarray(orientation['frames'], dtype=int)
                desired_world = np.asarray(orientation['worldRotations'], dtype=float)
            except (KeyError, TypeError, ValueError):
                continue
            if (frames.ndim != 1 or frames.size == 0 or desired_world.shape != (len(frames), 3, 3)
                    or not np.isfinite(desired_world).all()
                    or np.any(frames < 0) or np.any(frames >= len(result))):
                continue
            roll_only = orientation.get('rollOnly')
            if roll_only is None:
                roll_mask = np.zeros(len(frames), dtype=bool)
            else:
                roll_mask = np.asarray(roll_only, dtype=bool)
                if roll_mask.shape != (len(frames),):
                    continue
            if np.any(roll_mask):
                local_axes = orientation.get('localMaterialAxes')
                if local_axes is not None:
                    try:
                        result = apply_foot_roll_targets(
                            self.rig, result, side, frames[roll_mask],
                            desired_world[roll_mask],
                            np.asarray(local_axes, dtype=float)[roll_mask])
                    except (KeyError, TypeError, ValueError):
                        pass
            placement = ~roll_mask
            if not np.any(placement):
                continue
            frames = frames[placement]
            desired_world = desired_world[placement]
            hip, knee, ankle, foot = (self.rig.names.index(f'{side}_{part}')
                                      for part in ('hip', 'knee', 'ankle', 'foot'))
            target = targets[frames, ankle]
            if not np.isfinite(target).all():
                continue
            thigh = np.linalg.norm(points[frames, knee] - points[frames, hip], axis=1)
            shin = np.linalg.norm(points[frames, ankle] - points[frames, knee], axis=1)
            offset = target - points[frames, hip]
            reach = np.linalg.norm(offset, axis=1)
            valid = (thigh > 1e-9) & (shin > 1e-9) & (reach > 1e-12)
            if not np.any(valid):
                continue
            rows = frames[valid]
            target, thigh, shin = target[valid], thigh[valid], shin[valid]
            offset, reach = offset[valid], reach[valid]
            desired_world = desired_world[valid]
            # Clamp a target that leaves the reachable annulus to its boundary.
            # A skipped placement creates a discontinuous pose jump near full
            # extension; clamping keeps the complete placement map continuous
            # so the restoration LP can hold its explicit reach margin.
            reachable = np.clip(reach, np.abs(thigh - shin) + 1e-8, thigh + shin - 1e-8)
            target = points[rows, hip] + offset * (reachable / reach)[:, None]
            solved = _solve_knee(points[rows, hip], points[rows, knee],
                                 points[rows, ankle], target, thigh, shin, side)
            knee_world = (_shortest_rotations(
                solved - points[rows, hip], points[rows, knee] - points[rows, hip])
                          @ world[knee][rows])
            ankle_world = (_shortest_rotations(
                target - solved, points[rows, ankle] - points[rows, knee])
                           @ world[ankle][rows])
            for joint, parent, rotation in (
                    (knee, world[hip][rows], knee_world),
                    (ankle, knee_world, ankle_world),
                    (foot, ankle_world, desired_world)):
                slot = self.rig.slots[joint]
                result[rows, slot:slot + 3] = Rotation.from_matrix(
                    np.swapaxes(parent, -1, -2) @ rotation).as_rotvec()
        return result

    def retract_contacts(self, coordinates, tracks, *, reach_out=None):
        """Eliminate key contact translation without eliminating shoe rotation.

        Reuse production two-bone IK; observed joint pins retain their authority.
        Invalid reach probes remain unprojected and fail the contact constraints.
        """
        from exercise_motion_pkg.contact_sampling import (
            _native_episode_by_frame, _solve_knee, is_native_rolling_interval_episode,
            _native_lowest_admissible_sole_points,
        )
        from exercise_motion_pkg.contact_interpolation import _native_material_points_at_poses
        from exercise_motion_pkg.surface_binding import _native_side_axes_for_coordinates
        from exercise_motion_pkg.supported_contact_rig import _shortest_rotations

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
            if tracks.get("projectionMode") == "continuous":
                rolling = np.array([is_native_rolling_interval_episode(episodes[f])
                                    for f in rows], dtype=bool)
                if rolling.any():
                    selected = [episodes[f] for f in rows[rolling]]
                    material[rolling], _ = _native_lowest_admissible_sole_points(
                        points[rows[rolling], ankle], points[rows[rolling], foot],
                        axes[side][rows[rolling]],
                        np.asarray([e["surfaceNormal"] for e in selected]),
                        [e.get("regionRole", "full_sole") for e in selected],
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
            if reach_out is not None:
                # The FK fallback below loses the derivative of an unreachable
                # target. Keep its signed distance for the seed projection only.
                margin = np.ones(len(points))
                margin[rows] = np.minimum(reach - abs(thigh-shin), thigh+shin - reach)
                reach_out.append(margin)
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
        from exercise_motion_pkg.hybrid_geometry_intent import apply_pivot_tracks
        return apply_pivot_tracks(self, tracks)

    def region_margins(self, value, payload, *, weights_by_region=None,
                       include_membership=False):
        return [
            self._region_rows(
                index, geometry, self.texture_weights(value, index)
                if weights_by_region is None else weights_by_region[index],
                include_membership=include_membership)
            for index, geometry in enumerate(self._region_geometry(payload))
        ]

    def _foot_chain_joint_indices(self):
        """Return rig joint indices along the leg/pelvis chains for both feet."""
        chain = set()
        for side in ("left", "right"):
            name = f"{side}_foot"
            if name not in self.rig.names:
                continue
            idx = self.rig.names.index(name)
            while idx >= 0 and idx not in chain:
                chain.add(idx)
                idx = int(self.rig.parents[idx])
        return chain

    def _prepare_evaluation_payload(self, value, *, coordinates=None):
        from exercise_motion_pkg.contact_interpolation import refresh_contact_foot_tracks
        from exercise_motion_pkg.surface_binding import _native_side_axes_for_coordinates

        q = self.coordinates(value) if coordinates is None else coordinates
        points = self.rig.decode(q)
        axes = _native_side_axes_for_coordinates(
            self.rig, q, {"_nativeFootMaterialTracks": self.tracks})
        refreshed = refresh_contact_foot_tracks(
            self.rig, points, self.contact_tracks(value), side_axes=axes)
        payload = {**self.payload, "coordinates": q,
                   "contactFootTracks": refreshed,
                   "_nativeFootGeometryForSampling": self.geometry,
                   "_nativeFootScaleForSampling": self.scale}
        return q, points, axes, refreshed, payload

    def _reference_samples_for_subdivisions(self, subdivisions, first, last, alpha):
        from exercise_motion_pkg.fit_observations import hinge_coordinates
        from exercise_motion_pkg.fitting.anatomy.playback_references import playback_reference_samples
        from exercise_motion_pkg.fitting.anatomy.frame_basis import frame_basis
        from exercise_motion_pkg.fitting.anatomy.motion_geometry import body_orientation_axes

        admission_context = getattr(self, "admission_context", None)
        replay_references = getattr(self, "_difference_reference_samples", None)
        reference_samples = replay_references.get(subdivisions) if replay_references is not None else None
        if reference_samples is None:
            source, anatomy_source = playback_reference_samples(
                self.reference, first, last, alpha, self.rig.names)
            admission_source = None
            if admission_context is not None:
                admission_source, _ = playback_reference_samples(
                    admission_context["reference"], first, last, alpha, self.rig.names)
                _, anatomy_source = playback_reference_samples(
                    admission_context["anatomyReference"], first, last, alpha, self.rig.names)
            body_axes = body_orientation_axes(source, self.rig.names)
            basis = frame_basis(body_axes[:, 1], body_axes[:, 0])
            source_parent, source_bend, _ = hinge_coordinates(source, self.rig.names)
            reference_samples = source, anatomy_source, admission_source, basis, source_parent, source_bend
            if replay_references is not None:
                replay_references[subdivisions] = reference_samples
        return reference_samples

    def extra_sample_cursors(self):
        """Probe-independent cursor sets the row families sample besides the requested grid samples."""
        sets = {"knots": np.arange(self.count, dtype=float)}
        if self.regions:
            sets["regions"] = np.unique(np.concatenate([region["cursors"] for region in self.regions]))
        if self.foot_rays:
            sets["rays"] = np.asarray([row["leftFrame"] + row["alpha"]
                                       for row in self.foot_rays["observations"]])
        return sets

    def foot_ray_evidence(self, payload, points):
        """Use the final heading gate on exact exposures of this contact trajectory."""
        from exercise_motion_pkg.fit_observations import _source_foot_ray_fit_evidence
        from exercise_motion_pkg.native_foot_observations import foot_markers_from_pose, projected_foot_vectors

        observation = self.foot_rays
        rows = observation['observations']
        cursors = np.asarray([row['leftFrame'] + row['alpha'] for row in rows])
        replays = getattr(self, "_difference_playback_replays", None)
        sample = replays[2].sample if (replays is not None and len(replays) > 2) else _sample_playback_domain
        sampled, axes, reach = _injected_samples(payload, "rays") or sample(payload, cursors, cyclic=self.cyclic)
        markers = foot_markers_from_pose(sampled, self.rig.names, axes, rows, self.geometry)
        physical = projected_foot_vectors(markers, observation['projection'])
        evidence = _source_foot_ray_fit_evidence(points, {
            'available': True, 'projection': observation['projection'],
            'sourceFootRayObservations': rows,
        }, physical_vectors=physical)
        evidence['unreachableExposureCount'] = int(np.count_nonzero(reach < 0.))
        return evidence, reach, cursors

    def foot_ray_exposure_angles(self, value):
        """Return per-exposure absolute angular residuals (degrees) and degenerate mask."""
        from exercise_motion_pkg.native_foot_observations import foot_markers_from_pose, projected_foot_vectors
        from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS

        _, _, _, _, payload = self._prepare_evaluation_payload(value)
        observation = self.foot_rays
        rows = observation['observations']
        cursors = np.asarray([row['leftFrame'] + row['alpha'] for row in rows])
        replays = getattr(self, "_difference_playback_replays", None)
        sample = replays[2].sample if (replays is not None and len(replays) > 2) else _sample_playback_domain
        sampled, axes, _ = _injected_samples(payload, "rays") or sample(payload, cursors, cyclic=self.cyclic)
        markers = foot_markers_from_pose(sampled, self.rig.names, axes, rows, self.geometry)
        physical = projected_foot_vectors(markers, observation['projection'])
        ankle_tolerances = [limit for label, _, _, _, limit in ARTICULATIONS
                            if label.endswith('_ankle')]
        tolerance = float(min(15., *ankle_tolerances)) if ankle_tolerances else 15.
        fitted = physical[:, 0]
        targets = np.asarray([row['targetRay'] for row in rows], dtype=float)
        degen = (~np.isfinite(fitted).all(axis=1)) | (np.linalg.norm(fitted, axis=1) <= 1e-9)
        angles_deg = np.abs(np.degrees(np.arctan2(
            targets[:, 0] * fitted[:, 1] - targets[:, 1] * fitted[:, 0],
            np.einsum('ij,ij->i', targets, fitted))))
        return angles_deg, degen, tolerance

    def _region_geometry(self, payload, *, region_indices=None):
        from exercise_motion_pkg.shoe_geometry import shoe_vertices

        if not self.regions:
            return []
        selected = None if region_indices is None else set(region_indices)
        # Sample each exact exposure once. Region order and original row
        # identity are restored by the inverse map, including repeated times.
        cursors, inverse = np.unique(
            np.concatenate([region["cursors"] for region in self.regions]),
            return_inverse=True)
        replays = getattr(self, "_difference_playback_replays", None)
        sample = replays[1].sample if replays is not None else _sample_playback_domain
        sampled, axes, reach = _injected_samples(payload, "regions") or sample(
            payload, cursors, cyclic=self.cyclic)
        side_vertices = {}
        geometry = []
        start = 0
        for index, region in enumerate(self.regions):
            stop = start + len(region["cursors"])
            rows = inverse[start:stop]
            start = stop
            if selected is not None and index not in selected:
                geometry.append(None)
                continue
            side = region["side"]
            ankle = self.rig.names.index(side+"_ankle")
            foot = self.rig.names.index(side+"_foot")
            if side not in side_vertices:
                side_vertices[side] = shoe_vertices(
                    sampled[:, ankle], sampled[:, foot], axes[side], None,
                    payload.get("_nativeFootScaleForSampling", self.scale),
                    native_geometry=self.geometry["sides"][side])
            geometry.append((side_vertices[side][rows], sampled[rows, ankle],
                             sampled[rows, foot], reach[rows]))
        return geometry

    def _region_rows(self, index, geometry, weights, *, include_membership):
        vertices, ankle, foot, reach = geometry
        region = self.regions[index]
        point = np.einsum("fvi,v->fi", vertices, weights)
        displacement = (point-point[0]) @ self.observations["projection"].T
        measured = np.asarray(region["positionsPixels"], float)
        radius = np.asarray(region["uncertaintyRadiusPixels"], float)
        error = np.linalg.norm(displacement-(measured-measured[0]), axis=1)
        rows = (radius+radius[0]-error, reach)
        if not include_membership:
            return rows
        forward = foot - ankle
        length = np.linalg.norm(forward, axis=1)
        longitudinal = np.einsum("fi,fi->f", point-ankle, forward) / length
        role = region.get("regionRole", "full_sole")
        if role == "forefoot":
            membership = longitudinal - length + 1e-8
        elif role == "heel":
            membership = 1e-8 - longitudinal
        elif role == "full_sole":
            membership = None
        else:
            raise ValueError(f"unsupported shoe region role: {role}")
        return (*rows, membership)

    def region_correspondence(self, value):
        return [
            dict(provenance="inferred_constant_convex_whole_shoe",
                 meshPointCorrespondenceObserved=False,
                 side=region["side"], regionRole=region.get("regionRole"),
                 sourceVideoSha256=region["sourceVideoSha256"],
                 sourceTimesSec=list(region["sourceTimesSec"]),
                 shoeVertexWeights=self.texture_weights(value, index).tolist())
            for index, region in enumerate(self.regions)
        ]

    def texture_weights(self, value, index):
        start = self.anchor_end + index*self.texture_vertex_count
        logits = np.asarray(value)[start:start+self.texture_vertex_count]
        weights = np.exp(logits-np.max(logits))
        return weights/weights.sum()

    def evaluate(self, value, subdivisions, *, coordinates=None):
        from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
        from exercise_motion_pkg.fitting.anatomy.heel_geometry import _INTERIOR_MARGIN_DEGREES
        from exercise_motion_pkg.contact_interpolation import (
            native_material_playback_residuals, refresh_contact_foot_tracks,
        )
        from exercise_motion_pkg.fit_observations import hinge_coordinates, transported_hinge_dots
        from exercise_motion_pkg.shoe_geometry import shoe_vertices
        from exercise_motion_pkg.sole_orientation import _foot_pose_report
        from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles
        from exercise_motion_pkg.fitting.anatomy.articulation_bounds import source_articulation_fit_bounds
        from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
        from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
        from exercise_motion_pkg.fitting.contacts.playback_measurements import (
            PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS,
            playback_reference_samples,
            sample_contact_reach_margins,
        )
        from exercise_motion_pkg.fitting.anatomy.frame_basis import frame_basis
        from exercise_motion_pkg.surface_binding import _native_side_axes_for_coordinates
        from exercise_motion_pkg.fitting.anatomy.motion_geometry import body_orientation_axes

        key = (subdivisions, np.asarray(value).tobytes())
        if coordinates is None and self.cache is not None and self.cache[0] == key:
            return self.cache[1]
        q, points, axes, refreshed, payload = self._prepare_evaluation_payload(
            value, coordinates=coordinates)
        cursors = (np.arange(self.count)[:, None]
                   + np.arange(subdivisions) / subdivisions).ravel()
        if not self.cyclic:
            cursors = np.minimum(cursors, self.count - 1)
        contact_reach = {}
        replays = getattr(self, "_difference_playback_replays", None)
        sample = replays[0].sample if replays is not None else _sample_playback_domain
        sampled, side_axes, reach = sample(
            payload, cursors, cyclic=self.cyclic, contact_reach_out=contact_reach)
        first = np.floor(cursors).astype(int)
        last = np.ceil(cursors).astype(int)
        last = last % self.count if self.cyclic else np.minimum(last, self.count - 1)
        alpha = cursors - first
        admission_context = getattr(self, "admission_context", None)
        source, anatomy_source, admission_source, basis, source_parent, source_bend = (
            self._reference_samples_for_subdivisions(subdivisions, first, last, alpha))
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
        if getattr(self, "bench_pads", None):
            for label, margin in self._bench_margins(sampled):
                add(label, margin, "meters", .1)
        if contact_reach:
            raw_reach, reach_active = contact_reach["margins"], contact_reach["active"]
        else:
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
                + PLAYBACK_FLOOR_LIMIT_METERS
                - PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS, "meters", .1)
        contact, contact_metrics = native_material_playback_residuals(
            sampled, self.rig.names, self.rig.offsets, refreshed, cursors,
            wrap=self.cyclic, interpolation=payload["interpolation"],
            key_side_axes=side_axes, fractional_side_axes=side_axes,
            native_geometry=self.geometry, foot_scale=self.scale,
            return_metrics=True)
        limit = np.where(alpha == 0., 1e-5,
                         PLAYBACK_CONTACT_LIMIT_METERS)
        active_sides = [s for s in ("left", "right") if s in contact_metrics["bySide"]]
        side_offset = {s: idx * 3 for idx, s in enumerate(active_sides)}
        for side in ("left", "right"):
            if side not in refreshed:
                continue
            if side in side_offset:
                col0 = side_offset[side]
                norm = np.linalg.norm(contact[:, col0:col0 + 3], axis=1)
            else:
                norm = np.zeros(len(cursors))
            add(side + "_material_contact", limit - norm, "meters", .1)
        anatomy, anatomy_labels = repair_residuals(
            sampled, self.rig.names, self.span_targets, reference=anatomy_source,
            signed=True)
        for index, label in enumerate(anatomy_labels):
            add(label, -anatomy[:, index], "anatomy_residual")
        if admission_context is not None:
            from exercise_motion_pkg.anatomy_constraints import (
                articulation_repair_margins, hinge_direction_events, body_scale,
            )
            from exercise_motion_pkg.fitting.anatomy.articulation_bounds import PreparedHingeContext
            for label, margin in articulation_repair_margins(
                    sampled, self.rig.names, admission_source).items():
                add("immutable_articulation:" + label, np.deg2rad(margin))
            hinge_margins = {}
            authority = admission_context["directionAuthority"]
            if not hasattr(self, "_hinge_contexts"):
                self._hinge_contexts = {}
            if subdivisions not in self._hinge_contexts:
                # Bound retained grids, not the history of numerical probes.
                if len(self._hinge_contexts) >= 2:
                    self._hinge_contexts.pop(next(iter(self._hinge_contexts)))
                self._hinge_contexts[subdivisions] = PreparedHingeContext()
            hinge_direction_events(
                sampled, self.rig.names, admission_source, fps=self.fps*subdivisions,
                direction_authority=authority[first] & authority[last],
                constraint_out=hinge_margins,
                prepared=self._hinge_contexts[subdivisions])
            for label, margin in hinge_margins.items():
                add(label, margin)
            if self.cyclic:
                from exercise_motion_pkg.loop_seam import loop_motion_constraint_rows
                knots = sampled[::subdivisions]
                temporal, temporal_labels = loop_motion_constraint_rows(
                    knots, self.rig.names, admission_context["reference"],
                    fps=self.fps, scale=body_scale(knots, self.rig.names))
                for index, label in enumerate(temporal_labels):
                    dense = np.ones(len(cursors))
                    dense[::subdivisions] = temporal[:, index]
                    add(label, dense, "body_ratio")
        parent, bend, sine = hinge_coordinates(sampled, self.rig.names, basis_points=source)
        dots = transported_hinge_dots(source_parent, source_bend, parent, bend)
        hinge_specs = [row for row in ARTICULATIONS if row[0].endswith(("_knee", "_elbow"))]
        reliable = self.specs[0]["sourceHingeContext"][-1] if self.specs else None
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
        # A relative episode owns stationarity, not the reconstruction's
        # absolute height. Use one mean of this candidate's stored key pose
        # for the whole episode, exactly as immutable playback validation does.
        from exercise_motion_pkg.sole_orientation import _resolve_ankle_height_episodes
        height_episodes = (_resolve_ankle_height_episodes(self.heights, points)
                           if self.regions else self.heights)
        for index, episode in enumerate(height_episodes):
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
        if getattr(self, 'foot_rays', None):
            self.latest_foot_ray_evidence, ray_reach, ray_cursors = self.foot_ray_evidence(payload, points)
            locations = np.minimum(np.rint(ray_cursors*subdivisions).astype(int), len(cursors)-1)
            exposure_reach = np.ones(len(cursors))
            np.minimum.at(exposure_reach, locations, ray_reach)
            add('observed_foot_ray_reach', exposure_reach, 'meters', .1)
            for side, side_evidence in self.latest_foot_ray_evidence['bySide'].items():
                if not any(row['sourceSide'] == side for row in self.foot_rays['observations']):
                    continue
                angle = side_evidence['absoluteAngularResidualP95Degrees']
                tolerance = side_evidence['headingToleranceDegrees']
                signed = (-np.pi if angle is None or side_evidence['degenerateObservationCount']
                          else np.deg2rad(tolerance - angle))
                values = np.ones(len(cursors))
                values[0] = signed
                add('observed_foot_ray_p95:' + side, values)
        if getattr(self, "fullsole_orientations", None):
            for side, (frames, reach_margin) in self._fullsole_reach_margins(points).items():
                values = np.ones(len(cursors))
                if frames.size:
                    mask = (alpha == 0.) & np.isin(first, frames)
                    values[mask] = reach_margin[np.searchsorted(frames, first[mask])]
                add(side + "_fullsole_reach", values, "meters", 1.)
        margins = np.column_stack(rows)
        self.labels, self.units = labels, units
        self.source_preferences = preferences
        result = margins, q, sampled, meshes, side_axes, cursors
        self._region_sampling_payload = payload
        if coordinates is None:
            self.cache = key, result
        return result

    def joint_residual(self, value, subdivisions):
        """Physical/image feasibility and temporal quality share one iterate."""
        state = self.evaluate(value, subdivisions)
        margins, coordinates, positions, meshes, axes, cursors = state
        key_clock = _trajectory_playback_clock(self)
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
        from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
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
        from exercise_motion_pkg.fitting.contacts.orientation_frames import sampled_orientation_frames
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
        from exercise_motion_pkg.hybrid_geometry_intent import heading_preference_rows
        parts.extend(heading_preference_rows(self, positions, axes, cursors))
        return np.column_stack(parts)

    def hard_contract_margins(self, value, *, subdivisions=64):
        """Signed hard rows on production-sampled coordinates, not soft costs.

        Invalid-playback fallback supplies reach derivatives only. Its explicit
        negative production reach row prevents it from ever satisfying this
        contract. Inferred anchors remain variables; source observations/pins,
        calibrated shoes and immutable admission context retain their authority.
        No solver tolerance is added to the physical margins.
        """
        return self.evaluate(value, subdivisions)[0].copy()

    def evaluate_selected_rows(self, value, subdivisions, row_indices, _capture=None):
        """Evaluate only requested flat hard-margin rows identically to evaluate().

        ``_capture`` (accelerator hand-off): a dict with ``skip``, label prefixes whose
        rows the caller computes itself, and the sampled playback poses of every
        requested sample are returned in it as ``sampled``/``side_axes``/``sample_indices``.
        Skipped rows are left at zero here.
        """
        from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
        from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals
        from exercise_motion_pkg.shoe_geometry import shoe_vertices
        from exercise_motion_pkg.sole_orientation import _resolve_ankle_height_episodes
        from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
        from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
        from exercise_motion_pkg.fitting.contacts.playback_measurements import PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS, sample_contact_reach_margins

        if not getattr(self, "labels", None):
            return self.hard_contract_margins(value, subdivisions=subdivisions).ravel()
        width = len(self.labels)
        n_samples = self.count * subdivisions
        row_indices = np.asarray(row_indices, dtype=int)
        out = np.zeros((n_samples, width), dtype=float)
        if not row_indices.size:
            return out.ravel()
        sample_indices = np.unique(row_indices // width)
        col_indices = np.unique(row_indices % width)
        requested = {self.labels[c] for c in col_indices}
        if _capture is not None:
            requested -= {label for label in requested
                          if label.startswith(tuple(_capture.get("skip", ())))}
        col_map = {label: i for i, label in enumerate(self.labels)}

        _, points, _, refreshed, payload = (
            _capture["prepared"] if _capture is not None and "prepared" in _capture
            else self._prepare_evaluation_payload(value))
        cursors = (np.arange(self.count)[:, None]
                   + np.arange(subdivisions) / subdivisions).ravel()
        if not self.cyclic:
            cursors = np.minimum(cursors, self.count - 1)

        grid_labels = {
            lbl for lbl in requested
            if not (lbl.startswith(("region_image:", "region_reach:"))
                    or lbl == "observed_foot_ray_reach"
                    or lbl.startswith("observed_foot_ray_p95:"))
        }
        if grid_labels or _capture is not None:
            need_hinge = any(lbl.startswith("repair_hinge_") for lbl in requested)
            need_loop = self.cyclic and any(lbl.startswith("loop_motion:") for lbl in requested)
            need_reach = any(
                lbl.endswith(("_unrepaired_contact_reach_lower", "_unrepaired_contact_reach_upper"))
                for lbl in requested)
            need_anatomy = any(lbl.startswith(("anatomy_", "repair_head_articulation_distortion:"))
                               for lbl in requested)
            need_articulation = any(lbl.startswith("immutable_articulation:") for lbl in requested)
            admission_context = getattr(self, "admission_context", None)
            hinge_ctx = (
                getattr(self, "_hinge_contexts", {}).get(subdivisions)
                if (need_hinge and admission_context is not None) else None
            )
            hinge_sample_local = bool(
                hinge_ctx is not None
                and getattr(hinge_ctx, "source_frames", None) is not None
                and hinge_ctx.blocks
                and not any(b is None for b in hinge_ctx.source_body)
            )
            need_full_hinge = bool(need_hinge and admission_context is not None and not hinge_sample_local)
            first = np.floor(cursors).astype(int)
            last = np.ceil(cursors).astype(int)
            last = last % self.count if self.cyclic else np.minimum(last, self.count - 1)
            alpha = cursors - first
            contact_reach = {} if need_reach else None
            if need_full_hinge:
                replays = getattr(self, "_difference_playback_replays", None)
                sample = replays[0].sample if replays is not None else _sample_playback_domain
                sampled_full, side_axes_full, reach_full = sample(
                    payload, cursors, cyclic=self.cyclic,
                    contact_reach_out={} if contact_reach is None else contact_reach)
                sampled = sampled_full[sample_indices]
                side_axes = {s: side_axes_full[s][sample_indices] for s in side_axes_full}
                reach = reach_full[sample_indices]
                if contact_reach:
                    raw_reach = contact_reach["margins"][sample_indices]
                    reach_active = contact_reach["active"][sample_indices]
            elif _capture is not None and "precomputed" in _capture:
                # Accelerator hand-off: the samples of this probe were produced on the device.
                sampled, side_axes, precomputed_reach = _capture["precomputed"]
                reach = np.ones(len(sample_indices))
                if contact_reach is not None:
                    contact_reach.update(precomputed_reach)
                    raw_reach, reach_active = contact_reach["margins"], contact_reach["active"]
            else:
                sampled, side_axes, reach = _sample_playback_domain(
                    payload, cursors[sample_indices], cyclic=self.cyclic,
                    contact_reach_out=contact_reach)
                if contact_reach:
                    raw_reach, reach_active = contact_reach["margins"], contact_reach["active"]
            sub_cursors = cursors[sample_indices]
            sub_first = first[sample_indices]
            sub_alpha = alpha[sample_indices]
            if _capture is not None:
                _capture.update(sampled=sampled, side_axes=side_axes, sample_indices=sample_indices)
            if "production_playback_reach" in requested:
                out[sample_indices, col_map["production_playback_reach"]] = reach / .1
            if any(label.startswith("bench_contact:") for label in requested):
                # The native torso shell binds its dimensions on frame zero.
                for label, margin in self._bench_margins(np.concatenate([points[:1], sampled])):
                    if label in requested:
                        out[sample_indices, col_map[label]] = margin[1:] / .1
            if need_reach:
                if not contact_reach:
                    raw_reach, reach_active = sample_contact_reach_margins(
                        payload, sub_cursors, wrap=self.cyclic)
                for side_index, side in enumerate(("left", "right")):
                    for bound_index, bound in enumerate(("lower", "upper")):
                        lbl = side + "_unrepaired_contact_reach_" + bound
                        if lbl in requested:
                            out[sample_indices, col_map[lbl]] = np.where(
                                reach_active[:, side_index],
                                raw_reach[:, side_index, bound_index], 1.) / .1
            for side in ("left", "right"):
                lbl = side + "_native_floor"
                if lbl in requested:
                    ankle, foot = (self.rig.names.index(side + "_" + part)
                                   for part in ("ankle", "foot"))
                    vertices = shoe_vertices(
                        sampled[:, ankle], sampled[:, foot],
                        side_axes[side], None,
                        self.scale, native_geometry=self.geometry["sides"][side])
                    out[sample_indices, col_map[lbl]] = (
                        vertices[..., 1].min(axis=1) - self.floor
                        + PLAYBACK_FLOOR_LIMIT_METERS
                        - PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS) / .1
            if any(lbl.endswith("_fullsole_reach") for lbl in requested):
                for side, (frames, reach_margin) in self._fullsole_reach_margins(points).items():
                    lbl = side + "_fullsole_reach"
                    if lbl not in requested or not frames.size:
                        continue
                    mask = (sub_alpha == 0.) & np.isin(sub_first, frames)
                    values = np.ones(len(sample_indices))
                    values[mask] = reach_margin[np.searchsorted(frames, sub_first[mask])]
                    out[sample_indices, col_map[lbl]] = values
            if any(lbl.endswith("_material_contact") for lbl in requested):
                limit = np.where(sub_alpha == 0., 1e-5, PLAYBACK_CONTACT_LIMIT_METERS)
                for side in ("left", "right"):
                    lbl = side + "_material_contact"
                    if lbl in requested and side in refreshed:
                        side_tracks = {k: v for k, v in refreshed.items() if k not in ("left", "right")}
                        side_tracks[side] = refreshed[side]
                        contact = native_material_playback_residuals(
                            sampled, self.rig.names, self.rig.offsets,
                            side_tracks, sub_cursors,
                            wrap=self.cyclic, interpolation=payload["interpolation"],
                            key_side_axes=side_axes, fractional_side_axes=side_axes,
                            native_geometry=self.geometry, foot_scale=self.scale)
                        norm = (np.linalg.norm(contact[:, :3], axis=1)
                                if contact.shape[1] >= 3 else np.zeros(len(sample_indices)))
                        out[sample_indices, col_map[lbl]] = (limit - norm) / .1
            if need_anatomy or need_articulation or need_hinge:
                _, anatomy_source, admission_source, _, _, _ = (
                    self._reference_samples_for_subdivisions(subdivisions, first, last, alpha))
                if need_anatomy:
                    anatomy, anatomy_labels = repair_residuals(
                        sampled, self.rig.names, self.span_targets,
                        reference=anatomy_source[sample_indices], signed=True)
                    for index, lbl in enumerate(anatomy_labels):
                        if lbl in requested:
                            out[sample_indices, col_map[lbl]] = -anatomy[:, index]
                if need_articulation and admission_source is not None:
                    from exercise_motion_pkg.anatomy_constraints import articulation_repair_margins
                    for label, margin in articulation_repair_margins(
                            sampled, self.rig.names,
                            admission_source[sample_indices]).items():
                        lbl = "immutable_articulation:" + label
                        if lbl in requested:
                            out[sample_indices, col_map[lbl]] = np.deg2rad(margin)
            if admission_context is not None:
                if need_hinge:
                    from exercise_motion_pkg.fitting.anatomy.articulation_bounds import PreparedHingeContext
                    from exercise_motion_pkg.anatomy_constraints import hinge_direction_events
                    hinge_margins = {}
                    authority = admission_context["directionAuthority"]
                    if not hasattr(self, "_hinge_contexts"):
                        self._hinge_contexts = {}
                    if subdivisions not in self._hinge_contexts:
                        if len(self._hinge_contexts) >= 2:
                            self._hinge_contexts.pop(next(iter(self._hinge_contexts)))
                        self._hinge_contexts[subdivisions] = PreparedHingeContext()
                    if hinge_sample_local:
                        hinge_direction_events(
                            sampled, self.rig.names, admission_source,
                            fps=self.fps * subdivisions,
                            direction_authority=authority[first] & authority[last],
                            constraint_out=hinge_margins,
                            prepared=self._hinge_contexts[subdivisions],
                            sample_indices=sample_indices)
                        for lbl, margin in hinge_margins.items():
                            if lbl in requested:
                                out[sample_indices, col_map[lbl]] = margin
                    else:
                        hinge_direction_events(
                            sampled_full, self.rig.names, admission_source,
                            fps=self.fps * subdivisions,
                            direction_authority=authority[first] & authority[last],
                            constraint_out=hinge_margins,
                            prepared=self._hinge_contexts[subdivisions])
                        for lbl, margin in hinge_margins.items():
                            if lbl in requested:
                                out[sample_indices, col_map[lbl]] = margin[sample_indices]
                if need_loop:
                    from exercise_motion_pkg.loop_seam import loop_motion_constraint_rows
                    from exercise_motion_pkg.anatomy_constraints import body_scale
                    if need_full_hinge:
                        knots = sampled_full[::subdivisions]
                    else:
                        knots, _, _ = _injected_samples(payload, "knots") or _sample_playback_domain(
                            payload, np.arange(self.count, dtype=float), cyclic=self.cyclic)
                    temporal, temporal_labels = loop_motion_constraint_rows(
                        knots, self.rig.names, admission_context["reference"],
                        fps=self.fps, scale=body_scale(knots, self.rig.names))
                    for index, lbl in enumerate(temporal_labels):
                        if lbl in requested:
                            out[:, col_map[lbl]] = 1.
                            out[::subdivisions, col_map[lbl]] = temporal[:, index]
            for lbl in requested:
                if lbl.startswith("joint_pin:"):
                    joint = self.rig.names.index(lbl.split(":", 1)[1])
                    error = np.linalg.norm(
                        sampled[:, joint] - self.targets[sub_first, joint], axis=1)
                    out[sample_indices, col_map[lbl]] = np.where(
                        (sub_alpha == 0.) & self.pins[sub_first, joint],
                        1e-5 - error, 1.) / .1
            if any(lbl.startswith("ankle_height:") for lbl in requested):
                height_episodes = (_resolve_ankle_height_episodes(self.heights, points)
                                   if self.regions else self.heights)
                for lbl in requested:
                    if lbl.startswith("ankle_height:"):
                        episode = height_episodes[int(lbl.split(":", 1)[1])]
                        active = ((sub_cursors >= episode["startFrame"])
                                  & (sub_cursors <= episode["endFrame"]))
                        out[sample_indices, col_map[lbl]] = np.where(
                            active, 1e-5 - abs(
                                sampled[:, episode["jointIndex"], 1] - episode["heightMeters"]),
                            1.) / .1

        req_regions = sorted({
            int(lbl.split(":", 1)[1]) for lbl in requested
            if lbl.startswith(("region_image:", "region_reach:"))
        })
        if req_regions:
            geoms = self._region_geometry(payload, region_indices=req_regions)
            for index in req_regions:
                region = self.regions[index]
                margin, region_reach = self._region_rows(
                    index, geoms[index], self.texture_weights(value, index),
                    include_membership=False)
                locations = np.minimum(
                    np.rint(region["cursors"] * subdivisions).astype(int), n_samples - 1)
                if f"region_image:{index}" in requested:
                    image_rows = np.full(n_samples, 1e3)
                    np.minimum.at(image_rows, locations, margin)
                    out[:, col_map[f"region_image:{index}"]] = image_rows / 10.
                if f"region_reach:{index}" in requested:
                    reach_rows = np.ones(n_samples)
                    np.minimum.at(reach_rows, locations, region_reach)
                    out[:, col_map[f"region_reach:{index}"]] = reach_rows / .1

        if getattr(self, "foot_rays", None) and (
                "observed_foot_ray_reach" in requested
                or any(lbl.startswith("observed_foot_ray_p95:") for lbl in requested)):
            ray_ev, ray_reach, ray_cursors = self.foot_ray_evidence(payload, points)
            if "observed_foot_ray_reach" in requested:
                locations = np.minimum(
                    np.rint(ray_cursors * subdivisions).astype(int), n_samples - 1)
                exposure_reach = np.ones(n_samples)
                np.minimum.at(exposure_reach, locations, ray_reach)
                out[:, col_map["observed_foot_ray_reach"]] = exposure_reach / .1
            for side, side_evidence in ray_ev["bySide"].items():
                lbl = "observed_foot_ray_p95:" + side
                if lbl in requested:
                    angle = side_evidence["absoluteAngularResidualP95Degrees"]
                    tolerance = side_evidence["headingToleranceDegrees"]
                    signed = (-np.pi if angle is None or side_evidence["degenerateObservationCount"]
                              else np.deg2rad(tolerance - angle))
                    out[:, col_map[lbl]] = 1.
                    out[0, col_map[lbl]] = signed
        return out.ravel()

    @contextmanager
    def hard_margin_difference_replay(self):
        """Scope playback reuse to probes around one linearization point.

        This changes evaluation cost, not the structural sparsity of the
        assembled rows. Call the complete margins at the base point first.
        Dense admission must run outside this context.
        """
        previous = getattr(self, "_difference_playback_replays", None)
        previous_references = getattr(self, "_difference_reference_samples", None)
        self._difference_playback_replays = (
            _LocalPlaybackReplay(), _LocalPlaybackReplay(), _LocalPlaybackReplay())
        self._difference_reference_samples = {}
        self.cache = None
        try:
            yield
        finally:
            self._difference_playback_replays = previous
            self._difference_reference_samples = previous_references
            self.cache = None

    def selected_hard_margins(self, value, row_plan, *, subdivisions=64):
        """Return selected canonical signed rows after authoritative evaluation.

        Production coordinates, contact refresh, playback interpolation and
        every global reduction remain exactly those of :meth:`evaluate`.
        Selection only omits downstream work in future consumers; it is not a
        second margin implementation or a shortcut around hard checks.
        """
        if not isinstance(row_plan, HardMarginRowPlan):
            raise TypeError("row_plan must be a HardMarginRowPlan")
        state = self.evaluate(value, subdivisions)
        margins, cursors = state[0], state[5]
        columns = {label: index for index, label in enumerate(self.labels)}
        selected = []
        identities = []
        for label, sample in row_plan.rows:
            if label not in columns:
                raise ValueError(f"unknown hard-margin family: {label}")
            if sample < 0 or sample >= margins.shape[0]:
                raise IndexError(f"hard-margin sample outside playback grid: {sample}")
            column = columns[label]
            selected.append(margins[sample, column])
            unit, scale = self.units[column]
            if label.startswith(("immutable_articulation:", "repair_hinge_",
                                 "loop_motion:")):
                authority = "immutable_admission"
            elif label.startswith(("region_image:", "region_reach:")):
                authority = "measured_image_region"
            elif label.startswith("joint_pin:"):
                authority = "explicit_joint_pin"
            elif "contact" in label or "floor" in label or "reach" in label:
                authority = "production_contact_contract"
            else:
                authority = "production_hard_contract"
            identities.append((label, float(cursors[sample]),
                               unit, float(scale), authority))
        return SelectedHardMargins(np.asarray(selected, dtype=float).copy(),
                                   tuple(identities))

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


class FullBodyWorldCoordinates:
    """All-key world-frame chart compiled into the existing local pose owner.

    Translation is total root position. Each rotation is a left SO(3)
    increment about that joint's retained world frame at that source key.
    Inactive sockets inherit their parent; they gain no independent freedom.
    This is not a playback mode: socket projection, contact retraction and
    encoded-coordinate interpolation still run downstream in ProductionTrajectory.
    In particular, holding world frames fixed need not hold endpoints fixed.
    """

    def __init__(self, problem, value):
        if set(problem.joints) != set(problem.rig.active):
            raise ValueError("full-body chart requires an owner with every active joint")
        self.problem = problem
        self.value = np.asarray(value, dtype=float).copy()
        if (self.value.ndim != 1 or len(self.value) < problem.pose_size
                or not np.isfinite(self.value).all()):
            raise ValueError("expected finite owner variables")
        # Never rebase on a projected pose: that would change the zero iterate.
        self.q = problem.pose_coordinates(self.value)
        self.world = problem.rig.global_rotations(self.q, project_socket=False)
        self.columns = {joint: slice(3+3*i, 6+3*i)
                        for i, joint in enumerate(problem.joints)}
        self.initial = np.zeros((problem.count, problem.width))
        self.initial[:, :3] = self.q[:, :3]
        self.tail = self.value[problem.pose_size:].copy()

    def expand(self, controls):
        """Compile to owner variables, retaining the local log branch at seed."""
        p = self.problem
        controls = np.asarray(controls, dtype=float)
        if controls.shape != self.value.shape or not np.isfinite(controls).all():
            raise ValueError("expected finite full-body controls including owner tail")
        samples = controls[:p.pose_size].reshape(p.count, p.width)
        value = self.value.copy()
        pose = value[:p.pose_size].reshape(p.count, p.width)
        pose[:, :3] += samples[:, :3] - self.initial[:, :3]
        world, changed = {}, {}
        identity = np.broadcast_to(np.eye(3), (p.count, 3, 3))
        for joint in p.rig.order:
            parent = p.rig.parents[joint]
            parent_world = identity if parent < 0 else world[parent]
            parent_changed = np.zeros(p.count, bool) if parent < 0 else changed[parent]
            if joint not in self.columns:
                world[joint], changed[joint] = parent_world, parent_changed
                continue
            column = self.columns[joint]
            increment = samples[:, column]
            changed[joint] = np.any(increment != 0., axis=1)
            world[joint] = (Rotation.from_rotvec(increment).as_matrix()
                            @ self.world[joint])
            rows = changed[joint] | parent_changed
            if not rows.any():
                continue  # Preserve exact retained numbers, including log branches.
            local = np.swapaxes(parent_world[rows], -1, -2) @ world[joint][rows]
            original = p.rotations[p.joints.index(joint)][rows]
            principal = (Rotation.from_matrix(local) * original.inv()).as_rotvec()
            reference = pose[rows, column]
            angle = np.linalg.norm(principal, axis=1, keepdims=True)
            axis = np.divide(principal, angle, out=np.zeros_like(principal),
                             where=angle > 0.)
            # Equivalent logs nearest the retained owner branch avoid gratuitous
            # 2*pi jumps when the owner increment straddles the principal cut.
            turns = np.rint(np.sum((reference-principal)*axis, axis=1, keepdims=True)
                            / (2*np.pi))
            pose[rows, column] = principal + 2*np.pi*turns*axis
        value[p.pose_size:] = controls[p.pose_size:]
        return value


class EpisodeSourceComparison:
    """Source-bound comparison using the delivered-payload admission owners.

    A source phase receipt is not a pose-fidelity receipt. Keep the retained
    camera and observations immutable and evaluate actual production samples,
    not the unreachable probe's diagnostic FK positions.
    """

    def __init__(self, problem, payload, *, source_pose):
        from exercise_motion_pkg.fitting.anatomy.pose_projection import materialized_camera_placement_transform

        self.problem = problem
        self.payload = deepcopy(payload)
        source = deepcopy(source_pose)
        if not isinstance(source, dict):
            raise ValueError("episode comparison requires explicit source observations")
        camera_source = (self.payload.get("sourcePoseCameraReference") or {}).get(
            "sourcePose") or {}
        identity = source.get("sourceVideoSha256")
        if not identity or camera_source.get("sourceVideoSha256") != identity:
            raise ValueError("episode comparison requires matching source and camera identity")
        playback_clock = np.asarray(
            [frame.get("timeSec", frame["sourceTimeSec"])
             for frame in self.payload["frames"]], float)
        self.source_clock = np.asarray(
            [frame["sourceTimeSec"] for frame in self.payload["frames"]], float)
        if (self.source_clock.shape != (problem.count,)
                or not np.isfinite(self.source_clock).all()
                or np.any(np.diff(self.source_clock) < 0.)
                or playback_clock.shape != (problem.count,)
                or not np.isfinite(playback_clock).all()
                or np.any(np.diff(playback_clock) <= 0.)):
            raise ValueError("episode comparison requires the exact ordered source clock")
        if not np.array_equal(
                self.source_clock, (problem.observations or {}).get("sourceTimesSec")):
            raise ValueError("episode comparison clock differs from trajectory owner")
        # Preserve .clock as the historical source-exposure clock; controls
        # consume playback_clock explicitly.
        self.clock = self.source_clock.copy()
        self.playback_clock = playback_clock
        if list(self.payload["fixedRig"]["jointNames"]) != list(problem.rig.names):
            raise ValueError("episode comparison joint ordering differs from owner")
        self.placement = materialized_camera_placement_transform(source, self.payload)
        if not self.placement.get("available"):
            raise ValueError("episode comparison camera placement unavailable: "
                             + str(self.placement.get("reason")))
        equipment = self.payload.get("equipmentConstraints") or {}
        from exercise_motion_pkg.equipment_constraints import declared_hand_relationship

        relationship = declared_hand_relationship(self.payload.get("exerciseMotionContract"))
        if (equipment.get("handRelationship") == "unknown"
                or (relationship == "rigid_pair"
                    and equipment.get("handRelationship") != relationship)):
            raise ValueError("episode equipment relationship unresolved")
        if (equipment.get("handRelationship") == "rigid_pair"
                and not equipment.get("available", False)):
            # validate_grip rejects this receipt for every possible trajectory.
            # Do not spend a restoration budget on a constant unavailable row,
            # or silently manufacture its distance from the rejected pose.
            raise ValueError(
                "episode admission requires an available rigid-pair grip constraint; "
                "source/calibration authority is missing")
        if equipment.get("handRelationship") == "rigid_pair":
            from exercise_motion_pkg.equipment_constraints import calibrated_grip_constraint

            calibrated_grip_constraint(self.payload, None, problem.rig.names)
        self.payload["sourcePoseReference"] = source
        self.last_report = None

    def materialize(self, value, state):
        """Create a detached candidate; never rewrite source or contact authority."""
        result = deepcopy(self._pose_overlay(value, state[1]))
        if self.problem.regions:
            result["episodeRegionCorrespondence"] = self.problem.region_correspondence(value)
        return result

    def _pose_overlay(self, value, coordinates):
        """Ephemeral pose overlay; read-only evidence can be shared during a probe."""
        from exercise_motion_pkg.contact_interpolation import refresh_contact_foot_tracks
        from exercise_motion_pkg.surface_binding import _native_side_axes_for_coordinates

        problem = self.problem
        points = problem.rig.decode(coordinates)
        axes = _native_side_axes_for_coordinates(problem.rig, coordinates, {})
        tracks = refresh_contact_foot_tracks(
            problem.rig, points, problem.contact_tracks(value), side_axes=axes)
        return {
            **self.payload,
            "fixedRig": {**self.payload["fixedRig"], "coordinates": coordinates.tolist(),
                         "contactFootTracks": tracks},
            "frames": [{**frame, "joints": dict(zip(problem.rig.names, point.tolist()))}
                       for frame, point in zip(self.payload["frames"], points, strict=True)],
        }

    def _serialized_region_rows(self, candidate, rows):
        regions = self.problem.regions
        receipts = candidate.get("episodeRegionCorrespondence", [])
        if not isinstance(receipts, list) or len(receipts) != len(regions):
            raise ValueError("serialized episode region correspondence coverage mismatch")
        seed = np.zeros(self.problem.anchor_end + self.problem.texture_vertex_count * len(regions))
        expected = self.problem.region_correspondence(seed)
        weights = []
        for receipt, authority in zip(receipts, expected, strict=True):
            expected_weights = authority.pop("shoeVertexWeights")
            if (not isinstance(receipt, dict)
                    or {k: v for k, v in receipt.items() if k != "shoeVertexWeights"} != authority):
                raise ValueError("serialized episode region correspondence identity mismatch")
            weight = np.asarray(receipt.get("shoeVertexWeights"), float)
            if (weight.shape != (len(expected_weights),) or not np.isfinite(weight).all()
                    or np.any(weight < 0.) or abs(weight.sum() - 1.) > 1e-12):
                raise ValueError("invalid serialized episode region correspondence weights")
            weights.append(weight)
        if not regions:
            return
        from exercise_motion_pkg.rig_sampling import _native_sampling_rig

        for index, (image, reach, membership) in enumerate(self.problem.region_margins(
                None, _native_sampling_rig(candidate), weights_by_region=weights,
                include_membership=True)):
            rows["sourceRegion", index, "image"] = image
            rows["sourceRegion", index, "reach"] = reach
            if membership is not None:
                rows["sourceRegion", index, "membership"] = membership

    def __call__(self, value, state):
        return self.evaluate_materialized(self.materialize(value, state))

    def serialized_contract(self, candidate, *, _hinge_contexts=None, _sample_playback=None):
        """Return named rows from the production validators, on both grids."""
        rows = {}
        self.evaluate_materialized(candidate, contract_rows=rows, _hinge_contexts=_hinge_contexts,
                                   _sample_playback=_sample_playback)
        return rows

    def episode_contract(self, value, state):
        return self.serialized_contract(self.materialize(value, state))

    def initialize_region_correspondence(self, value, bounds, *, deadline, should_yield=None):
        """Propose bounded convex correspondences without moving the pose.

        Membership is affine in the weights. Image discs are not; retain the
        LP witness only after checking them with the owning region evaluator.
        No inferred mesh point is promoted to an observed correspondence.
        """
        from scipy.optimize import linprog
        from exercise_motion_pkg.rig_sampling import _native_sampling_rig

        problem = self.problem
        if not problem.regions:
            return value, 0
        state = problem.evaluate(value, 64)
        candidate = json.loads(json.dumps(self.materialize(value, state), allow_nan=False))
        serialized = problem._region_geometry(_native_sampling_rig(candidate))
        raw = problem._region_geometry(problem._region_sampling_payload)
        result = value.copy()
        initialized = 0
        n = problem.texture_vertex_count
        vertices = np.eye(n)
        for index, (geometry, raw_geometry) in enumerate(zip(serialized, raw, strict=True)):
            remaining = deadline - monotonic()
            if remaining <= 0. or (should_yield is not None and should_yield()):
                break
            start = problem.anchor_end + index*n
            limits = bounds[start:start+n]
            weight = problem.texture_weights(value, index)
            _, reach, membership = problem._region_rows(
                index, geometry, weight, include_membership=True)
            if (membership is None or membership.min() >= 0. or np.any(reach < 0.)
                    or limits.min() <= .05):
                continue
            members = np.column_stack([
                problem._region_rows(index, geometry, vertex, include_membership=True)[2]
                for vertex in vertices])
            # s <= w_i <= ratio*s; centered logarithms remain strictly inside
            # the owner bounds. Scaling the upper inequalities avoids large
            # LP coefficients for an otherwise tiny lower weight.
            inverse_ratio = np.exp(-2.*(limits.min()-.05))
            fit = linprog(
                np.r_[np.zeros(n+1), -1.],
                A_ub=np.vstack((
                    np.c_[-members, np.zeros(len(members)), np.ones(len(members))],
                    np.c_[-vertices, np.ones(n), np.zeros(n)],
                    np.c_[inverse_ratio*vertices, -np.ones(n), np.zeros(n)],
                )),
                b_ub=np.zeros(len(members)+2*n),
                A_eq=np.r_[np.ones(n), 0., 0.][None, :], b_eq=[1.],
                bounds=[(0., None)]*(n+1)+[(None, None)],
                options={"time_limit": remaining})
            if not fit.success:
                continue
            # The LP feasibility tolerance can round a tiny admissible
            # weight to zero. Restore the representable floor before the
            # exact geometry checks, not after them.
            weights = fit.x[:n]
            logits = np.log(np.maximum(weights, weights.max()*inverse_ratio))
            logits -= .5*(logits.min()+logits.max())
            if np.any(abs(logits) >= limits):
                continue
            proposal = result.copy()
            proposal[start:start+n] = logits
            corrected = problem.texture_weights(proposal, index)
            new_image, _, new_membership = problem._region_rows(
                index, geometry, corrected, include_membership=True)
            raw_image, _ = problem._region_rows(index, raw_geometry, weight, include_membership=False)
            raw_corrected, _ = problem._region_rows(
                index, raw_geometry, corrected, include_membership=False)
            if (np.any(new_membership < 0.) or np.any(new_image < 0.)
                    or np.any((raw_image >= 0.) & (raw_corrected < 0.))):
                continue
            result = proposal
            initialized += 1
        return result, initialized

    def evaluate_materialized(self, candidate, *, contract_rows=None, _hinge_contexts=None,
                              _sample_playback=None):
        """Independently replay a candidate already compiled into production format."""
        from exercise_motion_pkg.fitting.anatomy.materialized_fidelity import materialized_source_pose_fidelity_metrics
        from exercise_motion_pkg.fitting.anatomy.pose_projection import (
            _motion_frame_at_time, _pose_frames, source_pose_reference_for_motion,
        )
        from exercise_motion_pkg.rig_sampling import _native_sampling_rig, sample_rig
        from exercise_motion_pkg.fitting.contacts.playback_measurements import measure_rig_playback as validate_rig_playback

        if hasattr(self, "payload"):
            for field in ("sourcePoseReference", "sourcePoseCameraReference",
                          "sourceFootSupportEvidence", "sourceObjectBinding",
                          "equipmentConstraints", "exerciseMotionContract",
                          "nativeFootGeometry", "loop", "fps"):
                if candidate.get(field) != self.payload.get(field):
                    raise ValueError(f"materialized episode changed {field}")
            for field in ("jointNames", "parents", "order", "rotationJointNames",
                          "offsets", "materialFrames", "interpolation"):
                if candidate["fixedRig"].get(field) != self.payload["fixedRig"].get(field):
                    raise ValueError(f"materialized episode changed rig {field}")
            before = self.payload["fixedRig"].get("contactFootTracks") or {}
            after = candidate["fixedRig"].get("contactFootTracks") or {}
            if before.keys() != after.keys():
                raise ValueError("materialized episode changed contact track coverage")
            movable = {(side, index) for (side, _), indices in self.problem.anchor_groups
                       for index in indices}
            for side, original in before.items():
                if side not in ("left", "right"):
                    if original != after[side]:
                        raise ValueError("materialized episode changed contact track version")
                    continue
                updated = after[side]
                mutable = {"directions", "sideAxes", "episodes"}
                if ({k: v for k, v in original.items() if k not in mutable}
                        != {k: v for k, v in updated.items() if k not in mutable}):
                    raise ValueError("materialized episode changed contact ownership")
                old_episodes, new_episodes = original.get("episodes", []), updated.get("episodes", [])
                if len(old_episodes) != len(new_episodes):
                    raise ValueError("materialized episode changed contact episode count")
                for index, (old, new) in enumerate(zip(old_episodes, new_episodes, strict=True)):
                    mutable_episode = {"targetWorld"} if (side, index) in movable else set()
                    if ({k: v for k, v in old.items() if k not in mutable_episode}
                            != {k: v for k, v in new.items() if k not in mutable_episode}):
                        raise ValueError("materialized episode changed contact episode topology")
            fields = ("sourceTimeSec", "sourceFrameIndex", "timeSec")
            def clock(payload):
                return [tuple(frame.get(field) for field in fields)
                        for frame in payload["frames"]]
            if clock(candidate) != clock(self.payload):
                raise ValueError("materialized episode changed source/playback clock")
        # Always read a serialized candidate, independently of the owner's cache.
        candidate = json.loads(json.dumps(candidate, allow_nan=False))
        if contract_rows is None:
            physical = validate_rig_playback(candidate, subdivisions=64)
        else:
            reports = {}
            if hasattr(self, "payload"):
                self._serialized_region_rows(candidate, contract_rows)
            for grid, subdivisions, offset in (("nominal", 64, 0.), ("holdout", 127, .5)):
                dense, temporal = {}, {}
                playback = validate_rig_playback(
                    candidate, subdivisions=subdivisions, sample_offset=offset,
                    dense_margins_out=dense, temporal_margins_out=temporal,
                    _prepared_hinge=None if _hinge_contexts is None else _hinge_contexts[grid],
                    _sample_playback=_sample_playback)
                reports[grid] = playback
                checks = playback.get("admissionChecks")
                if not checks or playback.get("reason") == "material_phase_wear_playback_unsupported":
                    raise ValueError(f"{grid} playback unavailable: {playback.get('reason')}")
                equipment = candidate.get("equipmentConstraints") or {}
                if equipment.get("handRelationship") == "rigid_pair":
                    mandatory = {"gripSpacing"}
                    shared = equipment.get("sharedObject")
                    if shared is not None:
                        mandatory.update(f"gripAttachment:{name}" for name in equipment["endpointPair"])
                    if not mandatory.issubset(dense):
                        raise ValueError(f"{grid} required rigid grip rows unavailable")
                for label, passed in checks.items():
                    contract_rows[grid, "check", label] = 1. if passed else -1.
                verdicts = ("passed", "seamContinuous") if self.problem.cyclic else ("passed",)
                for label in verdicts:
                    contract_rows[grid, "verdict", label] = (
                        1. if playback.get(label) is True else -1.)
                for label, values in dense.items():
                    # Ordered sample indices are encoded in the mask rather
                    # than allocating a Python tuple for every dense value.
                    mask = ~np.isnan(values)
                    identity = (grid, "dense", label, len(values), np.packbits(mask).tobytes())
                    contract_rows[identity] = values[mask]
                for identity, (_, margin) in temporal.items():
                    contract_rows[(grid, "temporal", *identity)] = float(margin)
                boundary = playback.get("boundaryVelocityAdmission")
                if boundary is not None:
                    for knot, margins in zip(boundary["knotIndices"],
                                             boundary["marginsMetersPerSecond"]):
                        for name, margin in zip(boundary["jointNames"], margins):
                            # The owning boundary gate uses strict inequality.
                            contract_rows[grid, "velocity", knot, name] = (
                                float(margin) if margin != 0. else -np.finfo(float).eps)
            physical = reports["nominal"]
        self.last_report = {"physical": physical, "source": None, "passed": False}
        if physical.get("reason") == "contact_foot_ik_unreachable":
            # Missing physical playback cannot supply source-comparison evidence.
            if contract_rows is not None:
                raise ValueError("nominal source comparison unavailable: contact IK unreachable")
            return np.full(5, -1.)
        # Source measurements have their own exposure times. Production samples
        # at those times avoid comparing linearly interpolated joint positions.
        source = candidate["sourcePoseReference"]
        selected = source_pose_reference_for_motion(source, candidate)
        source_frames = selected.get("frames", [])
        times = np.asarray([frame["sourceTimeSec"] for frame in source_frames], float)
        if (not len(times) or not np.isfinite(times).all()
                or np.any(np.diff(times) <= 0.)
                or times[0] < self.clock[0] or times[-1] > self.clock[-1]):
            raise ValueError("source comparison exposure clock is outside retained playback")
        cursors = np.interp(times, self.clock, np.arange(len(self.clock)))
        sample = sample_rig if _sample_playback is None else _sample_playback
        points = sample(_native_sampling_rig(candidate), cursors, wrap=self.problem.cyclic)
        comparison = deepcopy(candidate)
        coordinate_frames = _pose_frames(
            candidate["sourcePoseCameraReference"]["coordinateReference"],
            source=False, time_field="sourceTimeSec")
        comparison["frames"] = []
        for time, point in zip(times, points):
            before = _motion_frame_at_time(coordinate_frames, float(time))
            if before is None:
                raise ValueError("source exposure has no retained camera coordinate reference")
            # Transport only immutable calibration geometry, never fit a new
            # camera to the candidate being scored.
            placed = {
                name: (self.placement["scale"] * np.asarray(position)
                       @ self.placement["orientation"]
                       + self.placement["origin"]).tolist()
                for name, position in before["joints"].items()}
            comparison["frames"].append({
                "timeSec": float(time), "sourceTimeSec": float(time),
                "cameraPlacementReferenceJoints": placed,
                "joints": dict(zip(self.problem.rig.names, point.tolist()))})
        comparison["frameCount"] = len(times)
        source_report = materialized_source_pose_fidelity_metrics(
            source_pose_payload=source, output_motion_payload=comparison, required=True)
        self.last_report["source"] = source_report
        limits = source_report.get("thresholds") or {}
        signed = source_report.get("signedSourceMargins") or {}
        pairs = (
            ("p90JointErrorBodyRatio", "maxP90JointErrorBodyRatio"),
            ("medianLowerJointErrorBodyRatio", "maxMedianLowerJointErrorBodyRatio"),
        )
        rows = [1. if physical.get("passed") else -1.,
                1. if source_report.get("passed") else -1.]
        for metric, limit in pairs:
            margin, maximum = signed.get(metric), limits.get(limit)
            rows.append(-1. if margin is None or maximum is None
                        else float(margin)/float(maximum))
        rows.append(float(signed.get("comparableFrameRatio", -1.)))
        self.last_report["passed"] = bool(np.min(rows) >= 0.)
        if contract_rows is not None:
            for label, margin in zip(("verdict", *(metric for metric, _ in pairs),
                                      "comparableFrameRatio"), rows[1:]):
                contract_rows["source", label] = margin
            for name, passed in source_report["sourceEndpointChecks"].items():
                contract_rows["source", "endpoint", name] = 1. if passed else -1.
            self.last_report["holdout"] = reports["holdout"]
            self.last_report["passed"] &= reports["holdout"].get("passed") is True
            if self.problem.cyclic:
                self.last_report["passed"] &= all(
                    report.get("seamContinuous") is True for report in reports.values())
        return np.asarray(rows)


def serialized_episode_passes(comparison, candidate):
    """Check both playback grids and every signed source and contact margin."""
    rows = comparison.serialized_contract(candidate)
    return (comparison.last_report["passed"]
            and all(np.all(np.asarray(row) >= 0.) for row in rows.values()))


def validate_episode_readback(candidate, *, fit_input, pre_render_gate):
    """Rebuild admission outside fit-local support scopes, using original source authority."""
    evidence = {}
    try:
        encoded = json.dumps(candidate, sort_keys=True, separators=(",", ":"), allow_nan=False)
        readback = json.loads(encoded)
        _, comparison = ProductionTrajectory.from_retained_payload(
            readback, source_pose=fit_input.get("sourcePoseReference"))
        if not serialized_episode_passes(comparison, readback):
            raise ValueError("serialized source or playback admission rejected")
        gate = pre_render_gate(
            readback, fit_input["sourcePoseReference"],
            exercise_motion_contract=fit_input.get("exerciseMotionContract"))
        if not gate["passed"]:
            evidence["preRenderRejectionReasons"] = gate["rejectionReasons"]
            raise ValueError("serialized pre-render admission rejected")
    except (KeyError, TypeError, ValueError) as error:
        evidence.update(admitted=False, reason="independent_episode_readback_rejected",
                        error=str(error))
        return evidence
    return {
        "admitted": True,
        "reason": "independent_episode_readback_passed",
        "readbackPayloadSha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
    }


def _transport_native_track_basis(rig, reference, coordinates, tracks):
    """Move retained material directions with FK, without rebasing at zero."""
    from exercise_motion_pkg.contact_interpolation import refresh_native_contact_side_axes
    from exercise_motion_pkg.supported_contact_rig import _shortest_rotations

    transported = deepcopy(tracks)
    original = rig.decode(reference)
    current = rig.decode(coordinates)
    before_rotations = rig.global_rotations(reference)
    after_rotations = rig.global_rotations(coordinates)
    axes = {}
    for side in ("left", "right"):
        if side not in transported:
            continue
        ankle, foot = (rig.names.index(f"{side}_{part}") for part in ("ankle", "foot"))
        delta = _shortest_rotations(current[:, foot] - current[:, ankle],
                                    original[:, foot] - original[:, ankle])
        directions = np.asarray(tracks[side]["directions"], dtype=float)
        transported[side]["directions"] = np.einsum("fij,fj->fi", delta, directions).tolist()
        rotation_delta = after_rotations[foot] @ np.swapaxes(before_rotations[foot], -1, -2)
        axes[side] = np.einsum("fij,fj->fi", rotation_delta,
                               np.asarray(tracks[side]["sideAxes"], dtype=float))
    return refresh_native_contact_side_axes(transported, axes)


class MaterialPhaseTrajectory:
    """Persistent material controls, followed by fixed-length contact closure.

    Legacy exports sample the compact proposal at the source keys. Diagnostic
    phase exports compile continuous base paths and preserve the original
    source-clock translation and world rotation increments.
    Contact and socket projection can still break base continuity, so neither
    export constitutes an admission receipt.
    """

    def __init__(self, problem, comparison, knot_indices, *, whole_body=False):
        from scipy.interpolate import CubicSpline

        if comparison.problem is not problem:
            raise ValueError("material phase requires its own source comparison")
        self.problem = problem
        self.payload = deepcopy(comparison.payload)
        self.source_clock = np.asarray(
            getattr(comparison, "source_clock", comparison.clock), dtype=float).copy()
        self.clock = np.asarray(
            getattr(comparison, "playback_clock", comparison.clock), dtype=float).copy()
        if not hasattr(comparison, "source_clock") and not hasattr(comparison, "playback_clock"):
            self.source_clock = self.clock.copy()
        if (self.clock.shape != (problem.count,) or not np.isfinite(self.clock).all()
                or np.any(np.diff(self.clock) <= 0)
                or self.source_clock.shape != (problem.count,)
                or not np.isfinite(self.source_clock).all()
                or np.any(np.diff(self.source_clock) < 0)
                or not np.array_equal(self.source_clock, problem.observations["sourceTimesSec"])):
            raise ValueError("material phase requires the unchanged owner clock")
        knots = np.asarray(knot_indices)
        if (knots.ndim != 1 or len(knots) < 2 or knots.dtype.kind not in "iu"
                or knots[0] != 0 or knots[-1] != problem.count-1
                or np.any(np.diff(knots) <= 0)):
            raise ValueError("material phase knots must span the ordered source keys")
        self.knots = knots.copy()
        times = self.clock[knots]
        basis = np.eye(len(knots))
        if problem.cyclic:
            # The runtime has a final last-to-first interval. Never identify
            # the last observed key with the first, even for an enabled loop.
            times = np.r_[times, self.clock[-1] + 1. / problem.fps]
            basis = np.vstack((basis, basis[:1]))
        self.basis = CubicSpline(
            times, basis, bc_type="periodic" if problem.cyclic else "natural")
        self.key_basis = self.basis(self.clock)
        seed = np.zeros(problem.anchor_end + problem.texture_vertex_count*len(problem.regions))
        self.world = FullBodyWorldCoordinates(problem, seed)
        material_joints = (problem.rig.root,) + tuple(
            problem.rig.names.index(f"{side}_{part}")
            for part in ("foot", "hand") for side in ("left", "right")
            if f"{side}_{part}" in problem.rig.names)
        # A shoe rotation alone cannot change an incoming knee path while
        # contact is unknown. Expose upstream joints without adding anchors.
        self.material_joints = tuple(self.world.columns) if whole_body else material_joints
        if any(joint not in self.world.columns for joint in self.material_joints):
            raise ValueError("material joints require active rotation slots")
        self.shared = (self.payload.get("equipmentConstraints") or {}).get("sharedObject")
        self.width = 3 + 3*len(self.material_joints) + (6 if self.shared else 0)
        self.initial = np.zeros((len(knots), self.width))

    @staticmethod
    def projection_branch(candidate):
        """Return the production mirror branch, not an inferred contact state."""
        from exercise_motion_pkg.contact_sampling import _native_mirrored_leg_sampling_authority
        from exercise_motion_pkg.rig_sampling import _native_sampling_rig

        rig = _native_sampling_rig(candidate)
        tracks = rig.get("contactFootTracks") or {}
        return (_native_mirrored_leg_sampling_authority(rig, tracks)
                if tracks.get("version") == 2 else None)

    def materialize(self, controls, *, close_contacts=False, close_grasp=False,
                    serialize_phase=False):
        """Return a detached, unadmitted proposal; zero is the exact replay control."""
        return self._materialize(controls, close_contacts=close_contacts,
                                 close_grasp=close_grasp, serialize_phase=serialize_phase,
                                 detached=True)

    def _materialize(self, controls, *, close_contacts=False, close_grasp=False,
                     serialize_phase=False, detached):
        """Internal probes borrow immutable source metadata; they must not escape."""
        from exercise_motion_pkg.rig_coordinates import decode_rig
        from exercise_motion_pkg.rig_sampling import sample_rig_pose_coordinates

        controls = np.asarray(controls, dtype=float)
        if controls.shape != self.initial.shape or not np.isfinite(controls).all():
            raise ValueError("expected finite material phase controls")
        candidate = (deepcopy(self.payload) if detached else {
            **self.payload, "fixedRig": dict(self.payload["fixedRig"]),
            "frames": [dict(frame) for frame in self.payload["frames"]],
        })
        if not close_contacts and not close_grasp and not serialize_phase and not np.any(controls):
            return candidate

        p = self.problem
        phase = self.key_basis @ controls
        samples = self.world.initial.copy()
        samples[:, :3] += phase[:, :3]
        for i, joint in enumerate(self.material_joints):
            samples[:, self.world.columns[joint]] = phase[:, 3+3*i:6+3*i]
        value = self.world.expand(np.r_[samples.ravel(), self.world.tail])
        coordinates = p.pose_coordinates(value)
        tracks = deepcopy(p.tracks)
        if close_contacts and tracks.get("version") == 2:
            tracks["projectionMode"] = "continuous"
            coordinates = p.retract_contacts(coordinates, tracks)

        if self.shared and (detached or close_grasp or serialize_phase or np.any(controls[:, -6:])):
            if not detached:
                candidate["equipmentConstraints"] = deepcopy(candidate["equipmentConstraints"])
            shared = candidate["equipmentConstraints"]["sharedObject"]
            for pose, delta in zip(shared["poses"], phase[:, -6:], strict=True):
                if np.any(delta[:3]):
                    pose["translation"] = (np.asarray(pose["translation"]) + delta[:3]).tolist()
                if np.any(delta[3:]):
                    pose["quaternionXYZW"] = (
                        Rotation.from_rotvec(delta[3:])
                        * Rotation.from_quat(pose["quaternionXYZW"])).as_quat().tolist()
            if close_grasp:
                coordinates = self._close_grasp(candidate, coordinates)

        rig = candidate["fixedRig"]
        rig["coordinates"] = coordinates.tolist()
        if serialize_phase:
            from exercise_motion_pkg.periodic_phase import (
                compact_translation_coefficients, compile_compact_rotation_track, source_binding,
            )

            clock = np.r_[self.clock, self.basis.x[-1]] if p.cyclic else self.clock
            root_delta = compact_translation_coefficients(self.basis, clock, controls[:, :3])
            quaternions = Rotation.from_rotvec(coordinates[:, 3:].reshape(-1, 3)).as_quat()
            values = np.column_stack((coordinates[:, :3], quaternions.reshape(p.count, -1)))
            slots = {name: index for index, name in enumerate(rig["rotationJointNames"])}
            topology, inherited = [], {}
            angular = np.zeros((len(clock) - 1, 4, len(slots), 3))
            for joint in rig["order"]:
                parent = inherited.get(rig["parents"][joint], -1)
                slot = slots.get(rig["jointNames"][joint])
                inherited[joint] = parent if slot is None else slot
                if slot is not None:
                    topology.append([slot, parent])
            for i, joint in enumerate(self.material_joints):
                slot = slots[p.rig.names[joint]]
                angular[:, :, slot] = compact_translation_coefficients(
                    self.basis, clock, controls[:, 3+3*i:6+3*i])
            rig["materialPhaseTrack"] = {
                **compile_compact_rotation_track(
                    values, wrap=p.cyclic, translation_delta=root_delta,
                    rotation_delta=angular, topology=topology),
                "sourceBinding": source_binding(candidate),
            }
            if self.shared:
                shared["materialPhaseTrack"] = compile_compact_rotation_track(
                    [pose["translation"] + pose["quaternionXYZW"] for pose in shared["poses"]],
                    wrap=p.cyclic, translation_delta=compact_translation_coefficients(
                        self.basis, clock, controls[:, -6:-3]),
                    rotation_delta=compact_translation_coefficients(
                        self.basis, clock, controls[:, -3:])[:, :, None, :],
                    topology=[[0, -1]])
        key_positions = np.arange(p.count)
        actual = sample_rig_pose_coordinates(rig, key_positions, wrap=p.cyclic)
        points = decode_rig(rig, actual)
        if tracks.get("version") == 2:
            rig["contactFootTracks"] = _transport_native_track_basis(
                p.rig, p.rig.initial, actual, tracks)
        for index, frame in enumerate(candidate["frames"]):
            frame["joints"] = dict(zip(p.rig.names, points[index].tolist()))
        # A proposal must not inherit the input's admission or promotion.
        candidate.update(accepted=False, promotable=False, diagnosticOnly=True)
        if not detached:
            return candidate
        from exercise_motion_pkg.fit_identity import invalidate_changed_controlled_motion_receipt
        return invalidate_changed_controlled_motion_receipt(candidate)

    def _close_grasp(self, candidate, coordinates):
        """Use actual material contacts, including bend-dependent palm offsets."""
        from exercise_motion_pkg.contact_sampling import _solve_knee
        from exercise_motion_pkg.equipment_constraints import equipment_attachment_points, sample_shared_object_contacts
        from exercise_motion_pkg.supported_contact_rig import _shortest_rotations

        p = self.problem
        shared = candidate["equipmentConstraints"]["sharedObject"]
        targets = sample_shared_object_contacts(shared, np.arange(p.count), wrap=p.cyclic)
        tolerance = float(shared["attachmentToleranceMeters"])
        if not np.isfinite(tolerance) or tolerance < 0:
            raise ValueError("invalid material attachment tolerance")
        result = coordinates.copy()
        rig = p.rig
        topology = (shared.get("inferredGrasp") or {}).get("contacts", {})
        for _ in range(6):
            points = rig.decode(result)
            anchors = equipment_attachment_points(candidate, points, rig.names)
            if all(np.max(np.linalg.norm(targets[name]-point, axis=1))
                   <= tolerance + 1e-10 for name, point in anchors.items()):
                return result
            world = rig.global_rotations(result)
            for name, target in targets.items():
                side = topology[name]["side"] if topology else name.split("_")[0]
                shoulder, elbow, wrist, hand = (
                    rig.names.index(f"{side}_{part}")
                    for part in ("shoulder", "elbow", "wrist", "hand"))
                shift = target-anchors[name]
                distance = np.linalg.norm(shift, axis=1)
                reserve = .5 * tolerance
                rows = distance > reserve
                if not rows.any():
                    continue
                # Leave half of the permissible error as a reserve for fractional
                # replay; do not make exact closure an extra source constraint.
                origin, middle, distal = points[rows][:, [shoulder, elbow, wrist]].transpose(1, 0, 2)
                goal = distal + shift[rows]*(1.-reserve/distance[rows, None])
                solved = _solve_knee(origin, middle, distal, goal,
                                     np.linalg.norm(rig.offsets[elbow]),
                                     np.linalg.norm(rig.offsets[wrist]), side)
                upper = _shortest_rotations(solved-origin, middle-origin) @ world[elbow][rows]
                lower = _shortest_rotations(goal-solved, distal-middle) @ world[wrist][rows]
                for joint, parent_frame, frame in (
                        (elbow, world[shoulder][rows], upper),
                        (wrist, upper, lower),
                        (hand, lower, world[hand][rows])):
                    slot = rig.slots[joint]
                    result[rows, slot:slot+3] = Rotation.from_matrix(
                        np.swapaxes(parent_frame, -1, -2) @ frame).as_rotvec()
        points = rig.decode(result)
        anchors = equipment_attachment_points(candidate, points, rig.names)
        if any(np.max(np.linalg.norm(targets[name]-point, axis=1)) > tolerance + 1e-10
               for name, point in anchors.items()):
            raise ValueError("bounded material grasp closure did not meet key tolerance")
        return result


class EpisodeWorldCoordinates:
    """Compact C2 episode corrections compiled into the full-body pose owner.

    The source clock and material episodes are inputs, not optimization variables.
    All active world frames (including both shoes and arms) remain independent.
    This chart changes stored controls only: production interpolation, contact IK
    and final admission still own fractional playback. Smooth controls alone do
    not certify smooth playback.
    """

    def __init__(self, problem, value, source_times, *, modes=3, movable_anchors=False,
                 cyclic_seam=False):
        if isinstance(modes, bool) or not isinstance(modes, int) or not 1 <= modes <= 5:
            raise ValueError("episode modes must be an integer from 1 to 5")
        times = np.asarray(source_times, dtype=float)
        if (times.shape != (problem.count,) or not np.isfinite(times).all()
                or np.any(np.diff(times) <= 0.)):
            raise ValueError("episode controls require the unchanged ordered source clock")
        observed_clock = (problem.observations or {}).get("sourceTimesSec")
        if observed_clock is None or not np.array_equal(times, observed_clock):
            raise ValueError("episode controls must retain the owner's source clock exactly")
        self.world = FullBodyWorldCoordinates(problem, value)
        self.source_times = times.copy()
        self.source_times.setflags(write=False)
        columns, identities = [], []
        seen = set()
        for side in ("left", "right"):
            for episode in problem.tracks.get(side, {}).get("episodes", []):
                start, end = episode["startFrame"], episode["endFrame"]
                if (isinstance(start, bool) or isinstance(end, bool)
                        or int(start) != start or int(end) != end
                        or not 0 <= start <= end < problem.count):
                    raise ValueError("episode endpoints must index the retained source clock")
                # One neighboring observed key supplies the release transition.
                # No constant world target or stationary evidence is introduced.
                left, right = max(0, int(start)-1), min(problem.count-1, int(end)+1)
                if (left, right) in seen or left == right:
                    continue
                seen.add((left, right))
                phase = np.clip((times-times[left])/(times[right]-times[left]), 0., 1.)
                envelope = 64.*phase**3*(1.-phase)**3
                for degree in range(modes):
                    basis = envelope * (2.*phase-1.)**degree
                    magnitude = np.max(abs(basis))
                    if magnitude <= np.finfo(float).eps:
                        continue
                    columns.append(basis/magnitude)
                    identities.append((left, right, degree))
        if cyclic_seam and problem.cyclic:
            # The first and last exposed keys are distinct source observations,
            # not duplicate endpoint poses. Use the first interior episode
            # boundary from either end to taper independent corrections into
            # the observed motion; wrap continuity is judged by playback.
            interior = sorted({key for left, right in seen for key in (left, right)
                               if 1 < key < problem.count - 2})
            if interior:
                for endpoint, boundary in ((0, interior[0]),
                                           (problem.count - 1, interior[-1])):
                    phase = np.clip(
                        (times-times[endpoint])/(times[boundary]-times[endpoint]), 0., 1.)
                    basis = (1.-phase)**3 * (1.+3.*phase+6.*phase**2)
                    columns.append(basis)
                    identities.append((endpoint, boundary, "seam"))
        if not columns:
            raise ValueError("no nondegenerate material episode on this source clock")
        # Coincident/overlapping intervals can generate redundant polynomial
        # columns. Keep a deterministic independent prefix, not an ill-conditioned
        # least-squares parameterization.
        keep = []
        for column in range(len(columns)):
            trial = np.column_stack([columns[i] for i in keep+[column]])
            if np.linalg.matrix_rank(trial) > len(keep):
                keep.append(column)
        self.basis = np.column_stack([columns[i] for i in keep])
        self.identities = tuple(identities[i] for i in keep)
        self.shape = (len(keep), problem.width)
        self.pose_controls = int(np.prod(self.shape))
        self.texture_start = getattr(problem, "anchor_end", len(value))
        # The owner allocates only tangent coordinates for explicitly inferred
        # stationary groups, never for observed XYZ anchors.
        self.anchor_controls = self.texture_start - problem.pose_size if movable_anchors else 0
        self.coupled_controls = self.pose_controls + self.anchor_controls
        self.texture_controls = len(value) - self.texture_start
        self.size = self.coupled_controls + self.texture_controls

    def expand(self, controls):
        controls = np.asarray(controls, dtype=float)
        if controls.shape != (self.size,) or not np.isfinite(controls).all():
            raise ValueError("expected finite episode controls")
        samples = (self.world.initial
                   + self.basis @ controls[:self.pose_controls].reshape(self.shape))
        tail = self.world.tail.copy()
        if self.anchor_controls:
            tail[:self.anchor_controls] += controls[self.pose_controls:self.coupled_controls]
        if self.texture_controls:
            tail[-self.texture_controls:] += controls[self.coupled_controls:]
        return self.world.expand(np.r_[samples.ravel(), tail])

    def restoration_columns(self):
        """Bounded first chart for coupled support, swing and seam restoration.

        Restrict controls, never rows. Pelvis, knee and shoe rotations remain
        independent on both sides, and each admitted derivative measures the
        entire residual including source, nonlocal and wrap dependencies.
        """
        problem = self.world.problem
        groups = [[1]]
        for name in ("pelvis", "left_knee", "right_knee", "left_foot", "right_foot"):
            if name in problem.rig.names:
                slot = self.world.columns.get(problem.rig.names.index(name))
                if slot is not None:
                    groups.append(list(range(slot.start, slot.stop)))
        groups.append([0, 2])
        # Interleave owners, endpoint windows and anchors rather than spending
        # an entire short wall budget on the root or on stationary points.
        phase_order = sorted(range(self.shape[0]), key=lambda phase: (
            self.identities[phase][2] != "seam",
            -abs(self.identities[phase][0] - self.identities[phase][1])))
        families = [[phase * problem.width + component
                     for phase in phase_order for component in group] for group in groups]
        families.append(list(range(self.pose_controls, self.coupled_controls)))
        from itertools import zip_longest

        return np.array([column for sweep in zip_longest(*families)
                         for column in sweep if column is not None], dtype=int)


def _validate_inferred_stationary_ankle_gauge(problem, payload, pins, hypothesis,
                                               *, support_evidence=None):
    """Validate a fit-only gauge against an existing stationary source-pose pin span."""
    if hypothesis is None:
        return None
    if (not isinstance(hypothesis, dict)
            or set(hypothesis) != {
                "provenance", "side", "startFrame", "endFrame", "targetMeters"}
            or hypothesis.get("provenance") != "inferred"):
        raise ValueError("ankle gauge must have explicitly inferred provenance")
    side = hypothesis.get("side")
    start, end = hypothesis.get("startFrame"), hypothesis.get("endFrame")
    target = np.asarray(hypothesis.get("targetMeters"), dtype=float)
    if (side not in ("left", "right") or type(start) is not int or type(end) is not int
            or start < 0 or end < start or end >= problem.count
            or target.shape != (3,) or not np.isfinite(target).all()):
        raise ValueError("invalid inferred stationary ankle gauge")
    joint = f"{side}_ankle"
    if joint not in problem.rig.names:
        raise ValueError("inferred stationary ankle gauge joint is unavailable")
    authority = ((payload.get("selectedPreviewSettings") or {}).get(
        "sourceFootSupportEvidence") or {})
    contacts = authority.get("contacts") or []
    matching = [contact for contact in contacts if isinstance(contact, dict)
                and contact.get("jointName") == joint
                and contact.get("contactMotion") == "stationary"
                and contact.get("anchorKind") == "ankle"
                and contact.get("source") == "source_pose_stationary_ankle_excluding_observed_airborne"
                and type(contact.get("startFrame")) is int
                and type(contact.get("endFrame")) is int
                and contact["startFrame"] <= start and end <= contact["endFrame"]]
    if not matching:
        raise ValueError("inferred ankle gauge must be within stationary source-pose pins")
    from exercise_motion_pkg.support_contacts import (
        ankle_contact_owns_observed_world_anchor, fit_frame_foot_patch_states_by_side,
        motion_support_contacts,
    )
    from exercise_motion_pkg.contact_exposures import contact_frame_bounds
    # Materialized fit evidence can be a lossy projection of source authority.
    # Check both independently: a fit-local summary must not erase a source
    # world-anchor or airborne owner and thereby turn it into an inferred gauge.
    evidence_sources = [authority]
    if isinstance(support_evidence, dict) and support_evidence is not authority:
        evidence_sources.append(support_evidence)
    for evidence in evidence_sources:
        for contact in motion_support_contacts(evidence):
            if (contact.get("jointName") != joint
                    or not ankle_contact_owns_observed_world_anchor(contact, evidence)):
                continue
            first, last = contact_frame_bounds(contact, problem.count)
            if first <= end and last >= start:
                raise ValueError("inferred ankle gauge overlaps an observed world anchor")
    if any(
        state == "airborne"
        for evidence in evidence_sources
        for state in fit_frame_foot_patch_states_by_side(evidence, problem.count).get(side, ())[start:end + 1]
    ):
        raise ValueError("inferred ankle gauge overlaps observed airborne evidence")
    indices = np.arange(start, end + 1)
    joint_index = problem.rig.names.index(joint)
    if not np.all(pins[indices, joint_index]):
        raise ValueError("inferred ankle gauge span is not wholly pinned")
    return {"provenance": "inferred", "side": side, "jointName": joint,
            "startFrame": start, "endFrame": end, "targetMeters": target.tolist(),
            "source": "fit_only_stationary_source_pose_gauge",
            "approval": "not_source_observation_or_admission"}


def _material_repair_reference(problem, payload, *, inferred_ankle_gauge=None,
                               return_gauge=False):
    """Prepare positional priors separately from native material ownership."""
    from exercise_motion_pkg.fitting.contacts.sole_support import materialize_stationary_sole_support
    from exercise_motion_pkg.support_contacts import stationary_contact_anchor_ids
    from exercise_motion_pkg.contact_tracks import suppress_native_foot_pins
    from exercise_motion_pkg.fitting.contacts.playback_measurements import _playback_loop_reference_tracks, rig_contact_targets
    from exercise_motion_pkg.fitting.contacts.observed_pins import observed_contact_pins

    names = problem.rig.names
    evidence = materialize_stationary_sole_support(payload)
    evidence.update(_nativeFootMaterialTracks=problem.tracks, _nativeFootScale=problem.scale,
                    nativeFootGeometry=problem.geometry)
    pins = observed_contact_pins(names, problem.count, evidence)
    if pins is None:
        raise ValueError("material repair positional prior unavailable")
    pins = suppress_native_foot_pins(pins, names, problem.tracks, support_evidence=evidence)
    gauge = _validate_inferred_stationary_ankle_gauge(
        problem, payload, pins, inferred_ankle_gauge, support_evidence=evidence)
    source = None
    if np.any(pins):
        authority = [frame.get("supportContactReferenceJoints", frame.get("controlledSourceJoints"))
                     for frame in payload["frames"]]
        if not all(joints is not None and all(name in joints for name in names)
                   for joints in authority):
            raise ValueError("material repair positional prior has no immutable reference")
        source = np.asarray([[joints[name] for name in names] for joints in authority], float)
    placement = payload.get("scenePlacement", {})
    floor = payload.get("renderFloorY")
    if source is not None and placement.get("version") == 1:
        rotation = Rotation.from_rotvec(placement["rotationVector"])
        origin = np.asarray(placement["originAfterRotation"])
        source = rotation.inv().apply((source + origin).reshape(-1, 3)).reshape(source.shape)
        floor = None if floor is None or placement.get("floorInferred") else floor + origin[1]
    anchors = np.zeros((problem.count, len(names), 3))
    if source is not None:
        anchors, _ = rig_contact_targets(
            source, names, pins, problem.rig.offsets, evidence=evidence, floor=floor,
            rest_pitches=payload.get("footRestPitchRadians"),
            native_tracks_in_fit_frame=(problem.tracks if placement.get("version") != 1 else None))
        if placement.get("version") == 1:
            anchors = rotation.apply(anchors.reshape(-1, 3)).reshape(source.shape) - origin
        if gauge is not None:
            joint = names.index(gauge["jointName"])
            anchors[gauge["startFrame"]:gauge["endFrame"] + 1, joint] = gauge["targetMeters"]
    ref = _playback_loop_reference_tracks(payload, names)
    loop_reference = (None if ref is None else
                      np.stack([np.asarray(ref[name])[:problem.count] for name in names], axis=1))
    result = (anchors, pins, stationary_contact_anchor_ids(evidence, names, problem.count),
              loop_reference)
    return (*result, gauge) if return_gauge else result


def _stationary_material_key_margins(candidate, names, stored, native):
    from exercise_motion_pkg.contact_interpolation import (
        native_material_key_sample_requirements, native_material_playback_residuals,
    )
    from exercise_motion_pkg.fit_projection import KEYFRAME_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.shoe_geometry import _sample_material_foot_geometry, foot_scale_from_pose

    tracks = native["contactFootTracks"]
    required = native_material_key_sample_requirements(tracks)["keyframeStationarySampleCount"]
    margins = np.full((len(stored), 2), KEYFRAME_CONTACT_LIMIT_METERS)
    if not required:
        return margins, ()
    cursors = np.arange(len(stored), dtype=float)
    geometry = _sample_material_foot_geometry(candidate, cursors, stored)
    rows = []
    _, metrics = native_material_playback_residuals(
        stored, names, native["offsets"], tracks, cursors,
        key_side_axes={side: data["lateral"] for side, data in geometry.items()},
        native_geometry=candidate.get("nativeFootGeometry"),
        foot_scale=foot_scale_from_pose(stored[0], names),
        return_metrics=True, sample_rows_out=rows)
    ownership = []
    for row in rows:
        if row["clock"] == "keyframe" and row["mode"] == "stationary":
            key, side = row["sampleIndex"], row["side"]
            ownership.append((key, side, row["anchorId"]))
            margins[key, ("left", "right").index(side)] -= np.linalg.norm(row["vector"])
    if not metrics["available"] or len(ownership) != required:
        raise ValueError("material feasibility missing stationary material key measurements")
    return margins, tuple(ownership)


def _inferred_line_support_margins(points, names, hypothesis, *, return_origin=False):
    """Diagnostic-only joint proxy against a caller-supplied inferred line."""
    if not isinstance(hypothesis, dict) or hypothesis.get("provenance") != "inferred":
        raise ValueError("support line must be explicitly inferred")
    name = hypothesis.get("jointName")
    if name not in names:
        raise ValueError("inferred support joint unavailable")
    origin = np.asarray(hypothesis.get("linePointMeters"), dtype=float)
    axis = np.asarray(hypothesis.get("lineDirection"), dtype=float)
    limit = float(hypothesis.get("maxDistanceMeters", float("nan")))
    translation_limit = float(hypothesis.get("maxTranslationMeters", 0.))
    if (origin.shape != (3,) or axis.shape != (3,) or not np.isfinite(origin).all()
            or not np.isfinite(axis).all() or np.linalg.norm(axis) < 1e-9
            or not np.isfinite(limit) or limit <= 0.
            or not np.isfinite(translation_limit) or translation_limit < 0.):
        raise ValueError("inferred support line geometry invalid")
    axis = axis / np.linalg.norm(axis)
    delta = points[:, names.index(name)] - origin
    perpendicular = delta - np.outer(delta @ axis, axis)
    shift = np.mean(perpendicular, axis=0)
    shift_norm = np.linalg.norm(shift)
    if shift_norm > translation_limit:
        shift *= translation_limit / shift_norm
    margins = (limit - np.linalg.norm(perpendicular - shift, axis=1))[:, None]
    return (margins, origin + shift) if return_origin else margins


def _inferred_foot_contact_margins(shoes, floor, cursors, hypothesis):
    """Diagnostic-only floor and no-slip constraints on explicit foot phases."""
    if not isinstance(hypothesis, dict) or hypothesis.get("provenance") != "inferred":
        raise ValueError("foot-contact phase must be explicitly inferred")
    sides = hypothesis.get("sides")
    if not isinstance(sides, dict) or not sides or set(sides) - {"left", "right"}:
        raise ValueError("inferred foot-contact sides invalid")
    cursors = np.asarray(cursors, dtype=float)
    result = np.ones((len(cursors), 2), dtype=float)
    for column, side in enumerate(("left", "right")):
        if side not in sides:
            continue
        spec = sides[side]
        try:
            start, end = map(float, spec["intervalFrames"])
            heel_target = np.asarray(spec["heelXZ"], dtype=float)
            toe_target = np.asarray(spec["toeXZ"], dtype=float)
            height_limit = float(spec["heightToleranceMeters"])
            slide_limit = float(spec["slideToleranceMeters"])
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise ValueError("inferred foot-contact phase invalid") from error
        if (not np.isfinite([start, end, height_limit, slide_limit]).all()
                or start < 0. or end < start or height_limit <= 0. or slide_limit <= 0.
                or heel_target.shape != (2,) or toe_target.shape != (2,)
                or not np.isfinite(heel_target).all() or not np.isfinite(toe_target).all()):
            raise ValueError("inferred foot-contact phase invalid")
        vertices = np.asarray(shoes[side], dtype=float)
        if vertices.ndim != 3 or vertices.shape[0] != len(cursors) or vertices.shape[1] < 23:
            raise ValueError("inferred foot-contact shoe geometry unavailable")
        heel = vertices[:, [5, 6]].mean(axis=1)
        toe = vertices[:, [21, 22]].mean(axis=1)
        height_error = np.maximum(abs(heel[:, 1] - floor), abs(toe[:, 1] - floor))
        slide_error = np.maximum(np.linalg.norm(heel[:, [0, 2]] - heel_target, axis=1),
                                 np.linalg.norm(toe[:, [0, 2]] - toe_target, axis=1))
        active = (cursors >= start) & (cursors <= end)
        result[active, column] = np.minimum(height_limit - height_error[active],
                                            slide_limit - slide_error[active])
    return result


def _material_repair_rows(problem, candidate, cursors, *, wrap, reference,
                          inferred_support=None, inferred_foot_contact=None):
    """Signed metric rows. Invalid IK geometry is useful only for proposing steps."""
    from exercise_motion_pkg.contact_interpolation import native_height_material_plane_residuals
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.anatomy_constraints import anatomical_structure_residuals, body_scale
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.fitting.contacts.reach_sampling import sample_contact_reach_margins
    from exercise_motion_pkg.rig_sampling import _native_sampling_rig
    from exercise_motion_pkg.contact_constraints import interpolated_contact_mask
    from exercise_motion_pkg.loop_seam import (
        MAX_STEP_EXCESS_BODY_RATIO, MAX_VELOCITY_MISMATCH_BODY_RATIO,
        SEAM_EVENT_CURVATURE_BODY_LIMIT, SEAM_EVENT_DISTAL_SUFFIXES,
        SEAM_EVENT_STEP_BODY_LIMIT, loop_motion_constraint_rows, root_relative_seam_errors,
        seam_errors,
    )

    native = _native_sampling_rig(candidate)
    tracks = native["contactFootTracks"]
    reach = {}
    points, axes, domain = _sample_playback_domain(
        native, cursors, cyclic=wrap, contact_reach_out=reach)
    # Use the same immutable anatomical authority and interpolation as the
    # playback validator; a contact improvement must not create new folds.
    from exercise_motion_pkg.fitting.anatomy.playback_references import playback_reference_samples
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int)
    last = last % problem.count if wrap else np.minimum(last, problem.count - 1)
    alpha = cursors - first
    context = problem.admission_context
    anatomy_reference = (context["anatomyReference"] if context is not None
                         else problem.reference)
    _, anatomy_source = playback_reference_samples(
        anatomy_reference, first, last, alpha, problem.rig.names)
    anatomy, _ = anatomical_structure_residuals(
        points, problem.rig.names, reference=anatomy_source, signed=True)
    if reach:
        margins, coverage = reach["margins"], reach["active"]
    else:
        margins, coverage = sample_contact_reach_margins(native, cursors, wrap=wrap)
    names = problem.rig.names
    limit = PLAYBACK_FLOOR_LIMIT_METERS
    shoes = []
    shoe_vertices_by_side = {}
    for side in ("left", "right"):
        ankle, foot = (names.index(f"{side}_{part}") for part in ("ankle", "foot"))
        vertices = shoe_vertices(
            points[:, ankle], points[:, foot], axes[side], None, problem.scale,
            native_geometry=problem.geometry["sides"][side])
        shoes.append(vertices[..., 1].min(axis=1) - problem.floor + limit)
        shoe_vertices_by_side[side] = vertices
    plane, evidence = native_height_material_plane_residuals(
        points, names, tracks, cursors, side_axes=axes,
        native_geometry=problem.geometry, foot_scale=problem.scale,
        wrap=wrap, return_metrics=True)
    stored = np.asarray([[frame["joints"][name] for name in names]
                         for frame in candidate["frames"]])
    stationary, stationary_ownership = _stationary_material_key_margins(
        candidate, names, stored, native)
    anchors, pins, anchor_ids, loop_reference = reference
    first, last = np.floor(cursors).astype(int), np.ceil(cursors).astype(int) % problem.count
    active = interpolated_contact_mask(pins, first, last, anchor_ids)
    prior = PLAYBACK_CONTACT_LIMIT_METERS - np.linalg.norm(points - anchors[first], axis=-1)
    seam = np.empty((0, len(names)))
    motion = np.empty((problem.count, 0))
    if wrap:
        scale = body_scale(points, names)
        _, excess, velocity = seam_errors(stored)
        step, _, curve = root_relative_seam_errors(stored, problem.rig.root)
        distal = np.array([name.endswith(SEAM_EVENT_DISTAL_SUFFIXES) for name in names])
        distal_margin = np.maximum(
            SEAM_EVENT_STEP_BODY_LIMIT * scale - np.linalg.norm(step, axis=-1),
            SEAM_EVENT_CURVATURE_BODY_LIMIT * scale - np.linalg.norm(curve, axis=-1).max(axis=0))
        seam = np.stack((
            MAX_STEP_EXCESS_BODY_RATIO * scale - excess,
            MAX_VELOCITY_MISMATCH_BODY_RATIO * scale / problem.fps
            - np.linalg.norm(velocity, axis=-1).max(axis=0),
            np.where(distal, distal_margin, limit),
        ))
        motion, _ = loop_motion_constraint_rows(
            stored, names, loop_reference, fps=problem.fps, scale=scale)
        motion *= scale  # Detector reports body ratios, not meters.
    result = {
        "anatomy": 1e-6 - anatomy,
        "reach": np.where(coverage[..., None], margins, limit).reshape(len(cursors), -1),
        "domain": domain[:, None],
        "floor": np.column_stack(shoes),
        "plane": limit - np.linalg.norm(plane.reshape(len(cursors), -1, 3), axis=-1),
        "prior": np.where(active, prior, limit),
        "stationaryMaterialKeys": stationary,
        "motion": motion,
        "seam": seam,
    }
    evidence = {**evidence, "stationaryKeyOwnership": stationary_ownership}
    if inferred_support is not None:
        result["inferredSupportLine"], resolved_origin = _inferred_line_support_margins(
            points, names, inferred_support, return_origin=True)
        evidence["inferredSupportLinePointMeters"] = resolved_origin.tolist()
    if inferred_foot_contact is not None:
        result["inferredFootContact"] = _inferred_foot_contact_margins(
            shoe_vertices_by_side, problem.floor, cursors, inferred_foot_contact)
    return result, coverage, evidence


def _material_hermite_windows(cursors, count, *, cyclic):
    """Group overlapping source-key stencils, including across the loop seam."""
    windows = []
    for interval in np.unique(np.floor(cursors).astype(int)):
        keys = interval + np.arange(-1, 3)
        window = set(keys % count if cyclic else keys.clip(0, count - 1))
        disjoint = []
        for existing in windows:
            if window.intersection(existing):
                window.update(existing)
            else:
                disjoint.append(existing)
        windows = [*disjoint, window]
    return windows


def _material_side_windows(problem, cursors, rows):
    """Rank unmerged Hermite stencils by the worst failing side-owned sample."""
    cursors = np.asarray(cursors)
    reach = rows["reach"].reshape(len(cursors), 2, 2).min(axis=2)
    invalid = rows["domain"][:, :1] < 0.
    margins = np.where(invalid, reach, np.minimum(reach, rows["floor"]))
    if "inferredFootContact" in rows:
        margins = np.minimum(margins, rows["inferredFootContact"])
    windows = []
    for flat in np.argsort(margins.ravel(), kind="stable"):
        sample, side = divmod(int(flat), 2)
        if margins[sample, side] >= 0.:
            break
        interval = int(np.floor(cursors[sample]))
        if any(owner == side and interval in keys for owner, keys in windows):
            continue
        keys, = _material_hermite_windows(
            cursors[sample:sample + 1], problem.count, cyclic=problem.cyclic)
        windows.append((side, keys))
    return windows


def _material_repair_controls(problem, cursors, rows):
    """Choose Hermite-neighbor windows and the chains that can move failing rows."""
    names = problem.rig.names
    cursors = np.asarray(cursors, dtype=float)
    bad = np.zeros(len(cursors), dtype=bool)
    for label in ("reach", "domain", "floor", "plane", "anatomy", "inferredSupportLine",
                  "inferredFootContact"):
        if label not in rows:
            continue
        bad |= np.any(rows[label] < 0., axis=1)
    prior = rows.get("prior", np.empty((len(cursors), 0)))
    motion = rows.get("motion", np.empty((problem.count, 0)))
    motion_keys = np.flatnonzero(np.any(motion < 0., axis=1))
    stationary = rows.get("stationaryMaterialKeys", np.empty((problem.count, 0)))
    failing_keys = np.flatnonzero(np.any(stationary < 0., axis=1))
    # Detector rows live at the third sample of a four-sample stencil.
    # Add its participating intervals before including their Hermite neighbors.
    intervals = np.r_[np.floor(cursors[bad | np.any(prior < 0., axis=1)]).astype(int),
                      failing_keys,
                      (motion_keys[:, None] + np.arange(-2, 1)).ravel()]
    windows = _material_hermite_windows(intervals, problem.count, cyclic=problem.cyclic)
    keys = set().union(*windows)
    seam_joints = np.flatnonzero(np.any(rows["seam"] <= 0., axis=0))
    if len(seam_joints):
        keys.update((0, 1, problem.count - 2, problem.count - 1))
    if not len(keys):
        return None
    # Controls are exported on the source-key clock. Inactive stored keys
    # stay fixed; production interpolation and protection checks still run
    # across the entire clock, not only inside these stencils.
    knots = np.arange(problem.count)
    active = np.isin(knots, sorted(keys))
    joints = {problem.rig.root}
    for side in ("left", "right"):
        if np.any(bad) or len(failing_keys):
            joints.update(names.index(f"{side}_{part}")
                          for part in ("hip", "knee", "ankle", "foot"))
    prior_joints = np.flatnonzero(np.any(prior < 0., axis=0))
    # Motion rows are bilateral and use the owning detector's named tracks.
    # Include the whole active chart if any such temporal row fails.
    if (np.any(motion < 0.) or np.any(rows.get("anatomy", np.empty(0)) < 0.)
            or np.any(rows.get("inferredSupportLine", np.empty(0)) < 0.)):
        joints.update(problem.rig.active)
    for joint in np.r_[seam_joints, prior_joints]:
        while joint >= 0:
            joints.add(joint)
            joint = problem.rig.parents[joint]
    return knots, active, joints


def _material_family_scales(initial, families):
    initial = np.asarray(initial, dtype=float)
    worst = max(float(np.max(-initial, initial=0.)), 1e-6)
    return [max(float(np.max(-initial[group], initial=0.)), 1e-6)
            if np.any(initial[group] < 0.) else worst for group in families]


def _material_family_progress(current, trial, families, *, initial=None):
    """Rank exploration by each family's worst normalized violation.

    This is an exploration merit only.  It deliberately does not define
    feasibility: callers must still run their unchanged final admission gates.
    """
    before = np.minimum(np.asarray(current, float), 0.)
    after = np.minimum(np.asarray(trial, float), 0.)
    if not np.isfinite(before).all() or not np.isfinite(after).all():
        return "nonfinite"
    scales = _material_family_scales(current if initial is None else initial, families)
    old_family = [max(0., -float(np.min(before[group]))) / scale
                  for group, scale in zip(families, scales)]
    new_family = [max(0., -float(np.min(after[group]))) / scale
                  for group, scale in zip(families, scales)]
    old_merit, new_merit = max(old_family), max(new_family)
    tolerance = 32 * np.finfo(float).eps * max(1., old_merit)
    if (new_merit > old_merit + tolerance
            or (new_merit >= old_merit - tolerance
                and sum(new_family) >= sum(old_family) - tolerance)):
        return "no_family_progress"
    return None


def _material_final_feasible(margins):
    """Unchanged zero-violation admission boundary; exploration never alters it."""
    margins = np.asarray(margins, float)
    return bool(margins.size and np.isfinite(margins).all()
                and np.all(margins >= 0.))


def _material_family_step(current, jacobian, families, initial, directions, value, deadline):
    from scipy.optimize import linprog

    width = jacobian.shape[1]
    scales = _material_family_scales(initial, families)
    family_matrix = np.zeros((len(current), len(families)))
    current_worst = 0.
    for column, (group, scale) in enumerate(zip(families, scales)):
        family_matrix[group, column] = scale
        current_worst = max(current_worst, max(0., -float(np.min(current[group]))) / scale)
    radius = .25
    # Bound the continuation step in the reduced chart, not individual margin
    # changes. Per-row linearized guards reproduce the original trap: they
    # prevent crossing a currently passing row even when the coupled endpoint
    # is feasible. The exact replay merit below decides whether a trial helps.
    limits = np.r_[np.minimum(radius, 1. - value),
                   np.minimum(radius, 1. + value)]
    if monotonic() >= deadline:
        return None
    # Improve all family deficits without increasing the worst normalized one.
    # Individual slacks let the solve progress when an unchanged family sets
    # the current worst bound.
    objective = np.r_[np.zeros(width), np.ones(len(families))]
    fit = linprog(
        objective,
        A_ub=np.vstack((np.c_[directions, np.zeros((len(directions), len(families)))],
                        np.c_[-directions, np.zeros((len(directions), len(families)))],
                        np.c_[-jacobian, -family_matrix])),
        b_ub=np.r_[limits, current],
        bounds=[(None, None)] * width + [(0., current_worst)] * len(families),
        method="highs", options={"time_limit": max(0., deadline - monotonic())})
    return directions @ fit.x[:width] if fit.success else None


def _material_subspace_restore(margins, bounds, selected, *, deadline, max_iterations,
                               local_windows=None, side_modes=()):
    """Linearize exact replay in small rotating subspaces, never assume row locality."""
    rng = np.random.default_rng(0)
    started = monotonic()
    value = np.zeros(len(bounds))
    calls = probes = steps = 0
    replay_seconds = jacobian_seconds = 0.
    rejected = {}
    layout = None

    def flatten(measured):
        nonlocal layout
        signature = tuple((name, rows.shape) for name, rows in measured.items())
        if layout is None:
            layout = signature
        if signature != layout:
            raise ValueError("material repair changed family row layout")
        flat = np.concatenate([rows.ravel() for rows in measured.values()])
        if not np.isfinite(flat).all():
            raise ValueError("nonfinite material repair margin")
        return flat

    def residual(normalized):
        nonlocal calls, replay_seconds
        start = monotonic()
        measured = margins(normalized * bounds)
        replay_seconds += monotonic() - start
        calls += 1
        return flatten(measured)

    if started >= deadline:
        return value, {"stopReason": "deadline", "acceptedSteps": 0}
    current = initial = residual(value)
    offsets = np.cumsum([0, *(int(np.prod(shape)) for _, shape in layout)])
    families = [slice(a, b) for a, b in zip(offsets, offsets[1:]) if b > a]
    keys, columns = np.nonzero(selected)
    stop = "iteration_budget"
    # Test coherent root placement before local finite-difference windows.
    # A full-clip gauge error can require moving both supports together; a
    # local-only direction may cross a passing row at every window boundary.
    if current.min() < 0.:
        active_families = [group for group in families if initial[group].min() < 0.]
        def worst_score(rows):
            return sum(min(0., rows[group].min()) / initial[group].min()
                       for group in active_families)
        best, best_score = None, worst_score(current)
        for axis in (1, 0, 2):
            mask = columns == axis
            if not mask.any():
                continue
            for sign in (1., -1.):
                for fraction in (.25, .5, .75, 1.):
                    if monotonic() >= deadline:
                        break
                    trial = np.clip(value + sign * fraction * mask, -1., 1.)
                    proposed = residual(trial)
                    if _material_family_progress(current, proposed, families, initial=initial) is not None:
                        continue
                    score = worst_score(proposed)
                    if score < best_score - 1e-12:
                        best, best_score = (trial, proposed), score
        if best is not None:
            value, current = best
            steps += 1
    for iteration in range(max_iterations):
        if current.min() >= 0.:
            stop = "no_diagnostic_deficit"
            break
        # Reserve full trials, not just derivative probes. Check the deadline
        # between replays; a single exact replay cannot be interrupted here.
        cost = replay_seconds / calls
        width = min(16, len(bounds), int((deadline - monotonic()) / max(cost, 1e-6)) - 3)
        if width < 1:
            stop = "insufficient_replay_budget"
            break
        jacobian_started = monotonic()
        directions = rng.choice((-1., 1.), size=(len(bounds), width))
        if side_modes:
            for index in range(width):
                mode = (iteration * width + index) % len(side_modes)
                directions[:, index] = side_modes[mode]
        elif local_windows:
            # Round-robin stencil modes spend early probes on root leverage
            # for each interval rather than translating all bad phases together.
            modes = [(window, axis) for window in local_windows
                     for axis in (1, None, 0, 2)]
            for index in range(width):
                mode = iteration * width + index
                window, axis = modes[mode % len(modes)]
                directions[:, index] *= np.isin(keys, sorted(window))
                if axis is not None and mode < len(modes):
                    directions[:, index] = (directions[:, index] != 0.) & (columns == axis)
        else:
            for axis in range(min(3, width)):
                directions[:, axis] = columns == axis
        # Reflect finite differences inward for controls near their bounds.
        epsilon = 1e-4
        proposed = value[:, None] + epsilon*directions
        directions *= np.where(abs(proposed) > 1., -epsilon, epsilon)
        derivatives = []
        for direction in directions.T:
            if monotonic() + 2*cost >= deadline:
                break
            derivatives.append((residual(value + direction) - current) / epsilon)
            probes += 1
        jacobian_seconds += monotonic() - jacobian_started
        if not derivatives:
            stop = "insufficient_replay_budget"
            break
        jacobian = np.column_stack(derivatives)
        step = _material_family_step(
            current, jacobian, families, initial,
            directions[:, :len(derivatives)] / epsilon, value, deadline)
        if step is None or not np.any(step):
            rejected["no_linear_step"] = rejected.get("no_linear_step", 0) + 1
            continue
        # Exact playback is nonlinear; a step safe in the linear model can
        # cross a passing boundary even at one quarter of its proposed size.
        for fraction in (1., .5, .25, .125, .0625, .03125, .015625):
            if monotonic() + cost >= deadline:
                break
            trial = np.clip(value + fraction*step, -1., 1.)
            proposed = residual(trial)
            reason = _material_family_progress(current, proposed, families, initial=initial)
            if reason is None:
                value, current = trial, proposed
                steps += 1
                break
            rejected[reason] = rejected.get(reason, 0) + 1
    return value * bounds, {
        "stopReason": stop, "infeasibilityProven": False, "acceptedSteps": steps,
        "constraintEvaluations": calls, "constraintEvaluationSeconds": replay_seconds,
        "jacobianProbes": probes, "jacobianSeconds": jacobian_seconds,
        "restorationSeconds": monotonic() - started,
        "rejectedTrials": rejected,
        "initialDeficitSquared": float(np.sum(np.minimum(initial, 0.)**2)),
        "bestEvaluatedDeficitSquared": float(np.sum(np.minimum(current, 0.)**2)),
        "minimumScaledMargin": float(min(0., current.min())),
    }


def _stored_material_pose(payload, names):
    return np.asarray([[frame["joints"][name] for name in names]
                       for frame in payload["frames"]], dtype=float)


def _material_excursion_margins(reference, pose, limit):
    # Compare on the fixed clock: changing phase cannot be hidden by
    # realignment or by keeping the same global range.
    return {
        "sameClockPose": limit - abs(pose - reference),
        "axisExcursion": limit - abs(np.ptp(pose, axis=0) - np.ptp(reference, axis=0)),
    }


def _material_solver_layout(selected, *, inferred_gauge):
    keys, columns = np.nonzero(selected)
    if not inferred_gauge:
        return selected, keys, columns
    gauge_row = np.zeros((1, selected.shape[1]), dtype=bool)
    gauge_row[0, :3] = True
    return (np.vstack((selected, gauge_row)), np.r_[keys, np.full(3, -1)],
            np.r_[columns, np.arange(3)])


def _material_seam_modes(keys, columns, knots, material_joints, seam):
    if not seam.size or not np.any(seam < 0.):
        return []
    modes = []
    for joint in np.argsort(np.min(seam, axis=0)):
        if np.min(seam[:, joint]) >= 0. or joint not in material_joints:
            continue
        slot = material_joints.index(joint)
        for key in dict.fromkeys((0, len(knots) - 1, 1, len(knots) - 2)):
            for axis in range(3):
                mask = (keys == key) & (columns == 3 + 3 * slot + axis)
                if mask.any():
                    modes.append(mask)
    return modes


def _material_serialize_diagnostic_gauge(candidate, gauge, target):
    """Bind playback to a validated fit-only anchor without changing source evidence."""
    result = deepcopy(candidate)
    target = np.asarray(target, dtype=float)
    if target.shape != (3,) or not np.isfinite(target).all():
        raise ValueError("diagnostic gauge target is malformed")
    names = result.get("jointNames") or []
    frames = result.get("frames") or []
    joint = gauge["jointName"]
    if joint not in names or not 0 <= gauge["startFrame"] <= gauge["endFrame"] < len(frames):
        raise ValueError("diagnostic gauge does not match candidate clock")
    for frame in frames[gauge["startFrame"]:gauge["endFrame"] + 1]:
        reference = frame.get("supportContactReferenceJoints")
        if not isinstance(reference, dict) or any(name not in reference for name in names):
            raise ValueError("diagnostic gauge requires complete serialized fit targets")
        reference[joint] = target.tolist()
    return result


def restore_material_feasibility(comparison, *, deadline, max_evaluations=12,
                                 subdivisions=4, trust_reference=None,
                                 max_pose_change_meters=None, additional_cursors=None,
                                 inferred_support=None, inferred_foot_contact=None,
                                 inferred_ankle_gauge=None):
    """Return a detached diagnostic proposal, never a production admission.

    The retained projection branch and declared coverage are immutable. Dense
    production validation and the independent source comparison remain owners
    of admission; even a successful numerical solve cannot override them.
    """
    from exercise_motion_pkg.fitting.anatomy.heel_geometry import _ROOT_LIMIT_METERS
    from exercise_motion_pkg.fitting.contacts.playback_measurements import measure_rig_playback as validate_rig_playback

    pose_limit = (DEFAULT_MATERIAL_REPAIR_POSE_TRUST_METERS if max_pose_change_meters is None
                  else float(max_pose_change_meters))
    if not np.isfinite(pose_limit) or pose_limit <= 0.:
        raise ValueError("material repair pose trust limit must be finite and positive")

    problem = comparison.problem
    span = problem.count if problem.cyclic else problem.count - 1
    cursors = np.arange(span * subdivisions + int(not problem.cyclic)) / subdivisions
    extra = np.empty(0, dtype=float)
    if additional_cursors is not None:
        extra = np.asarray(additional_cursors, dtype=float)
        if (extra.ndim != 1 or not np.isfinite(extra).all() or np.any(extra < 0.)
                or np.any(extra >= span if problem.cyclic else extra > span)):
            raise ValueError("material repair additional cursors outside playback clock")
        cursors = np.unique(np.r_[cursors, extra])
    initial = comparison.payload
    names = problem.rig.names
    stored_reference = _stored_material_pose(initial, names)
    if trust_reference is not None:
        reference_frames = trust_reference.get("frames") or []
        current_frames = initial.get("frames") or []
        def selected_video(payload):
            return ((payload.get("sourcePoseCameraReference") or {})
                    .get("sourceTimelineMapping") or {}).get("selectedSegmentSha256")
        video_identity = selected_video(initial)
        if (trust_reference.get("jointNames") != initial.get("jointNames")
                or not video_identity or selected_video(trust_reference) != video_identity
                or len(reference_frames) != len(current_frames)
                or any((a.get("sourceFrameIndex"), a.get("sourceTimeSec"), a.get("timeSec"))
                       != (b.get("sourceFrameIndex"), b.get("sourceTimeSec"), b.get("timeSec"))
                       for a, b in zip(reference_frames, current_frames))):
            raise ValueError("material repair trust reference clock or joint identity mismatch")
        stored_reference = _stored_material_pose(trust_reference, names)
    started = monotonic()
    reference_data = _material_repair_reference(
        problem, initial, inferred_ankle_gauge=inferred_ankle_gauge, return_gauge=True)
    anchors, pins, anchor_ids, loop_reference, gauge = reference_data
    reference = (anchors, pins, anchor_ids, loop_reference)
    rows, coverage, plane = _material_repair_rows(
        problem, initial, cursors, wrap=problem.cyclic, reference=reference,
        inferred_support=inferred_support, inferred_foot_contact=inferred_foot_contact)
    selection_started = monotonic()
    selection = _material_repair_controls(problem, cursors, rows)

    def summary(measured):
        return {key: {"negative": int(np.count_nonzero(value < 0.)),
                      "minimum": float(value.min()) if value.size else None}
                for key, value in measured.items()}

    report = {"admitted": False, "before": summary(rows),
              "poseTrustLimitMeters": pose_limit,
              "additionalPlaybackCursors": extra.tolist(),
              "inferredSupportHypothesis": deepcopy(inferred_support),
              "inferredFootContactHypothesis": deepcopy(inferred_foot_contact),
              "inferredAnkleGaugeHypothesis": deepcopy(gauge),
              "inferredAnkleGaugeProvenance": (
                  None if gauge is None else gauge["provenance"]),
              "inferredAnkleGaugeSource": (
                  None if gauge is None else gauge["source"]),
              "inferredAnkleGaugeApproval": (
                  None if gauge is None else gauge["approval"]),
              "proposalApproval": "diagnostic_only_not_source_observation_or_admission",
              "initialInferredSupportLinePointMeters": plane.get("inferredSupportLinePointMeters"),
              "controlSelectionSeconds": monotonic() - selection_started,
              "initialReplaySeconds": selection_started - started,
              "coarsePlaneCoverage": plane["sampleCount"],
              "stationaryMaterialKeyCoverage": len(plane["stationaryKeyOwnership"]),
              "coarseReachCoverage": coverage.sum(axis=0).tolist()}
    candidate = initial
    if selection is not None:
        knots, active, joints = selection
        phase = problem.material_phase(comparison, knots, whole_body=True)
        columns = np.repeat([True, *(joint in joints for joint in phase.material_joints),
                             *([False, False] if phase.shared else [])], 3)
        selected = active[:, None] & columns
        bounds = np.broadcast_to(np.r_[np.full(3, _ROOT_LIMIT_METERS),
                                       np.full(phase.width - 3, .25)], selected.shape)[selected]
        trajectory_control_count = len(bounds)
        gauge_bounds = np.full(3, pose_limit) if gauge is not None else np.empty(0)
        bounds = np.r_[bounds, gauge_bounds]

        def materialize(reduced, *, detached):
            controls = phase.initial.copy()
            controls[selected] = reduced[:trajectory_control_count]
            return phase._materialize(controls, detached=detached)

        def margins(reduced):
            probe = materialize(reduced, detached=False)
            replay_reference = reference
            if gauge is not None:
                replay_anchors = anchors.copy()
                joint = names.index(gauge["jointName"])
                target = np.asarray(gauge["targetMeters"]) + reduced[trajectory_control_count:]
                replay_anchors[gauge["startFrame"]:gauge["endFrame"] + 1, joint] = target
                replay_reference = (replay_anchors, pins, anchor_ids, loop_reference)
            measured, active_reach, evidence = _material_repair_rows(
                problem, probe, cursors, wrap=problem.cyclic, reference=replay_reference,
                inferred_support=inferred_support, inferred_foot_contact=inferred_foot_contact)
            if not np.array_equal(active_reach, coverage):
                raise ValueError("material feasibility changed reach row ownership")
            if evidence["stationaryKeyOwnership"] != plane["stationaryKeyOwnership"]:
                raise ValueError("material feasibility changed stationary key row ownership")
            # Conservative diagnostic trust envelope, not a source-admission
            # tolerance. Bind it to the retained pose, not the last iterate.
            return {**measured, **_material_excursion_margins(
                stored_reference, _stored_material_pose(probe, names),
                pose_limit)}

        side_windows = _material_side_windows(problem, cursors, rows)
        solver_selected, control_keys, control_columns = _material_solver_layout(
            selected, inferred_gauge=gauge is not None)
        side_modes = []
        # Interleave shared-root and leg modes so a long failure interval
        # cannot spend the entire bounded replay budget on root probes.
        for side_index, keys in side_windows:
            for axis in (1, None, 0, 2):
                side = ("left", "right")[side_index]
                local = np.isin(control_keys, sorted(keys))
                if axis is None:
                    leg = np.repeat([False, *(names[joint].startswith(f"{side}_")
                                    for joint in phase.material_joints),
                                    *([False, False] if phase.shared else [])], 3)
                    if gauge is not None:
                        leg = np.r_[leg, np.zeros(3, dtype=bool)]
                    for rotation_axis in range(3):
                        mask = local & leg[control_columns] & (control_columns % 3 == rotation_axis)
                        if mask.any():
                            side_modes.append(mask)
                else:
                    mask = local & (control_columns == axis)
                    if mask.any() and not any(np.array_equal(mask, m) for m in side_modes):
                        side_modes.append(mask)
        # If anatomy fails, give its owning articulated joints independent
        # probes; leg-only modes cannot repair a folded torso.
        if (np.any(rows.get("anatomy", np.empty(0)) < 0.)
                or np.any(rows.get("inferredSupportLine", np.empty(0)) < 0.)):
            anatomy_modes = []
            for joint_index, joint in enumerate(phase.material_joints):
                if names[joint].startswith(("left_knee", "right_knee",
                                            "left_ankle", "right_ankle",
                                            "left_foot", "right_foot")):
                    continue
                for axis in range(3):
                    mask = control_columns == 3 + 3 * joint_index + axis
                    if mask.any():
                        anatomy_modes.append(mask)
            # Do not let a long series of foot windows consume the probe
            # budget before the first torso direction is measured.
            side_modes = [mode for pair in zip_longest(side_modes, anatomy_modes)
                          for mode in pair if mode is not None]
        # A phase-specific sole defect needs independent shoe and leg
        # directions; rotating an entire leg as one mode cannot flatten a toe.
        foot_rows = rows.get("inferredFootContact")
        if foot_rows is not None:
            foot_modes = []
            for side_index, side in enumerate(("left", "right")):
                if not np.any(foot_rows[:, side_index] < 0.):
                    continue
                for part in ("foot", "ankle", "knee", "hip"):
                    joint = names.index(f"{side}_{part}")
                    if joint not in phase.material_joints:
                        continue
                    slot = phase.material_joints.index(joint)
                    for axis in range(3):
                        mask = control_columns == 3 + 3 * slot + axis
                        if mask.any():
                            foot_modes.append(mask)
            side_modes = [mode for pair in zip_longest(foot_modes, side_modes)
                          for mode in pair if mode is not None]
        # Whole-clip placement errors cannot be corrected by isolated foot
        # windows without temporarily breaking their neighboring samples.
        global_modes = [control_columns == axis for axis in (1, 0, 2)
                        if np.any(control_columns == axis)]
        side_modes = [mode for pair in zip_longest(global_modes, side_modes)
                      for mode in pair if mode is not None]
        if gauge is not None:
            gauge_modes = [np.arange(len(bounds)) == trajectory_control_count + axis
                           for axis in range(3)]
            side_modes = [mode for pair in zip_longest(gauge_modes, side_modes)
                          for mode in pair if mode is not None]
        seam_modes = _material_seam_modes(
            control_keys, control_columns, knots, phase.material_joints, rows["seam"])
        side_modes = [mode for pair in zip_longest(seam_modes, side_modes)
                      for mode in pair if mode is not None]
        best, solve = _material_subspace_restore(
            margins, bounds, solver_selected, deadline=started + (deadline - started) * .65,
            max_iterations=max_evaluations,
            side_modes=side_modes,
            local_windows=_material_hermite_windows(
                cursors[rows["domain"][:, 0] < 0.], problem.count, cyclic=problem.cyclic)
            or _material_hermite_windows(knots[active], problem.count, cyclic=problem.cyclic))
        if solve["acceptedSteps"]:
            candidate = materialize(best, detached=True)
        report.update(solver=solve, selectedControls=len(bounds),
                      sideWindows=[{"side": ("left", "right")[side], "keys": list(map(int, sorted(keys)))}
                                   for side, keys in side_windows],
                      selectedKnots=knots[active].tolist(),
                      selectedJoints=[problem.rig.names[j] for j in sorted(joints)])
        if gauge is not None:
            report["solvedInferredAnkleGaugeTargetMeters"] = (
                np.asarray(gauge["targetMeters"]) + best[trajectory_control_count:]).tolist()

    grids = [("open", False, 64, 0.)]
    if problem.cyclic:
        grids.extend((("wrapped", True, 64, 0.), ("shifted", True, 127, .5)))
    if gauge is not None and selection is not None:
        candidate = _material_serialize_diagnostic_gauge(
            candidate, gauge, np.asarray(gauge["targetMeters"]) + best[trajectory_control_count:])
        report["diagnosticPlaybackGaugeBinding"] = "serialized_fit_reference_not_source_observation"
    candidate = json.loads(json.dumps(candidate, allow_nan=False))
    report["verification"] = {}
    for label, wrap, dense, offset in grids:
        if monotonic() >= deadline:
            break
        trial = {**candidate, "loop": {**(candidate.get("loop") or {}), "enabled": wrap}}
        measured = validate_rig_playback(trial, subdivisions=dense, sample_offset=offset)
        report["verification"][label] = measured
    final_reference = reference
    if gauge is not None and selection is not None:
        final_anchors = anchors.copy()
        joint = names.index(gauge["jointName"])
        solved_target = np.asarray(gauge["targetMeters"]) + best[trajectory_control_count:]
        final_anchors[gauge["startFrame"]:gauge["endFrame"] + 1, joint] = solved_target
        final_reference = (final_anchors, pins, anchor_ids, loop_reference)
        report["solvedInferredAnkleGaugeTargetMeters"] = solved_target.tolist()
    final_rows, _, final_evidence = _material_repair_rows(
        problem, candidate, cursors, wrap=problem.cyclic, reference=final_reference,
        inferred_support=inferred_support, inferred_foot_contact=inferred_foot_contact)
    report["after"] = summary(final_rows)
    report["finalInferredSupportLinePointMeters"] = final_evidence.get("inferredSupportLinePointMeters")
    poses = [stored_reference, _stored_material_pose(candidate, names)]
    ranges = [np.ptp(pose, axis=0) for pose in poses]
    peak_after = np.argmax(poses[1], axis=0)
    peak_before = np.argmax(poses[0], axis=0)
    report["storedMotionChange"] = {
        "maximumJointAxisRangeChangeMeters": float(np.max(abs(ranges[1] - ranges[0]))),
        "maximumSameClockJointAxisChangeMeters": float(np.max(abs(poses[1] - poses[0]))),
        "maximumJointAxisPeakKeyShift": int(np.max(abs(peak_after - peak_before))),
    }
    return deepcopy(candidate), report


def restore_episode_reach(comparison, initial, *, deadline, max_evaluations=192):
    """Propose a phase-local coupled seed; only exact dense reach can retain it.

    Unreachable playback cannot author source, collision or temporal rows.
    This stage measures reach only and does not issue a fit/admission receipt.
    """
    from exercise_motion_pkg.fitting.anatomy.heel_geometry import _ROOT_LIMIT_METERS
    from exercise_motion_pkg.rig_sampling import _native_sampling_rig
    from exercise_motion_pkg.fitting.contacts.reach_sampling import sample_contact_reach_margins

    problem = comparison.problem
    initial = np.asarray(initial, dtype=float)
    span = problem.count if problem.cyclic else problem.count - 1

    def clock(subdivisions, offset):
        end = span * subdivisions
        indices = np.arange(end + int(not problem.cyclic and offset == 0.))
        return (indices + offset) / subdivisions

    def margins(native, grid):
        measured, coverage = sample_contact_reach_margins(native, grid, wrap=problem.cyclic)
        if not np.isfinite(measured).all():
            raise ValueError("nonfinite reach measurement")
        return measured, coverage

    def materialized(value):
        return _native_sampling_rig(comparison._pose_overlay(value, problem.coordinates(value)))

    grids = (clock(64, 0.), clock(127, .5))
    start = monotonic()
    seed_native = materialized(initial)
    seed = [margins(seed_native, grid) for grid in grids]
    replay_seconds = monotonic() - start
    proposal_deadline = deadline - 2. * replay_seconds
    report = {"applied": False, "admitted": False, "solverCalled": False}
    report["negativeRowsBefore"] = [int(np.count_nonzero(m < 0.)) for m, _ in seed]
    if not any(report["negativeRowsBefore"]):
        return initial, {**report, "reason": "reach_already_feasible"}

    def exact_trial(value, label, fraction):
        if monotonic() + replay_seconds >= deadline:
            report["exactReplayBudgetExhausted"] = True
            return False
        native = materialized(value)
        trial = [margins(native, grid) for grid in grids]
        failures = [int(np.count_nonzero(m < 0.)) for m, _ in trial]
        regressions = [
            int(np.count_nonzero((old >= 0.) & (new < 0.)))
            for (old, _), (new, _) in zip(seed, trial, strict=True)]
        coverage_unchanged = all(
            np.array_equal(active, old_active)
            for (_, old_active), (_, active) in zip(seed, trial, strict=True))
        report.setdefault("exactTrials", []).append(dict(
            proposal=label, fraction=fraction, negativeRows=failures,
            reopenedRows=regressions, coverageUnchanged=coverage_unchanged,
            minimumReachMeters=[float(m.min()) for m, _ in trial]))
        return (monotonic() < deadline and coverage_unchanged
                and not any(regressions) and not any(failures))

    # A smooth descent is cheap to try when the dense reach deficit is due to
    # an overly high hip trajectory. Its sign and amplitude are only a proposal:
    # replay both reach limits on both clocks before handing it to the full fit.
    from scipy.ndimage import gaussian_filter1d, maximum_filter1d

    key_deficit = np.zeros(problem.count)
    for grid, (measured, _) in zip(grids, seed, strict=True):
        np.maximum.at(key_deficit, grid.astype(int),
                      np.maximum(0., -measured.min(axis=(1, 2))))
    filter_mode = "wrap" if problem.cyclic else "nearest"
    envelope = gaussian_filter1d(
        maximum_filter1d(key_deficit, 7, mode=filter_mode), 1.4, mode=filter_mode)
    vertical = initial.copy()
    root_y = vertical[:problem.pose_size].reshape(problem.count, problem.width)[:, 1]
    root_y -= np.minimum(np.maximum(0., root_y + _ROOT_LIMIT_METERS), 2.1 * envelope)
    if not np.array_equal(vertical, initial) and exact_trial(vertical, "smooth_descent", 1.):
        return vertical, {**report, "applied": True, "reason": "reach_feasible_seed",
                          "negativeRowsAfter": [0, 0]}

    bad_keys = np.concatenate([
        np.floor(grid[np.any(measured < 0., axis=(1, 2))]).astype(int)
        for grid, (measured, _) in zip(grids, seed, strict=True)])
    # One shared control window per connected neighborhood of marked source
    # keys. Padding retains room for the contact onset/release transition.
    dirty = np.zeros(problem.count, dtype=bool)
    for offset in range(-3, 5):
        keys = bad_keys + offset
        keys = keys % problem.count if problem.cyclic else keys.clip(0, problem.count - 1)
        dirty[keys] = True
    centers = np.flatnonzero(dirty)[::12]
    if not len(centers):
        return initial, {**report, "reason": "no_nominal_reach_window"}
    # Separate smooth coverage from the amplitudes. Keep endpoints and all
    # original times; for a loop use circular distance across the seam.
    distance = abs(np.arange(problem.count)[:, None] - centers)
    if problem.cyclic:
        distance = np.minimum(distance, problem.count - distance)
    phase = np.clip(distance / 16., 0., 1.)
    basis = (1. - phase)**4 * (1. + 4.*phase)
    basis /= np.maximum(1., basis.sum(axis=1, keepdims=True))
    columns = [0, 1, 2]
    # Root translation alone cannot change bilateral relative reach. Include
    # pelvis and both material foot orientations in the same trial.
    failed_sides = [side for index, side in enumerate(("left", "right"))
                    if any(np.any(measured[:, index] < 0.) for measured, _ in seed)]
    for name in ("pelvis", *(side + "_foot" for side in failed_sides)):
        if name in problem.rig.names:
            joint = problem.rig.names.index(name)
            if joint in problem.joints:
                slot = 3 + 3*problem.joints.index(joint)
                columns.extend(range(slot, slot+3))
    limits = np.array([_ROOT_LIMIT_METERS if c < 3 else .25 for c in columns])
    control_count = len(centers) * len(columns)
    anchor_controls = []
    for group_index, ((side, _), episode_indices) in enumerate(problem.anchor_groups):
        if side not in failed_sides:
            continue
        episodes = problem.tracks[side]["episodes"]
        if any(np.any(dirty[episodes[index]["startFrame"]:episodes[index]["endFrame"] + 1])
               for index in episode_indices):
            anchor_controls.extend((problem.pose_size + 2 * group_index,
                                    problem.pose_size + 2 * group_index + 1))
    reduced_bounds = np.r_[np.tile(limits, len(centers)),
                           np.full(len(anchor_controls), _ROOT_LIMIT_METERS)]

    def expand(control):
        value = initial.copy()
        value[:problem.pose_size].reshape(problem.count, problem.width)[:, columns] += (
            basis @ control[:control_count].reshape(len(centers), len(columns)))
        value[np.asarray(anchor_controls, dtype=int)] += control[control_count:]
        return value

    # Subsample nominal failures for the cheap proposal Jacobian, not for
    # admission. Retain the worst witness in every key window and side.
    nominal = seed[0][0]
    witnesses = np.arange(0, len(grids[0]), 16)
    for start in range(0, len(grids[0]), 64):
        block = nominal[start:start+64].reshape(-1, 4)
        witnesses = np.r_[witnesses, start + np.argmin(block, axis=0)]
    probe_grid = grids[0][np.unique(witnesses)]
    probe_seed, coverage = margins(seed_native, probe_grid)
    already_passing = probe_seed[coverage] >= 0.
    accepted = []
    calls = 0

    def residual(control):
        nonlocal calls
        if calls >= max_evaluations or monotonic() >= proposal_deadline:
            raise TimeoutError
        calls += 1
        measured, active = margins(materialized(expand(control)), probe_grid)
        if not np.array_equal(active, coverage):
            raise ValueError("reach probe changed contact coverage")
        deficit = np.minimum(measured[coverage], 0.)
        deficit[already_passing] *= 8.
        return np.r_[deficit.ravel(), 1e-4 * control / reduced_bounds]

    # If there is no time for a complete reduced Jacobian the exact seed
    # remains unchanged. Never publish an arbitrary finite-difference probe.
    try:
        if len(reduced_bounds) + 2 <= max_evaluations and monotonic() < proposal_deadline:
            report["solverCalled"] = True
            fit = least_squares(residual, np.zeros(len(reduced_bounds)),
                                bounds=(-reduced_bounds, reduced_bounds),
                                max_nfev=max_evaluations,
                                callback=lambda intermediate_result:
                                    accepted.append(intermediate_result.x.copy()))
            proposal = fit.x
        else:
            return initial, {**report, "reason": "reach_jacobian_budget",
                             "controls": len(reduced_bounds)}
    except TimeoutError:
        if not accepted:
            return initial, {**report, "reason": "reach_proposal_budget", "evaluations": calls,
                             "controls": len(reduced_bounds)}
        proposal = accepted[-1]
    report.update(evaluations=calls, controls=len(reduced_bounds),
                  inferredAnchorControls=len(anchor_controls))
    for fraction in (1., .5, .25, .125):
        value = expand(fraction * proposal)
        if exact_trial(value, "coupled", fraction):
            return value, {**report, "applied": True, "reason": "reach_feasible_seed",
                           "negativeRowsAfter": [0, 0]}
        if report.get("exactReplayBudgetExhausted"):
            break
    return initial, {**report, "reason": "no_guarded_reach_feasible_seed"}


def solve_episode_trajectory(problem, initial, bounds, source_times, *,
                             complete_contract, deadline, max_evaluations=256,
                             modes=3, checkpoint=None, preflight_jacobian_budget=False,
                             serialized_comparison=None, should_yield=None,
                             reduced_restoration=False):
    """Bounded joint episode proposal with exact, caller-complete admission rows.

    ``complete_contract(value, state)`` must return signed source/image,
    temporal and caller-comparison rows not already owned by ``problem``.
    It must retain missing-observation uncertainty, not invent grip depth.
    Every probe uses 64-subdivision production playback, including reach rows.
    A failed proposal is returned for preservation, never reported as admitted.
    The caller must serialize/read back and independently validate the result.
    """
    if not callable(complete_contract):
        raise ValueError("an explicit complete episode contract is required")
    if serialized_comparison is not None and (
            serialized_comparison.problem is not problem
            or complete_contract != serialized_comparison.episode_contract):
        raise ValueError("split episode solve requires its owning comparison")
    if (isinstance(max_evaluations, bool) or not isinstance(max_evaluations, int)
            or max_evaluations < 1):
        raise ValueError("max_evaluations must be a positive integer")
    initial, bounds = np.asarray(initial, float), np.asarray(bounds, float)
    if (initial.shape != bounds.shape or not np.isfinite(initial).all()
            or not np.isfinite(bounds).all()
            or np.any(bounds <= 0.) or np.any(abs(initial) > bounds)):
        raise ValueError("initial owner variables must satisfy finite positive bounds")
    initialized_regions = 0
    if serialized_comparison is not None:
        initial, initialized_regions = serialized_comparison.initialize_region_correspondence(
            initial, bounds, deadline=deadline, should_yield=should_yield)
    chart = EpisodeWorldCoordinates(
        problem, initial, source_times, modes=modes,
        movable_anchors=serialized_comparison is not None,
        cyclic_seam=serialized_comparison is not None)
    limit = bounds[:problem.pose_size].reshape(problem.count, problem.width).min(axis=0)
    # Triangle-inequality box on the control sum; actual owner bounds are also
    # checked after world-to-local compilation (rotations do not add linearly).
    reduced_bounds = np.tile(limit/len(chart.basis.T), chart.shape[0])
    if chart.anchor_controls or chart.texture_controls:
        start = problem.pose_size if chart.anchor_controls else chart.texture_start
        reduced_bounds = np.r_[reduced_bounds,
                               bounds[start:] - abs(initial[start:])]
        if np.any(reduced_bounds <= 0.):
            raise ValueError("episode anchor and correspondence seeds require interior bounds")
    best = None
    calls = 0
    row_count = None
    row_keys = None
    row_sizes = None
    protected = None
    active_rows = None
    rejected_regressions = 0
    reopened_trial_groups = {}
    stop = "evaluation_budget"
    seed_rows = None
    snapshot = None
    texture_probes = 0
    jacobian_calls = 0
    coupled_probes = 0
    accepted_replays = 0
    solver_trial_calls = 0
    pending_trial = None
    split = serialized_comparison is not None and (bool(chart.texture_controls)
                                                    or reduced_restoration)
    coupled_columns = np.arange(chart.coupled_controls)
    if serialized_comparison is not None:
        from exercise_motion_pkg.fitting.anatomy.articulation_bounds import PreparedHingeContext

        hinge_contexts = {grid: PreparedHingeContext() for grid in ("nominal", "holdout")}

    def retain_candidate(score, value, margins, controls, motion_cost):
        nonlocal best
        if best is None or (score, motion_cost) < (best[0], best[4]):
            best = (score, value.copy(), margins.copy(), controls.copy(), motion_cost)
            if protected is not None:
                protected[:] |= margins >= 0.
            if checkpoint is not None:
                checkpoint(value.copy(), dict(evaluations=calls, deficitSquared=score))

    def residual(controls, *, accepted_iterate=False, capture=False, sample_playback=None):
        nonlocal best, calls, row_count, row_keys, row_sizes, protected, active_rows
        nonlocal rejected_regressions, snapshot, pending_trial, solver_trial_calls
        if (calls >= max_evaluations or monotonic() >= deadline
                or (should_yield is not None and should_yield())):
            raise TimeoutError
        # TRF asks for x0 again after the measured admission preflight.
        # Reuse only the exact seed and only before protection has advanced.
        if (seed_rows is not None and not accepted_iterate and not capture
                and calls == 1 and not np.any(controls)):
            return seed_rows.copy()
        calls += 1
        value = chart.expand(controls)
        state = problem.evaluate(value, 64)
        solver_trial = split and not accepted_iterate and sample_playback is None
        if solver_trial:
            solver_trial_calls += 1
            pending_trial = None
        if serialized_comparison is None or accepted_iterate or solver_trial:
            measured = complete_contract(value, state)
        else:
            measured = serialized_comparison.serialized_contract(
                serialized_comparison.materialize(value, state), _hinge_contexts=hinge_contexts,
                _sample_playback=sample_playback)
        named = isinstance(measured, dict)
        if named:
            if row_keys is None:
                row_keys = tuple(measured)
            if measured.keys() != set(row_keys):
                raise ValueError("episode contract changed row identities between probes")
            groups = [np.asarray(measured[key], float).ravel() for key in row_keys]
            sizes = tuple(group.size for group in groups)
            if row_sizes is None:
                row_sizes = sizes
            elif sizes != row_sizes:
                raise ValueError("episode contract changed sample coverage between probes")
            measured = np.concatenate(groups) if groups else np.empty(0)
        elif row_keys is not None:
            raise ValueError("episode contract dropped its row identities")
        extra = np.asarray(measured, float).ravel()
        if not extra.size:
            raise ValueError("complete episode contract must supply admission rows")
        margins = np.r_[state[0].ravel(), extra,
                        (bounds-abs(value))/bounds]
        if not np.isfinite(margins).all():
            raise ValueError("nonfinite complete episode contract")
        if row_count is None:
            row_count = len(margins)
        elif len(margins) != row_count:
            raise ValueError("episode contract changed row coverage between probes")
        deficits = np.minimum(margins, 0.)
        score = float(deficits @ deficits)
        # Carry the existing whole-body acceleration/material-motion objective
        # on the very same fractional state. In particular C2 key corrections
        # are not a substitute for checking contact-IK temporal behavior.
        motion_rows = problem.joint_residual(value, 64)
        if not np.isfinite(motion_rows).all():
            raise ValueError("nonfinite episode motion objective")
        motion_cost = float(np.sum(motion_rows**2))
        if capture:
            snapshot = (value, state, margins, motion_cost)
        if named and protected is None:
            # Feasibility continuation uses every signed row in one smooth
            # hinge-deficit objective. A passing row may temporarily fail;
            # only the complete final contract can report feasibility.
            protected = margins >= 0.
            active_rows = np.ones(len(margins), dtype=bool)
        regressed = named and np.any(protected & (margins < 0.))
        if regressed:
            if sample_playback is None:
                rejected_regressions += 1
                if solver_trial:
                    violations = protected & (margins < 0.)
                    raw = state[0].size
                    groups = np.r_[0, raw, raw + np.cumsum(row_sizes), len(margins)]
                    labels = ("owner", *(str(key[:3]) for key in row_keys), "bounds")
                    counts = np.diff(np.r_[0, np.cumsum(violations, dtype=np.int64)][groups])
                    for label, count in zip(labels, counts, strict=True):
                        if count:
                            reopened_trial_groups[label] = max(
                                reopened_trial_groups.get(label, 0), int(count))
        if not named or accepted_iterate:
            retain_candidate(score, value, margins, controls, motion_cost)
        # Regularization changes neither the admission rows nor source phase.
        if named:
            # Keep all signed constraints in the hinge objective. This permits
            # temporary cross-family tradeoffs without relaxing the zero-
            # deficit final acceptance boundary.
            rows = np.r_[deficits, 1e-3*np.sqrt(motion_cost),
                         1e-5*controls/reduced_bounds]
            if solver_trial:
                pending_trial = ((score, value, margins, controls.copy(), motion_cost),
                                 .5 * float(rows @ rows))
            return rows
        return np.r_[deficits, 1e-3*motion_rows.ravel(), 1e-5*controls/reduced_bounds]

    def block_jacobian(controls):
        """Replay local FK/contact samples without coloring global reductions."""
        nonlocal jacobian_calls, pending_trial, accepted_replays, accepted_cost
        jacobian_calls += 1
        # With TRF and a callable Jacobian this is reached at x0 and after
        # strictly positive actual reduction, before SciPy's iteration
        # callback. The matching trial already ran uncached on both grids.
        # Record it before starting any derivative work that may time out.
        trial, pending_trial = pending_trial, None
        if trial is not None and np.array_equal(controls, trial[0][3]):
            candidate, accepted_cost = trial
            retain_candidate(*candidate)
            accepted_replays += 1
        with problem.hard_margin_difference_replay():
            return assemble_jacobian(controls, _SerializedPlaybackReplay())

    def assemble_jacobian(controls, sample_playback):
        nonlocal texture_probes, coupled_probes
        from scipy.sparse import csc_matrix, hstack
        from exercise_motion_pkg.rig_sampling import _native_sampling_rig

        base = residual(controls, capture=True, sample_playback=sample_playback)
        value, state, margins, motion_cost = snapshot
        raw_geometry = problem._region_geometry(problem._region_sampling_payload)
        candidate = serialized_comparison.materialize(value, state)
        readback = json.loads(json.dumps(candidate, allow_nan=False))
        serialized_geometry = problem._region_geometry(_native_sampling_rig(readback))
        if not row_keys:
            raise ValueError("split episode Jacobian requires named serialized rows")
        raw_count = state[0].size
        raw_width = state[0].shape[1]
        offsets = dict(zip(row_keys, raw_count + np.r_[0, np.cumsum(row_sizes[:-1])]))
        active_index = np.cumsum(active_rows) - 1
        active_count = int(np.count_nonzero(active_rows))
        raw_scale = [problem.units[problem.labels.index(f"region_image:{i}")][1]
                     for i in range(len(problem.regions))]
        step = np.sqrt(np.finfo(float).eps) * np.maximum(1., abs(controls))
        step = np.where(controls + step <= reduced_bounds, step, -step)
        columns = []
        for column in coupled_columns:
            trial = controls.copy()
            trial[column] += step[column]
            measured = residual(trial, sample_playback=sample_playback)
            coupled_probes += 1
            columns.append(csc_matrix(((measured-base) /
                                       (trial[column]-controls[column]))[:, None]))

        for index, region in enumerate(problem.regions):
            start = chart.coupled_controls + index * problem.texture_vertex_count
            locations = np.minimum(np.rint(region["cursors"]*64).astype(int),
                                   len(state[0])-1)
            samples, inverse = np.unique(locations, return_inverse=True)
            raw_rows = samples * raw_width + problem.labels.index(f"region_image:{index}")
            for column in range(start, start + problem.texture_vertex_count):
                if monotonic() >= deadline or (should_yield is not None and should_yield()):
                    raise TimeoutError
                texture_probes += 1
                owner_column = chart.texture_start + column - chart.coupled_controls
                trial_value = value.copy()
                trial_value[owner_column] += (
                    (controls[column]+step[column])-controls[column])
                weight = problem.texture_weights(trial_value, index)
                image, _ = problem._region_rows(
                    index, raw_geometry[index], weight, include_membership=False)
                scatter = np.full(len(samples), 1e3)
                np.minimum.at(scatter, inverse, image)
                raw_trial = scatter / raw_scale[index]
                trial_cost = motion_cost + 1e4 * np.sum(
                    np.minimum(raw_trial, 0.)**2 - np.minimum(margins[raw_rows], 0.)**2)
                image, _, membership = problem._region_rows(
                    index, serialized_geometry[index], weight, include_membership=True)
                ids = [raw_rows, np.array([len(margins)-len(value)+owner_column])]
                vals = [raw_trial, np.array([(bounds[owner_column]-abs(
                    trial_value[owner_column]))/bounds[owner_column]])]
                for label, rows in (("image", image), ("membership", membership)):
                    if rows is not None:
                        offset = offsets["sourceRegion", index, label]
                        ids.append(offset + np.arange(len(rows)))
                        vals.append(rows)
                ids, vals = np.concatenate(ids), np.concatenate(vals)
                occurs = active_rows[ids]
                rows = np.r_[active_index[ids[occurs]], active_count,
                             active_count+1+column]
                delta = np.r_[np.minimum(vals[occurs], 0.)-base[active_index[ids[occurs]]],
                              1e-3*np.sqrt(max(0., trial_cost))-base[active_count],
                              1e-5*step[column]/reduced_bounds[column]]
                keep = delta != 0.
                columns.append(csc_matrix(
                    (delta[keep]/step[column], (rows[keep], np.zeros(np.count_nonzero(keep)))),
                    shape=(len(base), 1)))
        return hstack(columns, format="csr")

    accepted_cost = 0.
    optimizer_called = False
    minimum_full_calls = None
    scipy_nfev = scipy_njev = None
    solver_started = monotonic()
    try:
        seed = np.zeros(chart.size)
        first_started = monotonic()
        first = residual(seed, accepted_iterate=True)
        if row_keys is not None:
            seed_rows = first.copy()
        first_seconds = monotonic() - first_started
        accepted_cost = .5 * float(first @ first)

        def accept_iterate(intermediate_result):
            nonlocal accepted_cost, accepted_replays
            rows = residual(intermediate_result.x, accepted_iterate=True)
            accepted_replays += 1
            accepted_cost = .5 * float(rows @ rows)

        if split and reduced_restoration:
            # Reserve the Jacobian base and uncached trial; choose only
            # directions that fit both the deadline and full-call watchdog.
            affordable = min(max_evaluations - calls,
                             int((deadline - monotonic()) / max(first_seconds, 1e-6))) - 3
            coupled_columns = chart.restoration_columns()[:max(0, affordable)]
        solver_columns = np.r_[coupled_columns, np.arange(chart.coupled_controls, chart.size)]
        full_probes = len(coupled_columns) if split else chart.size
        if split:
            # One explicit Jacobian (base + differences) and one uncached
            # trial. Retention precedes the second Jacobian's first probe.
            minimum_full_calls = full_probes + 2
        elif row_keys is not None:
            # TRF refreshes its Jacobian at the accepted point *before* calling
            # the callback. Both sweeps consume our full-call watchdog, even
            # though SciPy's nfev omits the differentiation probes.
            minimum_full_calls = 2 * full_probes + 2
        else:
            minimum_full_calls = full_probes + 3
        if (split and reduced_restoration and not len(coupled_columns)) or (
                preflight_jacobian_budget and (
                max_evaluations - calls < minimum_full_calls
                or monotonic() + minimum_full_calls * first_seconds >= deadline)):
            stop = "insufficient_measured_jacobian_budget"
        else:
            options = {}
            if split:
                def lift(active):
                    controls = seed.copy()
                    controls[solver_columns] = active
                    return controls

                def reduced_jacobian(active):
                    matrix = block_jacobian(lift(active))
                    # SciPy's sparse TRF subproblem assumes two dimensions.
                    return matrix.toarray() if len(solver_columns) == 1 else matrix

                options["jac"] = reduced_jacobian
            if row_keys is not None and not split:
                from inspect import signature

                if "callback" not in signature(least_squares).parameters:
                    raise ValueError("named episode solve requires SciPy TRF callback support")
                options["callback"] = accept_iterate
            optimizer_called = True
            solver_bounds = reduced_bounds[solver_columns] if split else reduced_bounds
            fit = least_squares((lambda active: residual(lift(active))) if split else residual,
                                np.zeros_like(solver_bounds), method="trf",
                                bounds=(-solver_bounds, solver_bounds),
                                max_nfev=max_evaluations, x_scale=solver_bounds,
                                ftol=1e-8, xtol=1e-8, gtol=1e-8, **options)
            scipy_nfev, scipy_njev = fit.nfev, fit.njev
            stop = str(fit.message)
    except TimeoutError:
        stop = "deadline" if monotonic() >= deadline else "evaluation_budget"
    report = dict(evaluations=calls, stopReason=stop, sourceClockChanged=False,
                  productionSubdivisions=64, episodeBasis=list(chart.identities),
                  controlCount=chart.size, admitted=False,
                  optimizerCalled=optimizer_called,
                  fullEvaluationBudget=max_evaluations,
                  scipyMaxNfev=max_evaluations,
                  scipyNfev=scipy_nfev, scipyNjev=scipy_njev,
                  solverWallSeconds=monotonic() - solver_started,
                  minimumAdditionalCallsForFirstRetainedStep=minimum_full_calls,
                  explicitJacobianCalls=jacobian_calls,
                  completedCoupledJacobianProbes=coupled_probes,
                  acceptedIterateReplays=accepted_replays,
                  uncachedSolverTrials=solver_trial_calls,
                  coupledJacobianColumns=len(coupled_columns) if split else chart.size,
                  inferredAnchorControlCount=chart.anchor_controls,
                  initializedRegionCount=initialized_regions,
                  regionalJacobianColumns=chart.texture_controls if split else 0,
                  regionalJacobianProbes=texture_probes,
                  rejectedRowRegressions=rejected_regressions,
                  maxReopenedTrialRowsByGroup=reopened_trial_groups,
                  independentSerializationAdmissionRequired=True)
    if best is None:
        report.update(contractFeasible=False, status="no_evaluated_candidate")
        return initial.copy(), report
    report.update(contractFeasible=_material_final_feasible(best[2]),
                  remainingNegativeRows=int(np.count_nonzero(best[2] < 0.)),
                  minimumMargin=float(best[2].min()), deficitSquared=best[0],
                  status="candidate_requires_readback")
    return best[1], report


class ContactTransitionCoordinates:
    """Reduced cyclic root / knee-pole / world-shoe coordinates.

    A supported ankle is determined by the material anchor and shoe rotation;
    its knee has only one remaining bend-plane freedom. Rotate both incoming
    leg frames about the hip-to-ankle axis to expose that freedom without
    changing length or adding a second independent ankle target. Retraction
    and fractional production playback remain the owners of contact IK.
    """

    def __init__(self, problem, value, *, side, knots, torso_joint=None):
        from scipy.interpolate import CubicSpline

        self.problem, self.value, self.side = problem, value.copy(), side
        self.q = problem.coordinates(value)
        self.points = problem.rig.decode(self.q)
        self.world = problem.rig.global_rotations(self.q)
        self.knots = np.asarray(knots, dtype=float)
        if (len(self.knots) < 4 or self.knots[0] != 0
                or self.knots[-1] >= problem.count
                or np.any(np.diff(self.knots) <= 0) or not problem.cyclic):
            raise ValueError("transition coordinates require ordered cyclic knots starting at zero")
        # Linear cardinal basis, evaluated on the unchanged source key clock.
        identity = np.eye(len(self.knots))
        self.basis = CubicSpline(
            np.r_[self.knots, problem.count], np.vstack((identity, identity[0])),
            bc_type="periodic")(np.arange(problem.count))
        self.hip, self.knee, self.ankle, self.foot = (
            problem.rig.names.index(side+"_"+part)
            for part in ("hip", "knee", "ankle", "foot"))
        self.origin = Rotation.from_matrix(self.world[self.foot][0])
        relative = (Rotation.from_matrix(self.world[self.foot]) * self.origin.inv()).as_rotvec()
        if np.max(np.linalg.norm(relative, axis=1)) >= np.pi - .1:
            raise ValueError("shoe trajectory crosses the local rotation chart boundary")
        self.root = problem.rig.parents.index(-1)
        self.root_origin = Rotation.from_matrix(self.world[self.root][0])
        root_relative = (Rotation.from_matrix(self.world[self.root])
                         * self.root_origin.inv()).as_rotvec()
        if np.max(np.linalg.norm(root_relative, axis=1)) >= np.pi - .1:
            raise ValueError("root trajectory crosses the local rotation chart boundary")
        self.initial = np.zeros((len(self.knots), 10))
        for columns, values in ((slice(0, 3), self.q[:, :3]),
                                (slice(3, 6), root_relative),
                                (slice(7, 10), relative)):
            self.initial[:, columns] = np.linalg.lstsq(self.basis, values, rcond=None)[0]
        self.tail = value[problem.pose_size:].copy()
        self.torso_joint = None if torso_joint is None else problem.rig.names.index(torso_joint)
        self.torso_size = 0 if self.torso_joint is None else 3

    def recover(self, value):
        """Recover a retained chart iterate, verifying the exact raw pose."""
        p = self.problem
        q = p.pose_coordinates(value)
        world = p.rig.global_rotations(q)
        samples = np.zeros((p.count, 10))
        samples[:, :3] = q[:, :3]
        samples[:, 3:6] = (Rotation.from_matrix(world[self.root])
                           * self.root_origin.inv()).as_rotvec()
        axis = self.points[:, self.ankle]-self.points[:, self.hip]
        axis /= np.linalg.norm(axis, axis=1, keepdims=True)
        rotation = Rotation.from_matrix(
            world[self.knee] @ np.swapaxes(self.world[self.knee], -1, -2)).as_rotvec()
        samples[:, 6] = np.sum(rotation*axis, axis=1)
        samples[:, 7:10] = (Rotation.from_matrix(world[self.foot])
                            * self.origin.inv()).as_rotvec()
        controls = np.linalg.lstsq(self.basis, samples, rcond=None)[0]
        recovered = np.r_[controls.ravel(), np.zeros(self.torso_size),
                          value[p.pose_size:]]
        if not np.allclose(p.pose_coordinates(self.expand(recovered)), q, atol=1e-10, rtol=0.):
            raise ValueError("retained iterate is not exactly representable in this transition chart")
        return recovered

    def expand(self, reduced):
        """Return the existing owner's coordinates; no post-fit pose filter."""
        p = self.problem
        controls = np.asarray(reduced)[:self.initial.size].reshape(self.initial.shape)
        samples = self.basis @ controls
        q = self.q.copy()
        q[:, :3] = samples[:, :3]
        root_world = (Rotation.from_rotvec(samples[:, 3:6]) * self.root_origin).as_matrix()
        root_slot = p.rig.slots[self.root]
        q[:, root_slot:root_slot+3] = Rotation.from_matrix(root_world).as_rotvec()
        # Hip sockets follow the new pelvis. Keep independent leg world frames
        # explicit rather than accidentally rotating the other planted shoe.
        updated_world = p.rig.global_rotations(q)
        axis = self.points[:, self.ankle] - self.points[:, self.hip]
        axis /= np.linalg.norm(axis, axis=1, keepdims=True)
        pole = Rotation.from_rotvec(axis*samples[:, 6:7]).as_matrix()
        knee_world = pole @ self.world[self.knee]
        ankle_world = pole @ self.world[self.ankle]
        shoe_world = (Rotation.from_rotvec(samples[:, 7:10]) * self.origin).as_matrix()
        for joint, parent, world in (
                (self.knee, updated_world[self.hip], knee_world),
                (self.ankle, knee_world, ankle_world),
                (self.foot, ankle_world, shoe_world)):
            q[:, p.rig.slots[joint]:p.rig.slots[joint]+3] = Rotation.from_matrix(
                np.swapaxes(parent, -1, -2) @ world).as_rotvec()
        other_side = "left" if self.side == "right" else "right"
        other_hip = p.rig.names.index(other_side+"_hip")
        other_knee = p.rig.names.index(other_side+"_knee")
        slot = p.rig.slots[other_knee]
        q[:, slot:slot+3] = Rotation.from_matrix(
            np.swapaxes(updated_world[other_hip], -1, -2) @ self.world[other_knee]).as_rotvec()
        if self.torso_joint is not None:
            slot = p.rig.slots[self.torso_joint]
            correction = np.asarray(reduced)[self.initial.size:self.initial.size+3]
            q[:, slot:slot+3] = (
                Rotation.from_rotvec(correction)
                * Rotation.from_rotvec(q[:, slot:slot+3])).as_rotvec()
        value = self.value.copy()
        pose = value[:p.pose_size].reshape(p.count, p.width)
        pose[:, :3] = q[:, :3] - p.baseline[:, :3]
        for index, (slot, original) in enumerate(zip(p.slots, p.rotations)):
            pose[:, 3+3*index:6+3*index] = (
                Rotation.from_rotvec(q[:, slot:slot+3]) * original.inv()).as_rotvec()
        value[p.pose_size:] = np.asarray(reduced)[self.initial.size+self.torso_size:]
        return value


def solve_coupled_trajectory(rig, baseline, specs, pins, targets, *, project,
                             tracks, geometry, scale, floor_y, cyclic, deadline,
                             projection_inputs=None,
                             height_episodes=None, region_observations=None, fps=30.,
                             coarse_seed=False, seed_coordinates=None,
                             fullsole_orientations=None, capture_admission=None):
    from exercise_motion_pkg.fitting.anatomy.heel_geometry import _ROOT_LIMIT_METERS

    problem = ProductionTrajectory(
        rig, baseline, specs, pins, targets, project=project, tracks=tracks,
        geometry=geometry, scale=scale, floor_y=floor_y, cyclic=cyclic,
        height_episodes=height_episodes, region_observations=region_observations, fps=fps,
        fullsole_orientations=fullsole_orientations)
    initial = np.zeros((problem.count, problem.width))
    initial[:, :3] = np.clip(specs[0]["rootSeed"], -_ROOT_LIMIT_METERS, _ROOT_LIMIT_METERS)
    # Full SO(3) search coordinates, not a .35-radian anatomical restriction.
    bounds = np.r_[np.tile(np.r_[np.full(3, _ROOT_LIMIT_METERS),
                                np.full(problem.width-3, np.pi)], problem.count),
                   np.full(2*len(problem.anchor_groups), _ROOT_LIMIT_METERS),
                   np.full(len(problem.regions)*problem.texture_vertex_count, 8.)]
    initial = np.r_[initial.ravel(), np.zeros(len(bounds)-problem.pose_size)]
    if seed_coordinates is not None:
        seed = np.asarray(seed_coordinates, dtype=float)
        if seed.shape == problem.baseline.shape and np.isfinite(seed).all():
            pose = initial[:problem.pose_size].reshape(problem.count, problem.width)
            pose[:, :3] = seed[:, :3] - problem.baseline[:, :3]
            for index, joint in enumerate(problem.joints):
                slot = problem.rig.slots[joint]
                base_rotation = Rotation.from_rotvec(
                    problem.baseline[:, slot:slot + 3]).as_matrix()
                seed_rotation = Rotation.from_rotvec(
                    seed[:, slot:slot + 3]).as_matrix()
                pose[:, 3 + 3 * index:6 + 3 * index] = Rotation.from_matrix(
                    seed_rotation @ np.swapaxes(base_rotation, -1, -2)).as_rotvec()
            initial[:problem.pose_size] = pose.ravel()
    if problem.regions:
        from exercise_motion_pkg.sole_orientation import _paired_material_seed
        initial = _paired_material_seed(problem, initial, bounds)
        q, offsets, report = _solve_observed_trajectory(
            problem, initial, bounds, deadline, coarse_seed=coarse_seed)
        tail = report.pop("_admittedNonPoseVariables", None)
        if q is not None and tail is not None and capture_admission is not None:
            # Keep the exact inferred anchors and image correspondences. Re-fitting
            # either would silently change the contract when judging a later pose.
            initial[problem.pose_size:] = tail
            # The worker may have coupled several inferred episodes into a
            # single authorized pivot. Preserve that identity during readback.
            intent = report.get("inferredGeometryIntent") or {}
            problem.continuous_pivot_groups = [
                (row["side"], row["master"], row["episodes"])
                for row in intent.get("continuousPivots", ())]
            capture_admission(problem, initial, report["admissionSubdivisions"])
        return q, offsets, report
    progress_key = _trajectory_progress_key(problem, initial, bounds, projection_inputs)
    initial_margins = problem.evaluate(initial, 16)[0]
    violated = {label for i, label in enumerate(problem.labels)
                if np.min(initial_margins[:, i]) < -1e-8}
    # Root translation and leg rotations cannot affect the bend between
    # hips, spine1 and upper torso. A shared local increment at the next
    # spine joint preserves relative rotations across keys and the loop seam.
    torso = {label for label in violated if label.startswith("anatomy_torso_bend:")}
    if torso:
        problem.shared_torso_slot = rig.slots[rig.names.index("spine2")]
    if torso and torso == violated:
        # Keep the already satisfied leg/anchor solution. Check every hard
        # row on the dense grid, including between-key torso extrema.
        delta, report = _bounded_feasibility(
            np.zeros(3), np.full(3, np.pi),
            lambda rotation: problem.evaluate(np.r_[initial, rotation], 16)[0],
            None, deadline=deadline, progress_key=progress_key)
        value = np.r_[initial, delta] if delta is not None else None
        report.update(sharedTorsoOnly=True)
    else:
        if torso:
            initial = np.r_[initial, np.zeros(3)]
            bounds = np.r_[bounds, np.full(3, np.pi)]
        sparsity = _local_sparsity(problem.count, 4, initial_margins.shape[1], problem.width)
        tail_size = len(initial) - problem.pose_size
        if tail_size:
            from scipy.sparse import hstack, csr_matrix
            # Global anchors and the shared rotation can affect every sample.
            sparsity = hstack((sparsity, csr_matrix(np.ones((
                sparsity.shape[0], tail_size), dtype=bool))), format="csr")
        value, report = _bounded_feasibility(
            initial, bounds, lambda x: problem.evaluate(x, 4)[0],
            sparsity, deadline=deadline, progress_key=progress_key, groups=_trajectory_difference_groups(
                problem.count, problem.width, tail_size))
    report.update(singleTrajectoryOwner=True, persistentMaterialRotations=True,
                  loopEnabled=bool(cyclic), sourceClockChanged=False,
                  searchRotationComponentLimitRadians=float(np.pi),
                  optimizationSubdivisions=16 if report.get("sharedTorsoOnly") else 4, admissionSubdivisions=16)
    report["sourceAuthorityPolicy"] = "hybrid_inferred_3d_preferences_observed_contacts_hard"
    report["inferredAnchorVariables"] = [
        {"side": side, "anchorId": anchor, "episodeIndices": indices}
        for (side, anchor), indices in problem.anchor_groups]
    if not report["feasible"]:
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

    from exercise_motion_pkg.rig_sampling import sample_rig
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
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS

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
    window_best = None
    window_evaluations = int(np.count_nonzero(movable)) + 2
    cached_evaluation = None
    lower_movable = lower[movable]
    upper_movable = upper[movable]

    class _ConditioningSettled(Exception):
        pass

    def residual(reduced):
        nonlocal best, window_best, cached_evaluation
        key = np.asarray(reduced, dtype=float).tobytes()
        if cached_evaluation is not None and cached_evaluation[0] == key:
            return cached_evaluation[1]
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
        cached_evaluation = key, rows
        if best is None or cost < best[0] * (1. - 1e-6):
            best = cost, value, displacement.copy()
        if report["evaluations"] % window_evaluations == 0:
            if window_best is not None:
                improvement = (window_best - best[0]) / max(abs(window_best), 1e-30)
                if improvement < .02:
                    raise _ConditioningSettled()
            window_best = best[0]
        return rows

    def jacobian(reduced):
        base = residual(reduced)
        step = 1e-4
        columns = []
        for index in range(len(reduced)):
            delta = step
            if reduced[index] + delta > upper_movable[index]:
                delta = -step
            trial = reduced.copy()
            trial[index] += delta
            columns.append((residual(trial) - base) / delta)
        return np.column_stack(columns)

    try:
        start = np.zeros(np.count_nonzero(movable))
        initial_rows = residual(start)
        report["objectiveBefore"] = float(initial_rows @ initial_rows)
        if np.any(initial_rows):
            fit = least_squares(
                residual, start, jac=jacobian,
                bounds=(lower_movable, upper_movable),
                x_scale=PLAYBACK_CONTACT_LIMIT_METERS, diff_step=None,
                max_nfev=20, ftol=1e-8, xtol=1e-9, gtol=1e-8)
            residual(fit.x)
    except TimeoutError:
        report["deadlineReached"] = True
    except _ConditioningSettled:
        report["settledEarly"] = True
    if best is None:
        return initial, report
    report.update(applied=bool(np.any(best[2])),
                  translationMeters=best[2].tolist(), objectiveAfter=best[0])
    return best[1], report


def _solve_observed_trajectory(problem, initial, bounds, deadline, *, subdivisions=16,
                               checkpoint_directory=None, coarse_seed=False):
    """Supervise all internal work, including initialization and dense admission."""
    from exercise_motion_pkg.coupled_solver_execution import supervise_observed_solve

    if not isinstance(subdivisions, int) or not 2 <= subdivisions <= 16:
        raise ValueError("optimization subdivisions must be an integer from 2 to 16")
    return supervise_observed_solve(
        problem, initial, bounds, deadline, subdivisions, checkpoint_directory,
        coarse_seed=coarse_seed)


_COARSE_SEED_DEFICIT_ALLOWANCE = 1e-4


def _coarse_contact_seed(problem, initial, bounds, active, initial_hard, deadline,
                         evidence, *, expand, hard_subdivisions):
    """Train a seed on a nested grid, but rank it only with dense production rows."""
    import pickle
    from exercise_motion_pkg.coupled_solver_execution import SolverEvidence, atomic_pickle, restore_feasibility

    coarse_subdivisions = 4
    seed_directory = evidence.directory / "coarse_seed"
    seed_directory.mkdir(exist_ok=True)
    seed_evidence = SolverEvidence(seed_directory)
    start = initial[active].copy()

    def production_rows(reduced):
        return problem.hard_contract_margins(expand(reduced), subdivisions=coarse_subdivisions)

    start_rows = production_rows(start)
    # A proposal may move through a small signed deficit on already-satisfied
    # coarse rows. This allowance is not used to rank seeds or admit playback.
    proposal_allowance = np.where(start_rows >= 0., _COARSE_SEED_DEFICIT_ALLOWANCE, 0.)

    def margins(reduced):
        return production_rows(reduced) + proposal_allowance

    try:
        sparsity, coloring = _observed_sparsity(
            problem, initial, coarse_subdivisions, start_rows.shape[1], active=active,
            return_coloring_stencil=True)
        candidate = restore_feasibility(
            margins, start, (-bounds[active], bounds[active]), sparsity, deadline,
            seed_evidence, max_nfev=12, difference_replay=problem.hard_margin_difference_replay,
            coloring_stencil=coloring)
    except TimeoutError:
        candidate = None
    if candidate is None:
        retained = seed_directory / "restoration.pkl"
        if not retained.is_file():
            return start
        with retained.open("rb") as stream:
            candidate = pickle.load(stream)["value"]
    if np.array_equal(candidate, start):
        return start

    dense = problem.hard_contract_margins(expand(candidate), subdivisions=hard_subdivisions)
    before = np.minimum(initial_hard, 0.)
    after = np.minimum(dense, 0.)
    # Allow a small, bounded tradeoff in existing failing families. Newly
    # failing families are not useful seeds. Neither allowance reaches the
    # ordinary solver or dense admission.
    before_worst = before.min(axis=0)
    family_allowance = np.where(before_worst < 0., _COARSE_SEED_DEFICIT_ALLOWANCE, 0.)
    regressions = np.flatnonzero(after.min(axis=0) < before_worst - family_allowance)
    accepted = bool(np.isfinite(dense).all()
                    and not regressions.size
                    and np.sum(after**2) < np.sum(before**2))
    evidence.event("coarse_contact_seed_screen", selected=accepted,
                   beforeNegativeRows=int((before < 0.).sum()),
                   afterNegativeRows=int((after < 0.).sum()),
                   beforeSquaredDeficit=float(np.sum(before**2)),
                   afterSquaredDeficit=float(np.sum(after**2)),
                   regressedFamilyIndexes=regressions.tolist())
    if accepted:
        atomic_pickle(seed_directory / "dense-screened-proposal.pkl", {
            "value": expand(candidate), "kind": "dense_screened_seed", "admitted": False,
            "denseWitnessRows": np.flatnonzero(dense.ravel() < 0.),
        })
    return candidate if accepted else start


def _record_native_joint_leverage(problem, active, evidence, current, jac, iteration):
    """Measure which source-phase controls can correct current dense deficits."""
    violated = current < 0.
    direction = np.asarray(jac[violated].T @ -current[violated]).ravel()
    full_columns = np.flatnonzero(active)
    pose_columns = full_columns < problem.pose_size
    phase = full_columns[pose_columns] // problem.width
    slots = full_columns[pose_columns] % problem.width
    blocks = np.where(slots < 3, 0, (slots - 3) // 3 + 1)
    leverage = np.zeros((problem.count, len(problem.joints) + 1))
    np.add.at(leverage, (phase, blocks), direction[pose_columns]**2)
    clock = problem.observations.get("sourceTimesSec")
    evidence.event("source_joint_leverage", iteration=int(iteration),
                   violatedRows=int(violated.sum()), optimizedFrames=problem.count,
                   clock="original_source_exposure", projectedGradientNormByJoint={
                       name: float(np.sqrt(leverage[:, column].sum()))
                       for column, name in enumerate(
                           ["root_translation"] + [problem.rig.names[j] for j in problem.joints])
                   }, strongestSourceFrameRows=[
                       {"keyIndex": int(i), "sourceTimeSec": float(clock[i]),
                        "projectedGradientNorm": float(np.sqrt(leverage[i].sum()))}
                       for i in np.argsort(-leverage.sum(axis=1), kind="stable")[:8]
                   ])


def _native_phase_local_direction(problem, active, current, jac, step):
    """Localize the coupled direction to its most helpful source-clock phase."""
    full_columns = np.flatnonzero(active)
    pose = full_columns < problem.pose_size
    phase = full_columns[pose] // problem.width
    violated = current < 0.
    improvement = np.asarray(jac[violated].T @ -current[violated]).ravel() * step
    leverage = np.bincount(phase, weights=improvement[pose], minlength=problem.count)
    if not np.any(leverage > 0.):
        return None
    clock = _trajectory_playback_clock(problem)
    spacing = float(np.median(np.diff(clock)))
    radius = min(12.*spacing, (clock[-1] - clock[0]) / 3.)
    if radius <= 0.:
        return None
    delta = clock - clock[np.argmax(leverage)]
    if problem.cyclic:
        period = clock[-1] - clock[0] + 1./problem.fps
        delta = (delta + period/2.) % period - period/2.
    taper = .5 + .5*np.cos(np.pi*np.minimum(1., abs(delta)/radius))
    local = np.zeros_like(step)
    local[pose] = step[pose]*taper[phase]
    return local if np.any(local) else None


def _temporal_restoration_seed(problem, initial, bounds, active, base, deadline,
                               evidence, *, expand, subdivisions, exact_chart=False,
                               margin_pool=None):
    """Measure local native-channel directions before building a full Jacobian."""
    from scipy.optimize import linprog
    from scipy.sparse import csr_matrix, eye, hstack, vstack
    from exercise_motion_pkg.coupled_solver_execution import atomic_pickle

    start = initial[active].copy()
    full_columns = np.flatnonzero(active)
    pose = full_columns < problem.pose_size
    grid = base.reshape(problem.count, subdivisions, -1)
    before = np.maximum(-base, 0.)
    joint_ray_chart = bool(getattr(problem, 'foot_rays', None))
    local_families = np.array([not label.startswith('observed_foot_ray_p95:')
                               for label in problem.labels]) if joint_ray_chart else slice(None)
    local_deficits = np.sum(np.minimum(grid[..., local_families], 0.)**2, axis=(1, 2))
    if joint_ray_chart and float(local_deficits.max()) == 0.:
        ray_angles, ray_degen, ray_tol = problem.foot_ray_exposure_angles(initial)
        excess = np.where(ray_degen, 180., ray_angles - ray_tol)
        worst = problem.foot_rays['observations'][int(np.argmax(excess))]
        center = int(round(worst['leftFrame'] + worst['alpha'])) % problem.count
    else:
        center = int(local_deficits.argmax())
    clock = _trajectory_playback_clock(problem)
    delta = clock - clock[center]
    duration = clock[-1] - clock[0]
    if duration <= 0. or not np.isfinite(delta).all():
        return start
    if problem.cyclic:
        period = duration + 1./problem.fps
        delta = (delta + period/2.) % period - period/2.
    taper = .5 + .5*np.cos(np.pi*np.minimum(1., abs(delta)/(duration/3.)))
    pose_frames = full_columns[pose] // problem.width
    pose_channels = full_columns[pose] % problem.width
    profiles = [taper]
    if joint_ray_chart:
        # A per-side percentile couples all exposures. A compact chart can
        # move the source excursion and its root/leg chain without paying for
        # a fully global numerical coloring before the first feasible step.
        from exercise_motion_pkg.fitting.anatomy.phase_signals import robust_phase_track_values
        rays = problem.foot_rays['observations']
        phases = []
        for side in ('left', 'right'):
            rows = sorted((row for row in rays if row['sourceSide'] == side),
                          key=lambda row: row['leftFrame'] + row['alpha'])
            if not rows:
                continue
            directions = np.array([row['targetRay'] for row in rows])
            angles = np.unwrap(np.arctan2(directions[:, 1], directions[:, 0]))
            excursion = np.abs(angles - np.median(angles[[0, -1]]))
            phases.append(np.interp(np.arange(problem.count),
                                    [row['leftFrame'] + row['alpha'] for row in rows],
                                    robust_phase_track_values(excursion.tolist())))
        excursion = np.mean(phases, axis=0)
        if np.max(excursion) > 0. and not exact_chart:
            profiles = [np.ones(problem.count), excursion / np.max(excursion), taper]
        leg_channels = np.r_[np.ones(3, dtype=bool), np.repeat([
            problem.rig.names[joint] == 'pelvis' or problem.rig.names[joint].endswith(
                ('_hip', '_knee', '_ankle', '_foot')) for joint in problem.joints], 3)]
        pose &= leg_channels[full_columns % problem.width]
        pose_frames = full_columns[pose] // problem.width
        pose_channels = full_columns[pose] % problem.width
    basis = np.zeros((len(start), len(profiles)*problem.width))
    for index, profile in enumerate(profiles):
        basis[np.flatnonzero(pose), index*problem.width + pose_channels] = profile[pose_frames]
    basis = basis[:, basis.any(axis=0)]
    if not basis.shape[1]:
        return start

    # A proposal chart can use bounds-aware, one-sided probes. The eventual
    # native full solver retains all authorized anchor coordinates.
    limits = bounds[active]
    variable = basis.any(axis=1)
    chart = csr_matrix(basis[variable])
    chart_limits = np.r_[limits[variable]-start[variable],
                         limits[variable]+start[variable]]
    # The chart only proposes a seed. Its derivatives need not repeatedly
    # evaluate the admission grid; every candidate still has to improve the
    # original dense signed rows without breaking a protected constraint.
    proposal_subdivisions = subdivisions if exact_chart else min(subdivisions, 4)
    model = problem.hard_contract_margins(initial, subdivisions=proposal_subdivisions)
    flat = model.ravel()
    width = model.shape[1]
    model_grid = model.reshape(problem.count, proposal_subdivisions, width)
    frame, family = np.indices((problem.count, width))
    weakest = ((frame*proposal_subdivisions + model_grid.argmin(axis=1))*width + family).ravel()
    satisfied = np.where(model_grid >= 0., model_grid, np.inf)
    closest = ((frame*proposal_subdivisions + satisfied.argmin(axis=1))*width + family).ravel()
    rows = np.unique(np.r_[weakest, closest[satisfied.min(axis=1).ravel() < .02]])
    derivative_samples = rows if exact_chart else slice(None)
    derivatives = np.empty((len(rows) if exact_chart else len(flat), basis.shape[1]), dtype=float)

    def replay(value, grid_subdivisions, selected_rows=None):
        if monotonic() >= deadline:
            raise TimeoutError
        if selected_rows is not None:
            return problem.evaluate_selected_rows(
                expand(value), grid_subdivisions, selected_rows)
        return problem.hard_contract_margins(expand(value), subdivisions=grid_subdivisions).ravel()

    best = start
    baseline_cost = float(np.sum(before**2))
    rank = (int(np.count_nonzero(before.max(axis=0))), baseline_cost)
    # Protect every clean family strictly, and bound already-failing families
    # by their worst and RMS deficits so single-sample boundary migration in an
    # improving failing family does not block a net restoration step.
    protected = np.broadcast_to(before.max(axis=0) == 0., base.shape)
    worst_budget = before.max(axis=0)*1.05
    rms_budget = np.mean(before**2, axis=0)*1.05**2
    try:
        with problem.hard_margin_difference_replay():
            if not np.array_equal(replay(start, proposal_subdivisions), flat):
                raise ValueError("temporal chart replay differs from the proposal base")
            probes = []
            for i, vector in enumerate(basis.T):
                step = 1e-5
                if np.any(start + step*vector > limits):
                    step = -step
                probe = start + step*vector
                if np.any(abs(probe) > limits):
                    derivatives[:, i] = 0.
                    continue
                probes.append((i, step, probe))
            selected = rows if exact_chart else None
            pooled = None
            if margin_pool is not None and probes:
                if monotonic() >= deadline:
                    raise TimeoutError
                verify_probe = (lambda: replay(probes[0][2], proposal_subdivisions, selected)
                                if selected is None
                                else replay(probes[0][2], proposal_subdivisions, selected)[selected])
                if selected is not None:
                    pooled = margin_pool.probe_rows(
                        expand(start), [(expand(probe), selected) for _, _, probe in probes],
                        proposal_subdivisions, None, verify_probe)
                elif (pool := margin_pool.get()) is not None:
                    pooled = pool.evaluate(
                        [(expand(start), proposal_subdivisions)],
                        [(expand(probe), proposal_subdivisions, None) for _, _, probe in probes],
                        verify_probe)
            for number, (i, step, probe) in enumerate(probes):
                # A pooled result is already restricted to the selected rows.
                values = (pooled[number] if pooled is not None
                          else replay(probe, proposal_subdivisions, selected))
                if pooled is not None and selected is not None:
                    derivatives[:, i] = (values - flat[selected])/step
                else:
                    derivatives[:, i] = (values[derivative_samples] - flat[derivative_samples])/step
        if not np.isfinite(derivatives).all():
            return start
        evidence.event("temporal_chart_linearized", directions=basis.shape[1],
                       phaseKeyIndex=center, sampledRows=len(rows),
                       proposalSubdivisions=proposal_subdivisions, admissionSubdivisions=subdivisions)
        for iteration in range(3):
            if monotonic() >= deadline:
                break
            negative = np.flatnonzero(flat[rows] < 0.)
            counts = np.bincount(rows[negative] % width, minlength=width)
            cost = 1./counts[rows[negative] % width]
            k = basis.shape[1]
            m_neg = len(negative)
            slack = csr_matrix((-np.ones(m_neg), (negative, np.arange(m_neg))),
                               shape=(len(rows), m_neg))
            trial_derivatives = derivatives if exact_chart else derivatives[rows]
            # Small L1 minimum-norm regularization keeps the box-constrained LP
            # from taking large null-space motions across coupled chart modes.
            reg_eye = eye(k, format="csr")
            matrix = vstack([
                hstack([-csr_matrix(trial_derivatives), slack, csr_matrix((len(rows), k))]),
                hstack([vstack([chart, -chart]), csr_matrix((2*chart.shape[0], m_neg + k))]),
                hstack([reg_eye, csr_matrix((k, m_neg)), -reg_eye]),
                hstack([-reg_eye, csr_matrix((k, m_neg)), -reg_eye]),
            ], format="csr")
            chart_radius = .08 if joint_ray_chart else .1
            fit = linprog(np.r_[np.zeros(k), cost, np.full(k, 1e-4)],
                          A_ub=matrix, b_ub=np.r_[flat[rows], chart_limits, np.zeros(2*k)],
                          bounds=[(-chart_radius, chart_radius)]*k + [(0., None)]*(m_neg + k),
                          method="highs", options={"time_limit": max(.001, deadline-monotonic())})
            if not fit.success:
                break
            direction = basis @ fit.x[:basis.shape[1]]
            witnesses = np.empty(0, dtype=int)
            fractions = (1., .5, .25, .125, .0625, .03125, .015625)
            trials = {fraction: start + fraction*direction for fraction in fractions
                      if not np.any(abs(start + fraction*direction) > limits)}
            # The nonlinear trials are independent evaluations at known points;
            # evaluate them together and still accept the first in the same
            # order the serial search would.
            pooled_values = {}
            pool = margin_pool.get() if margin_pool is not None and len(trials) >= 2 else None
            if pool is not None:
                if monotonic() >= deadline:
                    raise TimeoutError
                batch = pool.evaluate(
                    [(expand(start), proposal_subdivisions)],
                    [(expand(trial), subdivisions, None) for trial in trials.values()],
                    lambda: replay(next(iter(trials.values())), subdivisions), minimum=2)
                if batch is not None:
                    pooled_values = dict(zip(trials, batch))
            for fraction in fractions:
                if fraction not in trials:
                    continue
                trial = trials[fraction]
                values = pooled_values.get(fraction)
                if values is None:
                    values = replay(trial, subdivisions)
                failures = np.flatnonzero(protected.ravel() & (values < 0.))
                if failures.size:
                    worst = failures[np.argsort(values[failures], kind="stable")[:256]]
                    model_samples = np.minimum(
                        np.rint((worst // width) * proposal_subdivisions / subdivisions).astype(int),
                        len(model) - 1,
                    )
                    witnesses = np.union1d(witnesses, model_samples * width + worst % width)
                deficit = np.maximum(-values.reshape(base.shape), 0.)
                trial_rank = (int(np.count_nonzero(deficit.max(axis=0))), float(np.sum(deficit**2)))
                safe = (np.isfinite(values).all() and not failures.size
                        and np.all(deficit.max(axis=0) <= worst_budget)
                        and np.all(np.mean(deficit**2, axis=0) <= rms_budget))
                evidence.event("temporal_chart_trial", iteration=iteration, fraction=fraction,
                               safe=bool(safe), rank=list(trial_rank), newFailures=len(failures))
                if safe and trial_rank < rank and trial_rank[1] < baseline_cost:
                    rank, best = trial_rank, trial
                    atomic_pickle(evidence.directory / "temporal-restoration-seed.pkl", {
                        "value": expand(best), "rank": rank, "admitted": False,
                        "kind": "temporal_restoration_seed",
                    })
                    break
            if exact_chart or (joint_ray_chart and not np.array_equal(best, start)):
                # The next joint direction must be differentiated about the
                # accepted nonlinear point, not the original contact chart.
                break
            extra = np.setdiff1d(witnesses, rows)
            if not extra.size or not rank[0]:
                break
            evidence.event("temporal_chart_witness_feedback", rows=extra.tolist())
            rows = np.union1d(rows, extra)
    except TimeoutError:
        evidence.event("temporal_chart_budget_exhausted")
    except (ValueError, FloatingPointError, ArithmeticError) as error:
        evidence.event("temporal_chart_search_unavailable", detail=str(error))
    return best


CHART_STAGE_MAX_STEPS = 60  # runaway guard only; the deadline and measured progress decide
CHART_STALL_RELATIVE_IMPROVEMENT = 1e-4


def _temporal_chart_stage(restored, hard_margins, seed_step, deadline, evidence, *,
                          guard=None, clock=monotonic):
    """Alternate the coarse and exact temporal charts on measured progress.

    ``seed_step(restored, margins, exact)`` proposes a new state from ``margins``,
    which must be ``hard_margins(restored)``; the state, its margins and its cost
    are only ever replaced together. The coarse chart runs until it stagnates or
    until the last exact attempt delivered more log-improvement per second than
    the last coarse step. An attempt starts only when the time left covers
    1.25x its own measured duration; ``deadline`` is a safety boundary. The stage
    ends at the restoration's near-feasible band, not at exact zero.
    """
    def squared_deficit(margins):
        return float(np.sum(np.maximum(-margins, 0.)**2))

    def rate(before, after, seconds):
        if before <= 0. or seconds <= 0.:
            return 0.
        return float(np.log(before / max(after, 1e-300)) / seconds)

    current = hard_margins(restored)
    cost = squared_deficit(current)
    seconds = {False: None, True: None}   # last measured duration per mode
    rates = {False: None, True: None}     # last measured log-improvement per second
    coarse_stalls, exact_futile, peak_coarse_rate = 0, False, 0.
    from exercise_motion_pkg.coupled_solver_execution import NEAR_FEASIBLE_DEFICIT
    for _ in range(CHART_STAGE_MAX_STEPS):
        # Within the restoration's own near-feasible band the exact LP stages
        # finish the job in one step; more chart steps only polish noise.
        if float(np.max(np.maximum(-current, 0.))) <= NEAR_FEASIBLE_DEFICIT:
            break
        if guard is not None:
            guard(current)
        remaining = deadline - clock()
        # Exact attempts cost about twice a coarse step; use that until measured.
        estimate = {exact: (seconds[exact] if seconds[exact] is not None
                            else (2.*seconds[False] if exact and seconds[False] is not None else 5.))
                    for exact in (False, True)}
        # Diminishing coarse returns (below half its own best) justify measuring
        # the exact chart once; afterwards the two measured rates decide.
        exact_due = (coarse_stalls >= 2 or (rates[False] is not None and (
            rates[False] < .5*peak_coarse_rate if rates[True] is None
            else rates[True] > rates[False])))
        exact = exact_due and not exact_futile
        if remaining < 1.25*estimate[exact]:
            if (exact and coarse_stalls >= 2) or remaining < 1.25*estimate[False]:
                break
            exact = False
        started = clock()
        candidate = seed_step(restored, current, exact)
        elapsed = max(clock() - started, 1e-9)
        seconds[exact] = elapsed
        if np.array_equal(candidate, restored):
            rates[exact] = 0.
            evidence.event("temporal_chart_stage_step", exact=exact, accepted=False,
                           stepSeconds=elapsed, cost=cost, remaining=remaining)
            if exact:
                if coarse_stalls < 2:
                    exact_futile = True   # nothing for exact here; let coarse try again
                    coarse_stalls = 0
                    continue
                break
            if exact_futile:
                break   # both charts proposed nothing from this state
            coarse_stalls = 2
            continue
        after = hard_margins(candidate)
        new_cost = squared_deficit(after)
        rates[exact] = rate(cost, new_cost, elapsed)
        if not exact:
            peak_coarse_rate = max(peak_coarse_rate, rates[False])
        relative = (cost - new_cost) / max(cost, 1e-12)
        evidence.event("temporal_chart_stage_step", exact=exact, accepted=True,
                       stepSeconds=elapsed, cost=cost, newCost=new_cost, remaining=remaining,
                       coarseRate=rates[False], exactRate=rates[True])
        restored, current, cost = candidate, after, new_cost
        exact_futile = False
        if exact:
            coarse_stalls = 0
            if relative < CHART_STALL_RELATIVE_IMPROVEMENT:
                break
        else:
            coarse_stalls = coarse_stalls + 1 if relative < CHART_STALL_RELATIVE_IMPROVEMENT else 0
    return restored


# Every saved solve whose proposal chart reached feasibility had at most 3 failing
# hard-row families within 15 s of chart time; none of the solves still at 6 or
# more after 30 s ever became feasible. The exact stages cannot rescue a chart
# that far away, so spending the remaining budget on them only delays the failure.
CHART_FAR_AFTER_SECONDS = 45.
CHART_FAR_FAILING_FAMILIES = 6


def chart_far_from_feasible(chart_seconds, margins):
    """Whether the proposal chart is still far from feasible; also the failing family count."""
    failing = int(np.count_nonzero(np.maximum(-np.asarray(margins), 0.).max(axis=0)))
    return (chart_seconds >= CHART_FAR_AFTER_SECONDS
            and failing >= CHART_FAR_FAILING_FAMILIES), failing


def _foot_chain_local_mask(problem, active):
    """Return boolean mask of lower-body, anchor, and texture columns within active."""
    foot_chain = (
        problem._foot_chain_joint_indices()
        if callable(getattr(problem, "_foot_chain_joint_indices", None))
        else {
            idx for idx, name in enumerate(problem.rig.names)
            if name == "pelvis" or name.endswith(("_hip", "_knee", "_ankle", "_foot"))
        }
    )
    pose_channels = np.r_[np.ones(3, dtype=bool), np.repeat([
        joint in foot_chain for joint in problem.joints
    ], 3)]
    local = active.copy()
    local[:problem.pose_size] &= np.tile(pose_channels, problem.count)
    if not getattr(problem, "regions", None):
        local[problem.anchor_end:] = False
    return local


def _condition_support_articulation(problem, initial, bounds, active, deadline):
    """Project key inequalities before paying for temporal finite differences.

    Contact retraction and sole placement are frame-local. Perturb one channel
    at every key together, keeping planted leg controls fixed. Only a full
    production replay may accept the resulting trajectory.
    """
    from scipy.ndimage import gaussian_filter1d
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.anatomy_constraints import articulation_repair_margins
    from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.surface_binding import _native_side_axes_for_coordinates

    def pose(value):
        return value[:problem.pose_size].reshape(problem.count, problem.width)

    rig = problem.rig
    reference = problem.admission_context["reference"]
    sides = ("left", "right")
    columns = list(range(3))
    for side in sides:
        if side in (problem.fullsole_orientations or {}):
            continue
        for part in ("knee", "ankle", "foot"):
            joint = rig.names.index(f"{side}_{part}")
            start = 3 + 3 * problem.joints.index(joint)
            columns.extend(range(start, start + 3))
    movable = pose(active)[:, columns]
    # Scale translations to a typical foot lever arm in meters per radian.
    scale = np.where(np.asarray(columns) < 3, .2, 1.)

    def margins(value):
        reach = []
        q = problem.coordinates(
            value, reach_out=None if problem.fullsole_orientations else reach)
        points = rig.decode(q)
        axes = _native_side_axes_for_coordinates(
            rig, q, {"_nativeFootMaterialTracks": problem.tracks})
        angles = articulation_repair_margins(points, rig.names, reference)
        rows = [np.deg2rad(angles[f"{side}_{joint}"])
                for side in sides for joint in ("knee", "ankle")]
        for side in sides:
            ankle, foot = (rig.names.index(f"{side}_{joint}") for joint in ("ankle", "foot"))
            vertices = shoe_vertices(points[:, ankle], points[:, foot], axes[side],
                                     None, problem.scale, native_geometry=problem.geometry["sides"][side])
            rows.append((vertices[..., 1].min(axis=1) - problem.floor
                         + PLAYBACK_FLOOR_LIMIT_METERS) / .1)
        return np.column_stack(rows + [margin / .1 for margin in reach])

    value = initial.copy()
    # Interior targets allow for subframe interpolation and solver clearance.
    interior = .008
    for iteration in range(8):
        current = margins(value)
        if current.min() >= interior / 2:
            break
        derivatives = []
        for index, column in enumerate(columns):
            if monotonic() >= deadline:
                return None
            probe = value.copy()
            pose(probe)[:, column] += 1e-4 * movable[:, index]
            derivatives.append((margins(probe) - current) / 1e-4)
        jacobian = np.stack(derivatives, axis=-1) * scale
        # Alternating projections onto the linearized half spaces, batched
        # across keys. Smooth the correction, never the source motion.
        step = np.zeros_like(movable, dtype=float)
        for _ in range(30):
            for row, gradient in enumerate(jacobian.transpose(1, 0, 2)):
                deficit = interior - current[:, row] - (gradient * step).sum(axis=1)
                length2 = (gradient * gradient).sum(axis=1)
                step += gradient * (np.maximum(deficit, 0.) / (length2 + 1e-6))[:, None]
        correction = gaussian_filter1d(
            step * scale, max(.6, 2. - iteration * .35), axis=0,
            mode="wrap" if problem.cyclic else "nearest")
        pose(value)[:, columns] += correction * movable
        np.clip(value, -bounds, bounds, out=value)
    return value


def _improves_support_seed(before, after):
    """Compare initial guesses on the same dense rows, never grant admission."""
    if not np.isfinite(after).all():
        return False
    old, new = np.minimum(before, 0.), np.minimum(after, 0.)
    return (np.count_nonzero(new.min(axis=0)) <= np.count_nonzero(old.min(axis=0))
            and new.min() > old.min() and np.sum(new**2) < np.sum(old**2))


def _floor_offset_seed(problem, initial, bounds, local, deadline, subdivisions):
    """Correct persistent sole bias without changing frame-to-frame controls."""
    from scipy.optimize import minimize

    pose = slice(0, problem.pose_size)
    channels = np.flatnonzero(local[pose].reshape(problem.count, -1).all(axis=0))
    channels = channels[(channels >= 3) & (channels < 3 + 3 * len(problem.joints))]
    if not channels.size:
        return None

    def shifted(offset):
        value = initial.copy()
        value[pose].reshape(problem.count, -1)[:, channels] += offset
        return value

    def minimum(offset):
        return problem.hard_contract_margins(shifted(offset), subdivisions=4).ravel()

    limit = bounds[pose].reshape(problem.count, -1)[:, channels]
    start = initial[pose].reshape(problem.count, -1)[:, channels]
    limits = list(zip((-limit - start).max(axis=0), (limit - start).min(axis=0)))
    if any(low > high for low, high in limits):
        return None
    offset = np.zeros(len(channels))
    for _ in range(5):
        base = minimum(offset)
        floor = np.array([label.endswith("_native_floor") for label in problem.labels])
        rows = np.flatnonzero((base < 0.) | (np.resize(floor, base.shape) & (base < .05)))
        if not np.isfinite(base).all():
            return None
        if np.all(base >= 0.):
            candidate = shifted(offset)
            dense = problem.hard_contract_margins(candidate, subdivisions=subdivisions)
            return candidate if np.all(dense >= 0.) else None
        jac = []
        for delta in np.eye(len(offset)) * 1e-4:
            if monotonic() >= deadline:
                return None
            jac.append((minimum(offset + delta)[rows] - base[rows]) / 1e-4)
        matrix = np.asarray(jac).T
        result = minimize(lambda x: (x-offset) @ (x-offset), offset, jac=lambda x: 2 * (x-offset),
                          bounds=limits, method="SLSQP",
                          constraints={"type": "ineq", "jac": lambda x: matrix,
                                       "fun": lambda x: base[rows] + matrix @ (x - offset) - .002})
        if not result.success:
            return None
        offset = result.x
    return None


def _support_first_restoration(problem, initial, bounds, active, base, deadline,
                               evidence, *, subdivisions,
                               proposal_subdivisions=None,
                               lane_name="support-first", margin_pool=None):
    """Try lower-body contact repair before opening every rotation and texture control."""
    from exercise_motion_pkg.coupled_solver_execution import SolverEvidence, restore_feasibility

    local = _foot_chain_local_mask(problem, active)
    if not local.any() or np.array_equal(local, active):
        return initial[active].copy()
    lane = evidence.directory / lane_name
    lane.mkdir(exist_ok=True)
    local_evidence = SolverEvidence(lane)

    def full_value(reduced):
        value = initial.copy()
        value[local] = reduced
        return value

    if proposal_subdivisions is None:
        proposal_subdivisions = min(subdivisions, 4)

    def margins(reduced):
        return problem.hard_contract_margins(full_value(reduced), subdivisions=proposal_subdivisions)

    before = np.maximum(-base, 0.)
    before_cost = float(np.sum(before**2))
    before_clean = before.max(axis=0) == 0.
    before_worst = before.max(axis=0) * 1.05
    before_rms = np.mean(before**2, axis=0) * 1.05**2

    dense_stall_reference = before_cost
    dense_stalled = 0

    def dense_progress(reduced):
        nonlocal best, best_cost, dense_stall_reference, dense_stalled
        after = np.maximum(-problem.hard_contract_margins(
            full_value(reduced), subdivisions=subdivisions), 0.)
        cost = float(np.sum(after**2))
        safe = (np.isfinite(after).all()
                and not np.any(before_clean & (after.max(axis=0) > 0.))
                and np.all(after.max(axis=0) <= before_worst)
                and np.all(np.mean(after**2, axis=0) <= before_rms)
                and cost < before_cost)
        if safe and cost < best_cost:
            best, best_cost = full_value(reduced), cost
        if safe:
            if cost < dense_stall_reference * (1. - .05):
                dense_stall_reference = cost
                dense_stalled = 0
            else:
                dense_stalled += 1
                # The proposal-subdivision restoration keeps improving below
                # dense-64 resolution while its dense-64 deficit has already
                # plateaued. Stop paying for full-grid guards once the best
                # dense trajectory is within 1e-5 of the initial squared
                # deficit and four safe trials failed to improve it by 5%.
                if dense_stalled >= 4 and best_cost <= before_cost * 1e-5:
                    local_evidence.event(
                        "support_first_dense_stalled", cost=cost, bestCost=best_cost,
                        referenceCost=dense_stall_reference,
                        stalledSteps=dense_stalled)
                    raise TimeoutError("support-first dense progress stalled")
        return bool(safe)

    pattern, coloring = _observed_sparsity(
        problem, initial, proposal_subdivisions, base.shape[1], active=local,
        return_coloring_stencil=True, lazy_rows=True,
    )
    dense_row_jacobian = (
        (lambda reduced, base_margins, row_indices, bnds: _global_row_csr_jacobian(
            problem, local, full_value, reduced, base_margins, bnds, row_indices,
            proposal_subdivisions, margin_pool=margin_pool))
        if (getattr(problem, "foot_rays", None) or getattr(problem, "heights", None))
        else None)
    search_margins = margins
    search_selective = (lambda reduced, rows: problem.evaluate_selected_rows(
        full_value(reduced), proposal_subdivisions, rows))
    search_pattern = pattern
    search_coloring = coloring
    search_width = base.shape[1]
    search_dense_jac = dense_row_jacobian
    best, best_cost = initial, before_cost
    trial_guard = None if proposal_subdivisions == subdivisions else dense_progress
    try:
        solution = restore_feasibility(
            search_margins, initial[local], (-bounds[local], bounds[local]), search_pattern, deadline,
            local_evidence, checkpoint_value=full_value, max_nfev=150,
            difference_replay=problem.hard_margin_difference_replay, coloring_stencil=search_coloring,
            family_width=search_width, trial_guard=trial_guard,
            selective_margins=search_selective,
            dense_row_jacobian=search_dense_jac,
            family_protected=True,
            shared_row_groups=_shared_height_row_groups(problem),
            stall_patience=4,
            stall_min_relative_improvement=0.05,
            parallel_probe=(_parallel_hard_probe(
                margin_pool, problem, full_value, proposal_subdivisions)
                if margin_pool is not None else None),
            trial_batch=(_ParallelTrials(
                margin_pool, full_value, proposal_subdivisions, local_evidence)
                if margin_pool is not None and trial_guard is None else None),
        )
        if trial_guard is None and solution is not None:
            after = np.maximum(-margins(solution), 0.)
            cost = float(np.sum(after**2))
            if np.isfinite(after).all() and cost < best_cost:
                best, best_cost = full_value(solution), cost
    except TimeoutError:
        pass
    if trial_guard is None and (lane / "restoration.pkl").exists():
        import pickle
        ckpt = pickle.loads((lane / "restoration.pkl").read_bytes())
        ckpt_value = ckpt.get("value") if isinstance(ckpt, dict) else ckpt
        if ckpt_value is not None:
            after = np.maximum(-problem.hard_contract_margins(ckpt_value, subdivisions=subdivisions), 0.)
            cost = float(np.sum(after**2))
            if np.isfinite(after).all() and not np.any(before_clean & (after.max(axis=0) > 0.)) and cost < best_cost:
                best, best_cost = ckpt_value, cost
    evidence.event("support_first_dense_screen", selected=best_cost < before_cost,
                   initialSquaredDeficit=before_cost, candidateSquaredDeficit=best_cost)
    return best[active].copy()


def _shared_height_row_groups(problem):
    """Row -> episode id for ``ankle_height:*`` rows of episodes without a fixed height, else -1.

    Every sample row of such an episode compares its ankle Y with the SAME mean of keyframe Y, so
    the rows share one derivative row; the id is the real row ownership the LP lift relies on."""
    labels = list(problem.labels)
    width = len(labels)
    owner = np.full(width, -1, dtype=int)
    for column, label in enumerate(labels):
        if label.startswith("ankle_height:"):
            episode = int(label.split(":", 1)[1])
            heights = getattr(problem, "heights", None) or []
            if episode < len(heights) and heights[episode].get("fixedHeightMeters") is None:
                owner[column] = episode
    if not (owner >= 0).any():
        return None
    return lambda rows: owner[np.asarray(rows, dtype=int) % width]


def _foot_ray_per_frame_restoration(problem, initial, bounds, active, base, deadline,
                                    evidence, *, subdivisions, margin_pool=None):
    """Expose individual failing foot-ray exposures in unused p95 column slots."""
    from scipy.optimize._numdiff import _adjust_scheme_to_bounds, _compute_absolute_step, group_columns
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.coupled_parallel_margins import selected_rows_with_ray_exposures
    from exercise_motion_pkg.coupled_solver_execution import SolverEvidence, restore_feasibility

    local = _foot_chain_local_mask(problem, active)
    if not local.any() or np.array_equal(local, active):
        return initial[active].copy()

    width = len(problem.labels)
    n_samples = base.shape[0]
    p95_cols = {
        idx: lbl.split(":", 1)[1]
        for idx, lbl in enumerate(problem.labels)
        if lbl.startswith("observed_foot_ray_p95:") and base[:, idx].min() < 0.
    }
    if not p95_cols:
        return initial[active].copy()

    angles_deg, degen, tol = problem.foot_ray_exposure_angles(initial)
    obs_rows = problem.foot_rays["observations"]
    side_obs = {}
    for col_idx, side in p95_cols.items():
        p95_deg = tol - float(np.rad2deg(base[0, col_idx]))
        selected = [
            i for i, r in enumerate(obs_rows)
            if r["sourceSide"] == side and not degen[i] and tol < angles_deg[i] <= p95_deg + 0.25
        ]
        if len(selected) > n_samples - 1:
            selected = selected[:n_samples - 1]
        if selected:
            side_obs[col_idx] = np.asarray(selected, dtype=int)
    if not side_obs:
        return initial[active].copy()

    lane = evidence.directory / "foot-ray-per-frame"
    lane.mkdir(exist_ok=True)
    local_evidence = SolverEvidence(lane)

    def full_value(reduced):
        value = initial.copy()
        value[local] = reduced
        return value

    def aug_margins(reduced):
        val = full_value(reduced)
        m = problem.hard_contract_margins(val, subdivisions=subdivisions).copy()
        if np.all(m >= 0.):
            return m
        a_deg, a_degen, a_tol = problem.foot_ray_exposure_angles(val)
        for col_idx, obs_idx in side_obs.items():
            m[1:1 + len(obs_idx), col_idx] = np.where(
                a_degen[obs_idx], -np.pi, np.deg2rad((a_tol - 0.05) - a_deg[obs_idx])
            )
        return m

    def aug_selective(reduced, row_indices):
        return selected_rows_with_ray_exposures(
            problem, full_value(reduced), subdivisions, row_indices, side_obs)

    full_cols = np.flatnonzero(local)
    col_map = np.full(len(local), -1, dtype=np.int32)
    col_map[local] = np.arange(len(full_cols), dtype=np.int32)
    pose_cols = col_map[:problem.pose_size].reshape(problem.count, problem.width)
    foot_chain = problem._foot_chain_joint_indices()
    foot_mask = np.r_[np.ones(3, dtype=bool), np.repeat([j in foot_chain for j in problem.joints], 3)]
    foot_pose_cols = np.where(foot_mask[None, :], pose_cols, -1)
    anchors = col_map[problem.pose_size:problem.anchor_end]
    anchors = anchors[anchors >= 0]

    def aug_dense_jacobian(reduced, base_margins, row_indices, bnds):
        row_arr = np.asarray(row_indices, dtype=int)
        slot0_mask = np.array([
            (int(r % width) not in side_obs) or (int(r // width) == 0)
            for r in row_arr
        ], dtype=bool)
        handled_parts = []
        jac_total = None
        if np.any(slot0_mask):
            h0, j0 = _global_row_csr_jacobian(
                problem, local, full_value, reduced, base_margins, bnds, row_arr[slot0_mask], subdivisions,
                margin_pool=margin_pool)
            if len(h0):
                handled_parts.append(h0)
            if j0 is not None:
                jac_total = j0
        slot_k_rows = [
            int(r) for r in row_arr[~slot0_mask]
            if 1 <= int(r // width) <= len(side_obs[int(r % width)])
        ]
        if slot_k_rows:
            handled_parts.append(np.asarray(slot_k_rows, dtype=int))
            steps = _compute_absolute_step(None, reduced, base_margins, "2-point")
            steps, _ = _adjust_scheme_to_bounds(reduced, steps, 1, "1-sided", *bnds)
            s_indptr, s_cols = [0], []
            for r in slot_k_rows:
                col_idx = int(r % width)
                obs_i = int(side_obs[col_idx][int(r // width) - 1])
                f_k = int(obs_rows[obs_i]["leftFrame"])
                frames = (
                    (f_k + np.arange(-1, 3)) % problem.count
                    if problem.cyclic else np.clip(f_k + np.arange(-1, 3), 0, problem.count - 1)
                )
                cols = np.unique(np.r_[foot_pose_cols[frames].ravel(), anchors])
                cols = cols[cols >= 0]
                s_cols.append(cols)
                s_indptr.append(s_indptr[-1] + len(cols))
            s_flat = np.concatenate(s_cols) if s_cols else np.empty(0, dtype=np.int32)
            s_pat = csr_matrix(
                (np.ones(len(s_flat), dtype=bool), s_flat, np.asarray(s_indptr, dtype=np.int32)),
                shape=(len(slot_k_rows), len(reduced)),
            )
            s_csc = s_pat.tocsc()
            s_rel = np.flatnonzero(np.diff(s_csc.indptr) > 0)
            out_r, out_c, out_d = [], [], []
            if s_rel.size:
                s_groups = group_columns(s_pat[:, s_rel])
                for color in range(int(s_groups.max()) + 1):
                    g_cols = s_rel[s_groups == color]
                    if not g_cols.size:
                        continue
                    trial = reduced.copy()
                    trial[g_cols] += steps[g_cols]
                    a_deg, a_degen, a_tol = problem.foot_ray_exposure_angles(full_value(trial))
                    for col in g_cols:
                        dx = float(trial[col] - reduced[col])
                        if dx == 0.:
                            continue
                        for k_idx in s_csc.indices[s_csc.indptr[col]:s_csc.indptr[col + 1]]:
                            r = slot_k_rows[k_idx]
                            col_idx = int(r % width)
                            obs_i = int(side_obs[col_idx][int(r // width) - 1])
                            pert = -np.pi if a_degen[obs_i] else float(np.deg2rad((a_tol - 0.05) - a_deg[obs_i]))
                            deriv = (pert - float(base_margins[r])) / dx
                            if deriv != 0.:
                                out_r.append(r)
                                out_c.append(int(col))
                                out_d.append(deriv)
            jk = csr_matrix((out_d, (out_r, out_c)), shape=(len(base_margins), len(reduced)))
            jac_total = jk if jac_total is None else (jac_total + jk)
        handled = np.unique(np.concatenate(handled_parts)) if handled_parts else np.empty(0, dtype=int)
        return handled, jac_total

    pattern, coloring = _observed_sparsity(
        problem, initial, subdivisions, width, active=local,
        return_coloring_stencil=True, lazy_rows=True,
    )
    before = np.maximum(-base, 0.)
    before_cost = float(np.sum(before**2))
    before_clean = before.max(axis=0) == 0.
    best, best_cost = initial, before_cost
    try:
        solution = restore_feasibility(
            aug_margins, initial[local], (-bounds[local], bounds[local]), pattern, deadline,
            local_evidence, checkpoint_value=full_value, max_nfev=150,
            difference_replay=problem.hard_margin_difference_replay, coloring_stencil=coloring,
            family_width=width,
            selective_margins=aug_selective,
            dense_row_jacobian=aug_dense_jacobian,
            family_protected=True,
            parallel_probe=(_parallel_hard_probe(
                margin_pool, problem, full_value, subdivisions, side_obs)
                if margin_pool is not None else None),
        )
        if solution is not None:
            cand = full_value(solution)
            after = np.maximum(-problem.hard_contract_margins(cand, subdivisions=subdivisions), 0.)
            cost = float(np.sum(after**2))
            if np.isfinite(after).all() and cost < best_cost:
                best, best_cost = cand, cost
    except TimeoutError:
        pass
    if (lane / "restoration.pkl").exists():
        import pickle
        ckpt = pickle.loads((lane / "restoration.pkl").read_bytes())
        ckpt_value = ckpt.get("value") if isinstance(ckpt, dict) else ckpt
        if ckpt_value is not None:
            after = np.maximum(-problem.hard_contract_margins(ckpt_value, subdivisions=subdivisions), 0.)
            cost = float(np.sum(after**2))
            if np.isfinite(after).all() and not np.any(before_clean & (after.max(axis=0) > 0.)) and cost < best_cost:
                best, best_cost = ckpt_value, cost
    return best[active].copy()


# A soft-polish solve must be able to afford at least this many Jacobians in
# its remaining budget, otherwise it can only return its initial point.
SOFT_SOLVE_MINIMUM_JACOBIANS = 3
# The optional soft polish runs after hard feasibility is already established and
# the main trajectory solve re-optimizes everything afterwards, so it may use at most
# this share of the time still available. Without a cap it fills the whole stage
# deadline and a larger fit budget leaves the main solve less time (split squat,
# 900 s budget: soft polish 481 s, main solve 34 s).
SOFT_POLISH_MAX_SHARE = 0.25

class _LazyMarginPool:
    """Starts the shared hard-margin worker pool on first use; None when unavailable."""

    def __init__(self, problem, evidence):
        self.problem, self.evidence = problem, evidence
        self.pool, self.tried, self.lease = None, False, None
        self.gpu, self._gpu_tried = None, False

    def probe_rows(self, center_value, items, subdivisions, side_obs, verify):
        """Rows of every ``(value, rows)`` probe in order: opt-in CUDA backend (hinge and
        native-floor families), else the process pool; None when neither applies."""
        backend = self.gpu_backend()
        cuda = backend is not None and not backend.disabled
        if cuda and backend.live:
            rows = backend.evaluate(center_value, items, subdivisions, side_obs, verify)
            if rows is not None:
                return rows
        pool = self.get()
        if pool is None:
            return None
        cpu = pool.evaluate([(center_value, subdivisions)],
                            [(value, subdivisions, rows) for value, rows in items], verify, side_obs)
        if cuda and backend.shadow and cpu is not None:
            backend.evaluate(center_value, items, subdivisions, side_obs, verify, cpu_reference=cpu)
        return cpu

    def gpu_backend(self):
        """The opt-in CUDA probe backend, or None (default); CPU-only runs never import torch."""
        if not self._gpu_tried:
            self._gpu_tried = True
            from exercise_motion_pkg.coupled_gpu_probes import GpuProbeBackend, probe_backend_mode
            mode = probe_backend_mode()
            if mode != "cpu":
                self.gpu = GpuProbeBackend(self.problem, self.evidence, self, mode)

        return self.gpu

    def get(self):
        if not self.tried:
            self.tried = True
            from exercise_motion_pkg.coupled_gpu_probes import probe_backend_mode
            from exercise_motion_pkg.coupled_parallel_margins import ParallelHardMargins, requested_worker_count
            from exercise_motion_pkg.resource_budget import SolverPoolLease, solver_pool_core_capacity
            capacity = solver_pool_core_capacity()
            self.lease = SolverPoolLease(0)
            leased = self.lease.live_workers()
            requested, reason = requested_worker_count(
                probe_backend_mode() == "cuda_sampler", leased, capacity)
            self.lease.requested = requested
            workers = self.lease.acquire()
            self.evidence.event("parallel_pool_allocation", requested=requested, granted=workers,
                                reason=reason, otherLeasedWorkers=leased, capacity=capacity)
            if workers < 2:
                self.evidence.event("parallel_margins_no_machine_capacity",
                                    requested=self.lease.requested)
            else:
                try:
                    with self.evidence.phase("parallel_pool_start"):
                        from exercise_motion_pkg.coupled_solver_execution import snapshot_observed_problem
                        snapshot = snapshot_observed_problem(self.problem)
                        snapshot._difference_playback_replays = None
                        snapshot._difference_reference_samples = None
                        self.pool = ParallelHardMargins(
                            snapshot, self.evidence.directory, workers)
                except Exception as error:
                    self.evidence.event("parallel_margins_unavailable", error=repr(error))
                    self.lease.release()
        if self.pool is not None and self.pool.failed:
            self.evidence.event("parallel_margins_disabled", reason=self.pool.failure)
            self.close()
        return self.pool

    def close(self):
        if getattr(self, "gpu", None) is not None:
            self.gpu.close()
            self.gpu = None
        if self.pool is not None:
            self.pool.close()
            self.pool = None
        if getattr(self, "lease", None) is not None:
            self.lease.release()


def _parallel_hard_probe(holder, problem, full_value, subdivisions, side_obs=None):
    """Batch probe for ``restore_feasibility``: compact rows per perturbed reduced value."""
    from exercise_motion_pkg.coupled_parallel_margins import selected_rows_with_ray_exposures

    def probe(center, items):
        def verify():
            trial, rows = items[0]
            return selected_rows_with_ray_exposures(
                problem, full_value(trial), subdivisions, rows, side_obs).ravel()[rows]

        return holder.probe_rows(full_value(center),
                                 [(full_value(trial), rows) for trial, rows in items],
                                 subdivisions, side_obs, verify)
    return probe


class _ParallelTrials:
    """Ordered full-grid trial evaluation on the shared hard-margin pool.

    Workers only evaluate; the parent's reducer decides. The first speculative wave
    also recomputes the parent's own trial once, and the pool is disabled for good
    unless the worker's rows are bit-identical.
    """

    def __init__(self, holder, full_value, subdivisions, evidence):
        self.holder, self.full_value = holder, full_value
        self.subdivisions, self.evidence = subdivisions, evidence
        self.parity_pending, self.disabled = True, False

    @property
    def enabled(self):
        return not self.disabled and self.holder.get() is not None

    def submit(self, reduced_values):
        pool = self.holder.get()
        if pool is None or self.disabled:
            return None
        return pool.submit_trials(
            [(self.full_value(value), self.subdivisions) for value in reduced_values])

    def check_parity(self, future, rows):
        self.parity_pending = False
        status, payload = future.result()
        if status != "ok" or not np.array_equal(np.asarray(payload, float).ravel(), rows):
            self.disable("trial parity mismatch")

    def disable(self, reason):
        self.disabled = True
        pool = self.holder.pool
        if pool is not None:
            pool.failed, pool.failure = True, reason
        self.evidence.event("parallel_trials_disabled", reason=reason)


def _verified_parallel_joint_residual(problem, subdivisions, evidence, value):
    """A worker pool for the soft Jacobian, only if it reproduces the serial residual."""
    from exercise_motion_pkg.coupled_parallel_residual import ParallelJointResidual, default_worker_count
    from exercise_motion_pkg.coupled_solver_execution import snapshot_observed_problem

    workers = default_worker_count()
    if workers < 2:
        return None
    pool = None
    try:
        pool = ParallelJointResidual(
            snapshot_observed_problem(problem), subdivisions, evidence.directory, workers)
        expected = problem.joint_residual(value, subdivisions).ravel()
        rows = np.arange(0, len(expected), max(1, len(expected)//4096))
        if pool.verified_against(value, expected, rows):
            evidence.event("parallel_residual_enabled", workers=workers)
            return pool
        evidence.event("parallel_residual_rejected", reason="worker_residual_mismatch")
    except Exception as exc:  # The serial Jacobian remains the reference.
        evidence.event("parallel_residual_unavailable", error=type(exc).__name__,
                       message=str(exc)[:200])
    if pool is not None:
        pool.close()
    return None


def _arm_wrap_seed(problem, initial, bounds, active, margins, subdivisions, deadline):
    """Close an isolated arm wrap in local rotations, preserving the interior."""
    if not problem.cyclic or problem.count < 5 or not np.isfinite(margins).all():
        return None
    rows, columns = np.nonzero(margins < 0.)
    if not len(rows) or np.any((rows != 0) & (rows != (problem.count - 1) * subdivisions)):
        return None
    sides = set()
    for column in np.unique(columns):
        label = problem.labels[column]
        if label not in {f"loop_motion:{side}_{joint}" for side in ("left", "right")
                         for joint in ("elbow", "wrist", "hand")}:
            return None
        sides.add(label.split(":")[1].split("_")[0])
    # A joint-by-joint Cartesian correction can bend elbows through their
    # source plane. Move the chain together, tapering to zero away from wrap.
    span = min(problem.count // 4, max(2, round(.3 * problem.fps)))
    taper = np.zeros(problem.count)
    taper[:span] = .25 * (1. + np.cos(np.pi * np.arange(span) / span))
    taper[-span:] = -taper[:span][::-1]
    pose = problem.pose_coordinates(initial)
    chains = []
    for index, (joint, slot) in enumerate(zip(problem.joints, problem.slots)):
        if problem.rig.names[joint] not in {f"{side}_{part}" for side in sides
                                            for part in ("shoulder", "elbow", "wrist")}:
            continue
        rotations = Rotation.from_rotvec(pose[:, slot:slot+3])
        gap = (rotations[-1] * rotations[0].inv()).as_rotvec()
        chains.append((index, rotations, gap))
    if not chains:
        return None
    low, high = 0., 1.
    for _ in range(5):
        if monotonic() >= deadline:
            break
        fraction = (low + high) / 2
        trial = initial.copy()
        delta = trial[:problem.pose_size].reshape(problem.count, problem.width)
        for index, rotations, gap in chains:
            correction = Rotation.from_rotvec(taper[:, None] * fraction * gap)
            delta[:, 3+3*index:6+3*index] = (
                correction * rotations * problem.rotations[index].inv()).as_rotvec()
        trial[~active] = initial[~active]
        if np.any(np.abs(trial) > bounds):
            high = fraction
            continue
        tested = problem.hard_contract_margins(trial, subdivisions=subdivisions)
        if np.all(np.isfinite(tested) & (tested >= 0.)):
            return trial, tested
        if not np.isfinite(tested).all() or np.any((tested < 0.) & (margins >= 0.)):
            high = fraction
        else:
            low = fraction
    return None


def _solve_observed_trajectory_in_process(problem, initial, bounds, deadline, *,
                                         subdivisions=16, evidence, coarse_seed=False):
    """Sparse joint solve on one production candidate; dense admission is final."""
    if not isinstance(subdivisions, int) or not 2 <= subdivisions <= 16:
        raise ValueError("optimization subdivisions must be an integer from 2 to 16")
    from exercise_motion_pkg.hybrid_geometry_intent import prepare_geometry_intent
    with evidence.phase("initialization"):
        initial, geometry_intent = prepare_geometry_intent(problem, initial, bounds)
        if getattr(problem, "bench_pads", None):
            initial = problem.bench_contact_seed(initial, bounds)
        initial, reach_initialization = _condition_contact_reach_translation(
            problem, initial, bounds, subdivisions, deadline)
    evidence.checkpoint(initial, "prepared_initial")
    from exercise_motion_pkg.contact_sampling import _native_episode_by_frame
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
    # A placed full-sole frame fixes its world anchor. Letting its inferred
    # anchor variable move would shift the material track target away from the
    # exact placed geometric target, turning a 1e-5m equality into a conflict.
    fullsole_orientations = getattr(problem, 'fullsole_orientations', None)
    def _placement_orientation_frames(values):
        frames = np.asarray(values.get('frames', ()), dtype=int)
        roll_only = values.get('rollOnly')
        if roll_only is not None:
            roll_only = np.asarray(roll_only, dtype=bool)
            if roll_only.shape == frames.shape:
                frames = frames[~roll_only]
        return frames
    if fullsole_orientations:
        fullsole_frames = {
            side: {int(frame) for frame in _placement_orientation_frames(values)}
            for side, values in fullsole_orientations.items()}
        for index, ((side, _), episodes) in enumerate(problem.anchor_groups):
            frames = fullsole_frames.get(side)
            if not frames:
                continue
            affected = False
            track_episodes = problem.tracks.get(side, {}).get('episodes', ())
            for episode_index in episodes:
                try:
                    episode = track_episodes[int(episode_index)]
                    start, stop = int(episode['startFrame']), int(episode['endFrame'])
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
                if any(frame in frames for frame in range(max(0, start), stop + 1)):
                    affected = True
                    break
            if affected:
                start = problem.pose_size + 2 * index
                active[start:start + 2] = False
        # The placement projection rewrites the three leg joints on placed
        # full-sole keys; keep their pose controls fixed so their zero-gradient
        # columns cannot move the IK branch or the trust-region model.
        for side, values in fullsole_orientations.items():
            frames = _placement_orientation_frames(values)
            if not frames.size:
                continue
            joints = [problem.rig.names.index(f'{side}_{part}')
                      for part in ('knee', 'ankle', 'foot')]
            for frame in frames:
                if frame < 0 or frame >= problem.count:
                    continue
                for joint in joints:
                    if joint not in problem.joints:
                        continue
                    start = (int(frame) * problem.width + 3
                             + 3 * problem.joints.index(joint))
                    active[start:start + 3] = False
    # Keep one full state for playback/admission; remove contact-retracted
    # redundant directions only from the numerical optimization.
    evaluations = 0
    margin_pool = _LazyMarginPool(problem, evidence)

    def expand(reduced):
        value = initial.copy()
        value[active] = reduced
        return value

    def residual(reduced):
        nonlocal evaluations
        if monotonic() >= deadline:
            raise TimeoutError
        value = expand(reduced)
        rows = problem.joint_residual(value, subdivisions).ravel()
        if not np.isfinite(rows).all():
            raise ValueError("nonfinite joint image/physical trajectory residual")
        evaluations += 1
        return rows

    reason = "deadline"
    admission_reserve = None
    from exercise_motion_pkg.coupled_solver_execution import (
        SoftSolveUnaffordable, measured_least_squares, restore_feasibility)
    hard_subdivisions = 64

    def hard_margins(reduced):
        return problem.hard_contract_margins(
            expand(reduced), subdivisions=hard_subdivisions)

    try:
        with evidence.phase("hard_initial_admission"):
            initial_hard = hard_margins(initial[active])
        evidence.event("production_hard_row_families", labels=list(problem.labels),
                       subdivisions=hard_subdivisions)
        # The supervisor owns the absolute deadline. Reserve one measured dense
        # playback plus time to write the result so optimization cannot consume
        # the checkpoint's opportunity for independent admission.
        admission_reserve = 2. * evidence.totals["hard_initial_admission"] + 1.
        optimization_deadline = deadline - admission_reserve
        restored = initial[active].copy()
        failed = np.flatnonzero(np.any(initial_hard < 0., axis=0))
        if len(failed) and not coarse_seed:
            wrap = _arm_wrap_seed(problem, initial, bounds, active, initial_hard,
                                  hard_subdivisions, optimization_deadline)
            if wrap is not None:
                initial, initial_hard = wrap
                restored = initial[active].copy()
                failed = np.empty(0, dtype=int)
                evidence.checkpoint(initial, "arm_wrap_seed")
        ankle_only = fullsole_orientations and all(
            problem.labels[i] in ("immutable_articulation:left_ankle",
                                  "immutable_articulation:right_ankle") for i in failed)
        # A material pivot does not fix a shoe plane. Let the root and shoe
        # rotate together with the knee bend before the first sparse solve.
        pivot_stance = (not fullsole_orientations and problem.anchor_groups
                        and not problem.pins.any()
                        and any(problem.labels[i].endswith("_native_floor") for i in failed)
                        and any(problem.labels[i].endswith(("_material_contact", "_knee"))
                                for i in failed))
        if (not coarse_seed and problem.regions and (ankle_only or pivot_stance)
                and problem.admission_context is not None
                and len(failed) and np.isfinite(initial_hard).all()
                and optimization_deadline - monotonic() > 15.):
            with evidence.phase("support_articulation_seed"):
                seed = _condition_support_articulation(
                    problem, initial, bounds, active,
                    min(optimization_deadline, monotonic() + 10.))
                if seed is not None:
                    candidate = hard_margins(seed[active])
                    if (np.all(np.isfinite(candidate) & (candidate >= 0.))
                            or (pivot_stance and _improves_support_seed(initial_hard, candidate))):
                        initial = expand(seed[active])
                        restored = seed[active].copy()
                        initial_hard = candidate
                        failed = np.flatnonzero(np.any(candidate < 0., axis=0))
                        evidence.checkpoint(initial, "support_articulation_seed")
        if (not coarse_seed and len(failed) and np.isfinite(initial_hard).all()
                and all(problem.labels[i].endswith("_native_floor") for i in failed)
                and optimization_deadline - monotonic() > 25.):
            with evidence.phase("constant_floor_offset"):
                now = monotonic()
                seed = _floor_offset_seed(
                    problem, initial, bounds, _foot_chain_local_mask(problem, active),
                    now + min(20., (optimization_deadline - now) * .2), hard_subdivisions)
                if seed is not None:
                    restored = seed[active].copy()
                    initial_hard = hard_margins(restored)
        if not np.all(np.isfinite(initial_hard) & (initial_hard >= 0.)):
            if coarse_seed:
                # This separate non-admission lane cannot overwrite the
                # production checkpoint, even if it runs out of budget.
                seed_deadline = monotonic() + min(90., max(
                    0., (optimization_deadline - monotonic()) / 3.))
                with evidence.phase("coarse_contact_seed"):
                    restored = _coarse_contact_seed(
                        problem, initial, bounds, active, initial_hard, seed_deadline,
                        evidence, expand=expand, hard_subdivisions=hard_subdivisions)
            elif getattr(problem, 'foot_rays', None) and optimization_deadline - monotonic() >= 12.:
                chart_deadline = monotonic() + min(110., (optimization_deadline - monotonic()) * .45)
                chart_started = monotonic()

                def far_guard(current):
                    far, failing_families = chart_far_from_feasible(
                        monotonic() - chart_started, current)
                    if far:
                        evidence.event("coupled_ray_restoration_far_from_feasible",
                                       failingFamilies=failing_families,
                                       chartSeconds=monotonic() - chart_started)
                        raise TimeoutError("chart_far_from_feasible: "
                                           f"{failing_families} hard families still failing")

                with evidence.phase('coupled_ray_restoration'):
                    restored = _temporal_chart_stage(
                        restored, hard_margins,
                        lambda state, margins, exact: _temporal_restoration_seed(
                            problem, expand(state), bounds, active, margins, chart_deadline,
                            evidence, expand=expand, subdivisions=hard_subdivisions,
                            exact_chart=exact, margin_pool=margin_pool),
                        chart_deadline, evidence, guard=far_guard)
            elif optimization_deadline - monotonic() >= 80.:
                seed_deadline = min(monotonic()+55., monotonic()
                                    + (optimization_deadline-monotonic())/3.)
                with evidence.phase("temporal_restoration_seed"):
                    restored = _temporal_restoration_seed(
                        problem, initial, bounds, active, initial_hard, seed_deadline,
                        evidence, expand=expand, subdivisions=hard_subdivisions,
                        margin_pool=margin_pool)
            with evidence.phase("hard_sparsity_pattern"):
                restoration_sparse, coloring = _observed_sparsity(
                    problem, initial, hard_subdivisions, initial_hard.shape[1],
                    active=active, return_coloring_stencil=True, lazy_rows=True)
            support_columns = [
                i for i, label in enumerate(problem.labels)
                if label.endswith(("_native_floor", "_material_contact"))
                or "_contact_reach_" in label
            ]
            remaining = optimization_deadline - monotonic()
            if (not coarse_seed and not getattr(problem, 'foot_rays', None)
                    and problem.regions and remaining > 24.
                    and np.any(initial_hard[:, support_columns] < 0.)):
                seed = expand(restored)
                support_first_deadline = monotonic() + min(120., remaining * .55)
                with evidence.phase("support_first_restoration"):
                    restored = _support_first_restoration(
                        problem, seed, bounds, active, hard_margins(restored),
                        support_first_deadline, evidence,
                        subdivisions=hard_subdivisions, margin_pool=margin_pool,
                    )
            if not coarse_seed and problem.regions and optimization_deadline - monotonic() > 5.:
                after_sf = hard_margins(restored)
                failing_rows = np.flatnonzero(after_sf.ravel() < 0.)
                local = _foot_chain_local_mask(problem, active)
                if (len(failing_rows) > 0
                        and restoration_sparse[failing_rows][:, ~local[active]].nnz == 0):
                    if (getattr(problem, "foot_rays", None)
                            and all(problem.labels[int(r % initial_hard.shape[1])].startswith("observed_foot_ray_p95:")
                                    for r in failing_rows)):
                        with evidence.phase("support_first_restoration"):
                            restored = _foot_ray_per_frame_restoration(
                                problem, expand(restored), bounds, active, after_sf,
                                optimization_deadline, evidence,
                                subdivisions=hard_subdivisions, margin_pool=margin_pool,
                            )
                        after_sf = hard_margins(restored)
                        failing_rows = np.flatnonzero(after_sf.ravel() < 0.)
                    if (len(failing_rows) > 0
                            and restoration_sparse[failing_rows][:, ~local[active]].nnz == 0
                            and optimization_deadline - monotonic() > 5.):
                        dense_sf_deadline = min(optimization_deadline, monotonic() + 45.)
                        with evidence.phase("support_first_restoration"):
                            restored = _support_first_restoration(
                                problem, expand(restored), bounds, active, after_sf,
                                dense_sf_deadline, evidence,
                                subdivisions=hard_subdivisions,
                                proposal_subdivisions=hard_subdivisions,
                                lane_name="support-first-dense", margin_pool=margin_pool,
                            )
            if np.all(hard_margins(restored) >= 0.):
                pass
            else:
                dense_row_jacobian = (
                    (lambda reduced, base_margins, row_indices, bnds: _global_row_csr_jacobian(
                        problem, active, expand, reduced, base_margins, bnds, row_indices,
                        hard_subdivisions, margin_pool=margin_pool))
                    if (getattr(problem, "foot_rays", None) or getattr(problem, "heights", None))
                    else None)
                restored = restore_feasibility(
                    hard_margins, restored, (-bounds[active], bounds[active]),
                    restoration_sparse, optimization_deadline, evidence, checkpoint_value=expand,
                    difference_replay=problem.hard_margin_difference_replay,
                    coloring_stencil=coloring,
                    family_width=initial_hard.shape[1],
                    linearization_feedback=lambda current, jac, iteration:
                        _record_native_joint_leverage(problem, active, evidence, current, jac, iteration),
                    max_nfev=150,
                    phase_local_direction=lambda current, jac, step:
                        _native_phase_local_direction(problem, active, current, jac, step),
                    selective_margins=lambda reduced, rows: problem.evaluate_selected_rows(
                        expand(reduced), hard_subdivisions, rows),
                    dense_row_jacobian=dense_row_jacobian,
                    family_protected=bool(problem.regions),
                    shared_row_groups=_shared_height_row_groups(problem),
                    parallel_probe=_parallel_hard_probe(
                        margin_pool, problem, expand, hard_subdivisions),
                    trial_batch=(_ParallelTrials(
                        margin_pool, expand, hard_subdivisions, evidence)
                        if margin_pool is not None else None))
        if restored is None:
            reason = "bounded_restoration_without_feasible_checkpoint"
        else:
            # Restoration has already verified the full hard grid. Preserve
            # that result even if the soft solver runs out of time before its
            # own initial-cost evaluation or first accepted callback.
            evidence.checkpoint(expand(restored), "hard_feasible")
            soft_deadline = optimization_deadline - 8.0
            soft_deadline = min(
                soft_deadline,
                monotonic() + SOFT_POLISH_MAX_SHARE * max(0., soft_deadline - monotonic()))
            if soft_deadline - monotonic() >= 15.0:
                from exercise_motion_pkg.coupled_solver_execution import _cached_group_columns
                with evidence.phase("soft_sparsity_pattern"):
                    probe_started = monotonic()
                    initial_rows = problem.joint_residual(expand(restored), subdivisions)
                    residual_seconds = monotonic() - probe_started
                    # The representative stencil has the same colouring structure as
                    # the full pattern; use it to price the soft solve before paying
                    # for the full joint-residual pattern or the residual pool.
                    _, soft_coloring = _observed_sparsity(
                        problem, initial, subdivisions, initial_rows.shape[1], active=active,
                        return_coloring_stencil=True, lazy_rows=True)
                    soft_groups = _cached_group_columns(soft_coloring)
                try:
                    remaining_soft = soft_deadline - monotonic()
                    estimated_jacobian = residual_seconds * int(soft_groups.max() + 1)
                    if remaining_soft < SOFT_SOLVE_MINIMUM_JACOBIANS * estimated_jacobian:
                        evidence.event("soft_solve_affordability",
                                       estimatedJacobianSeconds=estimated_jacobian,
                                       remainingSeconds=remaining_soft,
                                       requiredJacobians=SOFT_SOLVE_MINIMUM_JACOBIANS)
                        raise SoftSolveUnaffordable(
                            f"{remaining_soft:.0f}s left, {SOFT_SOLVE_MINIMUM_JACOBIANS} "
                            f"Jacobians need {SOFT_SOLVE_MINIMUM_JACOBIANS * estimated_jacobian:.0f}s")
                    with evidence.phase("soft_sparsity_pattern"):
                        sparse = _observed_sparsity(
                            problem, initial, subdivisions, initial_rows.shape[1], active=active)
                    pool = _verified_parallel_joint_residual(
                        problem, subdivisions, evidence, expand(restored))
                    try:
                        fit = measured_least_squares(
                            residual, restored, (-bounds[active], bounds[active]),
                            sparse, soft_deadline, evidence, checkpoint_value=expand,
                            trial_feasible=lambda x: bool(np.all(hard_margins(x) >= 0.)),
                            parallel_residual_rows=pool.evaluate if pool else None,
                            minimum_jacobians=SOFT_SOLVE_MINIMUM_JACOBIANS,
                            groups=soft_groups)
                    finally:
                        if pool:
                            pool.close()
                except SoftSolveUnaffordable as unaffordable:
                    reason = f"hard_feasible_soft_polish_unaffordable: {unaffordable}"
                    fit = None
                # Only the checked initial point and real SciPy callback own the
                # checkpoint, including when termination follows a rejected trial.
                if fit is not None:
                    reason = str(fit.message)
            else:
                reason = "hard_feasible_without_soft_polish"
    except TimeoutError:
        pass
    finally:
        margin_pool.close()
    import pickle
    with (evidence.directory / "checkpoint.pkl").open("rb") as stream:
        checkpoint = pickle.load(stream)
    value = checkpoint["value"]
    # Independent dense production playback, including loop seam. Diagnostic
    # optimization grids may be coarser; they never reduce this admission grid.
    with evidence.phase("dense_admission"):
        problem.cache = None
        problem._difference_playback_replays = None
        if hasattr(problem, "_hinge_contexts"):
            problem._hinge_contexts.clear()
        failures = problem.diagnostics(value, hard_subdivisions)
        final_hard = problem.hard_contract_margins(value, subdivisions=hard_subdivisions)
        hard_feasible = bool(np.all(np.isfinite(final_hard) & (final_hard >= 0.)))
    report = dict(
        feasible=hard_feasible and not failures,
        status="feasible" if hard_feasible and not failures else "bounded_solver_failure",
        hardContractFeasible=hard_feasible,
        minimumHardMargin=float(np.min(final_hard)),
        infeasibilityProven=False, singleTrajectoryOwner=True,
        persistentMaterialRotations=True, sourceClockChanged=False,
        jointTemporalOptimization=True, optimizationSubdivisions=subdivisions,
        optimizedRotationJoints=[problem.rig.names[joint] for joint in problem.joints],
        reachConditioningInitialization=reach_initialization,
        inferredGeometryIntent=geometry_intent,
        admissionSubdivisions=hard_subdivisions, constraintEvaluations=evaluations,
        stopReason=reason, constraintDiagnostics=failures,
        denseAdmissionReserveSeconds=admission_reserve,
        checkpointKind=checkpoint["kind"],
        textureCorrespondence="inferred_constant_convex_whole_shoe_not_observed",
        textureRegionMembershipVerified=False,
        sourceVideoSha256=[r["sourceVideoSha256"] for r in problem.regions],
        objectiveAfter=checkpoint.get("cost"),
        solverPhaseSeconds=evidence.totals, solverPhaseCounts=evidence.counts,
        trajectoryContactTracks=problem.contact_tracks(value))
    report["inferredTextureCorrespondences"] = [
        dict(side=region["side"], regionRole=region.get("regionRole"),
             sourceVideoSha256=region["sourceVideoSha256"],
             sourceTimesSec=list(region["sourceTimesSec"]),
             shoeVertexWeights=problem.texture_weights(value, index).tolist(),
             worldXyzObserved=False, meshPointCorrespondenceObserved=False)
        for index, region in enumerate(problem.regions)]
    if getattr(problem, 'foot_rays', None):
        report['coupledSourceFootRays'] = problem.latest_foot_ray_evidence
    if not hard_feasible or failures:
        report.update(feasible=False, status="bounded_solver_failure")
        return None, None, report
    q = problem.evaluate(value, hard_subdivisions)[1]
    report["_admittedNonPoseVariables"] = value[problem.pose_size:].tolist()
    return q, q[:, :3]-problem.baseline[:, :3], report


class _ObservedRowStencil:
    """Canonical CSR row stencils without multiplying shared rows by the grid."""

    def __init__(self, row_columns, column_count):
        self._rows = row_columns
        self.shape = len(row_columns), column_count
        self.nnz = sum(map(len, row_columns))

    def __getitem__(self, indices):
        from scipy.sparse import csr_matrix

        rows = [self._rows[i] for i in indices]
        nnz = sum(map(len, rows))
        dtype = np.int32 if nnz <= np.iinfo(np.int32).max else np.int64
        indptr = np.r_[np.zeros(1, dtype=dtype),
                       np.cumsum([len(columns) for columns in rows], dtype=dtype)]
        columns = np.concatenate(rows, dtype=dtype) if rows else np.empty(0, dtype=dtype)
        return csr_matrix((np.ones(nnz, dtype=bool), columns, indptr),
                          shape=(len(rows), self.shape[1]))


def _color_payloads(problem, margin_pool, kind, values, argument, minimum=4):
    """Raw geometry for every perturbed color, on the resident pool when it pays off.

    The pooled and serial paths run the same ``derivative_payload``; the first color is
    recomputed in the parent once per pool and kind, and any difference disables the pool.
    """
    from exercise_motion_pkg.coupled_parallel_margins import derivative_payload, payloads_equal

    pool = margin_pool.get() if margin_pool is not None and len(values) >= minimum else None
    if pool is not None:
        parts = pool.derivative_payloads(kind, values, argument)
        if parts is not None:
            key = ("derivative", kind)
            if key in pool._verified:
                return parts
            if payloads_equal(parts[0], derivative_payload(kind, problem, values[0], argument)):
                pool._verified.add(key)
                return parts
            pool.failed, pool.failure = True, f"derivative payload mismatch {kind}"
    return [derivative_payload(kind, problem, value, argument) for value in values]


def _global_row_csr_jacobian(problem, active, expand, reduced, base_margins,
                             bounds, row_indices, subdivisions, margin_pool=None):
    """Exact local-colored Jacobians for global reduction rows (p95 rays & ankle heights)."""
    handled_parts = []
    jac_parts = []
    if getattr(problem, "foot_rays", None):
        h_ray, j_ray = _foot_ray_p95_csr_jacobian(
            problem, active, expand, reduced, base_margins, bounds, row_indices,
            margin_pool=margin_pool)
        if h_ray is not None and len(h_ray):
            handled_parts.append(h_ray)
        if j_ray is not None:
            jac_parts.append(j_ray)
    if getattr(problem, "heights", None):
        h_ah, j_ah = _ankle_height_csr_jacobian(
            problem, active, expand, reduced, base_margins, bounds, row_indices, subdivisions,
            margin_pool=margin_pool)
        if h_ah is not None and len(h_ah):
            handled_parts.append(h_ah)
        if j_ah is not None:
            jac_parts.append(j_ah)
    if not handled_parts:
        return np.empty(0, dtype=int), None
    handled = np.unique(np.concatenate(handled_parts))
    if not jac_parts:
        return handled, None
    jac = jac_parts[0] if len(jac_parts) == 1 else (jac_parts[0] + jac_parts[1])
    return handled, jac


def _assemble_ankle_height_derivatives(active_rows, height_episodes, base_sampled, s_pattern,
                                       s_colors, sampled_slabs, pert_mean_by_ep, actual_dx,
                                       base_margins, tile_entries=4_000_000):
    """Vectorized exact twin of the per-row dictionary assembly.

    Per active row the entries are the union of its structural sample columns and its
    episode's mean-affected columns; a missing side keeps the base sample/episode height.
    Arithmetic, ordering (active-row major, column ascending) and the dx/derivative filters
    match the dictionary loop element for element.
    """
    n_active = len(active_rows)
    empty = (np.empty(0, dtype=np.int32), np.empty(0, dtype=np.int32), np.empty(0, dtype=float))
    if not n_active:
        return empty
    n_cols = len(actual_dx)
    row_ids = np.asarray([row for row, _, _, _ in active_rows], dtype=np.int64)
    episode_of = np.asarray([ep for _, _, _, ep in active_rows], dtype=np.int64)
    joint_of = np.asarray([height_episodes[ep]["jointIndex"] for ep in episode_of], dtype=np.int64)
    base_s = np.asarray(base_sampled)[np.arange(n_active), joint_of, 1].astype(float)

    # Sample side: every structural (row, column) pair carries its color's perturbed Y.
    counts = np.diff(s_pattern.indptr)
    sample_rows = np.repeat(np.arange(n_active, dtype=np.int64), counts)
    sample_cols = np.asarray(s_pattern.indices, dtype=np.int64)
    sample_vals = np.empty(sample_cols.size, dtype=float)
    if sample_cols.size:
        color_of_col = np.full(n_cols, -1, dtype=np.int64)
        for color, columns in enumerate(s_colors):
            color_of_col[columns] = color
        colors = color_of_col[sample_cols]
        assert (colors >= 0).all(), "structural sample column without a perturbation color"
        sample_vals = sampled_slabs[colors, sample_rows]

    keys, derivs = [], []
    for ep_idx in np.unique(episode_of):
        rows = np.flatnonzero(episode_of == ep_idx)
        mean_map = pert_mean_by_ep.get(int(ep_idx)) or {}
        mean_cols = np.fromiter(sorted(mean_map), dtype=np.int64, count=len(mean_map))
        mean_vals = np.asarray([mean_map[int(c)] for c in mean_cols], dtype=float)
        height = float(height_episodes[int(ep_idx)]["heightMeters"])
        per_row = max(1, mean_cols.size + int(counts[rows].max()))
        tile = max(1, tile_entries // per_row)
        in_episode = np.zeros(n_active, dtype=bool)
        for start in range(0, rows.size, tile):
            tile_rows = rows[start:start + tile]
            in_episode[:] = False
            in_episode[tile_rows] = True
            selected = in_episode[sample_rows]
            key_s = sample_rows[selected] * n_cols + sample_cols[selected]
            val_s = sample_vals[selected]
            key_m = (tile_rows[:, None] * n_cols + mean_cols[None, :]).ravel()
            val_m = np.tile(mean_vals, tile_rows.size)
            union = np.union1d(key_s, key_m)
            rows_u, cols_u = union // n_cols, union % n_cols
            base_margin = base_margins[row_ids[rows_u]]
            s_arr = base_s[rows_u].copy()
            s_arr[np.searchsorted(union, key_s)] = val_s
            m_arr = np.full(union.size, height)
            m_arr[np.searchsorted(union, key_m)] = val_m
            dx = actual_dx[cols_u]
            keep = dx != 0.
            pert_margin = (1e-5 - np.abs(s_arr - m_arr)) / .1
            with np.errstate(divide="ignore", invalid="ignore"):
                deriv = (pert_margin - base_margin) / np.where(keep, dx, 1.)
            keep &= deriv != 0.
            keys.append(union[keep])
            derivs.append(deriv[keep])
    if not keys:
        return empty
    key = np.concatenate(keys)
    deriv = np.concatenate(derivs)
    order = np.argsort(key, kind="stable")      # active-row major, column ascending, like the loop
    key, deriv = key[order], deriv[order]
    return (row_ids[key // n_cols].astype(np.int32), (key % n_cols).astype(np.int32), deriv)


def _ankle_height_csr_jacobian(problem, active, expand, reduced, base_margins,
                               bounds, row_indices, subdivisions, margin_pool=None):
    """Exact 1-frame + 4-frame colored Jacobian for relative ankle_height:* rows."""
    from scipy.optimize._numdiff import (
        _adjust_scheme_to_bounds, _compute_absolute_step, group_columns,
    )
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.sole_orientation import _resolve_ankle_height_episodes

    width = len(problem.labels)
    row_indices = np.asarray(row_indices, dtype=int)
    ah_cols = {
        idx: int(lbl.split(":", 1)[1])
        for idx, lbl in enumerate(problem.labels)
        if lbl.startswith("ankle_height:")
    }
    if not ah_cols:
        return np.empty(0, dtype=int), None
    handled_mask = np.isin(row_indices % width, list(ah_cols))
    handled_rows = row_indices[handled_mask]
    if not handled_rows.size:
        return handled_rows, None

    _, base_points, _, _, base_payload = problem._prepare_evaluation_payload(expand(reduced))
    height_episodes = (_resolve_ankle_height_episodes(problem.heights, base_points)
                       if problem.regions else problem.heights)

    full_columns = np.flatnonzero(active)
    column_map = np.full(len(active), -1, dtype=np.int32)
    column_map[active] = np.arange(len(full_columns), dtype=np.int32)
    pose_columns = column_map[:problem.pose_size].reshape(problem.count, problem.width)
    foot_chain = problem._foot_chain_joint_indices()
    foot_mask = np.r_[np.ones(3, dtype=bool), np.repeat([j in foot_chain for j in problem.joints], 3)]
    foot_pose_columns = np.where(foot_mask[None, :], pose_columns, -1)
    anchors = column_map[problem.pose_size:problem.anchor_end]
    anchors = anchors[anchors >= 0]

    steps = _compute_absolute_step(None, reduced, base_margins, "2-point")
    steps, _ = _adjust_scheme_to_bounds(reduced, steps, 1, "1-sided", *bounds)
    actual_dx = np.empty(len(reduced), dtype=float)
    for col in range(len(reduced)):
        actual_dx[col] = (reduced[col] + steps[col]) - reduced[col]

    active_rows = []
    for row_idx in handled_rows:
        sample = int(row_idx // width)
        ep_idx = ah_cols[int(row_idx % width)]
        ep = height_episodes[ep_idx]
        cursor = float(sample // subdivisions + (sample % subdivisions) / subdivisions)
        if not problem.cyclic:
            cursor = min(cursor, float(problem.count - 1))
        if ep["startFrame"] <= cursor <= ep["endFrame"]:
            active_rows.append((int(row_idx), sample, cursor, ep_idx))
    if not active_rows:
        return handled_rows, csr_matrix((len(base_margins), len(reduced)))

    needed_eps = sorted({ep_idx for _, _, _, ep_idx in active_rows})
    pert_mean_by_ep = {ep_idx: {} for ep_idx in needed_eps}
    unfixed_eps = [ep_idx for ep_idx in needed_eps
                   if height_episodes[ep_idx].get("fixedHeightMeters") is None]
    if unfixed_eps:
        all_frames = sorted({
            frame
            for ep_idx in unfixed_eps
            for frame in range(height_episodes[ep_idx]["startFrame"],
                               height_episodes[ep_idx]["endFrame"] + 1)
        })
        frame_to_p_row = {f: i for i, f in enumerate(all_frames)}
        p_indptr, p_cols = [0], []
        for frame in all_frames:
            cols = np.unique(np.r_[foot_pose_columns[frame], anchors])
            cols = cols[cols >= 0]
            p_cols.append(cols)
            p_indptr.append(p_indptr[-1] + len(cols))
        p_flat = np.concatenate(p_cols) if p_cols else np.empty(0, dtype=np.int32)
        p_pattern = csr_matrix(
            (np.ones(len(p_flat), dtype=bool), p_flat, np.asarray(p_indptr, dtype=np.int32)),
            shape=(len(all_frames), len(reduced)),
        )
        p_csc = p_pattern.tocsc()
        p_relevant = np.flatnonzero(np.diff(p_csc.indptr) > 0)
        if p_relevant.size:
            p_groups = group_columns(p_pattern[:, p_relevant])
            p_colors = [p_relevant[p_groups == color]
                        for color in range(int(p_groups.max()) + 1)]
            p_colors = [cols for cols in p_colors if cols.size]
            p_trials = []
            for g_cols in p_colors:
                trial = reduced.copy()
                trial[g_cols] += steps[g_cols]
                p_trials.append(expand(trial))
            joint_list = sorted({height_episodes[e]["jointIndex"] for e in unfixed_eps})
            joint_slot = {joint: slot for slot, joint in enumerate(joint_list)}
            for g_cols, pert_y in zip(p_colors, _color_payloads(
                    problem, margin_pool, "points_y", p_trials, joint_list)):
                for col in g_cols:
                    affected_p_rows = p_csc.indices[p_csc.indptr[col]:p_csc.indptr[col + 1]]
                    affected_frames = {all_frames[r] for r in affected_p_rows}
                    for ep_idx in unfixed_eps:
                        ep = height_episodes[ep_idx]
                        start_f, end_f = ep["startFrame"], ep["endFrame"]
                        overlap = [f for f in affected_frames if start_f <= f <= end_f]
                        if not overlap:
                            continue
                        j_idx = ep["jointIndex"]
                        vals = base_points[start_f:end_f + 1, j_idx, 1].copy()
                        for f in overlap:
                            vals[f - start_f] = pert_y[f, joint_slot[j_idx]]
                        pert_mean_by_ep[ep_idx][int(col)] = float(np.mean(vals))

    unique_cursors = np.asarray([c for _, _, c, _ in active_rows], dtype=float)
    base_sampled, _, _ = _sample_playback_domain(
        base_payload, unique_cursors, cyclic=problem.cyclic)
    s_indptr, s_cols = [0], []
    for _, _, cursor, _ in active_rows:
        f_k = int(np.floor(cursor))
        stencil_frames = (
            (f_k + np.arange(-1, 3)) % problem.count
            if problem.cyclic else np.clip(f_k + np.arange(-1, 3), 0, problem.count - 1)
        )
        cols = np.unique(np.r_[foot_pose_columns[stencil_frames].ravel(), anchors])
        cols = cols[cols >= 0]
        s_cols.append(cols)
        s_indptr.append(s_indptr[-1] + len(cols))
    s_flat = np.concatenate(s_cols) if s_cols else np.empty(0, dtype=np.int32)
    s_pattern = csr_matrix(
        (np.ones(len(s_flat), dtype=bool), s_flat, np.asarray(s_indptr, dtype=np.int32)),
        shape=(len(active_rows), len(reduced)),
    )
    s_csc = s_pattern.tocsc()
    s_relevant = np.flatnonzero(np.diff(s_csc.indptr) > 0)
    s_colors = []
    sampled_slabs = None
    if s_relevant.size:
        s_groups = group_columns(s_pattern[:, s_relevant])
        s_colors = [s_relevant[s_groups == color] for color in range(int(s_groups.max()) + 1)]
        s_colors = [cols for cols in s_colors if cols.size]
        s_trials = []
        for g_cols in s_colors:
            trial = reduced.copy()
            trial[g_cols] += steps[g_cols]
            s_trials.append(expand(trial))
        sample_joints = sorted({height_episodes[ep_idx]["jointIndex"]
                                for _, _, _, ep_idx in active_rows})
        sample_slot = {joint: slot for slot, joint in enumerate(sample_joints)}
        slot_of_row = np.asarray([sample_slot[height_episodes[ep_idx]["jointIndex"]]
                                  for _, _, _, ep_idx in active_rows], dtype=np.intp)
        row_range = np.arange(len(active_rows))

        def cpu_slabs(colors):
            # One compact [color, active row] slab holding each row's own joint Y. (Sampling only
            # each color's touched cursors was measured at 84% of all rows: not worth a new path.)
            return np.stack([
                np.asarray(pert_y)[row_range, slot_of_row]
                for pert_y in _color_payloads(
                    problem, margin_pool, "sampled_y", [s_trials[i] for i in colors],
                    (sample_joints, unique_cursors))])

        sampled_slabs = cpu_slabs(range(len(s_colors)))

    def build(slabs):
        rows, cols, data = _assemble_ankle_height_derivatives(
            active_rows, height_episodes, base_sampled, s_pattern, s_colors, slabs,
            pert_mean_by_ep, actual_dx, base_margins)
        jac = csr_matrix(
            (np.asarray(data, dtype=float),
             (np.asarray(rows, dtype=np.int32), np.asarray(cols, dtype=np.int32))),
            shape=(len(base_margins), len(reduced)),
        )
        jac.eliminate_zeros()
        return jac

    return handled_rows, build(sampled_slabs)


def _foot_ray_p95_csr_jacobian(problem, active, expand, reduced, base_margins,
                               bounds, row_indices, margin_pool=None):
    """Exact local-exposure colored finite-difference Jacobian for p95 foot rays."""
    from scipy.optimize._numdiff import (
        _adjust_scheme_to_bounds, _compute_absolute_step, group_columns,
    )
    from scipy.sparse import csr_matrix

    width = len(problem.labels)
    row_indices = np.asarray(row_indices, dtype=int)
    p95_cols = {
        idx: lbl.split(":", 1)[1]
        for idx, lbl in enumerate(problem.labels)
        if lbl.startswith("observed_foot_ray_p95:")
    }
    if not p95_cols:
        return np.empty(0, dtype=int), None
    handled_mask = np.isin(row_indices % width, list(p95_cols))
    handled_rows = row_indices[handled_mask]
    if not handled_rows.size:
        return handled_rows, None
    sample0_rows = [(int(r), p95_cols[int(r % width)]) for r in handled_rows if r // width == 0]
    if not sample0_rows:
        return handled_rows, csr_matrix((len(base_margins), len(reduced)))

    obs_rows = problem.foot_rays["observations"]
    obs_sides = np.asarray([row["sourceSide"] for row in obs_rows])
    base_angles, base_degen, tolerance = problem.foot_ray_exposure_angles(expand(reduced))
    base_margin_by_side = {}
    for _, side in sample0_rows:
        if side in base_margin_by_side:
            continue
        side_mask = obs_sides == side
        base_margin_by_side[side] = (
            -np.pi if base_degen[side_mask].any()
            else float(np.deg2rad(tolerance - np.percentile(base_angles[side_mask], 95))))

    full_columns = np.flatnonzero(active)
    column_map = np.full(len(active), -1, dtype=np.int32)
    column_map[active] = np.arange(len(full_columns), dtype=np.int32)
    pose_columns = column_map[:problem.pose_size].reshape(problem.count, problem.width)
    foot_chain = problem._foot_chain_joint_indices()
    foot_mask = np.r_[np.ones(3, dtype=bool), np.repeat([j in foot_chain for j in problem.joints], 3)]
    foot_pose_columns = np.where(foot_mask[None, :], pose_columns, -1)
    anchors = column_map[problem.pose_size:problem.anchor_end]
    anchors = anchors[anchors >= 0]

    n_obs = len(obs_rows)
    indptr = [0]
    exp_cols = []
    for obs in obs_rows:
        f_k = int(obs["leftFrame"])
        stencil_frames = (
            (f_k + np.arange(-1, 3)) % problem.count
            if problem.cyclic else np.clip(f_k + np.arange(-1, 3), 0, problem.count - 1)
        )
        cols = np.unique(np.r_[foot_pose_columns[stencil_frames].ravel(), anchors])
        cols = cols[cols >= 0]
        exp_cols.append(cols)
        indptr.append(indptr[-1] + len(cols))
    flat_cols = np.concatenate(exp_cols) if exp_cols else np.empty(0, dtype=np.int32)
    e_pattern = csr_matrix(
        (np.ones(len(flat_cols), dtype=bool), flat_cols, np.asarray(indptr, dtype=np.int32)),
        shape=(n_obs, len(reduced)),
    )
    e_csc = e_pattern.tocsc()
    relevant_cols = np.flatnonzero(np.diff(e_csc.indptr) > 0)
    if not relevant_cols.size:
        return handled_rows, csr_matrix((len(base_margins), len(reduced)))
    ray_groups = group_columns(e_pattern[:, relevant_cols])
    steps = _compute_absolute_step(None, reduced, base_margins, "2-point")
    steps, _ = _adjust_scheme_to_bounds(reduced, steps, 1, "1-sided", *bounds)

    out_rows, out_cols, out_data = [], [], []
    side_masks = {side: (obs_sides == side) for _, side in sample0_rows}
    ray_colors = [relevant_cols[ray_groups == color] for color in range(int(ray_groups.max()) + 1)]
    ray_colors = [cols for cols in ray_colors if cols.size]
    ray_trials = []
    for group_cols in ray_colors:
        trial = reduced.copy()
        trial[group_cols] += steps[group_cols]
        ray_trials.append(trial)
    ray_payloads = _color_payloads(
        problem, margin_pool, "ray", [expand(trial) for trial in ray_trials], None)
    for group_cols, trial, (pert_angles, pert_degen) in zip(ray_colors, ray_trials, ray_payloads):
        for col in group_cols:
            dx = float(trial[col] - reduced[col])
            if dx == 0.:
                continue
            affected = e_csc.indices[e_csc.indptr[col]:e_csc.indptr[col + 1]]
            for row_idx, side in sample0_rows:
                affected_side = affected[obs_sides[affected] == side]
                if not affected_side.size:
                    continue
                vals = base_angles.copy()
                degen = base_degen.copy()
                vals[affected_side] = pert_angles[affected_side]
                degen[affected_side] = pert_degen[affected_side]
                mask = side_masks[side]
                pert_margin = (
                    -np.pi if degen[mask].any()
                    else float(np.deg2rad(tolerance - np.percentile(vals[mask], 95))))
                deriv = (pert_margin - base_margin_by_side[side]) / dx
                if deriv != 0.:
                    out_rows.append(row_idx)
                    out_cols.append(int(col))
                    out_data.append(deriv)
    jac = csr_matrix(
        (np.asarray(out_data, dtype=float),
         (np.asarray(out_rows, dtype=np.int32), np.asarray(out_cols, dtype=np.int32))),
        shape=(len(base_margins), len(reduced)),
    )
    jac.eliminate_zeros()
    return handled_rows, jac


def _observed_sparsity(problem, initial, subdivisions, row_width, *, active=None,
                       return_coloring_stencil=False, lazy_rows=False):
    """Keep global anchor dependencies, but texture weights own one region."""
    from scipy.sparse import csr_matrix

    if lazy_rows and not return_coloring_stencil:
        raise ValueError("lazy restoration sparsity requires a compact coloring stencil")
    if not problem.regions and not getattr(problem, "heights", None) and not getattr(problem, "foot_rays", None):
        # The previous Kronecker/COO construction, global dense anchor matrix,
        # hstack and final column slice each materialized the entire 64x grid.
        # Write the same row stencil directly in its final reduced column space.
        if active is None:
            active = np.ones(len(initial), dtype=bool)
        column_map = np.full(len(initial), -1, dtype=np.int32)
        column_map[active] = np.arange(np.count_nonzero(active), dtype=np.int32)
        pose_columns = column_map[:problem.pose_size].reshape(problem.count, problem.width)
        anchor_columns = column_map[problem.pose_size:problem.anchor_end]
        # Exact per-family windows for fps >= 30: generic rows depend on frames
        # f-1..f+2 and loop-motion rows on f-2..f+1 (the detector residual at
        # times[k+2] is a 4-sample stencil k..k+3), so their union is -2..+2.
        # Slower inputs are resampled by PCHIP and keep the wider -3..+3 window.
        window = (-2, -1, 0, 1, 2) if float(getattr(problem, "fps", 30.)) >= 30. else tuple(range(-3, 4))
        offsets = np.asarray(window, dtype=np.int64)
        per_frame = []
        for frame in range(problem.count):
            neighbors = (frame + offsets) % problem.count
            columns = np.unique(np.r_[pose_columns[neighbors].ravel(), anchor_columns])
            per_frame.append(columns[columns >= 0])
        block_rows = subdivisions * row_width
        if lazy_rows:
            sparse = _ObservedRowStencil(
                [columns for columns in per_frame for _ in range(block_rows)],
                np.count_nonzero(active))
            return sparse, sparse[np.arange(problem.count) * block_rows]
        sizes = np.repeat([len(columns) for columns in per_frame], block_rows)
        nnz = int(sizes.sum())
        index_dtype = np.int32 if nnz <= np.iinfo(np.int32).max else np.int64
        indptr = np.r_[np.zeros(1, dtype=index_dtype), np.cumsum(sizes, dtype=index_dtype)]
        indices = np.empty(nnz, dtype=index_dtype)
        for frame, columns in enumerate(per_frame):
            start, end = indptr[frame * block_rows], indptr[(frame + 1) * block_rows]
            indices[start:end].reshape(block_rows, len(columns))[:] = columns
        sparse = csr_matrix((np.ones(nnz, dtype=bool), indices, indptr),
                            shape=(len(sizes), np.count_nonzero(active)))
        if return_coloring_stencil:
            return sparse, sparse[np.arange(problem.count) * block_rows]
        return sparse

    if active is None:
        active = np.ones(len(initial), dtype=bool)
    column_map = np.full(len(initial), -1, dtype=np.int32)
    column_map[active] = np.arange(np.count_nonzero(active), dtype=np.int32)
    pose_columns = column_map[:problem.pose_size].reshape(problem.count, problem.width)
    foot_chain = problem._foot_chain_joint_indices()
    foot_mask = np.r_[np.ones(3, dtype=bool), np.repeat([j in foot_chain for j in problem.joints], 3)]
    foot_pose_columns = np.where(foot_mask[None, :], pose_columns, -1)
    anchors = column_map[problem.pose_size:problem.anchor_end]
    anchors = anchors[anchors >= 0]
    sample_count = problem.count * subdivisions
    exceptions = {}
    for index, region in enumerate(problem.regions):
        texture_start = problem.anchor_end + index * problem.texture_vertex_count
        texture = column_map[texture_start:texture_start + problem.texture_vertex_count]
        for kind in ("image", "reach"):
            label = problem.labels.index(f"region_{kind}:{index}")
            exceptions[label] = {}
            for cursor in region["cursors"]:
                sample = min(round(float(cursor)*subdivisions), sample_count-1)
                columns = exceptions[label].setdefault(sample, set(anchors))
                queries = (cursor, region["cursors"][0]) if kind == "image" else (cursor,)
                for query in queries:
                    first = int(np.floor(query))
                    keys = [first] if float(query).is_integer() else np.arange(first-2, first+3)
                    columns.update(foot_pose_columns[np.asarray(keys) % problem.count].ravel())
                if kind == "image":
                    columns.update(texture)
    if getattr(problem, "foot_rays", None) and "observed_foot_ray_reach" in problem.labels:
        reach_label = problem.labels.index("observed_foot_ray_reach")
        exceptions[reach_label] = {}
        for row in problem.foot_rays["observations"]:
            cursor = float(row["leftFrame"] + row["alpha"])
            sample = min(round(cursor * subdivisions), sample_count - 1)
            first = int(row["leftFrame"])
            keys = np.arange(first - 1, first + 3)
            keys = keys % problem.count if problem.cyclic else np.clip(keys, 0, problem.count - 1)
            columns = exceptions[reach_label].setdefault(sample, set(anchors))
            columns.update(foot_pose_columns[keys].ravel())
    # A true percentile can change witness at any exposure. Its single scalar
    # row depends on all leg/pelvis pose and anchor controls, not on slot 0.
    for label, name in enumerate(problem.labels):
        if name.startswith('observed_foot_ray_p95:'):
            exceptions[label] = {0: set(foot_pose_columns.ravel()) | set(anchors) - {-1}}
    for index, episode in enumerate(getattr(problem, 'heights', ())):
        if episode.get('fixedHeightMeters') is not None:
            continue
        label = f'ankle_height:{index}'
        if label not in problem.labels:
            continue
        start, end = episode['startFrame'], episode['endFrame']
        keys = np.arange(start - 3, end + 4)
        if problem.cyclic:
            keys %= problem.count
        else:
            keys = np.clip(keys, 0, problem.count - 1)
        columns = np.unique(np.r_[foot_pose_columns[keys].ravel(), anchors])
        columns = columns[columns >= 0]
        exceptions[problem.labels.index(label)] = {
            sample: columns for sample in range(start*subdivisions, end*subdivisions+1)}
    # Reuse the same global stencil for all samples in an unresolved episode.
    for samples in exceptions.values():
        for sample, columns in samples.items():
            if isinstance(columns, set):
                samples[sample] = np.asarray(sorted(columns - {-1}), dtype=np.int32)
    per_frame_4 = []
    per_frame_7 = []
    per_frame_loop = []
    foot_per_frame_4 = []
    # A loop-motion detector residual at times[k+2] uses samples k..k+3, i.e.
    # frames f-2..f+1 for the row located at frame f; slower (PCHIP-resampled)
    # inputs keep the conservative -3..+3 window.  The non-label soft residual
    # columns (joint_residual smoothness terms) keep the wide -3..+3 window.
    loop_offsets = (np.array([-2, -1, 0, 1], dtype=np.int64)
                    if float(getattr(problem, "fps", 30.)) >= 30.
                    else np.arange(-3, 4, dtype=np.int64))
    for frame in range(problem.count):
        neighbors_4 = (frame + np.arange(-1, 3)) % problem.count
        neighbors_7 = (frame + np.arange(-3, 4)) % problem.count
        neighbors_loop = (frame + loop_offsets) % problem.count
        columns_4 = np.unique(np.r_[pose_columns[neighbors_4].ravel(), anchors])
        per_frame_4.append(columns_4[columns_4 >= 0])
        columns_7 = np.unique(np.r_[pose_columns[neighbors_7].ravel(), anchors])
        per_frame_7.append(columns_7[columns_7 >= 0])
        columns_loop = np.unique(np.r_[pose_columns[neighbors_loop].ravel(), anchors])
        per_frame_loop.append(columns_loop[columns_loop >= 0])
        foot_columns = np.unique(np.r_[foot_pose_columns[neighbors_4].ravel(), anchors])
        foot_per_frame_4.append(foot_columns[foot_columns >= 0])
    lower_body_labels = {
        label for label, name in enumerate(problem.labels)
        if label < row_width and (
            name.endswith(("_native_floor", "_material_contact"))
            or "_unrepaired_contact_reach_" in name
            or (name.startswith("immutable_articulation:") and name.endswith(("_knee", "_ankle"))))
    }
    n_hard = len(problem.labels)
    loop_labels = {
        label for label, name in enumerate(problem.labels)
        if label < row_width and name.startswith("loop_motion:")
    }
    stencil_7_labels = set(range(n_hard, row_width))
    groups = []
    for sample in range(sample_count):
        frame = sample // subdivisions
        generic_4 = per_frame_4[frame]
        generic_7 = per_frame_7[frame]
        generic_loop = per_frame_loop[frame]
        foot_generic = foot_per_frame_4[frame]
        groups.extend(
            exceptions[label].get(sample, anchors)
            if label in exceptions else (
                foot_generic if label in lower_body_labels else (
                    generic_7 if label in stencil_7_labels else (
                        generic_loop if label in loop_labels else generic_4)))
            for label in range(row_width))
    stencils = _ObservedRowStencil(groups, np.count_nonzero(active))
    sparse = stencils if lazy_rows else stencils[np.arange(len(groups))]
    if not return_coloring_stencil:
        return sparse
    labels = sorted(label for label in exceptions if label < row_width)
    special_labels = stencil_7_labels | loop_labels
    generic = next((label for label in range(row_width)
                    if label not in exceptions and label not in lower_body_labels
                    and label not in special_labels), None)
    generic_7_rep = next((label for label in range(row_width)
                          if label not in exceptions and label in stencil_7_labels), None)
    generic_loop_rep = next((label for label in range(row_width)
                             if label not in exceptions and label in loop_labels), None)
    lower_generic = next((label for label in range(row_width)
                          if label not in exceptions and label in lower_body_labels), None)
    representative = []
    for representative_label in (generic, generic_7_rep, generic_loop_rep, lower_generic):
        if representative_label is not None:
            representative.extend(
                (np.arange(problem.count) * subdivisions * row_width + representative_label).tolist())
    for label in labels:
        samples = sorted(exceptions[label])
        unique = {id(exceptions[label][sample]): sample for sample in samples}
        representative.extend(sample * row_width + label for sample in unique.values())
        if len(samples) < sample_count:
            # Every unobserved row has the same anchor-only stencil.
            observed = exceptions[label]
            representative.append(next(i for i in range(sample_count) if i not in observed)
                                  * row_width + label)
    return sparse, sparse[np.asarray(representative, dtype=int)]
