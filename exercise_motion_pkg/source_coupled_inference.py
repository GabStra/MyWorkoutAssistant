"""Bounded inferred geometry fitting through the actual serialized rig sampler.

This objective does not grant source admission. All assumptions and unknown
support intervals survive materialization, and full independent gates remain
mandatory after optimization.
"""
from copy import deepcopy
from dataclasses import asdict, dataclass
import hashlib
import json
from time import monotonic
from tempfile import NamedTemporaryFile

import numpy as np
from scipy.spatial.transform import Rotation

from .controlled_motion import FixedRig
from .coupled_trajectory_initialization import ProductionTrajectory
from .equipment_constraints import (
    _sampled_grasp_collision_from_surfaces, grasp_contact_points,
    conditional_two_contact_poses, sample_shared_object_contacts, equipment_attachment_points,
    scale_shared_object_geometry, sampled_grasp_collision,
    grasp_object_surface_preflight,
)
from .foot_geometry import sample_material_foot_points
from .physical_validation import (
    SPAN_TOLERANCE_METERS, SPAN_TOLERANCE_RATIO, anatomical_structure_residuals,
    span_rigidity_violations,
)
from .rig_playback import _native_sampling_rig, decode_rig, sample_rig
from .source_coupled_coordinates import SourceCoupledCoordinates, periodic_source_basis
from .source_support_timeline import support_height_margins


@dataclass(frozen=True)
class RegisteredPeriodicProposal:
    """Source-bound fit evidence and execution policy; no holdout pixels."""

    source_digest: str
    hypotheses_json: bytes
    support_mapping: tuple[tuple[str, str], ...]
    object_holdout_frames: tuple[int, ...]
    directory: str
    runtime: str
    memory_limit_bytes: int

    def __post_init__(self):
        if (not isinstance(self.source_digest, str) or len(self.source_digest) != 64
                or any(c not in "0123456789abcdef" for c in self.source_digest)
                or not isinstance(self.hypotheses_json, bytes)
                or type(self.support_mapping) is not tuple
                or any(type(pair) is not tuple or len(pair) != 2
                       or any(not isinstance(key, str) for key in pair)
                       for pair in self.support_mapping)
                or len(dict(self.support_mapping)) != len(self.support_mapping)
                or type(self.object_holdout_frames) is not tuple
                or any(type(index) is not int or index < 0 for index in self.object_holdout_frames)
                or len(set(self.object_holdout_frames)) != len(self.object_holdout_frames)):
            raise ValueError("periodic registration requires immutable source-bound evidence")


def run_registered_periodic_proposal(contract, *, payload, rig, tracks, source_points,
                                     projection, source_digest, deadline):
    """Prepare a fresh producer seed, before the stock joint-plant initializer."""
    from .controlled_motion import _sampling_payload, _source_projection_point_observations
    from .source_support_timeline import build_support_timeline

    started = monotonic()
    report = dict(applied=False, admitted=False, failureStage="periodic_proposal")
    try:
        if not isinstance(contract, RegisteredPeriodicProposal) or (
                source_digest != contract.source_digest):
            raise ValueError("periodic proposal source digest mismatch")
        hypotheses = json.loads(contract.hypotheses_json)
        if set(hypotheses) != {
                "equipmentConstraints", "sourceObjectBinding", "inferredSupportTimeline"}:
            raise ValueError("periodic registration must contain only fit hypotheses")
        seed = {**deepcopy(payload), **hypotheses}
        frames = seed["frames"]
        binding = seed["sourceObjectBinding"]
        timeline = seed["inferredSupportTimeline"]
        if build_support_timeline(
                frames, timeline["observations"], source_binding=binding) != timeline:
            raise ValueError("registered support timeline differs from reviewed exposures")
        equipment = seed["equipmentConstraints"]
        shared = equipment["sharedObject"]
        rows = shared["sourceObservations"]["observations"]
        keys = [row["candidateFrameIndex"] for row in rows]
        if (len(set(keys)) != len(keys) or any(
                not 0 <= key < len(frames)
                or row["originalFrameIndex"] in contract.object_holdout_frames
                or (row["originalFrameIndex"], row["sourceTimeSec"]) != (
                    frames[key]["sourceFrameIndex"], frames[key]["sourceTimeSec"])
                for key, row in zip(keys, rows, strict=True))):
            raise ValueError("object fit exposures overlap holdouts or the clock differs")
        if not projection.get("available"):
            raise ValueError("registered body projection unavailable")
        height, = {row["imageSizePixels"][1] for row in rows}
        camera = np.vstack((np.c_[height * projection["projection"],
                                  height * projection["offset"]], [0., 0., 0., 1.]))
        names = rig.names
        pixels = np.full((len(frames), len(names), 2), np.nan)
        confidence = np.zeros(pixels.shape[:2])
        for row in _source_projection_point_observations(projection):
            key = {0.: row["leftFrame"], 1.: row["rightFrame"]}.get(row["alpha"])
            joint = row["jointIndex"]
            if key is not None and row["confidenceWeight"] > confidence[key, joint]:
                pixels[key, joint] = height * np.asarray(row["sourcePoint"])
                confidence[key, joint] = row["confidenceWeight"]
        native = _sampling_payload(rig, rig.initial)
        seed["fixedRig"] = {
            key: value.tolist() if isinstance(value, np.ndarray) else deepcopy(value)
            for key, value in native.items() if not key.startswith("_")
        }
        if tracks is not None:
            seed["fixedRig"]["contactFootTracks"] = deepcopy(tracks)
        for frame, points in zip(frames, source_points, strict=True):
            frame.setdefault("controlledSourceJoints", dict(zip(names, points.tolist())))
        seeds = _registered_material_object_seeds(seed, camera, pixels, keys)
        owners = [name for i, name in enumerate(names) if i != rig.root
                  and any(parent == i for parent in rig.parents)
                  and all(j in rig.active for j, parent in enumerate(rig.parents)
                          if parent == i)]
        problems = [SourceCoupledInference.periodic(
            candidate, owners=owners, cameras=np.broadcast_to(camera, (len(frames), 3, 4)),
            local_modes=((0, max(1., len(frames) / 8)),),
            pixels=pixels, confidence=confidence, joint_names=names,
            support_timeline=timeline, support_mapping=dict(contract.support_mapping))
            for candidate in seeds]
        problem, report["periodicHypothesisScreen"] = _screen_registered_tilts(problems)
        problem.registration_identity = (
            source_digest, hashlib.sha256(contract.hypotheses_json).hexdigest(),
            contract.support_mapping, contract.object_holdout_frames)
        report["periodicPreparationSeconds"] = monotonic() - started
        remaining = deadline - monotonic()
        if remaining <= 0.:
            return {**report, "reason": "periodic_preparation_timed_out"}
        proposal = problem.restore_periodic_proposal(
            directory=contract.directory, runtime=contract.runtime, seconds=remaining,
            memory_limit_bytes=contract.memory_limit_bytes,
            control_limits=.1, radius=.025, audit_clearance_band=.025)
    except (KeyError, TypeError, ValueError, IndexError) as error:
        return {**report, "reason": "periodic_registration_unresolved", "error": str(error)}
    replay = None if proposal is None else proposal.get("finalReplay")
    candidate_ready = bool(
        replay and replay.get("finishedWithinBudget") and replay.get("sourceEnvelopePreserved")
        and [(item["subdivisions"], item["sampleOffset"]) for item in replay["grids"]]
        == [(64, 0.), (127, .5)]
        and all(item.get("playbackPassed") and item.get("coupledPassed")
                for item in replay["grids"]))
    return {**report,
            "reason": ("periodic_proposal_not_completed" if replay is None
                       else "periodic_proposal_requires_contextual_admission" if candidate_ready
                       else "periodic_proposal_failed_uncached_replay"),
            "periodicSearchReason": None if proposal is None else proposal.get("reason"),
            "periodicFinalReplay": replay}


def _registered_material_object_seeds(seed, camera, observations, keys):
    """Order fit-only head boxes from the named hand axis on this native rig."""
    from scipy.interpolate import PchipInterpolator
    from .equipment_constraints import bind_inferred_grasp, infer_fixed_grasp_contacts
    from .shared_object_hypothesis import (
        order_head_enclosures, orthographic_material_object_seed,
    )

    equipment = seed["equipmentConstraints"]
    shared = equipment["sharedObject"]
    names = seed["jointNames"]
    pairs = equipment["endpointPair"]
    sides = {name: name.split("_", 1)[0] for name in pairs}
    uncertainty = shared["modelAssumptions"]["contactErrorMeters"]
    bind = dict(orientation_uncertainty_radians=np.pi,
                contact_uncertainty_meters=uncertainty,
                contact_mesh_overlap_allowed=True)
    if "inferredGrasp" not in shared:
        seed = bind_inferred_grasp(
            seed, {name: dict(side=side, triangle=0, barycentric=[1., 0., 0.])
                   for name, side in sides.items()}, **bind)
        contacts, _ = infer_fixed_grasp_contacts(seed, sides)
        seed = bind_inferred_grasp(seed, contacts, **bind)
    points = sample_rig(_native_sampling_rig(seed), np.arange(len(seed["frames"])), wrap=True)
    anchors = equipment_attachment_points(seed, points, names)
    palms = np.stack([anchors[name] for name in pairs], axis=1)
    rows = shared["sourceObservations"]["observations"]
    if len(keys) >= 2 and all("headRegionsXYXY" in row for row in rows):
        order = np.argsort(keys)
        keys = np.asarray(keys)[order]
        boxes = np.asarray([row["headRegionsXYXY"] for row in rows], float)[order]
        heads = np.asarray([(np.asarray(row["start"]) + row["end"]) / 2
                            for row in shared["solidGeometry"]["capsules"]
                            if row["role"] == "head"])
        contacts = np.asarray([shared["localContacts"][name] for name in pairs])
        polarity = np.sign((heads[1] - heads[0]) @ (contacts[1] - contacts[0]))
        if polarity == 0:
            raise ValueError("named palms do not identify the implement head axis")
        projection, offset = camera[:2, :3], camera[:2, 3]
        observed_pair = observations[np.ix_(keys, [names.index(name) for name in pairs])]
        observed_direction = observed_pair[:, 1] - observed_pair[:, 0]
        inferred_direction = (palms[keys, 1] - palms[keys, 0]) @ projection.T
        directions = np.where(np.isfinite(observed_direction).all(axis=1, keepdims=True),
                              observed_direction, inferred_direction)
        boxes = order_head_enclosures(boxes, polarity * directions, cyclic=True)
        centers = (boxes[..., :2] + boxes[..., 2:]) / 2
        palm_pixels = palms.mean(axis=1) @ projection.T + offset
        cursors = np.arange(len(palms))
        target = (PchipInterpolator(keys, centers - palm_pixels[keys, None], axis=0)(
            np.clip(cursors, keys[0], keys[-1])) + palm_pixels[:, None])
        enclosures = np.broadcast_to([-1e6, -1e6, 1e6, 1e6], (*target.shape[:2], 4)).copy()
        enclosures[keys] = boxes
        alternatives = []
        for sign in (-1, 1):
            translations, rotations = orthographic_material_object_seed(
                projection, offset, target, palms, heads, contacts, tilt_sign=sign,
                head_enclosures=enclosures,
                cyclic_roll_weight=np.square(contacts[1] - contacts[0]).sum() / 4)
            branch = deepcopy(seed)
            branch["equipmentConstraints"]["sharedObject"]["poses"] = [
                dict(translation=t.tolist(), quaternionXYZW=q.tolist())
                for t, q in zip(translations, rotations, strict=True)]
            alternatives.append(branch)
        return alternatives
    return [seed]


def _screen_registered_tilts(problems):
    """Compare discrete proposals on common masks; never admit a seed here."""
    grids = ((4, 0.), (11, .5))
    screens = []
    for problem in problems:
        seed = problem.initial.copy()
        seed[-1] = float(problem.payload["renderFloorY"]) - problem.floor_prior
        candidate = problem.materialize(seed)
        by_grid = []
        for subdivisions, offset in grids:
            margins = problem.materialized_hard_contract_margins(
                candidate, subdivisions=subdivisions, sample_offset=offset,
                reuse_samples=False)
            by_grid.append((problem.hard_row_layout, margins))
        screens.append(by_grid)
    if any([layout for layout, _ in rows] != [layout for layout, _ in screens[0]]
           for rows in screens[1:]):
        raise ValueError("periodic tilt screen changed common physical row identities")

    def families(screen):
        return [{name: (int(np.count_nonzero(part < 0.)), float(min(0., part.min())))
                 for (name, _), part in zip(
                     layout, np.split(rows, np.cumsum([count for _, count in layout])[:-1]),
                     strict=True) if len(part)}
                for layout, rows in screen]

    metrics = [families(screen) for screen in screens]
    choice = 0
    if len(screens) == 2:
        protects = all(not np.any((before >= 0.) & (after < 0.))
                       for (_, before), (_, after) in zip(*screens, strict=True))
        comparisons = [(prior[name], current[name])
                       for prior, current in zip(*metrics, strict=True) for name in prior]
        if (protects and all(after[0] <= before[0] and after[1] >= before[1]
                             for before, after in comparisons)
                and any(before != after for before, after in comparisons)):
            choice = 1
    return problems[choice], dict(grids=grids, branches=metrics, selected=choice,
                                  admitted=False)


@dataclass(frozen=True)
class _CoarseClearanceWitness:
    grid: tuple[int, float]
    family: str
    sample: int
    base_digest: str
    trial_digest: str
    base_margin: float
    trial_margin: float
    evaluator: str = "serialized_coupled"


@dataclass(frozen=True)
class _GuardCutKey:
    """Exact witness identity tied to one immutable serialized proposal base."""
    evaluator: str
    wrap: bool
    grid: tuple[int, float]
    family: str
    sample: int
    component: str
    base_digest: str = ""

    @property
    def cursor(self):
        subdivisions, offset = self.grid
        return (self.sample + offset) / subdivisions


def _guard_plane_margin(margin, floor, error):
    """Signed margin from an exact witness to its restoration/protection target."""
    if margin < floor:
        target = min(0., margin + max(abs(error), 1e-6))
        return margin - target
    return max(floor, margin - min(.5 * (margin-floor), abs(error)))


def _bounded_probe_jacobian(probe, value, bounds, baseline):
    """Differentiate only movable coordinates, keeping fixed controls exact."""
    from scipy.optimize._numdiff import approx_derivative

    value = np.asarray(value, dtype=float)
    baseline = np.atleast_1d(baseline)
    lower, upper = (np.broadcast_to(limit, value.shape) for limit in bounds)
    if np.any(value < lower) or np.any(value > upper):
        raise ValueError("probe base outside differentiation bounds")
    movable = lower < upper
    jacobian = np.zeros((baseline.size, value.size))
    if not movable.any():
        return jacobian

    def expand_probe(reduced):
        point = value.copy()
        point[movable] = reduced
        return probe(point)

    jacobian[:, movable] = approx_derivative(
        expand_probe, value[movable], method="2-point",
        bounds=(lower[movable], upper[movable]), f0=baseline,
    ).reshape(baseline.size, -1)
    return jacobian


def _read_serialized_checkpoint(path, encoded):
    """Evaluate the persisted bytes, never a conflicting checkpoint or memory copy."""
    if not path.exists():
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = path.parent / stream.name
            stream.write(encoded)
        try:
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    persisted = path.read_bytes()
    if persisted != encoded:
        raise ValueError(f"serialized candidate checkpoint bytes changed: {path.name}")
    return json.loads(persisted)


def _identity_projection(coordinates, tracks):
    """Picklable identity projector for owned CPU workers."""
    return coordinates


def _rotate_foot_track_keys(direction, lateral, angles):
    """Apply local pitch, roll, and yaw to the two serialized shoe axes."""
    pitch, roll, yaw = np.asarray(angles).T
    rotation = Rotation.from_rotvec(lateral * pitch[:, None] + direction * roll[:, None]
                                    + np.cross(direction, lateral) * yaw[:, None])
    return rotation.apply(direction).tolist(), rotation.apply(lateral).tolist()


def _inferred_forefoot_episodes(track):
    return (episode for episode in track.get("episodes", ())
            if episode.get("regionRole") == "forefoot"
            and episode.get("mode") == "stationary"
            and str(episode.get("anchorId", "")).startswith("inferred-qualified-stationary:")
            and episode["endFrame"] > episode["startFrame"])


def _validate_foot_orientation_tracks(original, proposed):
    """Keep target, interval, provenance, and non-participating keys immutable."""
    axes = {"directions", "sideAxes"}
    for key in original.keys() | proposed.keys():
        if key not in {"left", "right"} and original.get(key) != proposed.get(key):
            raise ValueError("orientation controls changed native track authority")
    if original.get("version") != 2 or original.keys() != proposed.keys():
        raise ValueError("orientation controls require native v2 track authority")
    for side in ("left", "right"):
        if side not in original:
            continue
        old, new = original[side], proposed[side]
        if ({key: value for key, value in old.items() if key not in axes}
                != {key: value for key, value in new.items() if key not in axes}):
            raise ValueError("orientation controls changed source-bound material anchors")
        allowed = np.zeros(len(old["directions"]), dtype=bool)
        for episode in _inferred_forefoot_episodes(old):
            allowed[episode["startFrame"]:episode["endFrame"] + 1] = True
        for axis in axes:
            before, after = np.asarray(old[axis]), np.asarray(new[axis])
            if (after.shape != before.shape or not np.isfinite(after).all()
                    or not np.array_equal(before[~allowed], after[~allowed])):
                raise ValueError("orientation controls changed protected track keys")


def _periodic_collision_controls(basis, cursors, displacement):
    """Fit playback witnesses without treating fractional cursors as keys."""
    count = len(basis)
    left = np.floor(cursors).astype(int) % count
    alpha = (cursors % 1.)[:, None]
    witness_basis = (1. - alpha) * basis[left] + alpha * basis[(left + 1) % count]
    active = np.any(displacement != 0., axis=1)
    if not active.any():
        return np.zeros((basis.shape[1], displacement.shape[1]))
    # Protect keys outside the witnessed interval while giving fractional
    # samples leverage even when neither adjacent key intersects the mesh.
    return np.linalg.lstsq(
        np.vstack((witness_basis[active], basis)),
        np.vstack((displacement[active], np.zeros((count, displacement.shape[1])))),
        rcond=None,
    )[0]


def _collision_plateau_rank(layout, margins):
    """Order exact proposals by each non-hand family's worst and plateau size."""
    cursor = 0
    rank = {}
    for family, count in layout:
        rows = margins[cursor:cursor + count]
        cursor += count
        if count and family.startswith("dense:objectNonHandSurface:"):
            worst = min(0., float(rows.min()))
            ties = np.count_nonzero(rows <= worst + 1e-10) if worst < 0. else 0
            rank[family] = (worst, -int(ties))
    return rank


def _arm_escape_targets(escapes, names):
    """Map non-hand surface escape witnesses to opposing arm IK targets."""
    targets = {}
    for (_, mesh_id), displacement in escapes.items():
        if not mesh_id.startswith(("wearSegment:", "wearSphere:")):
            continue
        for joint in mesh_id.split(":", 1)[1].split("->"):
            if joint not in names or joint.split("_")[-1] not in (
                    "shoulder", "elbow", "wrist"):
                continue
            target = targets.setdefault(joint, np.zeros_like(displacement))
            larger = np.linalg.norm(displacement, axis=1) > np.linalg.norm(target, axis=1)
            target[larger] = -displacement[larger]
    return targets


def _roll_about_grip_line(translations, rotations, contacts, angles):
    """Finite object roll holds both material contact points at the keys."""
    first, second = np.asarray(contacts, float)
    axis = second - first
    length = np.linalg.norm(axis)
    if length <= 1e-10:
        return translations, rotations
    pivot = .5 * (first + second)
    rolled = rotations * Rotation.from_rotvec(angles[:, None] * (axis / length))
    return translations + rotations.apply(pivot) - rolled.apply(pivot), rolled


_SHOE_CONTACT_PREFIXES = ("dense:fullSole:", "dense:supportSurface:")


def _mapped_control_step_limits(value, lower, upper, trust):
    """Bounds in displacement space for represented full controls.

    At a physical bound a sub-half-ULP displacement still materializes the
    identical control. Leaving that interval out lets a numerically null chart
    row contract an otherwise useful direction to zero.
    """
    lo, hi = lower - value, upper - value
    at_lower = np.isfinite(lower) & (lo == 0.)
    at_upper = np.isfinite(upper) & (hi == 0.)
    lo[at_lower] = np.nextafter(
        (np.nextafter(value[at_lower], -np.inf) - value[at_lower]) / 2., 0.)
    hi[at_upper] = np.nextafter(
        (np.nextafter(value[at_upper], np.inf) - value[at_upper]) / 2., 0.)
    return np.maximum(lo, -trust), np.minimum(hi, trust)


def _material_contact_family(name):
    return name.startswith((
        "attachment:", "dense:objectNonHandSurface:", "dense:objectFloor:",
        "dense:graspClearance:", "shoe_vertex_floor:",
        "inferred_toe_plane_", "inferred_heel_rise",
    ))


def _material_contact_row_groups(layout):
    """Resolve shared material family identities and their serialized indices."""
    position = 0
    pointwise = {}
    for family, count in layout:
        end = position + count
        if family.startswith(_SHOE_CONTACT_PREFIXES):
            # Support episodes are serialized as singleton rows with the
            # playback sample in the label. Compare them as one family.
            label, sample = family.rsplit(":", 1)
            pointwise.setdefault(label, []).append((int(sample), position))
        elif count and _material_contact_family(family):
            yield family, np.arange(count), np.arange(position, end)
        position = end
    for label, entries in pointwise.items():
        samples, indices = np.asarray(entries).T
        yield label, samples, indices


def _material_contact_family_floor(family, values):
    worst = float(values.min())
    return worst if family.startswith("attachment:") else min(0., worst)


def _material_contact_floor_witnesses(layout, margins, *, band=1e-5, limit=8):
    """Seed binding and near-binding exact samples, including tied plateaus.

    The floor stays the exact family minimum. Distribute the additional
    witnesses over the near-floor region so a long tie does not spend the
    entire budget at one end of the sweep.
    """
    for family, samples, indices in _material_contact_row_groups(layout):
        before = margins[indices]
        worst = int(before.argmin())
        floor = _material_contact_family_floor(family, before)
        nearby = np.flatnonzero(before <= floor + band)
        if not len(nearby):
            continue
        selected = [worst]
        while len(selected) < min(limit, len(nearby)):
            distance = np.min(
                np.abs(samples[nearby, None] - samples[np.asarray(selected)]), axis=1)
            next_index = int(nearby[distance.argmax()])
            if distance.max() == 0:
                break
            selected.append(next_index)
        for index in selected:
            yield family, int(samples[index]), int(indices[index]), (
                max(0., floor) if before[index] >= 0. else floor)


def _material_contact_regressions(layout, previous, current):
    """Keep passing rows and the worst existing deficit of each family."""
    for family, samples, indices in _material_contact_row_groups(layout):
        before, after = previous[indices], current[indices]
        floor = _material_contact_family_floor(family, before)
        failed = np.flatnonzero((before >= 0.) & (after < 0.))
        worst = int(after.argmin())
        if after[worst] < floor:
            failed = np.union1d(failed, [worst])
        for index in failed:
            yield family, int(samples[index]), int(indices[index]), (
                max(0., floor) if before[index] >= 0. else floor)


_CONSTRUCTIVE_FAMILY_TRADEOFF = .05


def _constructive_checkpoint_improves(
        layout, previous, current, *, tradeoff=_CONSTRUCTIVE_FAMILY_TRADEOFF,
        regressions=None):
    """Compare exact deficits for an unadmitted seed, not playback acceptance."""
    cursor = 0
    ratios = []
    blocked = False
    for family, count in layout:
        end = cursor + count
        before = np.maximum(0., -previous[cursor:end])
        after = np.maximum(0., -current[cursor:end])
        total = before.sum()
        after_total = after.sum()
        before_worst = before.max(initial=0.)
        after_worst = after.max(initial=0.)
        if (after_total > (1 + tradeoff) * total
                or after_worst > (1 + tradeoff) * before_worst):
            if regressions is None:
                return False
            blocked = True
            regressions.append(dict(
                family=family, worstRow=cursor + int(after.argmax()),
                sumBefore=float(total), sumAfter=float(after_total),
                worstBefore=float(before_worst), worstAfter=float(after_worst)))
        if total > 0.:
            ratios.append(after_total / total)
        cursor = end
    return bool(not blocked and ratios and np.mean(ratios) < 1.)


class SourceCoupledInference:
    @classmethod
    def periodic(cls, payload, *, local_modes=(), **observations):
        """Create a periodic source-owner chart with independent object pose controls."""
        floor = float(payload["renderFloorY"])
        if not np.isfinite(floor):
            raise ValueError("periodic restoration requires a finite registered floor")
        problem = cls(
            payload, basis=periodic_source_basis(len(payload["frames"]),
                                                local_modes=local_modes),
            conditional_object_attachment=False, **observations)
        problem.floor_prior = floor
        tracks = problem.payload["fixedRig"].get("contactFootTracks") or {}
        layouts = []
        if tracks.get("version") == 2:
            for side in ("left", "right"):
                keys = tuple(sorted({
                    key for episode in _inferred_forefoot_episodes(tracks.get(side, {}))
                    for key in range(episode["startFrame"], episode["endFrame"] + 1)
                }))
                if keys:
                    layouts.append((side, keys))
        problem.periodic_foot_axis_keys = tuple(layouts)
        problem.initial = np.r_[problem.initial[:-2], np.zeros(9 * len(layouts)),
                                problem.initial[-2:]]
        return problem

    @property
    def object_slice(self):
        return slice(self.pose_size, self.pose_size + self.object_size)

    def _apply_periodic_foot_axes(self, result, parameters):
        controls = parameters[self.object_slice.stop:-2]
        if not np.any(controls):
            return
        tracks = result["fixedRig"]["contactFootTracks"]
        original = self.payload["fixedRig"]["contactFootTracks"]
        for (side, keys), coefficients in zip(
                self.periodic_foot_axis_keys, controls.reshape(-1, 3, 3), strict=True):
            keys = np.asarray(keys)
            angles = self.basis[keys, :3] @ coefficients
            track = tracks[side]
            directions, axes = _rotate_foot_track_keys(
                np.asarray(track["directions"])[keys], np.asarray(track["sideAxes"])[keys],
                angles)
            for key, angle, direction, axis in zip(keys, angles, directions, axes, strict=True):
                if np.any(angle):
                    track["directions"][key] = direction
                    track["sideAxes"][key] = axis
        _validate_foot_orientation_tracks(original, tracks)

    def restore_periodic_proposal(self, *, directory, runtime, seconds,
                                  memory_limit_bytes, control_limits,
                                  radius, audit_clearance_band):
        """Run the joint chart as a proposal; only the caller can admit it."""
        from .coupled_solver_execution import supervise_source_conic

        if self.conditional_object_attachment:
            raise ValueError("periodic restoration requires independent object controls")
        seed = self.initial.copy()
        seed[-1] = float(self.payload["renderFloorY"]) - self.floor_prior
        limits = np.broadcast_to(np.asarray(control_limits, float), seed[:-2].shape)
        if not np.isfinite(limits).all() or np.any(limits <= 0):
            raise ValueError("periodic control limits must be finite and positive")
        # Bound the maximum expanded correction per key, even where modes
        # overlap. Scale and floor remain exactly those of the registered seed.
        amplitudes = np.max(np.sum(np.abs(self.basis), axis=1))
        coefficient_limits = limits / amplitudes
        indices = self._periodic_search_indices()
        active_limits = coefficient_limits[indices]
        return supervise_source_conic(
            self, seed, (-active_limits, active_limits),
            directory=directory, runtime=runtime, seconds=seconds,
            memory_limit_bytes=memory_limit_bytes,
            parameter_indices=indices,
            radius=radius, audit_clearance_band=audit_clearance_band,
            model_subdivisions=4, max_bases=2, max_trials=4, max_active_sets=4,
            screen_fractional_clearance=True, bound_audit_witnesses=True,
            protect_audit_spacing=True,
            registered_contact_seed=hasattr(self, "registration_identity"),
            require_final_replay=True,
        )

    def _periodic_search_indices(self):
        # A compact correction can be sampled at every clock without fitting
        # every shoulder/torso coefficient in the first bounded solve.
        body = np.ones(self.chart.initial.shape, dtype=bool)
        if len(body) > 3:
            body[1:, 6:] = False
            rig = self.problem.rig
            for index, group in enumerate(self.chart.groups):
                owner = rig.names[rig.parents[group[0]]]
                if owner.endswith(("_hip", "_knee", "_ankle", "_shoulder", "_elbow", "_wrist")):
                    channel = 6 + 3 * index
                    body[1:3, channel:channel + 3] = True
        return np.r_[np.flatnonzero(body.ravel()),
                     np.arange(self.pose_size, self.initial.size - 2)]

    def __init__(self, payload, *, basis, owners, cameras, pixels, confidence,
                 joint_names, support_timeline, support_mapping,
                 conditional_object_attachment=False):
        if type(conditional_object_attachment) is not bool:
            raise ValueError("conditional_object_attachment must be a bool")
        self.conditional_object_attachment = conditional_object_attachment
        self.payload = deepcopy(payload)
        for frame in self.payload["frames"]:
            if "controlledSourceJoints" not in frame and "sourceJoints" in frame:
                # Preserve the retained immutable reconstruction reference.
                # This is not a new measured pose or an anatomical repair.
                frame["controlledSourceJoints"] = deepcopy(frame["sourceJoints"])
        native = payload["fixedRig"]
        rig = FixedRig.__new__(FixedRig)
        rig.names = list(native["jointNames"])
        rig.parents, rig.order = list(native["parents"]), list(native["order"])
        rig.root = rig.parents.index(-1)
        rig.active = [rig.names.index(name) for name in native["rotationJointNames"]]
        rig.slots = {j: 3 + 3*i for i, j in enumerate(rig.active)}
        rig.fixed = set(rig.order) - set(rig.active)
        rig.offsets = np.asarray(native["offsets"], float)
        rig.initial = np.asarray(native["coordinates"], float)
        rig.width = rig.initial.shape[1]
        rig.material_frames = deepcopy(native.get("materialFrames"))
        points = decode_rig(native, rig.initial)
        # This is an inferred seed reference, never a measured source skeleton.
        problem = ProductionTrajectory(
            rig, rig.initial, [{"sourceHingeContext": (None, None, points)}],
            np.zeros(points.shape[:2], bool), points, project=_identity_projection,
            tracks=deepcopy(native.get("contactFootTracks", {})),
            geometry=None, scale=1., floor_y=0., cyclic=True,
            height_episodes=None, region_observations={"regions": []},
            fps=float(payload["fps"]))
        self.chart = SourceCoupledCoordinates(
            problem, np.zeros(problem.anchor_end), source_owners=owners,
            basis=basis, root_motion=True)
        self.problem, self.basis = problem, np.asarray(basis)
        self.pose_size = self.chart.initial.size
        # Object translation and orientation are independent nuisance controls,
        # not recomputed from candidate hands. Last scalar is symmetric spacing.
        self.object_size = self.basis.shape[1]*6
        self.initial = np.zeros(self.pose_size + self.object_size + 2)
        self.cameras = np.asarray(cameras, float)
        self.pixels, self.confidence = np.asarray(pixels, float), np.asarray(confidence, float)
        self.joint_indices = [rig.names.index(n) for n in joint_names]
        n = len(points)
        if (self.cameras.shape != (n, 3, 4)
                or self.pixels.shape != (n, len(joint_names), 2)
                or self.confidence.shape != self.pixels.shape[:2]
                or not np.isfinite(self.cameras).all()
                or not np.isfinite(self.confidence).all()
                or np.any(self.confidence < 0)):
            raise ValueError("invalid source projection observations")
        # Occlusions never create synthetic zero-pixel targets.
        self.visible = (self.confidence > 0) & np.isfinite(self.pixels).all(axis=2)
        assumptions = payload["equipmentConstraints"]["sharedObject"].get(
            "modelAssumptions", {})
        depth_error = assumptions.get("depthErrorMeters")
        if (isinstance(depth_error, bool)
                or not isinstance(depth_error, (float, int))
                or not np.isfinite(depth_error) or depth_error < 0.):
            raise ValueError("explicit finite nonnegative depth uncertainty required")
        self.depth_error = float(depth_error)
        self.timeline, self.mapping = deepcopy(support_timeline), dict(support_mapping)
        self.source_times = np.asarray([f["sourceTimeSec"] for f in payload["frames"]])
        if (not np.isfinite(self.source_times).all()
                or np.any(np.diff(self.source_times) <= 0)):
            raise ValueError("source clock must be ordered")
        self.cursors = np.arange(n*4)/4
        self.seed_dense = sample_rig(_native_sampling_rig(payload), self.cursors, wrap=True)
        feet = sample_material_foot_points(payload, np.arange(n))
        self.floor_prior = float(np.median(np.concatenate(
            [feet[side]["toe"][:, 1] for side in ("left", "right")])))

    @staticmethod
    def _project_visible(projected, visible):
        """Do not turn an invalid camera domain into a finite optimization cost."""
        selected = np.asarray(projected)[visible]
        if (not np.isfinite(selected).all()
                or np.any(selected[..., 2] <= 0.)):
            raise ValueError("visible source projection requires positive finite depth")
        return selected[..., :2] / selected[..., 2, None]

    def _project_source_keys(self, keys):
        return np.einsum("fij,fkj->fki", self.cameras,
                         np.concatenate((keys[:, self.joint_indices],
                                         np.ones((*self.pixels.shape[:2], 1))), axis=2))

    def _source_key_observations(self, candidate):
        keys = sample_rig(_native_sampling_rig(candidate),
                          np.arange(len(self.source_times)), wrap=True)
        projected = self._project_source_keys(keys)
        targets = self.pixels[self.visible]
        residuals = self._project_visible(projected, self.visible) - targets
        depth = projected[self.visible, 2]
        return residuals, depth

    def _object_source_margins(self, candidate):
        """Signed implement and unordered head enclosures at reviewed fit keys."""
        reference = self.payload["equipmentConstraints"]["sharedObject"]
        shared = candidate["equipmentConstraints"]["sharedObject"]
        if "hypothesisSchemaVersion" not in reference:
            return None
        from .shared_object_hypothesis import validate_hypothesis_binding

        validate_hypothesis_binding(shared, candidate.get("sourceObjectBinding"))
        actual_observations = shared.get("sourceObservations")
        expected_observations = reference.get("sourceObservations")
        if actual_observations != expected_observations:
            # The producer may retain tuples before JSON materialization.
            import json
            actual_observations = json.dumps(actual_observations, sort_keys=True, allow_nan=False)
            expected_observations = json.dumps(expected_observations, sort_keys=True, allow_nan=False)
        if (shared.get("sourceBinding") != reference.get("sourceBinding")
                or actual_observations != expected_observations):
            raise ValueError("materialized contract changed object source evidence")
        rows = reference["sourceObservations"]["observations"]
        indices = [row["candidateFrameIndex"] for row in rows]
        for index, row in zip(indices, rows):
            frame = candidate["frames"][index]
            if (frame["sourceFrameIndex"] != row["originalFrameIndex"]
                    or frame["sourceTimeSec"] != row["sourceTimeSec"]):
                raise ValueError("object observation frame/clock mismatch")
        centers = np.asarray([shared["poses"][index]["translation"] for index in indices])
        projection = np.einsum("fij,fj->fi", self.cameras[indices],
                               np.c_[centers, np.ones(len(centers))])
        xy = self._project_visible(projection, np.ones(len(indices), dtype=bool))
        boxes = np.asarray([row["implementRegionXYXY"] for row in rows])
        margins = np.concatenate((xy - boxes[:, :2], boxes[:, 2:] - xy), axis=1)
        if not any(row.get("headRegionsXYXY") for row in rows) or "solidGeometry" not in shared:
            return margins
        from .equipment_constraints import shared_object_solid_primitives
        heads = [capsule for capsule in shared_object_solid_primitives(shared)
                 if capsule.get("role") == "head"]
        if len(heads) != 2 or not all("headRegionsXYXY" in row for row in rows):
            raise ValueError("reviewed paired head enclosures require two explicit solid heads")
        local = np.mean([[head["start"], head["end"]] for head in heads], axis=1)
        q = [shared["poses"][index]["quaternionXYZW"] for index in indices]
        rotations = Rotation.from_quat(q).as_matrix()
        world = centers[:, None] + np.einsum("fij,hj->fhi", rotations, local)
        projected = np.einsum("fij,fhj->fhi", self.cameras[indices],
                              np.concatenate((world, np.ones((*world.shape[:2], 1))), axis=-1))
        xy_heads = self._project_visible(projected, np.ones(world.shape[:2], dtype=bool))
        head_boxes = np.asarray([row["headRegionsXYXY"] for row in rows], float)

        def signed_regions(xy):
            return np.concatenate((xy - head_boxes[..., :2], head_boxes[..., 2:] - xy), axis=-1)

        forward = signed_regions(xy_heads.reshape(world.shape[:2] + (2,)))
        reverse = signed_regions(xy_heads.reshape(world.shape[:2] + (2,))[:, ::-1])
        use_reverse = reverse.min(axis=(1, 2)) > forward.min(axis=(1, 2))
        head_margins = np.where(use_reverse[:, None, None], reverse, forward)
        return np.concatenate((margins, head_margins.reshape(len(rows), -1)), axis=1)

    def restoration_parameter_indices(self):
        """A restricted search chart, NOT a sparsity/independence claim.

        Keep every root, support-chain and object temporal coefficient. Other
        outgoing owners get constant corrections around their complete moving
        source trajectory. This reduces search freedom, never physical rows.
        Global body scale, socket/IK branches and all cross-family dependencies
        are still recomputed by ``hard_contract_margins`` for every probe.
        """
        constant = np.flatnonzero(np.all(self.basis == 1., axis=0))
        if len(constant) != 1:
            raise ValueError("restricted restoration requires one exact constant basis mode")
        rig = self.problem.rig
        support_ancestors = set()
        for side in self.mapping.values():
            joint = rig.names.index(side + "_foot")
            while joint >= 0:
                support_ancestors.add(joint)
                joint = rig.parents[joint]
        keep = np.zeros(self.chart.initial.shape, dtype=bool)
        keep[constant[0], :] = True
        cursor = 0
        if self.chart.root_motion:
            keep[:, :6] = True
            cursor = 6
        for group in self.chart.groups:
            if any(joint in support_ancestors for joint in group):
                keep[:, cursor:cursor + 3] = True
            cursor += 3
        return np.r_[np.flatnonzero(keep.ravel()),
                     np.arange(self.pose_size, self.initial.size)]

    def contact_driven_pose_directions(self, parameters, *, damping=.025, couple_body=False,
                                       seed_source_scale=None, joint_escape=None,
                                       restore_floor=False, phase_subdivisions=1,
                                       target_parameters=None, phase_escape=None,
                                       coupled_object=False, phase_window=None,
                                       protect_arm_articulation=False):
        """Pull object-local grip targets back through the serialized arm FK.

        Different source keys may need opposite shoulder swings. Differentiate
        coherent key perturbations in a batch, solve each key's spatial reach
        problem, then project the resulting moving corrections into the
        existing temporal basis. These are proposal directions, not a repair
        or a replacement for the independent source and playback guards.
        A fractional phase window selects attachment samples only; the
        periodic coefficients and visible source regularizer remain global.
        """
        parameters = np.asarray(parameters, float)
        if not np.isfinite(damping) or damping <= 0:
            raise ValueError("contact direction damping must be positive")
        seed = self.materialize(parameters)
        equipment = seed["equipmentConstraints"]
        pair = equipment["endpointPair"]
        rig = self.problem.rig
        if (type(phase_subdivisions) is not int or phase_subdivisions < 1
                or (phase_subdivisions != 1 and couple_body)
                or (target_parameters is not None and phase_subdivisions == 1)
                or (coupled_object and (phase_subdivisions == 1 or target_parameters is not None))):
            raise ValueError("fractional reach proposals require independent arm owners")
        count = self.problem.count
        cursors = np.arange(count * phase_subdivisions) / phase_subdivisions
        if phase_window is not None:
            if phase_subdivisions == 1 or couple_body:
                raise ValueError("phase window requires fractional independent controls")
            phase_window = np.asarray(phase_window, dtype=bool)
            if phase_window.shape != cursors.shape or not phase_window.any():
                raise ValueError("phase window must select from the complete periodic grid")
            cursors = cursors[phase_window]
        phase_escape = phase_escape or {}
        if phase_escape and (phase_subdivisions == 1 or couple_body):
            raise ValueError("phase escape requires independent sampled arm owners")
        for owner, displacement in phase_escape.items():
            if (owner not in rig.names or np.shape(displacement) != (len(cursors), 3)
                    or not np.isfinite(displacement).all()):
                raise ValueError("invalid sampled arm escape displacement")
        escape_indices = [rig.names.index(owner) for owner in phase_escape]
        target_equipment = (equipment if target_parameters is None else
                            self.materialize(target_parameters)["equipmentConstraints"])
        targets = sample_shared_object_contacts(
            target_equipment["sharedObject"], cursors, wrap=True)
        articulation = []
        if protect_arm_articulation:
            if phase_subdivisions == 1 or couple_body:
                raise ValueError("arm articulation proposals require fractional independent controls")
            from .physical_validation import ARTICULATIONS, angles, immutable_articulation_context
            from .rig_playback import playback_reference_samples

            first = cursors.astype(int)
            reference = immutable_articulation_context(seed, rig.names)["reference"]
            reference, _ = playback_reference_samples(
                reference, first, (first + 1) % count, cursors - first, rig.names)
            for label, parent, joint, child, tolerance in ARTICULATIONS:
                if label not in {"left_elbow", "right_elbow"}:
                    continue
                if all(name in rig.names for name in (parent, joint, child)):
                    columns = [rig.names.index(name) for name in (parent, joint, child)]
                    center = np.rad2deg(angles(*(reference[:, i] for i in columns)))
                    articulation.append((columns, center, tolerance + .25))

        fit_support = couple_body and seed_source_scale is not None
        escape_owners = tuple(joint_escape or ())
        if escape_owners and not fit_support:
            raise ValueError("escape directions require coupled material support")
        if restore_floor and (not fit_support or escape_owners):
            raise ValueError("floor restoration requires a coupled fit without escape targets")
        if fit_support:
            support_active = {
                side: np.asarray([row[screen] == "heel_raised"
                                  for row in self.timeline["frames"]])
                for screen, side in sorted(self.mapping.items(), key=lambda item: item[1])
            }
            weights = np.where(self.visible, np.sqrt(self.confidence), 0.)

        def features(candidate):
            sampling_rig = _native_sampling_rig(candidate)
            if fit_support:
                points, axes = sample_rig(sampling_rig, cursors, wrap=True, return_side_axes=True)
            else:
                points = sample_rig(sampling_rig, cursors, wrap=True)
            attachments = equipment_attachment_points(candidate, points, rig.names)
            palms = np.stack([attachments[name] for name in pair], axis=1)
            escape_points = points[:, escape_indices]
            if coupled_object:
                sampled_targets = sample_shared_object_contacts(
                    candidate["equipmentConstraints"]["sharedObject"], cursors, wrap=True)
                object_points = np.stack([sampled_targets[name] for name in pair], axis=1)
                palms -= object_points
                # The witness asks for relative separation. With a movable
                # implement, its motion must contribute to the escape rows as
                # well as to the grip rows.
                escape_points = escape_points - object_points.mean(axis=1, keepdims=True)
            if not fit_support:
                arm_angles = (np.column_stack([
                    np.rad2deg(angles(*(points[:, i] for i in columns)))
                    for columns, _, _ in articulation]) if articulation else None)
                return np.concatenate((palms, escape_points), axis=1), arm_angles
            from .foot_geometry import _sample_material_foot_geometry

            feet = _sample_material_foot_geometry(candidate, cursors, points,
                                                  side_axes_override=axes)
            support = np.column_stack([
                np.where(active, feet[side][anchor][:, 1] - candidate["renderFloorY"], 0.)
                for side, active in support_active.items()
                for anchor in (("toe", "heel") if escape_owners else ("toe",))])
            if restore_floor:
                from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS

                floor = candidate["renderFloorY"] - PLAYBACK_FLOOR_LIMIT_METERS
                floor_deficits = np.column_stack([
                    np.minimum(feet[side][anchor][:, 1] - floor, 0.)
                    for side in support_active for anchor in ("toe", "heel")])
                support = np.column_stack((support, floor_deficits))
            image = np.zeros_like(self.pixels)
            projected = self._project_source_keys(points)
            image[self.visible] = (self._project_visible(projected, self.visible)
                                   - self.pixels[self.visible])
            return (np.column_stack((palms.reshape(len(cursors), -1), support,
                                     (image * weights[..., None]).reshape(len(cursors), -1)
                                     * seed_source_scale,
                                     *(points[:, rig.names.index(owner)] for owner in escape_owners))),
                    None)

        # A source owner acts on its incoming child edges. Do not recruit the
        # shared torso or root merely because they are ancestors of both grips.
        chains = []
        for name in pair:
            path = set()
            joint = rig.names.index(name)
            grasp = equipment["sharedObject"].get("inferredGrasp")
            if grasp:
                contact = grasp.get("contacts", {}).get(name, {})
                hand = contact.get("side", "") + "_hand"
                if hand in rig.names:
                    joint = rig.names.index(hand)
            while joint >= 0:
                path.add(joint)
                joint = rig.parents[joint]
            chains.append(path)
        shared = set.intersection(*chains)
        if fit_support:
            for side, active in support_active.items():
                if not restore_floor and not active.any():
                    continue
                joint = rig.names.index(side + "_foot")
                while joint >= 0:
                    chains.append({joint})
                    joint = rig.parents[joint]
        channels = (list(range(6)) if couple_body and self.chart.root_motion else []) + [
            channel
            for index, group in enumerate(self.chart.groups)
            if any((couple_body or joint not in shared) and any(joint in chain for chain in chains)
                   for joint in group)
            for channel in range(
                6 * self.chart.root_motion + 3 * index,
                6 * self.chart.root_motion + 3 * index + 3)
        ]
        if not channels:
            return np.empty((parameters.size, 0))
        current, seed_angles = features(seed)
        target = np.stack([targets[name] for name in pair], axis=1)
        if coupled_object:
            target.fill(0.)
        if phase_escape:
            target = np.concatenate((target, current[:, len(pair):] +
                                     np.stack(list(phase_escape.values()), axis=1)), axis=1)
        if fit_support:
            target = np.column_stack((target.reshape(len(cursors), -1),
                                      np.zeros_like(current[:, 3*len(pair):])))
        error = target - current
        if escape_owners:
            error[:, -3 * len(escape_owners):] = np.column_stack(
                [joint_escape[owner] for owner in escape_owners])
        constant = np.linalg.lstsq(self.basis, np.ones(count), rcond=None)[0]
        if not np.allclose(self.basis @ constant, 1., atol=1e-10, rtol=0.):
            raise ValueError("contact direction differentiation requires a constant mode")
        epsilon = 1e-5
        columns = []
        image_columns = []
        angle_columns = []
        if target_parameters is not None or phase_escape or coupled_object:
            baseline_image, _ = self._source_key_observations(seed)
            source_frames = np.nonzero(self.visible)[0]
            image_weights = np.sqrt(self.confidence[self.visible])
        coordinate_blocks = [(slice(0, self.pose_size), channel) for channel in channels]
        if coupled_object:
            coordinate_blocks.extend((self.object_slice, channel) for channel in range(6))
        for control_slice, channel in coordinate_blocks:
            trial = parameters.copy()
            trial[control_slice].reshape(len(constant), -1)[:, channel] += epsilon * constant
            candidate = self.materialize(trial)
            samples, candidate_angles = features(candidate)
            columns.append((samples - current) / epsilon)
            if articulation:
                angle_columns.append((candidate_angles - seed_angles) / epsilon)
            if target_parameters is not None or coupled_object:
                image, _ = self._source_key_observations(candidate)
                image_columns.append((image - baseline_image) / epsilon)
        jacobian = np.stack(columns, axis=-1)
        if phase_subdivisions != 1:
            # The sampled rotation derivative is a local approximation, but
            # the unknowns are periodic key coefficients, not independent
            # wrist offsets. Include the last-to-first interpolation block.
            left = cursors.astype(int)
            alpha = (cursors - left)[:, None]
            phase_basis = (1 - alpha) * self.basis[left] + alpha * self.basis[(left + 1) % count]
            cols = len(coordinate_blocks)
            directions = []
            if image_columns and len(source_frames):
                source_jacobian = np.stack(image_columns, axis=-1)
                source_matrix = np.einsum(
                    "nrc,nm,n->nrmc", source_jacobian,
                    self.basis[source_frames], image_weights,
                ).reshape(-1, self.basis.shape[1] * cols)
                # Meter-equivalent regularization only. The exact source
                # projection and support vetoes remain authoritative.
                source_matrix *= .001 * np.sqrt(phase_subdivisions)
            endpoint_groups = (tuple(range(len(pair))),) if phase_escape or coupled_object or articulation else tuple(
                (endpoint,) for endpoint in range(len(pair)))
            for endpoints in endpoint_groups:
                blocks = list(endpoints)
                if phase_escape:
                    blocks.extend(range(len(pair), current.shape[1]))
                block_jacobian = jacobian[:, blocks].reshape(len(cursors), -1, cols)
                target_error = error[:, blocks].copy()
                if phase_escape:
                    # Preserve both material attachments while independently
                    # recruiting arm joints. Zero displacement on an
                    # unwitnessed sample is not a request to pin that joint.
                    displacement = target_error[:, len(pair):]
                    magnitude = np.linalg.norm(displacement, axis=-1, keepdims=True)
                    normal = np.divide(displacement, magnitude, out=np.zeros_like(displacement),
                                       where=magnitude > 0.)
                    escape_jacobian = block_jacobian[:, 3 * len(pair):].reshape(
                        len(cursors), -1, 3, cols)
                    # Tangential motion is free in the witness plane and
                    # can be used to maintain the attachment and source fit.
                    normal_derivative = np.einsum("nei,neic->nec", normal, escape_jacobian)
                    block_jacobian[:, 3 * len(pair):] = (
                        normal[..., None] * normal_derivative[:, :, None, :]
                    ).reshape(len(cursors), -1, cols)
                    block_jacobian[:, :3 * len(pair)] *= 3.
                    target_error[:, :len(pair)] *= 3.
                matrix = np.einsum(
                    "nrc,nm->nrmc", block_jacobian, phase_basis
                ).reshape(-1, self.basis.shape[1] * cols)
                if target_parameters is not None and not phase_escape:
                    # The weakest grip must not be outvoted by many easy
                    # phases when the object has moved to clear a collision.
                    gap = np.linalg.norm(target_error, axis=2).max(axis=1)
                    worst = max(float(gap.max()), 1e-12)
                    weight = np.sqrt(1. + 8. * (gap / worst)**4)
                    matrix *= np.repeat(weight, 3 * len(endpoints))[:, None]
                    target_error *= weight[:, None, None]
                regularizer = np.kron(self.basis, np.eye(cols))
                if articulation:
                    # Near an articulation boundary, trade some local grip
                    # progress for staying inside the immutable envelope.
                    # Exact replay, not this directional penalty, owns admission.
                    centers = np.column_stack([center for _, center, _ in articulation])
                    limit = np.asarray([tolerance for _, _, tolerance in articulation])
                    relative_angle = seed_angles - centers
                    active = abs(relative_angle) >= .85 * limit
                    angle_jacobian = np.stack(angle_columns, axis=-1)[active]
                    angle_matrix = np.einsum(
                        "nc,nm->nmc", angle_jacobian,
                        phase_basis[np.nonzero(active)[0]]).reshape(
                            int(active.sum()), self.basis.shape[1] * cols)
                    angle_error = (np.clip(relative_angle, -.85 * limit, .85 * limit)
                                   - relative_angle)[active]
                    matrix = np.vstack((matrix, .004 * angle_matrix))
                    target_error = np.r_[target_error.ravel(), .004 * angle_error]
                if image_columns and len(source_frames):
                    matrix = np.vstack((matrix, source_matrix))
                    target_error = np.r_[target_error.ravel(), np.zeros(len(source_matrix))]
                step = np.linalg.lstsq(
                    np.vstack((matrix, damping * np.sqrt(phase_subdivisions) * regularizer)),
                    np.r_[target_error.ravel(), np.zeros(count * cols)],
                    rcond=None,
                )[0]
                controls = np.zeros_like(parameters)
                step = step.reshape(self.basis.shape[1], cols)
                for column, (control_slice, channel) in enumerate(coordinate_blocks):
                    controls[control_slice].reshape(len(constant), -1)[:, channel] = step[:, column]
                directions.append(controls)
            return np.column_stack(directions)
        directions = []
        blocks = ((jacobian.reshape(len(cursors), -1, len(channels)),
                   error.reshape(len(cursors), -1)),) if couple_body else tuple(
                       (jacobian[:, endpoint], error[:, endpoint])
                       for endpoint in range(len(pair)))
        if restore_floor:
            # Keep the two shoes independently selectable. A shared
            # correction can trade one penetration for the other even with
            # the floor plane and all material anchors held fixed.
            grip_end = 3 * len(pair)
            support_end = grip_end + 3 * len(support_active)
            jac, residual = blocks[0]
            blocks = []
            floor_start = grip_end + len(support_active)
            shoe_rows = [
                [grip_end + index, floor_start + 2 * index, floor_start + 2 * index + 1]
                for index in range(len(support_active))]
            for family in (slice(0, grip_end), *shoe_rows, slice(support_end, None)):
                rhs = np.zeros_like(residual)
                rhs[:, family] = residual[:, family]
                blocks.append((jac, rhs))
        for block_index, (j, target) in enumerate(blocks):
            output_channels = channels
            if restore_floor and 1 <= block_index <= len(support_active):
                # Do not let a foot restoration mode translate the pelvis
                # (or borrow motion from the other leg and implement).
                side = tuple(support_active)[block_index - 1]
                own_leg = {rig.names.index(f"{side}_{part}")
                           for part in ("hip", "knee", "ankle", "foot")
                           if f"{side}_{part}" in rig.names}
                root_channels = 6 * self.chart.root_motion
                selected = [
                    index for index, channel in enumerate(channels)
                    if channel >= root_channels and set(
                        self.chart.groups[(channel - root_channels) // 3]).issubset(own_leg)
                ]
                if not selected:
                    directions.append(np.zeros_like(parameters))
                    continue
                j = j[..., selected]
                output_channels = [channels[index] for index in selected]
            if escape_owners:
                # Swivel in the linearized null space of the material palms
                # and active support heights, rather than buying clearance
                # with attachment/support error in a weighted sum.
                locked = 3 * len(pair) + 2 * len(support_active)
                _, singular, vh = np.linalg.svd(j[:, :locked], full_matrices=True)
                significant = singular > 1e-8 * singular[:, :1]
                rank = significant.sum(axis=1)
                free = np.arange(j.shape[-1])[None, :] >= rank[:, None]
                null_basis = vh.swapaxes(-1, -2) * free[:, None, :]
                j = j[:, locked:] @ null_basis
                target = target[:, locked:]
            jt = j.swapaxes(-1, -2)
            if j.shape[1] > j.shape[2]:
                swing = np.linalg.solve(
                    jt @ j + damping**2 * np.eye(j.shape[2]),
                    jt @ target[..., None])[..., 0]
            else:
                swing = (jt @ np.linalg.solve(
                    j @ jt + damping**2 * np.eye(j.shape[1]),
                    target[..., None]))[..., 0]
            if escape_owners:
                swing = (null_basis @ swing[..., None])[..., 0]
            # Keep the direction periodic and suppress per-key branch noise.
            swing = (np.roll(swing, 1, axis=0) + 2*swing + np.roll(swing, -1, axis=0))/4
            controls = np.zeros_like(parameters)
            controls[:self.pose_size].reshape(self.chart.initial.shape)[:, output_channels] = (
                np.linalg.lstsq(self.basis, swing, rcond=None)[0])
            directions.append(controls)
        return np.column_stack(directions)

    def common_translation_directions(self, parameters, *, smoothing=.7):
        """Repair root acceleration without opening a grip at the source keys.

        A shared world translation changes neither grip geometry nor object
        attitude. Foot, image and between-key constraints can still change:
        these directions must go through the ordinary coupled separator.
        """
        value = np.asarray(parameters, float)
        if (value.shape != self.initial.shape or not np.isfinite(value).all()
                or not np.isfinite(smoothing) or smoothing <= 0):
            raise ValueError("invalid common translation direction")
        if not self.chart.root_motion or getattr(self, "conditional_object_attachment", False):
            return np.empty((value.size, 0))
        candidate = self.materialize(value)
        roots = np.asarray(candidate["fixedRig"]["coordinates"])[:, :3]
        identity = np.eye(len(roots))
        curvature = 2*identity - np.roll(identity, 1, axis=0) - np.roll(identity, -1, axis=0)
        target = np.linalg.solve(identity + smoothing * (curvature.T @ curvature), roots)
        coefficients = np.linalg.lstsq(self.basis, target - roots, rcond=None)[0]
        directions = np.zeros((value.size, 3))
        for axis in range(3):
            direction = directions[:, axis]
            direction[:self.pose_size].reshape(self.chart.initial.shape)[:, axis] = (
                coefficients[:, axis])
            direction[self.object_slice].reshape(-1, 6)[:, axis] = coefficients[:, axis]
        return directions

    def initialize_contact_first(self, initial, bounds, *, iterations=12,
                                 source_pixel_scale=20., object_pixel_scale=4.,
                                 contact_scale=.02, couple_body=False,
                                 proposal_only_deadline=None):
        """Construct a bounded two-hand seed without inheriting failed-seed gates.

        Alternate articulated reach with one rigid implement pose per key. A
        merit line search accounts for observed pixels and the reviewed fit
        boxes, but this is seed construction, not production admission.
        """
        initial = np.asarray(initial, float)
        lower, upper = np.broadcast_arrays(*bounds, initial)[:2]
        if (type(iterations) is not int or iterations < 1
                or not np.isfinite([source_pixel_scale, object_pixel_scale,
                                    contact_scale]).all()
                or min(source_pixel_scale, object_pixel_scale, contact_scale) <= 0
                or np.any(lower > initial) or np.any(upper < initial)
                or getattr(self, "conditional_object_attachment", False)):
            raise ValueError("invalid bounded independent contact initialization")
        cursors = np.arange(self.problem.count)
        grip_subdivisions = 4
        grip_cursors = np.arange(len(cursors) * grip_subdivisions) / grip_subdivisions
        names = self.problem.rig.names
        reference = self.payload["equipmentConstraints"]["sharedObject"]
        rotations = Rotation.from_quat([p["quaternionXYZW"] for p in reference["poses"]])
        translations = np.asarray([p["translation"] for p in reference["poses"]])
        fit_support = couple_body and bool(self.timeline.get("frames"))

        def reach_directions(value):
            return self.contact_driven_pose_directions(
                value, couple_body=couple_body,
                seed_source_scale=contact_scale / source_pixel_scale if fit_support else None,
                phase_subdivisions=1 if couple_body else grip_subdivisions,
                restore_floor=proposal_only_deadline is not None,
            )

        def reach_direction(value):
            return reach_directions(value).sum(axis=1)

        def evaluate(value):
            candidate = self.materialize(value)
            equipment = candidate["equipmentConstraints"]
            pair = equipment["endpointPair"]
            shared = equipment["sharedObject"]
            points = sample_rig(_native_sampling_rig(candidate), grip_cursors, wrap=True)
            a = equipment_attachment_points(candidate, points, names)
            targets = sample_shared_object_contacts(shared, grip_cursors, wrap=True)
            gaps = np.linalg.norm(np.stack([a[name] - targets[name] for name in pair]), axis=-1)
            pixels, _ = self._source_key_observations(candidate)
            object_rows = self._object_source_margins(candidate)
            object_penalty = (0. if object_rows is None else
                              np.mean(np.minimum(object_rows, 0.)**2) / object_pixel_scale**2)
            support_penalty = 0.
            if fit_support:
                from .source_support_timeline import inferred_support_samples

                toe_errors, heel_rises = inferred_support_samples(candidate, cursors)
                if toe_errors.size:
                    support_penalty = np.mean(
                        toe_errors**2 + np.minimum(heel_rises, 0.)**2) / contact_scale**2
            merit = ((np.mean(gaps**2) + gaps.max()**2) / contact_scale**2
                     + np.mean(np.sum(pixels**2, axis=1)) / source_pixel_scale**2
                     + object_penalty + support_penalty)
            key_anchors = {name: a[name][::grip_subdivisions] for name in pair}
            return merit, gaps, pixels, shared, pair, key_anchors, support_penalty, object_penalty

        def object_step(value, shared, pair, anchors):
            fit = conditional_two_contact_poses(
                [shared["localContacts"][name] for name in pair],
                np.stack([anchors[name] for name in pair], axis=1),
                [pose["quaternionXYZW"] for pose in shared["poses"]])
            target_keys = np.column_stack((
                fit["translations"] - translations,
                (rotations.inv() * Rotation.from_quat(fit["quaternionsXYZW"])).as_rotvec()))
            current = value[self.object_slice].reshape(-1, 6)
            update = target_keys - self.basis @ current
            update = (np.roll(update, 1, axis=0) + 2*update + np.roll(update, -1, axis=0))/4
            direction = np.zeros_like(value)
            direction[self.object_slice] = np.linalg.lstsq(
                self.basis, update, rcond=None)[0].ravel()
            return direction

        def collision_escape_step(value):
            from .equipment_constraints import sampled_nonhand_object_clearance

            candidate = self.materialize(value)
            # Interleaved proposal samples include collisions invisible on
            # the key grid. Exact serialized admission remains independent.
            samples = grip_cursors
            points = sample_rig(_native_sampling_rig(candidate), samples, wrap=True)
            escapes = {}
            clearances = sampled_nonhand_object_clearance(
                candidate, points, names, samples, wrap=True, escape_directions_out=escapes)
            direction = np.zeros_like(value)
            body_targets = {}
            rolls = []
            arm_escape = _arm_escape_targets(escapes, names)
            worst_direction = np.zeros_like(value)
            if escapes:
                # Try moving away from the deepest intersected mesh per key.
                # This is a finite proposal across the unsigned-distance plateau.
                moves = np.stack(list(escapes.values()), axis=1)
                strongest = np.linalg.norm(moves, axis=2).argmax(axis=1)
                motion = moves[np.arange(len(samples)), strongest]
                coefficients = _periodic_collision_controls(self.basis, samples, motion)
                direction[self.object_slice].reshape(-1, 6)[:, :3] = coefficients
                worst_primitive = min(
                    {index for index, _ in escapes},
                    key=lambda index: (clearances[f"objectNonHandSurface:{index}"].min(),
                                       index))
                worst_moves = np.stack([move for (index, _), move in escapes.items()
                                        if index == worst_primitive], axis=1)
                strongest = np.linalg.norm(worst_moves, axis=2).argmax(axis=1)
                worst_direction[self.object_slice].reshape(-1, 6)[:, :3] = (
                    _periodic_collision_controls(
                        self.basis, samples, worst_moves[np.arange(len(samples)), strongest]))
                for (_, mesh_id), displacement in escapes.items():
                    # The proximal endpoint can move away while the material
                    # palm remains attached through the normal grip feature.
                    if mesh_id.startswith("wearSegment:"):
                        owners = mesh_id.removeprefix("wearSegment:").split("->", 1)
                    elif mesh_id.startswith("wearSphere:"):
                        owners = [mesh_id.removeprefix("wearSphere:")]
                    else:
                        continue
                    owner = owners[0]
                    if owner not in names:
                        continue
                    target = body_targets.setdefault(owner, np.zeros_like(displacement))
                    larger = np.linalg.norm(displacement, axis=1) > np.linalg.norm(target, axis=1)
                    target[larger] = -displacement[larger]
                body_targets = {
                    owner: self.basis @ _periodic_collision_controls(
                        self.basis, samples, displacement)
                    for owner, displacement in body_targets.items()
                }
                active = samples[np.any(motion != 0., axis=1)]
                if not len(active):
                    return direction, body_targets, rolls, worst_direction, arm_escape
                distance = abs(cursors[:, None] - active)
                distance = np.minimum(distance, len(cursors) - distance).min(axis=1)
                window = .5 + .5 * np.cos(np.pi * np.minimum(1., distance / 2.))
                shared = candidate["equipmentConstraints"]["sharedObject"]
                contacts = [shared["localContacts"][name] for name in
                            candidate["equipmentConstraints"]["endpointPair"]]
                base_t = np.asarray([pose["translation"] for pose in shared["poses"]])
                base_q = Rotation.from_quat([pose["quaternionXYZW"] for pose in shared["poses"]])
                for angle in (-.5, .5):
                    target_t, target_q = _roll_about_grip_line(
                        base_t, base_q, contacts, angle * window)
                    key_change = np.column_stack((target_t - base_t,
                        (rotations.inv() * target_q).as_rotvec()
                        - (rotations.inv() * base_q).as_rotvec()))
                    roll = np.zeros_like(value)
                    roll[self.object_slice] = np.linalg.lstsq(
                        self.basis, key_change, rcond=None)[0].ravel()
                    rolls.append(roll)
            return direction, body_targets, rolls, worst_direction, arm_escape

        observations = reference.get("sourceObservations", {}).get("observations", [])
        observation_keys = np.array([row["candidateFrameIndex"] for row in observations], int)
        if len(observation_keys):
            # Smooth source corrections across exposures, not nearest-key jumps.
            dist = abs(cursors[:, None] - observation_keys[None, :])
            dist = np.minimum(dist, len(cursors) - dist)
            spread = np.maximum(0., 1 - dist / max(2., len(cursors) / (2*len(observations))))**2
            constant = np.linalg.lstsq(self.basis, np.ones(len(cursors)), rcond=None)[0]

        def object_source_step(value):
            direction = np.zeros_like(value)
            if not len(observation_keys):
                return direction
            margins = self._object_source_margins(self.materialize(value))
            if margins is None or margins.min() >= 0.:
                return direction
            delta = 1e-5
            columns = []
            for axis in range(6):
                trial = value.copy()
                trial[self.object_slice].reshape(-1, 6)[:, axis] += constant * delta
                columns.append((self._object_source_margins(self.materialize(trial))
                                - margins) / delta)
            derivative = np.stack(columns, axis=-1)
            corrections = np.zeros((len(margins), 6))
            for row, (margin, jacobian) in enumerate(zip(margins, derivative, strict=True)):
                violated = margin < 0.
                if violated.any():
                    # The exact box and enclosure ordering are reevaluated in
                    # the line search; this only supplies a local direction.
                    corrections[row] = np.linalg.lstsq(
                        np.vstack((jacobian[violated], 10. * np.eye(6))),
                        np.r_[-margin[violated], np.zeros(6)], rcond=None)[0]
            direction[self.object_slice] = np.linalg.lstsq(
                self.basis, spread @ corrections, rcond=None)[0].ravel()
            return direction

        value = initial.copy()
        state = evaluate(value)
        history = []
        from .contact_interpolation import ContactFootIKUnreachable
        native_tracks = self.payload["fixedRig"].get("contactFootTracks") or {}
        protected_reach = False
        rejected_reach_trials = 0
        rejected_material_trials = 0
        material_witnesses = []
        proposal_directions = []
        grids = (((4, 0.), (7, .5)) if proposal_only_deadline is not None
                 else ((64, 0.), (127, .5)))

        def replay_material(value):
            candidate = self.materialize(value)
            for subdivisions, offset in grids:
                margins = self.materialized_hard_contract_margins(
                    candidate, subdivisions=subdivisions, sample_offset=offset)
                yield self.hard_row_layout, margins

        def screen_joint_proposals(base, proposals):
            """Cheap serialized veto before the independent admission grids."""
            if not proposals:
                return []
            import json

            def rows(value, subdivisions, offset):
                payload = json.loads(json.dumps(self.materialize(value), allow_nan=False))
                margins = self.materialized_hard_contract_margins(
                    payload, subdivisions=subdivisions, sample_offset=offset)
                return self.hard_row_layout, margins

            for subdivisions, offset in ((4, 0.), (7, .5)):
                layout, before = rows(base, subdivisions, offset)
                rank = _collision_plateau_rank(layout, before)
                retained = []
                for trial, state in proposals:
                    trial_layout, after = rows(trial, subdivisions, offset)
                    if (trial_layout != layout or np.any((before >= 0.) & (after < 0.))
                            or next(_material_contact_regressions(layout, before, after), None)):
                        continue
                    proposed_rank = _collision_plateau_rank(layout, after)
                    if any(proposed_rank[key] > value for key, value in rank.items()):
                        retained.append((trial, state))
                proposals = retained
                if not proposals:
                    break
            return proposals

        def replay_reach(value):
            candidate = self.materialize(value)
            rig = _native_sampling_rig(candidate)
            cyclic = bool((candidate.get("loop") or {}).get("enabled"))
            # Include the fractional samples at which an immutable support
            # target can exceed leg reach even when every key is sampleable.
            stop = self.problem.count if cyclic else self.problem.count - 1
            try:
                for subdivisions, offset in grids:
                    count = stop * subdivisions + (not cyclic and offset == 0.)
                    sample_rig(rig, (np.arange(count) + offset) / subdivisions, wrap=cyclic)
            except ContactFootIKUnreachable:
                return False
            return True

        if couple_body and native_tracks.get("version") == 2:
            protected_reach = replay_reach(value)
        exact_baseline = (list(replay_material(value)) if fit_support and protected_reach
                          and "inferredGrasp" in reference else None)
        for _ in range(iterations):
            if proposal_only_deadline is not None and monotonic() >= proposal_only_deadline:
                break
            body_modes = reach_directions(value)
            body = body_modes.sum(axis=1)
            obj = object_step(value, *state[3:6])
            image = object_source_step(value)
            if proposal_only_deadline is not None:
                # Retain independent tangent proposals even when every
                # finite trial is vetoed. The conic model can combine them
                # while enforcing the protected families simultaneously.
                proposal_directions.extend((*body_modes.T, obj, image))
                # Surface-distance gradients can be flat inside a solid.
                # Use production mesh escape witnesses to add a finite
                # geometric direction, without treating it as a valid move.
                escape, _, _, worst_escape, _ = collision_escape_step(value)
                proposal_directions.extend((escape, worst_escape))
            directions = (body, obj, .5 * (body + obj))
            if np.any(image):
                directions += (image, .5 * (body + obj + image))
            trials = (np.clip(value + fraction * direction, lower, upper)
                      for direction in directions
                      for fraction in (1., .5))
            tested = []
            for trial in trials:
                try:
                    tested.append((trial, evaluate(trial)))
                except ContactFootIKUnreachable:
                    if proposal_only_deadline is None:
                        raise
                    rejected_reach_trials += 1
            collision_trials = []
            if np.any(image):
                # Moving the object to its observed region and then reaching
                # for it is a coupled alternative to scoring the transient
                # open grip as if it were the completed proposal.
                for fraction in (1., .5):
                    trial = np.clip(value + fraction * image, lower, upper)
                    for _ in range(2):
                        reach = reach_direction(trial)
                        trial = np.clip(trial + reach, lower, upper)
                    tested.append((trial, evaluate(trial)))
            if fit_support:
                if exact_baseline is not None and proposal_only_deadline is None:
                    escape, body_targets, rolls, worst_escape, arm_escape = collision_escape_step(value)
                    joint_trials = []
                    if arm_escape and grip_subdivisions > 1:
                        swivel = self.contact_driven_pose_directions(
                            value, phase_subdivisions=grip_subdivisions,
                            phase_escape=arm_escape).sum(axis=1)
                        for fraction in (1., .5, .25):
                            joint = np.clip(value + fraction * swivel, lower, upper)
                            joint_trials.append((joint, evaluate(joint)))
                    for object_direction in (worst_escape, *rolls):
                        if not np.any(object_direction):
                            continue
                        # Pull both palms toward the *same moved solid* on
                        # the phase grid. Neither an isolated roll nor an
                        # arm fit to the old solid models this correction.
                        for fraction in (.125, .5):
                            moved = np.clip(value + fraction * object_direction, lower, upper)
                            # Recompute remaining collision witnesses in the
                            # moved solid frame. Using the old escape vector
                            # here would ask the arm to clear the same gap
                            # twice and could undo the object's contribution.
                            _, _, _, _, moved_arm_escape = collision_escape_step(moved)
                            arms = self.contact_driven_pose_directions(
                                value, phase_subdivisions=grip_subdivisions,
                                target_parameters=moved,
                                phase_escape=moved_arm_escape).sum(axis=1)
                            joint = np.clip(moved + arms, lower, upper)
                            joint_trials.append((joint, evaluate(joint)))
                    collision_trials.extend(screen_joint_proposals(value, joint_trials))
                    for roll in rolls:
                        trial = np.clip(value + roll, lower, upper)
                        collision_trials.append((trial, evaluate(trial)))
                    if np.any(escape):
                        for fraction in (1., .5):
                            trial = np.clip(value + fraction * escape, lower, upper)
                            trial = np.clip(trial + reach_direction(trial), lower, upper)
                            collision_trials.append((trial, evaluate(trial)))
                    if body_targets:
                        swivel = self.contact_driven_pose_directions(
                            value, couple_body=True,
                            seed_source_scale=contact_scale / source_pixel_scale,
                            joint_escape=body_targets).sum(axis=1)
                        for direction in (swivel, .5 * (swivel + escape)):
                            for fraction in (1., .5):
                                trial = np.clip(value + fraction * direction, lower, upper)
                                collision_trials.append((trial, evaluate(trial)))
                # Refit the rigid pose to the moved palms, not the palms of
                # the previous support configuration.
                for fraction in ((.5,) if proposal_only_deadline is not None
                                 else (1., .5, .25, .125)):
                    if (proposal_only_deadline is not None
                            and monotonic() >= proposal_only_deadline):
                        break
                    trial = np.clip(value + fraction * body, lower, upper)
                    if proposal_only_deadline is not None and not replay_reach(trial):
                        rejected_reach_trials += 1
                        continue
                    # Preserve the new support during the reach update by
                    # using only the arm owners below the common trunk.
                    arm = self.contact_driven_pose_directions(
                        trial, phase_subdivisions=grip_subdivisions).sum(axis=1)
                    for arm_fraction in (0., .5, 1.):
                        reached = np.clip(trial + arm_fraction * arm, lower, upper)
                        moved = evaluate(reached)
                        if arm_fraction:
                            tested.append((reached, moved))
                        correction = object_step(reached, *moved[3:6])
                        for object_fraction in (1., .5):
                            fitted = np.clip(reached + object_fraction * correction, lower, upper)
                            tested.append((fitted, evaluate(fitted)))
            retained = None
            ordered = [(trial, trial_state, False) for trial, trial_state in sorted(
                tested, key=lambda item: item[1][0]) if trial_state[0] < state[0]]
            if exact_baseline is not None:
                ordered.extend((trial, trial_state, True) for trial, trial_state in sorted(
                    collision_trials, key=lambda item: item[1][0]))
            for trial, trial_state, collision_trial in ordered:
                if (proposal_only_deadline is not None
                        and monotonic() >= proposal_only_deadline):
                    break
                if np.array_equal(trial, value):
                    continue
                if fit_support and (
                    (not collision_trial and (
                        trial_state[1].max() > state[1].max()
                        or trial_state[6] > state[6]))
                    or np.mean(trial_state[1]**2) > np.mean(state[1]**2)
                    or np.sum(trial_state[2]**2) > np.sum(state[2]**2)
                    or trial_state[7] > state[7]
                ):
                    continue
                if exact_baseline is not None:
                    exact_trial = []
                    try:
                        for grid_index, ((layout, before), (trial_layout, after)) in enumerate(
                                zip(exact_baseline, replay_material(trial), strict=True)):
                            witness = (next(_material_contact_regressions(layout, before, after), None)
                                       if layout == trial_layout else None)
                            if (proposal_only_deadline is not None and layout == trial_layout
                                    and np.any((before >= 0.) & (after < 0.))):
                                rejected_material_trials += 1
                                newly_failed = (before >= 0.) & (after < 0.)
                                boundaries = np.cumsum([count for _, count in layout])[:-1]
                                material_witnesses.append({
                                    "gridIndex": grid_index,
                                    "newlyFailedByFamily": {
                                        family: int(np.count_nonzero(row))
                                        for (family, _), row in zip(
                                            layout, np.split(newly_failed, boundaries),
                                            strict=True) if row.any()
                                    },
                                })
                                break
                            if collision_trial and layout == trial_layout and witness is None:
                                baseline_rank = _collision_plateau_rank(layout, before)
                                trial_rank = _collision_plateau_rank(layout, after)
                                if (not any(trial_rank[key] > rank
                                            for key, rank in baseline_rank.items())
                                        or any(trial_rank[key] < rank
                                               for key, rank in baseline_rank.items())
                                        or np.any((before >= 0.) & (after < 0.))):
                                    break
                            if layout != trial_layout or witness is not None:
                                rejected_material_trials += 1
                                record = {"gridIndex": grid_index,
                                          "rowIdentityChanged": layout != trial_layout}
                                if witness is not None:
                                    family, sample, row, floor = witness
                                    record.update(family=family, sample=sample, floor=floor,
                                                  before=float(before[row]), after=float(after[row]))
                                material_witnesses.append(record)
                                break
                            exact_trial.append((trial_layout, after))
                    except ContactFootIKUnreachable:
                        rejected_reach_trials += 1
                        continue
                    if len(exact_trial) != len(exact_baseline):
                        continue
                    exact_baseline = exact_trial
                elif protected_reach and not replay_reach(trial):
                    rejected_reach_trials += 1
                    continue
                retained = trial, trial_state
                break
            if retained is None:
                break
            value, state = retained
            history.append(dict(merit=state[0], peakGripMeters=float(state[1].max()),
                                sourceRmsPx=float(np.sqrt(np.mean(np.sum(state[2]**2, axis=1)))),
                                inferredSupportPenalty=float(state[6])))
        return dict(value=value, history=history, admitted=False,
                    checkpointGrids=grids,
                    proposalDirections=proposal_directions,
                    protectedNativeReach=protected_reach,
                    rejectedNativeReachTrials=rejected_reach_trials,
                    rejectedExactMaterialTrials=rejected_material_trials,
                    rejectedExactMaterialWitnesses=material_witnesses,
                    requiresFullProductionValidation=True)

    def fixed_body_restoration_obstructions(self, parameters, *, subdivisions=64):
        """Necessary geometry conditions for the object/support-only chart.

        Eliminate unrestricted constant grip spacing and floor height exactly
        on actual production samples. Even arbitrary object poses cannot repair
        an empty spacing interval with a fixed body. These are obstructions to
        completing this chart, not to partial restoration or the full body
        problem. Do not use a nonempty interval as an acceptance gate.
        """
        from .equipment_constraints import constant_target_obstruction
        from .rig_playback import PLAYBACK_CONTACT_LIMIT_METERS
        from .source_support_timeline import inferred_support_samples

        if type(subdivisions) is not int or subdivisions < 1:
            raise ValueError("positive integer subdivisions required")
        candidate = self.materialize(parameters)
        cursors = np.arange(self.problem.count * subdivisions) / subdivisions
        points = sample_rig(_native_sampling_rig(candidate), cursors, wrap=True)
        equipment = candidate["equipmentConstraints"]
        anchors = equipment_attachment_points(candidate, points, self.problem.rig.names)
        left, right = equipment["endpointPair"]
        spacing = np.linalg.norm(anchors[left] - anchors[right], axis=1)
        errors, _ = inferred_support_samples(candidate, cursors)
        return {
            "rigidSpacing": constant_target_obstruction(
                spacing, equipment["toleranceMeters"]),
            "inferredFloorDisplacement": constant_target_obstruction(
                errors, PLAYBACK_CONTACT_LIMIT_METERS),
            "scope": "fixed_body_sampled_necessary_conditions_only",
            "subdivisions": subdivisions,
            "admitted": False,
        }

    def phase_local_grasp_basis(self, parameters, coupled_directions):
        """Localize body/object search directions at material grip and solid witnesses.

        This only changes the proposal chart. Source, support and exact
        clearance acceptance (including the shifted grid) stay with the
        serialized conic guards.
        """
        from .equipment_constraints import sampled_nonhand_object_clearance

        value = np.asarray(parameters, dtype=float)
        directions = np.asarray(coupled_directions, dtype=float)
        if (value.shape != self.initial.shape or directions.ndim != 2
                or directions.shape[0] != len(value)
                or not np.isfinite(value).all() or not np.isfinite(directions).all()):
            raise ValueError("invalid phase-local grasp chart")
        candidate = self.materialize(value)
        names = self.problem.rig.names
        count = self.problem.count
        cursors = (np.arange(4 * count) + .5) / 4.
        points = sample_rig(_native_sampling_rig(candidate), cursors, wrap=True)
        equipment = candidate["equipmentConstraints"]
        shared = equipment["sharedObject"]
        palms = equipment_attachment_points(candidate, points, names)
        targets = sample_shared_object_contacts(shared, cursors, wrap=True)
        pair = equipment["endpointPair"]
        span = np.linalg.norm(palms[pair[1]] - palms[pair[0]], axis=1)
        landmarks = [
            2. * shared["attachmentToleranceMeters"]
            - abs(span - equipment["distanceMeters"]),
            *(shared["attachmentToleranceMeters"] - np.linalg.norm(
                palms[name] - targets[name], axis=1) for name in pair),
        ]
        clearance = sampled_nonhand_object_clearance(candidate, points, names, cursors, wrap=True)
        landmarks.extend(gaps for label, gaps in clearance.items()
                         if label.startswith("objectNonHandSurface:"))
        selected = []
        keys = np.arange(count)
        radius = max(2., count / 8.)
        for rows in landmarks:
            i = int(rows.argmin())
            if rows[i] >= 0.:
                continue
            center = cursors[i]
            if any(min(abs(center - previous), count - abs(center - previous))
                   < radius / 2. for previous in selected):
                continue
            selected.append(center)
        if not selected:
            return np.empty((len(value), 0))

        inverse = np.linalg.pinv(self.basis)
        body = directions[:self.pose_size].reshape(
            self.basis.shape[1], self.chart.channels, -1)
        obj = directions[self.object_slice].reshape(self.basis.shape[1], 6, -1)
        columns = []
        for center in selected:
            distance = abs((keys - center + count / 2.) % count - count / 2.)
            window = .5 + .5 * np.cos(np.pi * np.minimum(1., distance / radius))
            local = (inverse * window) @ self.basis
            columns.append(np.vstack((
                np.einsum("ij,jck->ick", local, body).reshape(self.pose_size, -1),
                np.einsum("ij,jck->ick", local, obj).reshape(self.object_size, -1),
                np.zeros((2, directions.shape[1])),
            )))
        return np.column_stack(columns)

    def with_additional_source_owners(self, parameters, owners):
        """Expand representation without rebasing source evidence or moving pose.

        Return the new problem, exact lifted controls and linear embedding. New
        outgoing rotations start at zero; all old temporal coefficients and
        independent object/support controls retain their original meaning.
        """
        if getattr(self, "periodic_foot_axis_keys", ()):
            raise ValueError("the registered foot-axis chart cannot change owners")
        parameters = np.asarray(parameters, float)
        if parameters.shape != self.initial.shape or not np.isfinite(parameters).all():
            raise ValueError("invalid source controls")
        rig = self.problem.rig
        existing = [rig.names[rig.parents[group[0]]] for group in self.chart.groups]
        requested = list(owners)
        if len(set(requested)) != len(requested) or set(existing) & set(requested):
            raise ValueError("additional source owners must be new and unique")
        expanded = SourceCoupledInference(
            self.payload, basis=self.basis, owners=existing + requested,
            cameras=self.cameras, pixels=self.pixels, confidence=self.confidence,
            joint_names=[rig.names[i] for i in self.joint_indices],
            support_timeline=self.timeline, support_mapping=self.mapping,
            conditional_object_attachment=getattr(self, "conditional_object_attachment", False))
        # A retained problem may carry an explicitly selected inferred plane.
        # Expanding rotations must not recompute that nuisance reference.
        expanded.floor_prior = self.floor_prior
        expanded.seed_dense = self.seed_dense.copy()
        embedding = np.zeros((expanded.initial.size, self.initial.size))
        for mode in range(self.basis.shape[1]):
            old_start = mode * self.chart.channels
            new_start = mode * expanded.chart.channels
            embedding[new_start:new_start + self.chart.channels,
                      old_start:old_start + self.chart.channels] = np.eye(self.chart.channels)
        embedding[expanded.pose_size:, self.pose_size:] = np.eye(self.object_size + 2)
        return expanded, embedding @ parameters, embedding

    def with_additional_temporal_modes(self, parameters, modes):
        """Append key-space modes without changing any retained coefficients.

        All existing owners, the rigid object and both scalar controls remain
        available. The caller can project the enlarged chart onto selected
        channels for a bounded diagnostic without changing the source clock.
        """
        if getattr(self, "periodic_foot_axis_keys", ()):
            raise ValueError("the registered foot-axis chart cannot change temporal modes")
        parameters = np.asarray(parameters, float)
        if parameters.shape != self.initial.shape or not np.isfinite(parameters).all():
            raise ValueError("invalid source controls")
        modes = np.asarray(modes, float)
        if modes.ndim != 2 or modes.shape[0] != self.problem.count or not modes.shape[1]:
            raise ValueError("expected additional modes with one row per source key")
        rig = self.problem.rig
        expanded = SourceCoupledInference(
            self.payload, basis=np.column_stack((self.basis, modes)),
            owners=[rig.names[rig.parents[group[0]]] for group in self.chart.groups],
            cameras=self.cameras, pixels=self.pixels, confidence=self.confidence,
            joint_names=[rig.names[i] for i in self.joint_indices],
            support_timeline=self.timeline, support_mapping=self.mapping,
            conditional_object_attachment=getattr(self, "conditional_object_attachment", False))
        expanded.floor_prior = self.floor_prior
        expanded.seed_dense = self.seed_dense.copy()
        embedding = np.zeros((expanded.initial.size, self.initial.size))
        embedding[:self.pose_size, :self.pose_size] = np.eye(self.pose_size)
        embedding[expanded.pose_size:expanded.pose_size+self.object_size,
                  self.pose_size:self.pose_size+self.object_size] = np.eye(self.object_size)
        embedding[-2:, -2:] = np.eye(2)
        return expanded, embedding @ parameters, embedding

    def restore_hard_contract(self, initial, bounds, deadline, evidence, *,
                              parameter_indices=None, max_nfev=60, trial_guard):
        """Restore individual production samples; never minimize away identities.

        A caller may explicitly choose the existing restricted chart. Omitted
        controls remain at their supplied values, not assumed independent.
        The independent serialized production guard is mandatory.
        """
        from .coupled_solver_execution import restore_feasibility

        origin = np.asarray(initial, float).copy()
        self.require_grasp_object_surface(origin, evidence)
        indices = (np.arange(origin.size) if parameter_indices is None
                   else np.asarray(parameter_indices, dtype=int))
        if (origin.shape != self.initial.shape or indices.ndim != 1
                or len(np.unique(indices)) != len(indices)
                or np.any(indices < 0) or np.any(indices >= origin.size)):
            raise ValueError("invalid restoration chart")
        self.hard_contract_margins(origin, subdivisions=64)
        layout = self.hard_row_layout
        evidence.event("production_row_identity", subdivisions=64, rowLayout=layout,
                       fullVariables=origin.size, retainedIndices=indices.tolist(),
                       independentGuardRequired=True)

        def expand(value):
            full = origin.copy()
            full[indices] = value
            return full

        def margins(value):
            result = self.hard_contract_margins(expand(value), subdivisions=64)
            if self.hard_row_layout != layout:
                raise ValueError("hard-row identity changed")
            return result

        fit = restore_feasibility(
            margins, origin[indices], bounds, None, deadline, evidence,
            checkpoint_value=expand, max_nfev=max_nfev, row_layout=layout,
            norm_constraints=lambda: self.hard_norm_constraints,
            trial_guard=lambda value: trial_guard(expand(value)))
        return None if fit is None else expand(fit)

    def require_grasp_object_surface(self, parameters, evidence):
        """Check pose-invariant contact incompatibility before a large Jacobian."""
        candidate = self.materialize(parameters)
        shared = candidate["equipmentConstraints"]["sharedObject"]
        if "inferredGrasp" not in shared:
            return
        report = grasp_object_surface_preflight(shared)
        evidence.event("grasp_object_surface_preflight", **report)
        if not report["objectContactsCompatible"]:
            raise ValueError("inferred grasp requires object-side solid surface contacts; "
                             "wrist proxies cannot be repaired by body optimization")

    def materialize(self, parameters, *, foot_tracks=None):
        parameters = np.asarray(parameters, float)
        if parameters.shape != self.initial.shape or not np.isfinite(parameters).all():
            raise ValueError("invalid coupled parameters")
        value = self.chart.expand(parameters[:self.pose_size].reshape(self.chart.initial.shape))
        coordinates = self.problem.pose_coordinates(value)
        result = deepcopy(self.payload)
        result["fixedRig"]["coordinates"] = coordinates.tolist()
        if foot_tracks is not None:
            if getattr(self, "periodic_foot_axis_keys", ()):
                raise ValueError("external axes cannot replace the registered foot-axis chart")
            _validate_foot_orientation_tracks(
                result["fixedRig"].get("contactFootTracks", {}), foot_tracks)
            # Native playback owns the contact correction and its fade at
            # stored keys. Do not relabel corrected track axes as source
            # shoeOrientation or overwrite the legacy stored-key authority.
            result["fixedRig"]["contactFootTracks"] = deepcopy(foot_tracks)
        if getattr(self, "periodic_foot_axis_keys", ()):
            self._apply_periodic_foot_axes(result, parameters)
        # Production applies its socket guard even at integer cursors. Export
        # that exact state, not unguarded FK that disagrees with the objective.
        points = sample_rig(_native_sampling_rig(result),
                            np.arange(self.problem.count), wrap=True)
        for frame, point in zip(result["frames"], points):
            frame["joints"] = dict(zip(self.problem.rig.names, point.tolist()))
        shared = result["equipmentConstraints"]["sharedObject"]
        controls = parameters[self.object_slice].reshape(self.basis.shape[1], 6)
        delta = self.basis @ controls
        for pose, change in zip(shared["poses"], delta):
            pose["translation"] = (np.asarray(pose["translation"]) + change[:3]).tolist()
            pose["quaternionXYZW"] = (
                Rotation.from_quat(pose["quaternionXYZW"])
                * Rotation.from_rotvec(change[3:])).as_quat().tolist()
        # Positive scale, symmetric object-local grip prior; not measured spacing.
        scale = np.exp(parameters[-2])
        shared = scale_shared_object_geometry(shared, scale)
        result["equipmentConstraints"]["sharedObject"] = shared
        contacts = shared["localContacts"]
        result["equipmentConstraints"]["distanceMeters"] *= float(scale)
        if getattr(self, "conditional_object_attachment", False):
            pair = result["equipmentConstraints"]["endpointPair"]
            if len(pair) != 2 or set(pair) != set(contacts):
                raise ValueError("conditional attachment requires exactly the bound endpoint pair")
            anchors = equipment_attachment_points(result, points, self.problem.rig.names)
            fit = conditional_two_contact_poses(
                [contacts[name] for name in pair],
                np.stack([anchors[name] for name in pair], axis=1),
                [pose["quaternionXYZW"] for pose in shared["poses"]])
            for pose, translation, quaternion in zip(
                    shared["poses"], fit["translations"], fit["quaternionsXYZW"]):
                pose["translation"] = translation.tolist()
                pose["quaternionXYZW"] = quaternion.tolist()
            shared["conditionalAttachment"] = {
                "geometryProvenance": "inferred",
                "twistObserved": False,
                "twistGauge": "shortest_swing_from_retained_orientation",
                "interpolationEstablished": False,
            }
        result.update(accepted=False, promotable=False, diagnosticOnly=True)
        result["inferredSupportTimeline"] = deepcopy(self.timeline)
        result["inferredSupportMapping"] = dict(self.mapping)
        result["inferredSupportModel"] = {
            "contactHypothesis": "raised_heel_toe_on_horizontal_plane",
            "geometryProvenance": "inferred", "stationarityEstablished": False}
        result["renderFloorY"] = self.floor_prior + float(parameters[-1])
        if not hasattr(self, "periodic_foot_axis_keys"):
            result["renderFloorSource"] = "inferred_bilateral_toe_plane_nuisance_not_measured"
        return result

    def forefoot_orientation_seed(self, candidate, deadline):
        """Propose inferred shoe orientation without refitting material anchors."""
        from time import monotonic
        from scipy.optimize import minimize
        from .foot_geometry import _sample_material_foot_geometry, validate_material_shoes
        from .rig_playback import PLAYBACK_CONTACT_LIMIT_METERS, PLAYBACK_FLOOR_LIMIT_METERS

        tracks = candidate["fixedRig"].get("contactFootTracks", {})
        if tracks.get("version") != 2 or not any(
                next(_inferred_forefoot_episodes(tracks.get(side, {})), None) is not None
                for side in ("left", "right")):
            return None
        candidate = deepcopy(candidate)
        tracks = candidate["fixedRig"]["contactFootTracks"]
        residual, _ = self._source_key_observations(candidate)
        peak = np.linalg.norm(residual, axis=1).max()
        energy = np.linalg.norm(residual)
        floor = candidate["renderFloorY"]
        changed = False

        for side in ("left", "right"):
            track = tracks.get(side, {})
            for episode in _inferred_forefoot_episodes(track):
                start, end = episode["startFrame"], episode["endFrame"]
                keys = slice(start, end + 1)
                direction = np.asarray(track["directions"][keys])
                lateral = np.asarray(track["sideAxes"][keys])
                count = min(5, end - start + 1)
                modes = np.cos(np.pi * np.linspace(0, 1, end - start + 1)[:, None]
                               * np.arange(count))
                cursors = np.arange(2 * start, 2 * end + 1) / 2
                cache = None

                def apply(controls):
                    track["directions"][keys], track["sideAxes"][keys] = _rotate_foot_track_keys(
                        direction, lateral, modes @ controls.reshape(count, 3))

                def margins(controls):
                    nonlocal cache
                    if monotonic() >= deadline:
                        raise TimeoutError("forefoot orientation seed deadline")
                    if cache is not None and np.array_equal(cache[0], controls):
                        return cache[1]
                    apply(controls)
                    try:
                        points, axes = sample_rig(_native_sampling_rig(candidate), cursors,
                                                  wrap=True, return_side_axes=True)
                        geometry = _sample_material_foot_geometry(
                            candidate, cursors, points, side_axes_override=axes)
                        vertices = {}
                        validate_material_shoes(
                            candidate, points, cursors, floor_limit=PLAYBACK_FLOOR_LIMIT_METERS,
                            contact_limit=PLAYBACK_CONTACT_LIMIT_METERS,
                            _sampled_geometry=geometry, vertex_margins_out=vertices)
                        error, _ = self._source_key_observations(candidate)
                        result = np.r_[
                            geometry[side]["heel"][:, 1] - floor + PLAYBACK_FLOOR_LIMIT_METERS,
                            geometry[side]["toe"][:, 1] - floor + PLAYBACK_FLOOR_LIMIT_METERS,
                            vertices[side].min(axis=1),
                            .001 * (peak - np.linalg.norm(error, axis=1).max()),
                            .001 * (energy - np.linalg.norm(error))]
                    except ValueError:
                        result = np.full(3 * len(cursors) + 2, -1.)
                    cache = controls.copy(), result
                    return result

                def constrain(value):
                    rows = margins(value[:-1])
                    return np.r_[rows[:-2] - value[-1], rows[-2:]]

                zero = np.zeros(3 * count)
                initial = margins(zero)
                if initial[:len(cursors)].min() >= 0. or initial.min() <= -1.:
                    continue
                proposal = minimize(
                    lambda x: -x[-1] + .0001 * np.dot(x[:-1], x[:-1]),
                    np.r_[zero, initial.min()], method="SLSQP",
                    constraints=[dict(type="ineq", fun=constrain)],
                    bounds=[(-.08, .08)] * len(zero) + [(-.1, .1)],
                    options={"maxiter": 20, "ftol": 1e-8})
                # This is only a local proposal. The serialized independent
                # guards own the actual non-regression decision.
                rows = margins(proposal.x[:-1])
                if rows[:-2].min() > initial[:-2].min() and rows[:len(cursors)].min() >= 0.:
                    apply(proposal.x[:-1])
                    changed = True
                else:
                    apply(zero)
        return tracks if changed else None

    def spacing_geometry_direction(self, parameters, *, coefficient_radius, deadline,
                                   subdivisions=4, pose_columns=None):
        """One bounded arm/body proposal in the existing temporal chart.

        This is a geometry prerequisite, not a feasibility solve or admission.
        Sample between keys, including the wrap interval. Differentiate the
        fixed material witnesses through production FK, not the wrist proxies.
        Penalize confidence-weighted image displacement, not inferred depth.
        The retained object gauge and spacing controls are untouched. Use the
        direction in the coupled separator; this fit does not protect rows.
        """
        from time import monotonic
        from scipy.optimize import lsq_linear

        base = np.asarray(parameters, float)
        if (base.shape != self.initial.shape or not np.isfinite(base).all()
                or not np.isfinite(coefficient_radius) or coefficient_radius <= 0):
            raise ValueError("finite controls and positive coefficient radius required")

        if type(subdivisions) is not int or subdivisions < 1:
            raise ValueError("positive integer subdivisions required")
        columns = (np.arange(self.pose_size) if pose_columns is None
                   else np.asarray(pose_columns))
        if (columns.ndim != 1 or columns.dtype.kind not in "iu" or not len(columns)
                or np.any(columns < 0) or np.any(columns >= self.pose_size)
                or len(np.unique(columns)) != len(columns)):
            raise ValueError("distinct pose columns required")
        cursors = np.arange(self.problem.count * subdivisions) / subdivisions
        confidence = np.sqrt(self.confidence[self.visible])[:, None]
        equipment = self.payload["equipmentConstraints"]
        tolerance = min(equipment["toleranceMeters"],
                        2 * equipment["sharedObject"]["attachmentToleranceMeters"])
        if not np.isfinite(tolerance) or tolerance <= 0:
            raise ValueError("positive finite spacing and attachment tolerance required")

        def observe(value):
            if monotonic() >= deadline:
                raise TimeoutError("spacing geometry deadline")
            payload = self.materialize(value)
            equipment = payload["equipmentConstraints"]
            pair = equipment["endpointPair"]
            points = sample_rig(_native_sampling_rig(payload), cursors, wrap=True)
            anchors = equipment_attachment_points(payload, points, self.problem.rig.names)
            spacing = np.linalg.norm(anchors[pair[1]] - anchors[pair[0]], axis=1)
            projected = self._project_source_keys(points[::subdivisions])
            pixels = self._project_visible(projected, self.visible)
            return spacing - equipment["distanceMeters"], pixels

        residual, pixels = observe(base)
        jacobian = np.empty((len(residual), len(columns)))
        image_jacobian = np.empty((pixels.size, len(columns)))
        epsilon = 1e-5
        for index, column in enumerate(columns):
            probe = base.copy()
            probe[column] += epsilon
            spacing, projected = observe(probe)
            jacobian[:, index] = (spacing - residual) / epsilon
            image_jacobian[:, index] = ((projected - pixels) * confidence / epsilon).ravel()
        active = np.flatnonzero(np.max(abs(jacobian), axis=0) > 1e-9)
        if not len(active):
            raise ValueError("temporal body chart has no spacing leverage")
        excess = residual - np.clip(residual, -tolerance, tolerance)
        # Normalize by existing scales, not a new source acceptance tolerance.
        # Root/collar/spine modes without direct spacing leverage can still
        # compensate image motion, so retain them in the joint proposal.
        baseline_error = (pixels - self.pixels[self.visible]) * confidence
        image_scale = max(1., np.linalg.norm(baseline_error))
        spacing_scale = tolerance * np.sqrt(len(residual))
        matrix = np.vstack((jacobian / spacing_scale, image_jacobian / image_scale))
        target = np.r_[-excess / spacing_scale, np.zeros(pixels.size)]
        # Solve inside the trust box. Scaling an unconstrained inverse by its
        # largest coefficient can discard useful motion in every other mode
        # when nearly redundant temporal modes request cancelling corrections.
        fitted = lsq_linear(
            matrix, target, bounds=(-coefficient_radius, coefficient_radius),
            method="bvls", max_iter=40)
        step = fitted.x
        if monotonic() >= deadline:
            raise TimeoutError("spacing geometry deadline")
        direction = np.zeros_like(base)
        direction[columns] = step
        return {
            "direction": direction,
            "baseSpacingResiduals": residual,
            "predictedSpacingResiduals": residual + jacobian @ step,
            "activePoseColumns": columns[active],
            "subdivisions": subdivisions,
            "linearSolveConverged": bool(fitted.success),
            "linearSolveIterations": fitted.nit,
            "admitted": False,
            "requiresFullProductionValidation": True,
        }

    def restore_conic_contract(self, initial, bounds, deadline, evidence, *,
                               parameter_indices=None, parameter_basis=None, trial_guard=None,
                               radius=.0015625, max_bases=1, max_trials=4,
                               max_active_sets=4, failed_family_tradeoff=.1,
                               chart_coordinate_scales=None, model_subdivisions=64,
                               protect_audit_spacing=False, audit_clearance_band=None,
                               contact_driven=False, joint_ik_directions=False,
                               constructive_checkpoints=False,
                               proposal_family_weights=None,
                               collocated_object=False,
                               screen_fractional_clearance=False,
                               bound_audit_witnesses=False, registered_contact_seed=False,
                               require_final_replay=False):
        """Production-bound conic restoration; never grants source admission.

        Derivatives include every signed row and vector bound from the actual
        object/support chart on the configured proposal grid. The fixed nominal
        and shifted independent guards do not use that grid. No saved derivative
        or dependency coloring is used.
        Must be invoked through a memory/time supervised worker.
        With a parameter basis and explicit chart coordinate scales, bounds
        apply to the full controls and radius is in scaled chart units.
        """
        import hashlib
        import json
        import pickle
        from pathlib import Path
        from time import monotonic
        from scipy.sparse import csr_matrix
        from .coupled_solver_execution import bounded_conic_restoration, atomic_pickle
        from .rig_playback import validate_rig_playback

        if type(model_subdivisions) is not int or not 1 <= model_subdivisions <= 64:
            raise ValueError("model subdivisions must be an integer from 1 through 64")
        if audit_clearance_band is not None and (
                not np.isfinite(audit_clearance_band) or audit_clearance_band <= 0):
            raise ValueError("audit clearance band must be finite and positive")
        if constructive_checkpoints:
            # Do not let the model propose a family regression larger than its
            # exact checkpoint will accept (notably key-clock loop motion).
            failed_family_tradeoff = min(
                failed_family_tradeoff, _CONSTRUCTIVE_FAMILY_TRADEOFF)
        proposal_family_weights = dict(proposal_family_weights or {})
        if any(not isinstance(name, str) or not np.isfinite(weight) or weight <= 0
               for name, weight in proposal_family_weights.items()):
            raise ValueError("proposal family weights must be positive and finite")
        origin = np.asarray(initial, float).copy()
        self.require_grasp_object_surface(origin, evidence)
        depth = self.payload["equipmentConstraints"]["sharedObject"].get(
            "modelAssumptions", {}).get("depthErrorMeters")
        if (isinstance(depth, bool) or not isinstance(depth, (int, float))
                or not np.isfinite(depth) or depth < 0 or depth != self.depth_error):
            raise ValueError("source depth uncertainty changed or unbounded")
        indices = (np.arange(origin.size) if parameter_indices is None
                   else np.asarray(parameter_indices, dtype=int))
        if (origin.shape != self.initial.shape or indices.ndim != 1
                or not len(indices) or len(np.unique(indices)) != len(indices)
                or np.any(indices < 0) or np.any(indices >= origin.size)):
            raise ValueError("invalid conic restoration chart or guard")
        if registered_contact_seed:
            if parameter_basis is not None or not hasattr(self, "registration_identity"):
                raise ValueError("contact-seed probe requires the registered periodic chart")
            seed_bounds = (origin.copy(), origin.copy())
            for full, reduced in zip(seed_bounds, bounds, strict=True):
                full[indices] = reduced
            start = monotonic()
            # Limit speculative initialization to a small fraction of the
            # budget; neither proposal grid is used as an admission check.
            with evidence.phase("registered_joint_contact_seed"):
                seed_result = self.initialize_contact_first(
                    origin, seed_bounds, iterations=1, couple_body=True,
                    proposal_only_deadline=start + min(25., .08 * (deadline - start)))
            demonstrated = seed_result.pop("value") - origin
            directions = seed_result.pop("proposalDirections")
            magnitude = np.linalg.norm(demonstrated)
            axes = np.r_[np.arange(3),
                         np.arange(self.object_slice.start, self.object_slice.start + 6),
                         np.arange(self.object_slice.stop, origin.size - 2)]
            axes = np.intersect1d(axes, indices)
            active = np.isin(np.arange(origin.size), indices)
            modes = []
            for direction in (demonstrated, *directions):
                column = np.where(active, direction, 0.)
                norm = np.linalg.norm(column)
                if norm > 1e-10:
                    modes.append(column / norm)
            basis = np.column_stack((*modes, *np.eye(origin.size)[:, axes].T))
            u, singular, _ = np.linalg.svd(basis, full_matrices=False)
            evidence.event("registered_joint_contact_leverage",
                           retainedDirectionNorm=float(magnitude),
                           compactChartRank=int(np.count_nonzero(singular > 1e-10)),
                           **seed_result)
            # Keep the original seed and its protected checks as the origin.
            # Even a vetoed direction is only a linear mode, never a seed
            # replacement. The bounded restoration must satisfy its guards.
            chart_coordinate_scales = np.ones_like(origin)
            bounds = seed_bounds
            parameter_basis = u[:, singular > 1e-10]
            parameter_basis[~active] = 0.
            parameter_indices = None
        search_basis = None
        if parameter_basis is not None:
            search_basis = np.asarray(parameter_basis, float).copy()
            if (parameter_indices is not None or search_basis.ndim != 2
                    or search_basis.shape[0] != origin.size
                    or not 0 < search_basis.shape[1] <= origin.size
                    or not np.isfinite(search_basis).all()
                    or np.linalg.matrix_rank(search_basis) != search_basis.shape[1]):
                raise ValueError("invalid coupled search basis")
        contact_directions = None
        if joint_ik_directions and not contact_driven:
            raise ValueError("joint IK directions require a contact-driven chart")
        if collocated_object and not joint_ik_directions:
            raise ValueError("collocated object directions require joint IK directions")
        fractional_screen = collocated_object or screen_fractional_clearance
        if contact_driven:
            if search_basis is None or chart_coordinate_scales is None or audit_clearance_band is None:
                raise ValueError("contact directions require a scaled basis and clearance audit")
            directions = self.contact_driven_pose_directions(
                origin, phase_subdivisions=4 if joint_ik_directions else 1)
            common_translation = self.common_translation_directions(origin)
            if directions.shape[1] or common_translation.shape[1]:
                q, _ = np.linalg.qr(search_basis)
                contact_directions = np.column_stack((directions, common_translation))
                local_modes = self.phase_local_grasp_basis(origin, contact_directions)
                modes = np.column_stack((local_modes, contact_directions))
                unused = modes - q @ (q.T @ modes)
                u, singular, _ = np.linalg.svd(unused, full_matrices=False)
                independent = singular > 1e-10 * max(1., np.linalg.norm(modes))
                # Bound the FD cost independently of witness count; the
                # existing chart remains available alongside these modes.
                search_basis = np.column_stack((search_basis, u[:, independent][:, :6]))
            if joint_ik_directions:
                from .equipment_constraints import sampled_nonhand_object_clearance

                candidate = self.materialize(origin)
                names = self.problem.rig.names
                cursors = np.arange(4 * self.problem.count) / 4.
                sampled = sample_rig(_native_sampling_rig(candidate), cursors, wrap=True)
                escapes = {}
                sampled_nonhand_object_clearance(
                    candidate, sampled, names, cursors, wrap=True,
                    escape_directions_out=escapes)
                groups = ([escapes] if collocated_object else [
                    {key: move for key, move in escapes.items() if key[0] == primitive}
                    for primitive in sorted({index for index, _ in escapes})
                ])
                for witnesses in groups:
                    arm_targets = _arm_escape_targets(witnesses, names)
                    if not arm_targets and not collocated_object:
                        continue
                    arm_mode = self.contact_driven_pose_directions(
                        origin, phase_subdivisions=4, phase_escape=arm_targets,
                        coupled_object=collocated_object)
                    modes = arm_mode
                    if not collocated_object:
                        moves = np.stack(list(witnesses.values()), axis=1)
                        strongest = np.linalg.norm(moves, axis=2).argmax(axis=1)
                        object_mode = np.zeros_like(origin)
                        object_mode[self.object_slice].reshape(-1, 6)[:, :3] = (
                            _periodic_collision_controls(
                                self.basis, cursors, moves[np.arange(len(cursors)), strongest]))
                        modes = np.column_stack((arm_mode, object_mode))
                    q, _ = np.linalg.qr(search_basis)
                    u, singular, _ = np.linalg.svd(modes - q @ (q.T @ modes), full_matrices=False)
                    independent = singular > 1e-10 * max(1., np.linalg.norm(modes))
                    search_basis = np.column_stack((search_basis, u[:, independent]))
                # Localized arm corrections do not supply heel or trunk
                # authority. Add an independent joint IK direction that
                # sees source residuals and material support simultaneously.
                body_mode = self.contact_driven_pose_directions(
                    origin, couple_body=True, seed_source_scale=.001, restore_floor=True)
                q, _ = np.linalg.qr(search_basis)
                unused_body = body_mode - q @ (q.T @ body_mode)
                u, singular, _ = np.linalg.svd(unused_body, full_matrices=False)
                independent = singular > 1e-10 * max(1., np.linalg.norm(body_mode))
                search_basis = np.column_stack((search_basis, u[:, independent]))

        chart_trust_box = None
        chart_limits = None
        if chart_coordinate_scales is not None:
            scales = np.asarray(chart_coordinate_scales, float).copy()
            full_lo, full_hi = np.broadcast_arrays(*bounds, origin)[:2]
            if (search_basis is None or scales.shape != origin.shape
                    or not np.isfinite(scales).all() or np.any(scales <= 0)
                    or full_lo.shape != origin.shape or np.isnan(full_lo).any()
                    or np.isnan(full_hi).any() or np.any(full_lo > origin)
                    or np.any(full_hi < origin)):
                raise ValueError("invalid scaled full-chart trust domain")
            full_lo, full_hi = full_lo.copy(), full_hi.copy()
            chart_limits = (full_lo, full_hi, scales)
            bounds = (-np.inf, np.inf)

            def chart_trust_box(value, box):
                lo, hi = _mapped_control_step_limits(
                    expand(value), full_lo, full_hi, box * scales)
                return search_basis, lo, hi

        foot_tracks = None

        def materialize(controls):
            if foot_tracks is None:
                return self.materialize(controls)
            return self.materialize(controls, foot_tracks=foot_tracks)

        def identity():
            # Bind immutable observation inputs, not candidate-dependent caches.
            inputs = (self.payload, self.timeline, self.mapping, self.basis,
                      self.cameras, self.pixels, self.confidence, self.visible,
                      self.source_times, self.problem.rig.names,
                      self.chart.groups, self.problem.rig.offsets, indices, origin,
                      self.floor_prior, self.depth_error, self.joint_indices,
                      search_basis, getattr(self, "conditional_object_attachment", False),
                      failed_family_tradeoff, chart_limits, model_subdivisions,
                      protect_audit_spacing, audit_clearance_band, contact_driven,
                      constructive_checkpoints, proposal_family_weights, collocated_object,
                      fractional_screen,
                      foot_tracks)
            if hasattr(self, "periodic_foot_axis_keys"):
                inputs += (self.periodic_foot_axis_keys,)
            if hasattr(self, "registration_identity"):
                inputs += (self.registration_identity,)
            if bound_audit_witnesses:
                inputs += ("phase_cell_audit_witnesses",)
            if registered_contact_seed:
                inputs += ("registered_joint_contact_seed",)
            digest = hashlib.sha256(pickle.dumps(inputs, protocol=5))
            for path in sorted(Path(__file__).parent.glob("*.py")):
                digest.update(path.name.encode())
                digest.update(path.read_bytes())
            return digest.hexdigest()

        expected = identity()
        layout = None
        norm_ids = None
        linearization_index = 0
        replay_started = monotonic()
        baseline_bytes = json.dumps(self.materialize(origin), allow_nan=False).encode()
        baseline_payload = json.loads(baseline_bytes)
        retained_digest = hashlib.sha256(baseline_bytes).hexdigest()

        baseline_playback_margins = {}
        playback_seconds = {}
        exact_seconds = {}

        def replay_baseline(subdivisions, offset):
            margins = baseline_playback_margins[subdivisions, offset] = {}
            started = monotonic()
            with evidence.phase("serialized_baseline_playback"):
                report = validate_rig_playback(
                    baseline_payload, subdivisions=subdivisions, sample_offset=offset,
                    dense_margins_out=margins)
            playback_seconds[subdivisions, offset] = monotonic() - started
            has_authority = bool(report.get("admissionChecks"))
            evidence.event(
                "serialized_baseline_playback_result", subdivisions=subdivisions,
                sampleOffset=offset, playbackAuthority=has_authority,
                passed=bool(report.get("passed")), reason=report.get("reason"),
                contactReach=report.get("contactFootIKUnreachable"), admitted=False)
            if not has_authority:
                raise ValueError(
                    f"serialized conic baseline lacks playback authority ({subdivisions}, "
                    f"{offset}): {report.get('reason')}")
            return report

        baseline_report = replay_baseline(64, 0.)
        baseline_holdout = replay_baseline(127, .5)
        baseline_source, baseline_depth = self._source_key_observations(baseline_payload)
        if not len(baseline_source):
            raise ValueError("conic restoration requires visible source observations")
        source_limit = float(np.linalg.norm(baseline_source, axis=1).max())
        depth_scale_bound = max(1., source_limit)
        source_energy = float(np.square(baseline_source).sum())
        audit_grids = ((64, 0.), (127, .5))
        screen_grids = ((4, 0.), (7, .5))
        contact_families = {"attachment:" + name for name in
                            baseline_payload["equipmentConstraints"]["endpointPair"]}
        family_weights = {name: 8. for name in contact_families} if contact_driven else {}
        family_weights.update(proposal_family_weights)

        def exact_audit(candidate, grid, *, uncached=False):
            subdivisions, offset = grid
            rows = self.materialized_hard_contract_margins(
                candidate, subdivisions=subdivisions, sample_offset=offset,
                reuse_samples=not uncached, source_baseline=baseline_payload)
            return self.hard_row_layout, rows

        exact_baseline = []
        for grid in audit_grids:
            started = monotonic()
            # Time the uncached path that the final replay must be able to fund.
            exact_baseline.append(exact_audit(baseline_payload, grid, uncached=True))
            exact_seconds[grid] = monotonic() - started
        checkpoint_cost = 1.15 * (sum(playback_seconds.values()) + sum(exact_seconds.values()))
        final_deadline = deadline
        if require_final_replay:
            measured = monotonic() - replay_started
            reserve = 1.15 * measured + 2.
            deadline -= reserve
            evidence.event("conic_final_replay_reserve", measuredSeconds=measured,
                           reservedSeconds=reserve, remainingSearchSeconds=max(0., deadline-monotonic()))
            if monotonic() >= deadline:
                # The baseline audit already consumed this allocation; don't
                # start a search that cannot independently check its result.
                return dict(value=origin, admitted=False, accepted=[],
                            reason="insufficient_uncached_final_replay_budget")
        spacing_cursors = []
        if protect_audit_spacing:
            for (subdivisions, offset), (audit_layout, audit_rows) in zip(
                    audit_grids, exact_baseline, strict=True):
                position = 0
                for family, count in audit_layout:
                    if family == "rigid_spacing":
                        margins = audit_rows[position:position + count]
                        samples = np.flatnonzero(margins >= 0.)
                        if (contact_driven or bound_audit_witnesses) and len(samples):
                            # A shifted near-boundary grip witness can veto a
                            # nominally valid step. Keep the weakest passing row
                            # per local cell on each clock; the full replay still
                            # checks every omitted row.
                            cells = np.floor(4 * (samples + offset) / subdivisions)
                            order = np.lexsort((margins[samples], cells))
                            _, first = np.unique(cells[order], return_index=True)
                            samples = samples[order[first]]
                        spacing_cursors.extend((samples + offset) / subdivisions)
                        break
                    position += count
                else:
                    raise ValueError("production audit does not expose rigid spacing rows")
        spacing_cursors = np.unique(spacing_cursors)
        clearance_samples = {}
        solid_clearance_prefixes = ("dense:objectNonHandSurface:", "dense:objectFloor:",
                                    "dense:graspClearance:")
        shoe_clearance_prefix = "shoe_vertex_floor:"
        material_point_floor_prefix = "floor:"
        inferred_labels = {"inferred_toe_plane_upper", "inferred_toe_plane_lower",
                           "inferred_heel_rise"}

        def supports_sparse_feedback(family):
            return (family in contact_families or family in inferred_labels
                    or family == "rigid_spacing"
                    or family.startswith((*solid_clearance_prefixes,
                                          material_point_floor_prefix)))

        inferred_witnesses = {}
        for subdivisions, offset in (*audit_grids, *screen_grids):
            cursors = (np.arange(self.problem.count * subdivisions) + offset) / subdivisions
            first = np.floor(cursors).astype(int)
            last = (first + 1) % self.problem.count
            witnesses = inferred_witnesses[subdivisions, offset] = []
            for screen, side in self.mapping.items():
                raised = np.array([row[screen] == "heel_raised"
                                   for row in self.timeline["frames"]], dtype=bool)
                active = raised[first] & ((cursors == first) | raised[last])
                witnesses.extend((side, cursor) for cursor in cursors[active])
        if audit_clearance_band is not None:
            def add_clearance_witnesses(grid, audit, reference=None):
                subdivisions, offset = grid
                audit_layout, audit_rows = audit
                position = 0
                for family, count in audit_layout:
                    point_floor = collocated_object and family.startswith(
                        material_point_floor_prefix)
                    near_shoe_floor = (bound_audit_witnesses
                                       and family.startswith(shoe_clearance_prefix))
                    if (family.startswith(solid_clearance_prefixes)
                            or point_floor
                            or near_shoe_floor
                            or (contact_driven and (
                                family in contact_families
                                or family.startswith(shoe_clearance_prefix)))):
                        margins = audit_rows[position:position + count]
                        # The proposal grid already sees broad floor error;
                        # only near-boundary passing landmarks need extra cuts.
                        mask = ((margins >= 0.) & (margins <= .002)
                                if point_floor or near_shoe_floor
                                else margins <= audit_clearance_band)
                        if reference is not None:
                            mask &= reference[position:position + count] >= 0.
                        samples = np.flatnonzero(mask)
                        if (contact_driven or bound_audit_witnesses) and len(samples):
                            # Separate on the full grid, but differentiate only
                            # the worst witness in each quarter-key cell. All
                            # omitted samples still participate in exact vetoes.
                            # A failed witness must not hide a nearby passing
                            # witness in the same cell; the latter owns a
                            # distinct non-regression boundary.
                            cells = 2*np.floor(4 * (samples + offset) / subdivisions)
                            cells += margins[samples] >= 0.
                            order = np.lexsort((margins[samples], cells))
                            _, first = np.unique(cells[order], return_index=True)
                            samples = samples[order[first]]
                        clearance_samples.setdefault(family, []).extend(
                            (samples + offset) / subdivisions)
                    position += count

            for grid, audit in zip(audit_grids, exact_baseline, strict=True):
                add_clearance_witnesses(grid, audit)
            # Scouting adds model witnesses; it is not an admission check.
            # Leave time to check at least one search checkpoint after it.
            scout_cost = 1.15 * sum(exact_seconds.values())
            fund_scout = (not require_final_replay
                          or deadline - monotonic() >= scout_cost + checkpoint_cost)
            if contact_directions is not None and not fund_scout:
                evidence.event("conic_clearance_scout_skipped",
                               estimatedSeconds=scout_cost, admitted=False)
            if contact_directions is not None and fund_scout:
                # Scout the combined reach proposal on both independent clocks.
                # Promote threatened passing witnesses before differentiating.
                correction = contact_directions.sum(axis=1)
                extent = np.where(correction < 0., origin - full_lo, full_hi - origin)
                extent = np.minimum(extent, radius * scales)
                moving = correction != 0.
                if moving.any():
                    fraction = min(1., np.min(extent[moving] / abs(correction[moving])))
                    if fraction > 0.:
                        scout = materialize(origin + fraction * correction)
                        for grid, (audit_layout, audit_rows) in zip(
                                audit_grids, exact_baseline, strict=True):
                            audit = exact_audit(scout, grid)
                            if audit[0] != audit_layout:
                                raise ValueError("contact scout changed exact row identity")
                            add_clearance_witnesses(grid, audit, reference=audit_rows)
        clearance_cursors = np.unique([
            cursor for samples in clearance_samples.values() for cursor in samples])
        clearance_indices = {
            family: np.searchsorted(clearance_cursors, np.unique(samples))
            for family, samples in clearance_samples.items() if samples
        }
        evidence.event("serialized_coupled_row_identity", modelSubdivisions=model_subdivisions,
                       rigidSpacingAuditWitnesses=len(spacing_cursors),
                       clearanceAuditWitnesses={name: len(indices)
                                                for name, indices in clearance_indices.items()},
                       grids=[
            dict(subdivisions=grid[0], sampleOffset=grid[1], rowLayout=row_layout,
                 failedRows=np.flatnonzero(rows < 0.).tolist())
            for grid, (row_layout, rows) in zip(audit_grids, exact_baseline, strict=True)])
        source_frames, source_columns = np.nonzero(self.visible)
        evidence.event(
            "conic_source_observations", identity=expected, peakLimitPx=source_limit,
            observations=[
                dict(frame=int(f), sourceFrameIndex=baseline_payload["frames"][f].get(
                         "sourceFrameIndex"), timeSec=float(self.source_times[f]),
                     joint=self.problem.rig.names[self.joint_indices[j]],
                     targetPx=self.pixels[f, j].tolist(),
                     confidence=float(self.confidence[f, j]),
                     baselineResidualPx=residual.tolist())
                for f, j, residual in zip(source_frames, source_columns, baseline_source)
            ],
            depthUncertaintyMeters=self.depth_error, admitted=False)
        model_norm_vectors = None

        def passed_checks(report, prefix=()):
            checks = set()
            for key, value in report.items():
                if key == "passed" and value is True:
                    checks.add(prefix + (key,))
                elif isinstance(value, dict):
                    checks.update(passed_checks(value, prefix + (key,)))
            return checks

        protected_checks = passed_checks(baseline_report)
        pending_replay = None
        evidence.event("serialized_conic_baseline", playback=baseline_report, admitted=False)
        last_model_probe = None

        def expand(value):
            if search_basis is not None:
                return origin + search_basis @ value
            full = origin.copy()
            full[indices] = value
            return full

        def feasible_probe_bounds(value, search_bounds):
            if chart_limits is None:
                return search_bounds
            lower, upper = (
                np.broadcast_to(limit, value.shape) for limit in search_bounds)
            controls = expand(value)
            positive = search_basis > 0.
            moving = search_basis != 0.
            lo = np.full_like(search_basis, -np.inf)
            hi = np.full_like(search_basis, np.inf)
            np.divide(np.where(positive, (full_lo - controls)[:, None],
                               (full_hi - controls)[:, None]),
                      search_basis, out=lo, where=moving)
            np.divide(np.where(positive, (full_hi - controls)[:, None],
                               (full_lo - controls)[:, None]),
                      search_basis, out=hi, where=moving)
            return (np.maximum(lower, value + np.minimum(lo.max(axis=0), 0.)),
                    np.minimum(upper, value + np.maximum(hi.min(axis=0), 0.)))

        def separate(value):
            nonlocal layout, norm_ids, model_norm_vectors, last_model_probe
            if identity() != expected:
                raise ValueError("source/producer identity changed")
            if monotonic() >= deadline:
                raise TimeoutError("production conic deadline")
            # The solver separates the base and immediately linearizes it.
            # Reuse only an identical probe in this fixed proposal grid; the
            # serialized exact audits never read or seed this local cache.
            if last_model_probe is not None and np.array_equal(last_model_probe[0], value):
                _, margins, model_norm_vectors = last_model_probe
                return margins.copy()
            candidate = materialize(expand(value))
            rows = self.materialized_hard_contract_margins(
                candidate, subdivisions=model_subdivisions, reuse_samples=True,
                _share_proposal_hand_cages=True)
            ids, vectors = self.hard_norm_constraints
            all_layout = list(self.hard_row_layout)
            if len(spacing_cursors):
                names = self.problem.rig.names
                sampled = sample_rig(_native_sampling_rig(candidate), spacing_cursors, wrap=True)
                anchors = equipment_attachment_points(candidate, sampled, names)
                equipment = candidate["equipmentConstraints"]
                left, right = equipment["endpointPair"]
                span = anchors[left] - anchors[right]
                distance, tolerance = equipment["distanceMeters"], equipment["toleranceMeters"]
                spacing_vectors = np.column_stack((
                    span, np.full(len(span), distance - tolerance),
                    np.full(len(span), distance + tolerance)))
                lengths = np.linalg.norm(span, axis=1)
                spacing_rows = tolerance - abs(lengths - distance)
                ids = np.r_[ids, len(rows) + np.arange(len(span))]
                vectors = np.vstack((vectors, spacing_vectors))
                rows = np.r_[rows, spacing_rows]
                all_layout.append(("rigid_spacing_audit_witness", len(span)))
            if clearance_indices:
                names = self.problem.rig.names
                shoe_witnesses = any(family.startswith(shoe_clearance_prefix)
                                     for family in clearance_indices)
                sampled = sample_rig(_native_sampling_rig(candidate), clearance_cursors, wrap=True)
                clearance = {}
                if any(family.startswith(solid_clearance_prefixes)
                       for family in clearance_indices):
                    sampled_grasp_collision(
                        candidate, sampled, names, clearance_cursors, wrap=True,
                        include_authorized_witnesses=False, dense_margins_out=clearance)
                if shoe_witnesses:
                    from .foot_geometry import validate_material_shoes
                    from .rig_playback import PLAYBACK_CONTACT_LIMIT_METERS, PLAYBACK_FLOOR_LIMIT_METERS

                    shoe_vertices = {}
                    validate_material_shoes(
                        candidate, sampled, clearance_cursors,
                        floor_limit=PLAYBACK_FLOOR_LIMIT_METERS,
                        contact_limit=PLAYBACK_CONTACT_LIMIT_METERS,
                        vertex_margins_out=shoe_vertices)
                    for side, margins in shoe_vertices.items():
                        clearance[shoe_clearance_prefix + side] = margins.min(axis=1)
                if any(family.startswith(material_point_floor_prefix)
                       for family in clearance_indices):
                    from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS

                    for side, parts in sample_material_foot_points(
                            candidate, clearance_cursors).items():
                        for part in ("heel", "toe"):
                            clearance[f"floor:{side}:{part}"] = (
                                parts[part][:, 1] - candidate["renderFloorY"]
                                + PLAYBACK_FLOOR_LIMIT_METERS)
                if contact_families.intersection(clearance_indices):
                    shared = candidate["equipmentConstraints"]["sharedObject"]
                    anchors = equipment_attachment_points(candidate, sampled, names)
                    targets = sample_shared_object_contacts(shared, clearance_cursors, wrap=True)
                    tolerance = shared["attachmentToleranceMeters"]
                for family, samples in clearance_indices.items():
                    if family in contact_families:
                        endpoint = family.removeprefix("attachment:")
                        delta = (anchors[endpoint] - targets[endpoint])[samples]
                        witness = tolerance - np.linalg.norm(delta, axis=1)
                        ids = np.r_[ids, len(rows) + np.arange(len(samples))]
                        vectors = np.vstack((vectors, np.column_stack((
                            delta, np.full(len(samples), -tolerance),
                            np.full(len(samples), tolerance)))))
                    else:
                        witness = clearance[family.removeprefix("dense:")][samples]
                    rows = np.r_[rows, witness]
                    all_layout.append((family + ":audit_witness", len(samples)))
            residuals, depth = self._source_key_observations(candidate)
            # ||numerator|| <= pixel_limit * depth. Fix the scale at the
            # checkpoint, so it does not change the feasible set or degenerate
            # into an aggregate max derivative at whichever observation wins.
            scale = depth / baseline_depth
            source_vectors = np.column_stack((
                residuals * scale[:, None], np.zeros(len(depth)),
                -depth_scale_bound * scale, source_limit * scale))
            source_rows = source_vectors[:, 4] - np.linalg.norm(source_vectors[:, :3], axis=1)
            all_layout.append(("visible_source_peak", len(depth)))
            ids = np.r_[ids, len(rows) + np.arange(len(depth))]
            vectors = np.vstack((vectors, source_vectors))
            rows = np.r_[rows, source_rows]
            if layout is None:
                unknown_families = proposal_family_weights.keys() - dict(all_layout).keys()
                if unknown_families:
                    raise ValueError(f"unknown proposal families: {sorted(unknown_families)}")
                layout, norm_ids = all_layout, ids.copy()
            if all_layout != layout or not np.array_equal(ids, norm_ids):
                raise ValueError("production row identity changed")
            lengths = np.linalg.norm(vectors[:, :3], axis=1)
            if not np.allclose(rows[ids], np.minimum(
                    vectors[:, 4]-lengths, lengths-vectors[:, 3]),
                    atol=1e-12, rtol=1e-12):
                raise ValueError("production norm rows disagree")
            model_norm_vectors = vectors
            last_model_probe = (value.copy(), rows.copy(), vectors)
            return rows

        def linearize(value):
            nonlocal linearization_index
            rows = separate(value)
            vectors = model_norm_vectors.copy()

            def probe(point):
                margins = separate(point)
                return np.r_[margins, model_norm_vectors.ravel()]

            derivative = _bounded_probe_jacobian(
                probe, value, feasible_probe_bounds(value, bounds),
                np.r_[rows, vectors.ravel()])
            norm_jacobian = derivative[len(rows):].reshape(-1, 5, len(value))
            count = len(baseline_source)
            source_data = vectors[-count:]
            source_jacobian = norm_jacobian[-count:]
            scale = -source_data[:, 3] / depth_scale_bound
            pixels = source_data[:, :2] / scale[:, None]
            scale_jacobian = -source_jacobian[:, 3] / depth_scale_bound
            pixel_jacobian = (
                source_jacobian[:, :2] - pixels[:, :, None] * scale_jacobian[:, None]
            ) / scale[:, None, None]
            model = dict(base=value.copy(), margins=rows, identity=expected,
                         row_layout=layout, norm_rows=norm_ids.copy(),
                         norm_vectors=vectors,
                         jacobian=csr_matrix(derivative[:len(rows)]),
                         norm_jacobian=norm_jacobian,
                         rms_envelope=(pixels.ravel(), pixel_jacobian.reshape(2*count, -1),
                                       np.sqrt(source_energy)))
            atomic_pickle(evidence.directory / f"fresh-model-{linearization_index}.pkl",
                          dict(model=model, fullControls=expand(value),
                               parameterIndices=indices, parameterBasis=search_basis,
                               admitted=False))
            linearization_index += 1
            return model

        guard_witnesses = {}
        pending_guard_witnesses = {}
        pending_coarse_witnesses = {}
        guard_cut_base_digest = retained_digest
        guard_cut_identity = None
        pending_playback_margins = {}
        rejected_guard_value = None
        rejected_guard_digest = None
        screen_baseline = None
        pending_screen = None
        grip_witness_labels = {"gripSpacing", *(
            "gripAttachment:" + name for name in
            baseline_payload["equipmentConstraints"]["endpointPair"])}
        articulation_witness_prefix = "physical:repair_articulation_distortion:"
        material_shoe_floor_witness_prefix = "materialShoeFloor:"

        def stage_playback_witnesses(grid, lost_rows):
            if audit_clearance_band is None or constructive_checkpoints:
                return
            for row in lost_rows:
                if len(row) != 3 or row[0] != "dense":
                    continue
                _, label, sample = row
                family = "dense:" + label
                if (label not in grip_witness_labels
                        and not family.startswith(solid_clearance_prefixes)
                        and not label.startswith((articulation_witness_prefix,
                                                  material_shoe_floor_witness_prefix))):
                    continue
                margin = baseline_playback_margins[grid][label][sample]
                failed_margin = pending_playback_margins[grid][label][sample]
                cut_key = _GuardCutKey(
                    "serialized_playback",
                    bool((baseline_payload.get("loop") or {}).get("enabled")),
                    grid, family, int(sample), str(label), guard_cut_base_digest)
                if (len(guard_witnesses.get(cut_key, ())) < 3
                        and np.isfinite(margin) and margin >= 0.):
                    pending_guard_witnesses[cut_key] = (margin, failed_margin, 0.)

        def exact_guard_cuts(value, probe_bounds, *, preloaded=False):
            """Model missing exact playback witnesses without differentiating the dense audit."""
            nonlocal guard_cut_identity
            current_cut_identity = (guard_cut_base_digest, expected,
                                    tuple(sorted(clearance_indices)))
            if guard_cut_identity is not None and current_cut_identity != guard_cut_identity:
                guard_witnesses.clear()
                evidence.event("conic_guard_cuts_retired",
                               baseDigest=guard_cut_base_digest, admitted=False)
            guard_cut_identity = current_cut_identity
            if not pending_guard_witnesses:
                return None
            witnesses = tuple(pending_guard_witnesses)
            witness_base_digest = guard_cut_base_digest
            names = self.problem.rig.names
            groups = {}
            for key in witnesses:
                groups.setdefault((key.grid, key.wrap), []).append(key)

            def probe(point):
                if monotonic() >= deadline:
                    raise TimeoutError("exact clearance feedback deadline")
                candidate = materialize(expand(point))
                rig = _native_sampling_rig(candidate)
                values = {}
                for ((subdivisions, offset), wrap), keys in groups.items():
                    rows = [(key.family, key.cursor) for key in keys]
                    # Several native meshes bind dimensions to the first
                    # valid pose. Do not silently rebind them to a witness.
                    cursors = np.unique([offset / subdivisions, *(cursor for _, cursor in rows)])
                    sampled = sample_rig(rig, cursors, wrap=wrap)
                    margins = {}
                    if any(family.startswith(solid_clearance_prefixes) for family, _ in rows):
                        sampled_grasp_collision(
                            candidate, sampled, names, cursors, wrap=wrap,
                            include_authorized_witnesses=False, dense_margins_out=margins)
                    if any(family[6:] in grip_witness_labels for family, _ in rows):
                        equipment = candidate["equipmentConstraints"]
                        shared = equipment["sharedObject"]
                        anchors = equipment_attachment_points(candidate, sampled, names)
                        targets = sample_shared_object_contacts(shared, cursors, wrap=wrap)
                        left, right = equipment["endpointPair"]
                        spacing = np.linalg.norm(anchors[left] - anchors[right], axis=1)
                        margins["gripSpacing"] = equipment["toleranceMeters"] - abs(
                            spacing - equipment["distanceMeters"])
                        for name in targets:
                            margins["gripAttachment:" + name] = (
                                shared["attachmentToleranceMeters"]
                                - np.linalg.norm(anchors[name] - targets[name], axis=1))
                    if any(family[6:].startswith(articulation_witness_prefix)
                           for family, _ in rows):
                        from .physical_validation import (
                            articulation_repair_margins, immutable_articulation_context)
                        from .rig_playback import playback_reference_samples

                        reference = immutable_articulation_context(candidate, names)["reference"]
                        first = np.floor(cursors).astype(int)
                        last = (first + 1) % len(reference) if wrap else np.minimum(
                            first + 1, len(reference) - 1)
                        aligned, _ = playback_reference_samples(
                            reference, first, last, cursors - first, names)
                        margins.update({
                            articulation_witness_prefix + label: margin
                            for label, margin in articulation_repair_margins(
                                sampled, names, aligned).items()
                        })
                    if any(family.startswith((shoe_clearance_prefix, *_SHOE_CONTACT_PREFIXES))
                           or family.removeprefix("dense:").startswith(
                               material_shoe_floor_witness_prefix)
                           for family, _ in rows):
                        from .foot_geometry import validate_material_shoes
                        from .rig_playback import (
                            PLAYBACK_CONTACT_LIMIT_METERS, PLAYBACK_FLOOR_LIMIT_METERS)

                        vertices = {}
                        validate_material_shoes(
                            candidate, sampled, cursors,
                            floor_limit=PLAYBACK_FLOOR_LIMIT_METERS,
                            contact_limit=PLAYBACK_CONTACT_LIMIT_METERS,
                            vertex_margins_out=vertices, dense_margins_out=margins)
                        margins.update({
                            shoe_clearance_prefix + side: values.min(axis=1)
                            for side, values in vertices.items()
                        })
                    if any(family.split(":")[0] in inferred_labels
                           or family.startswith(material_point_floor_prefix) for family, _ in rows):
                        from .rig_playback import (
                            PLAYBACK_CONTACT_LIMIT_METERS, PLAYBACK_FLOOR_LIMIT_METERS)

                        feet = sample_material_foot_points(candidate, cursors)
                        for side, foot in feet.items():
                            toe = foot["toe"][:, 1]
                            error = toe - candidate["renderFloorY"]
                            margins[f"inferred_toe_plane_upper:{side}"] = (
                                PLAYBACK_CONTACT_LIMIT_METERS - error)
                            margins[f"inferred_toe_plane_lower:{side}"] = (
                                PLAYBACK_CONTACT_LIMIT_METERS + error)
                            margins[f"inferred_heel_rise:{side}"] = foot["heel"][:, 1] - toe
                            for part in ("heel", "toe"):
                                margins[f"floor:{side}:{part}"] = (
                                    foot[part][:, 1] - candidate["renderFloorY"]
                                    + PLAYBACK_FLOOR_LIMIT_METERS)
                    for key in keys:
                        values[key] = margins[key.family.removeprefix("dense:")][
                            np.searchsorted(cursors, key.cursor)]
                return np.asarray([values[key] for key in witnesses])

            with evidence.phase("exact_clearance_witness_linearization"):
                base = probe(value)
                reference = np.array([pending_guard_witnesses[key][0] for key in witnesses])
                mismatched = ~np.isclose(base, reference, rtol=0., atol=1e-8)
                if not preloaded:
                    trial_reference = np.array([
                        pending_guard_witnesses[key][1] for key in witnesses])
                    mismatched |= ~np.isclose(
                        probe(rejected_guard_value), trial_reference, rtol=0., atol=1e-8)
                if mismatched.any():
                    evidence.event("conic_clearance_probe_parity_failed", admitted=False,
                                   count=int(mismatched.sum()))
                if mismatched.all():
                    pending_guard_witnesses.clear()
                    pending_coarse_witnesses.clear()
                    return None
                derivatives = _bounded_probe_jacobian(
                    probe, value, feasible_probe_bounds(value, probe_bounds), base)
            added = []
            feedback_rows = []
            ray = np.zeros_like(value) if preloaded else rejected_guard_value - value
            ray_norm_squared = float(ray @ ray)
            cuts_made = []
            for witness, gradient, mismatch in zip(
                    witnesses, derivatives, mismatched, strict=True):
                margin, trial_margin, floor = pending_guard_witnesses[witness]
                coarse = pending_coarse_witnesses.get(witness)
                if (mismatch or witness.base_digest != witness_base_digest
                        or (coarse is not None and coarse.base_digest != witness_base_digest)):
                    continue
                if preloaded:
                    error = 0.
                else:
                    if ray_norm_squared == 0. or not np.isfinite(trial_margin):
                        continue
                    # Replace the sparse probe slope along the rejected ray
                    # with the actual serialized secant from the dense check.
                    error = margin + gradient @ ray - trial_margin
                    gradient = gradient - (error / ray_norm_squared) * ray
                # The conic solver uses g·step >= -plane_margin. Keep the
                # signed distance to the chosen target: a failed row therefore
                # has a negative plane margin and requires a restoring step.
                # At preload there has not been a rejected direction from
                # which to infer an improvement target. Protect the current
                # margin of failed rows; the restoration model owns merit.
                intercept = (max(0., margin - floor) if preloaded
                             else _guard_plane_margin(margin, floor, error))
                key = witness
                guard_witnesses.setdefault(key, []).append((intercept, gradient))
                added.append(key)
                cuts_made.append((key, intercept, gradient.copy()))
                feedback_rows.append((key, intercept, margin, trial_margin))
            pending_guard_witnesses.clear()
            pending_coarse_witnesses.clear()
            if not added:
                return None
            evidence.event("conic_exact_clearance_feedback", admitted=False,
                           preloaded=preloaded, baseDigest=witness_base_digest,
                           trialDigest=(witness_base_digest if preloaded
                                        else rejected_guard_digest),
                           witnesses=[
                               asdict(key) | {
                                   "planeMargin": intercept,
                                   "baseMargin": margin,
                                   "restorationTarget": margin - intercept,
                                   "trialMargin": trial_margin,
                               }
                               for key, intercept, margin, trial_margin in feedback_rows])
            planes = [plane for witness_planes in guard_witnesses.values()
                      for plane in witness_planes]
            self._last_exact_guard_cuts = tuple(cuts_made)
            return (np.array([plane[0] for plane in planes]),
                    np.stack([plane[1] for plane in planes]))

        def material_witness_key(grid, family, sample):
            subdivisions, offset = grid
            label = ("dense:gripAttachment:" + family.removeprefix("attachment:")
                     if family in contact_families else family)
            if family == "rigid_spacing":
                label = "dense:gripSpacing"
            cursor = (sample + offset) / subdivisions
            if family in inferred_labels:
                side, cursor = inferred_witnesses[grid][sample]
                label = f"{family}:{side}"
            return _GuardCutKey(
                "serialized_coupled", True, grid, label,
                int(round(cursor * subdivisions - offset)), label.rsplit(":", 1)[-1],
                guard_cut_base_digest)

        def preload_material_cuts(value, probe_bounds):
            for grid, (row_layout, rows) in zip(audit_grids, exact_baseline, strict=True):
                for family, sample, row, floor in _material_contact_floor_witnesses(
                        row_layout, rows):
                    key = material_witness_key(grid, family, sample)
                    pending_guard_witnesses[key] = (rows[row], rows[row], floor)
            return exact_guard_cuts(value, probe_bounds, preloaded=True)

        def guard(value, *, seed_tracks=None):
            # Validate precisely the serialized artifact the consumer would read.
            nonlocal pending_replay, rejected_guard_value, screen_baseline, pending_screen
            nonlocal guard_cut_base_digest, rejected_guard_digest
            from .controlled_motion import playback_path_admission_regressions

            pending_replay = None
            pending_screen = None
            pending_coarse_witnesses.clear()
            pending_guard_witnesses.clear()
            rejected_guard_value = value.copy()
            rejected_guard_digest = None
            controls = expand(value)
            if chart_limits is not None and (
                    np.any(controls < full_lo) or np.any(controls > full_hi)):
                return False
            candidate = (materialize(controls) if seed_tracks is None
                         else self.materialize(controls, foot_tracks=seed_tracks))
            encoded = json.dumps(candidate, allow_nan=False).encode()
            digest = hashlib.sha256(encoded).hexdigest()
            if digest == retained_digest:
                # The exact serialized checkpoint has already been audited.
                # A no-op is not progress; final replay stays independent.
                evidence.event("serialized_conic_duplicate_checkpoint",
                               candidateSha256=digest, admitted=False)
                return False
            artifact = evidence.directory / f"serialized-candidate-{digest}.json"
            candidate = _read_serialized_checkpoint(artifact, encoded)
            rejected_guard_digest = digest
            pending_playback_margins.clear()
            nominal, shifted = audit_grids
            def fund_replay(cost):
                if require_final_replay and monotonic() + 1.15 * cost >= deadline:
                    raise TimeoutError("trial replay would spend the final replay reserve")

            residuals, _ = self._source_key_observations(candidate)
            errors = np.linalg.norm(residuals, axis=1)
            energy = float(np.square(residuals).sum())
            source_passed = bool(errors.max() <= source_limit and energy <= source_energy)
            external = True if trial_guard is None else bool(trial_guard(expand(value)))
            if not (source_passed and external):
                evidence.event("serialized_conic_guard", sourcePassed=source_passed,
                               externalGuard=external, playback=None, admitted=False,
                               serializedCandidate=artifact.name, serializedCandidateSha256=digest,
                               sourcePeakPx=float(errors.max()),
                               sourceRmsPx=float(np.sqrt(energy / len(errors))),
                               shiftedReplayExecuted=False, exactCoupledReplayExecuted=False)
                return False
            if fractional_screen and seed_tracks is None:
                # This screen can only reject search proposals. A survivor
                # still has to execute both independent full grids below.
                if screen_baseline is None:
                    accepted_candidate = json.loads(
                        json.dumps(materialize(retained_controls), allow_nan=False))
                    screen_baseline = {
                        grid: exact_audit(accepted_candidate, grid) for grid in screen_grids}
                pending_screen = {}
                for grid in screen_grids:
                    pending_screen[grid] = exact_audit(candidate, grid)
                    before_layout, before = screen_baseline[grid]
                    after_layout, after = pending_screen[grid]
                    if before_layout != after_layout:
                        raise ValueError("fractional clearance screen row identity changed")
                    reopened = {}
                    witnesses = []
                    start = 0
                    for family, count in before_layout:
                        end = start + count
                        if supports_sparse_feedback(family):
                            failed = np.flatnonzero(
                                (before[start:end] >= 0.) & (after[start:end] < 0.))
                            if len(failed):
                                reopened[family] = int(len(failed))
                                sample = int(failed[np.argmin(after[start + failed])])
                                witness = _CoarseClearanceWitness(
                                    grid, family, sample, retained_digest, digest,
                                    float(before[start + sample]), float(after[start + sample]))
                                key = material_witness_key(grid, family, sample)
                                if (audit_clearance_band is not None
                                        and len(guard_witnesses.get(key, ())) < 3):
                                    pending_guard_witnesses[key] = (
                                        witness.base_margin, witness.trial_margin, 0.)
                                    pending_coarse_witnesses[key] = witness
                                    witnesses.append(asdict(witness))
                        start = end
                    evidence.event("collocated_clearance_screen", admitted=False,
                                   candidateSha256=digest, subdivisions=grid[0],
                                   sampleOffset=grid[1], reopened=reopened,
                                   exactFeedback=witnesses)
                    if reopened:
                        return False
            fund_replay(playback_seconds[nominal])
            nominal_margins = pending_playback_margins[nominal] = {}
            report = validate_rig_playback(
                candidate, subdivisions=64, dense_margins_out=nominal_margins)
            lost = sorted(protected_checks - passed_checks(report))
            lost_rows = []
            regressions = playback_path_admission_regressions(
                baseline_report, report, lost_rows_out=lost_rows)
            stage_playback_witnesses(nominal, lost_rows)
            holdout_lost_rows = []
            holdout_regressions = []
            exact_losses = []
            shifted_replayed = False
            coupled_replayed = False
            exact_counts = []
            def compatible(regression_codes):
                return not regression_codes or (
                    constructive_checkpoints and set(regression_codes)
                    == {"playback_admission_row_regressed"})

            if not lost and compatible(regressions) and external and source_passed:
                # Spend the independent shifted replay only on nominal survivors.
                shifted_margins = pending_playback_margins[shifted] = {}
                fund_replay(playback_seconds[shifted])
                holdout = validate_rig_playback(candidate, subdivisions=127, sample_offset=.5,
                                               dense_margins_out=shifted_margins)
                shifted_replayed = True
                holdout_regressions = playback_path_admission_regressions(
                    baseline_holdout, holdout, lost_rows_out=holdout_lost_rows)
                stage_playback_witnesses(shifted, holdout_lost_rows)
                # The shifted replay has independent check state in addition
                # to its sampled rows. Neither is optional for final admission.
                lost_shifted_checks = passed_checks(baseline_holdout) - passed_checks(holdout)
                if not lost_shifted_checks and compatible(holdout_regressions):
                    exact_trial = []
                    for grid in audit_grids:
                        fund_replay(exact_seconds[grid])
                        exact_trial.append(exact_audit(candidate, grid))
                    coupled_replayed = True
                    for grid, (previous_layout, previous), (trial_layout, rows) in zip(
                            audit_grids, exact_baseline, exact_trial, strict=True):
                        if previous_layout != trial_layout:
                            exact_losses.append(dict(grid=grid, rowIdentityChanged=True))
                        else:
                            failed = np.flatnonzero((previous >= 0.) & (rows < 0.))
                            exact_counts.append(dict(
                                grid=grid, failedBefore=int(np.count_nonzero(previous < 0.)),
                                failedAfter=int(np.count_nonzero(rows < 0.)),
                                reopened=int(len(failed))))
                            if len(failed) and (seed_tracks is not None
                                                or not constructive_checkpoints):
                                exact_losses.append(dict(grid=grid, rowIndices=failed.tolist()))
                                if audit_clearance_band is not None:
                                    start = 0
                                    for family, count in trial_layout:
                                        end = start + count
                                        if supports_sparse_feedback(family):
                                            for row in failed[(failed >= start) & (failed < end)]:
                                                witness = material_witness_key(
                                                    grid, family, int(row) - start)
                                                if len(guard_witnesses.get(witness, ())) < 3:
                                                    pending_guard_witnesses[witness] = (
                                                        previous[row], rows[row], 0.)
                                        start = end
                            if constructive_checkpoints:
                                regressions_at_grid = []
                                if not _constructive_checkpoint_improves(
                                        trial_layout, previous, rows,
                                        tradeoff=failed_family_tradeoff,
                                        regressions=regressions_at_grid):
                                    exact_losses.append(dict(
                                        grid=grid, constructiveMeritImproved=False,
                                        regressedFamilies=regressions_at_grid))
                            if contact_driven and (seed_tracks is not None
                                                   or not constructive_checkpoints):
                                for family, sample, row, floor in _material_contact_regressions(
                                        trial_layout, previous, rows):
                                    exact_losses.append(dict(
                                        grid=grid, regressedMaterialFamily=family, sample=sample,
                                        floor=floor, after=float(rows[row])))
                                    witness = material_witness_key(grid, family, sample)
                                    if (audit_clearance_band is not None
                                            and (family in contact_families or family in inferred_labels
                                                 or family.startswith(
                                                (*solid_clearance_prefixes, shoe_clearance_prefix,
                                                 *_SHOE_CONTACT_PREFIXES)))
                                            and len(guard_witnesses.get(witness, ())) < 3):
                                        pending_guard_witnesses[witness] = (
                                            previous[row], rows[row], floor)
                    if not exact_losses:
                        pending_replay = value.copy(), report, holdout, exact_trial, digest
            evidence.event("serialized_conic_guard", playback=report,
                           lostChecks=lost, lostAdmissionRows=lost_rows,
                           admissionRegressions=regressions, externalGuard=external,
                           holdoutRegressions=holdout_regressions,
                           holdoutLostAdmissionRows=holdout_lost_rows,
                           shiftedReplayExecuted=shifted_replayed,
                           exactCoupledReplayExecuted=coupled_replayed,
                           exactCoupledLosses=exact_losses,
                           exactCoupledCounts=exact_counts,
                           serializedCandidate=artifact.name, serializedCandidateSha256=digest,
                           sourcePassed=source_passed, sourcePeakPx=float(errors.max()),
                           sourceRmsPx=float(np.sqrt(energy / len(errors))),
                           sourceResidualPx=residuals.tolist(), admitted=False)
            # Restoration may retain pre-existing failures but cannot lose a
            # passing independent gate. Full admission is intentionally absent.
            return pending_replay is not None

        retained_controls = origin

        def retain_replay(value):
            nonlocal pending_replay, baseline_report, baseline_holdout, protected_checks, retained_controls
            nonlocal screen_baseline, retained_digest, guard_cut_base_digest, guard_cut_identity
            if pending_replay is None or not np.array_equal(value, pending_replay[0]):
                raise ValueError("accepted conic step is missing its exact serialized replay")
            _, baseline_report, baseline_holdout, exact_trial, retained_digest = pending_replay
            exact_baseline[:] = exact_trial
            previous_cut_base = guard_cut_base_digest
            guard_cut_base_digest = retained_digest
            if previous_cut_base != retained_digest and guard_witnesses:
                guard_witnesses.clear()
                evidence.event("conic_guard_cuts_retired",
                               baseDigest=retained_digest, admitted=False)
            guard_cut_identity = (guard_cut_base_digest, expected,
                                  tuple(sorted(clearance_indices)))
            baseline_playback_margins.update(pending_playback_margins)
            protected_checks = passed_checks(baseline_report)
            retained_controls = expand(value)
            screen_baseline = pending_screen
            guard_witnesses.clear()
            pending_guard_witnesses.clear()
            pending_coarse_witnesses.clear()
            pending_replay = None

        def model_source_guard(model, step):
            # Reconstruct each predicted residual before computing RMS. An
            # aggregate derivative hides both witness switches and off-axis error.
            count = len(baseline_source)
            data = model["norm_vectors"][-count:] + np.einsum(
                "ijk,k->ij", model["norm_jacobian"][-count:], step)
            scale = -data[:, 3] / depth_scale_bound
            if not np.all(scale > 0):
                return False
            energy = float(np.square(data[:, :2] / scale[:, None]).sum())
            evidence.event("conic_modeled_source", sourceRmsPx=float(np.sqrt(energy / count)),
                           sourcePassed=bool(energy <= source_energy), admitted=False)
            # The affine RMS cone already constrains the subproblem. This
            # rational approximation is telemetry, not source evidence: near
            # the cone boundary it can reject a genuinely improving replay.
            # `guard` still enforces the exact serialized peak and energy
            # limits before any restoration checkpoint can be retained.
            return True

        def restore():
            return bounded_conic_restoration(
                (origin[indices] if search_basis is None else
                 np.zeros(search_basis.shape[1])), separate, linearize, identity=identity,
                expected_identity=expected, bounds=bounds, deadline=deadline,
                evidence=evidence, trial_guard=guard, radius=radius,
                max_bases=max_bases, max_trials=max_trials,
                max_active_sets=max_active_sets, checkpoint_value=expand,
                model_step_guard=model_source_guard,
                chart_trust_box=chart_trust_box,
                on_accepted=retain_replay,
                max_ray_contractions=2 if contact_driven else 0,
                family_weights=family_weights,
                failed_family_tradeoff=failed_family_tradeoff,
                initial_guard_cuts=(preload_material_cuts if contact_driven
                                    and not constructive_checkpoints else None),
                exact_guard_cuts=(exact_guard_cuts if audit_clearance_band is not None
                                  else None))
        try:
            fund_foot_seed = (not require_final_replay
                              or deadline - monotonic() >= 2. * checkpoint_cost)
            if contact_driven and not fund_foot_seed:
                evidence.event("conic_forefoot_seed_skipped",
                               estimatedCheckpointSeconds=checkpoint_cost, admitted=False)
            if contact_driven and fund_foot_seed:
                with evidence.phase("forefoot_orientation_seed"):
                    proposal_tracks = self.forefoot_orientation_seed(baseline_payload, deadline)
                if proposal_tracks is not None:
                    base_value = (origin[indices] if search_basis is None
                                  else np.zeros(search_basis.shape[1]))
                    retained = guard(base_value, seed_tracks=proposal_tracks)
                    if retained:
                        foot_tracks = proposal_tracks
                        retain_replay(base_value)
                        expected = identity()
                    else:
                        # Rejected orientation slopes do not describe the body chart.
                        pending_guard_witnesses.clear()
                    evidence.event("forefoot_orientation_checkpoint",
                                   retained=retained, admitted=False)
            result = restore()
            result["value"] = expand(result["value"])
        except TimeoutError:
            if not require_final_replay:
                raise
            result = dict(value=retained_controls, admitted=False, accepted=[],
                          reason="search_deadline")
        if require_final_replay:
            encoded = json.dumps(materialize(result["value"]), allow_nan=False).encode()
            digest = hashlib.sha256(encoded).hexdigest()
            artifact = evidence.directory / f"serialized-final-candidate-{digest}.json"
            candidate = _read_serialized_checkpoint(artifact, encoded)
            checks = []
            with evidence.phase("uncached_conic_final_replay"):
                for subdivisions, offset in audit_grids:
                    playback = validate_rig_playback(
                        candidate, subdivisions=subdivisions, sample_offset=offset)
                    _, rows = exact_audit(candidate, (subdivisions, offset), uncached=True)
                    checks.append(dict(subdivisions=subdivisions, sampleOffset=offset,
                                       playbackPassed=bool(playback.get("passed")),
                                       coupledPassed=bool(np.all(np.isfinite(rows) & (rows >= 0.)))))
            residuals, _ = self._source_key_observations(candidate)
            result["finalReplay"] = dict(
                candidate=artifact.name, sha256=digest, grids=checks,
                sourceEnvelopePreserved=bool(
                    np.linalg.norm(residuals, axis=1).max() <= source_limit
                    and np.square(residuals).sum() <= source_energy),
                finishedWithinBudget=monotonic() < final_deadline, admitted=False)
            evidence.event("uncached_conic_final_replay_result", **result["finalReplay"])
        result["parameterIndices"] = indices
        result["parameterBasis"] = search_basis
        if foot_tracks is not None:
            result["footTracks"] = foot_tracks
        result["identity"] = expected
        return result

    def residual(self, parameters):
        candidate = self.materialize(parameters)
        names = self.problem.rig.names
        points = sample_rig(_native_sampling_rig(candidate), self.cursors, wrap=True)
        keys = points[::4]
        projected = self._project_source_keys(keys)
        depth = projected[..., 2]
        xy = self._project_visible(projected, self.visible)
        source = (xy - self.pixels[self.visible]) * np.sqrt(
            self.confidence[self.visible][:, None])
        anatomy, _ = anatomical_structure_residuals(points, names, signed=True)
        shared = candidate["equipmentConstraints"]["sharedObject"]
        contacts = sample_shared_object_contacts(shared, self.cursors, wrap=True)
        centers = np.asarray([pose["translation"] for pose in shared["poses"]])
        seed_centers = np.asarray([pose["translation"] for pose in
                                  self.payload["equipmentConstraints"]["sharedObject"]["poses"]])
        nuisance_excess = np.maximum(np.linalg.norm(centers-seed_centers, axis=1)
                                     - self.depth_error, 0.)
        object_margins = self._object_source_margins(candidate)
        if object_margins is None:
            center_projection = np.einsum("fij,fj->fi", self.cameras,
                                         np.c_[centers, np.ones(len(centers))])
            wrist_columns = [self.joint_indices.index(names.index(n))
                             for n in candidate["equipmentConstraints"]["endpointPair"]]
            wrist_visible = np.all(self.visible[:, wrist_columns], axis=1)
            center_xy = self._project_visible(center_projection, wrist_visible)
            observed_center = self.pixels[:, wrist_columns].mean(axis=1)
            object_source = center_xy-observed_center[wrist_visible]
        else:
            object_source = np.minimum(object_margins, 0.)
        anchors = equipment_attachment_points(candidate, points, names)
        attachment = np.concatenate([
            (anchors[name] - target).ravel()
            for name, target in contacts.items()])
        hand_penetration = (sampled_grasp_collision(
            candidate, points, names, self.cursors, wrap=True)["maximumUnpermittedPenetrationMeters"]
            if "inferredGrasp" in shared else 0.)
        feet = sample_material_foot_points(candidate, np.arange(len(keys)))
        support = support_height_margins(
            self.timeline, feet, self.mapping, frames=candidate["frames"],
            source_binding=candidate["sourceObjectBinding"], include_inferred=True)
        dense_feet = sample_material_foot_points(candidate, self.cursors)
        floor = candidate["renderFloorY"]
        penetration = np.concatenate([
            np.minimum(dense_feet[side][part][:, 1]-floor, 0.)
            for side in ("left", "right") for part in ("heel", "toe")])
        contact = []
        for i, row in enumerate(self.timeline["frames"]):
            for screen, side in self.mapping.items():
                if row[screen] == "heel_raised":
                    # Inferred toe-on-plane hypothesis; no no-slip anchoring.
                    contact.append(feet[side]["toe"][i, 1]-floor)
        dt = float(np.median(np.diff(self.source_times)))/4
        acceleration = (np.roll(points, -1, axis=0) - 2*points
                        + np.roll(points, 1, axis=0))/dt**2
        seed_acceleration = (np.roll(self.seed_dense, -1, axis=0)-2*self.seed_dense
                             + np.roll(self.seed_dense, 1, axis=0))/dt**2
        # Smoothness preserves legitimate source dynamics; seam has no reference
        # exemption. Final admission uses the unchanged production temporal gate.
        temporal = np.maximum(abs(acceleration)-abs(seed_acceleration), 0.)
        seam = acceleration[np.r_[0:4, len(points)-4:len(points)]]
        return np.concatenate((
            source.ravel()/20., object_source.ravel()/20.,
            nuisance_excess/.005,
            np.minimum(depth[self.visible], 0.).ravel(),
            np.maximum(anatomy, 0.).ravel()*100.,
            attachment/shared["attachmentToleranceMeters"],
            np.asarray([hand_penetration])/.001,
            np.minimum(support, 0.)/.005, penetration/.005,
            np.asarray(contact)/.005,
            temporal.ravel()*.005, seam.ravel()*.01,
            (keys-self.seed_dense[::4]).ravel()/.1,
            np.asarray(parameters)*.01))

    def hard_contract_margins(self, parameters, *, subdivisions=64, reuse_samples=True):
        """Signed physical rows, separate from inferred camera/prior costs.

        This is a restoration contract, not source admission. Its caller must
        independently validate the serialized result, including gates without
        signed derivatives. No image-error threshold is manufactured here.
        """
        # Also checks the source camera domain, independently of hard geometry.
        self.residual(parameters)
        return self.materialized_hard_contract_margins(
            self.materialize(parameters), subdivisions=subdivisions,
            reuse_samples=reuse_samples)

    def materialized_hard_contract_margins(
            self, candidate, *, subdivisions=64, sample_offset=0.,
            reuse_samples=True, source_baseline=None, _share_proposal_hand_cages=False):
        """Evaluate the same physical rows on an exported candidate.

        A caller supplying a baseline also gets non-regression rows for the
        measured image residuals. Unknown source observations stay excluded
        by the immutable visibility mask; they are not certified by this fit.
        A fractional sample offset shifts dense checks, not source-key checks.
        """
        from .loop_seam import (
            MAX_STEP_EXCESS_BODY_RATIO, loop_motion_constraint_rows, seam_errors,
        )
        from .physical_validation import (
            articulation_repair_margins, body_scale, immutable_articulation_context,
            hinge_direction_events, PreparedHingeContext)
        from .rig_playback import (
            PLAYBACK_CONTACT_LIMIT_METERS, PLAYBACK_FLOOR_LIMIT_METERS,
            playback_reference_samples)
        from .source_support_timeline import inferred_support_samples

        if type(subdivisions) is not int or subdivisions < 1:
            raise ValueError("positive integer subdivisions required")
        if not 0 <= sample_offset < 1:
            raise ValueError("sample offset must be in [0, 1)")
        if source_baseline is not None:
            clock_fields = ("sourceFrameIndex", "inferenceFrameIndex", "sourceTimeSec", "timeSec")
            def clock(payload):
                return [tuple(frame.get(field) for field in clock_fields)
                        for frame in payload["frames"]]

            if (clock(candidate) != clock(source_baseline)
                    or not np.array_equal(
                        [frame["sourceTimeSec"] for frame in candidate["frames"]],
                        self.source_times)
                    or any(candidate.get(field) != source_baseline.get(field) for field in (
                        "fps", "loop", "sourceObjectBinding", "sourcePoseCameraReference",
                        "sourcePoseReference", "sourceFootSupportEvidence", "nativeFootGeometry",
                        "inferredSupportTimeline", "inferredSupportMapping"))):
                raise ValueError("materialized contract changed source evidence or playback clock")
        names = self.problem.rig.names
        knot_cursors = np.arange(self.problem.count)
        cursors = (np.arange(self.problem.count * subdivisions) + sample_offset) / subdivisions
        rig = _native_sampling_rig(candidate)
        points, side_axes = sample_rig(
            rig, cursors, wrap=True, return_side_axes=True)
        knots = (sample_rig(rig, knot_cursors, wrap=True)
                 if sample_offset else points[::subdivisions])
        geometry = None
        # Material-foot sampling obeys the payload's loop flag. The hard
        # trajectory includes a wrap seam even for a non-loop diagnostic;
        # those are distinct sampling domains and cannot share geometry.
        reuse_samples = reuse_samples and bool((candidate.get("loop") or {}).get("enabled"))
        if reuse_samples:
            from .foot_geometry import _sample_material_foot_geometry
            geometry = _sample_material_foot_geometry(
                candidate, cursors, points, side_axes_override=side_axes)
            feet = {side: {part: values[part] for part in ("heel", "toe")}
                    for side, values in geometry.items()}
            key_feet = (sample_material_foot_points(candidate, knot_cursors) if sample_offset
                        else {side: {part: value[::subdivisions] for part, value in values.items()}
                              for side, values in feet.items()})
        else:
            feet = sample_material_foot_points(candidate, cursors)
            key_feet = None
        rows = {}
        context = immutable_articulation_context(candidate, names)
        reference = context["reference"]
        first = np.floor(cursors).astype(int)
        last = (first + 1) % len(reference)
        alpha = cursors - first
        dense_reference, _ = playback_reference_samples(reference, first, last, alpha, names)
        _, anatomy_reference = playback_reference_samples(
            context["anatomyReference"], first, last, alpha, names)
        anatomy, labels = anatomical_structure_residuals(
            points, names, signed=True, reference=anatomy_reference)
        mid_only = {"spine_deviation", "torso_bend", "spine_fold",
                    "chest_attachment", "neck_fold"}
        if sample_offset:
            _, knot_anatomy_reference = playback_reference_samples(
                context["anatomyReference"], knot_cursors,
                (knot_cursors + 1) % len(reference), np.zeros(len(knots)), names)
            knot_anatomy, _ = anatomical_structure_residuals(
                knots, names, signed=True, reference=knot_anatomy_reference)
        for column, label in enumerate(labels):
            row = -anatomy[:, column]
            # Match playback's enclosing-reference/knot-only structure policy.
            rows["anatomy:" + label] = (
                (-knot_anatomy[:, column] if sample_offset else row[::subdivisions])
                if label.split(":", 1)[0].removeprefix("anatomy_") in mid_only else row)
        for label, (deviation, median) in span_rigidity_violations(points, names).items():
            rows[f"anatomy_span_variation:{label}"] = (
                max(SPAN_TOLERANCE_METERS, median * SPAN_TOLERANCE_RATIO) - deviation)
        shared = candidate["equipmentConstraints"]["sharedObject"]
        contacts = sample_shared_object_contacts(shared, cursors, wrap=True)
        surfaces = None
        if _share_proposal_hand_cages and "inferredGrasp" in shared:
            anchors, surfaces = grasp_contact_points(candidate, points, names, return_surfaces=True)
        else:
            anchors = equipment_attachment_points(candidate, points, names)
        norm_families = {}
        for name, target in contacts.items():
            vector = anchors[name] - target
            rows["attachment:" + name] = shared["attachmentToleranceMeters"] - np.linalg.norm(
                vector, axis=1)
            norm_families["attachment:" + name] = np.column_stack((
                vector, np.full(len(vector), -shared["attachmentToleranceMeters"]),
                np.full(len(vector), shared["attachmentToleranceMeters"])))
        equipment = candidate["equipmentConstraints"]
        spacing_vector = (anchors[equipment["endpointPair"][0]]
                          - anchors[equipment["endpointPair"][1]])
        rows["rigid_spacing"] = equipment["toleranceMeters"] - abs(
            np.linalg.norm(spacing_vector, axis=1)
            - equipment["distanceMeters"])
        norm_families["rigid_spacing"] = np.column_stack((
            spacing_vector,
            np.full(len(points), equipment["distanceMeters"] - equipment["toleranceMeters"]),
            np.full(len(points), equipment["distanceMeters"] + equipment["toleranceMeters"])))
        errors, rises = inferred_support_samples(
            candidate, cursors, _key_feet=key_feet,
            _dense_feet=feet if reuse_samples else None)
        rows["inferred_toe_plane_upper"] = PLAYBACK_CONTACT_LIMIT_METERS - errors
        rows["inferred_toe_plane_lower"] = PLAYBACK_CONTACT_LIMIT_METERS + errors
        rows["inferred_heel_rise"] = rises
        for side in ("left", "right"):
            for part in ("heel", "toe"):
                rows[f"floor:{side}:{part}"] = (
                    feet[side][part][:, 1] - candidate["renderFloorY"]
                    + PLAYBACK_FLOOR_LIMIT_METERS)
        rows.update({"articulation:" + label: value for label, value in
                     articulation_repair_margins(points, names, dense_reference).items()})
        if not hasattr(self, "_hard_hinge_contexts"):
            self._hard_hinge_contexts = {}
        hinge_grid = (subdivisions, sample_offset)
        if hinge_grid not in self._hard_hinge_contexts:
            if len(self._hard_hinge_contexts) >= 2:
                self._hard_hinge_contexts.pop(next(iter(self._hard_hinge_contexts)))
            self._hard_hinge_contexts[hinge_grid] = PreparedHingeContext()
        hinge_direction_events(
            points, names, dense_reference, fps=candidate["fps"] * subdivisions,
            direction_authority=context["directionAuthority"][first]
            & context["directionAuthority"][last], constraint_out=rows,
            prepared=self._hard_hinge_contexts[hinge_grid])
        scale = body_scale(knots, names)
        temporal, labels = loop_motion_constraint_rows(
            knots, names, reference, fps=candidate["fps"], scale=scale)
        for column, label in enumerate(labels):
            rows[label] = temporal[:, column]
        rows["seam_step_excess"] = MAX_STEP_EXCESS_BODY_RATIO * scale - seam_errors(knots)[1]
        object_margins = self._object_source_margins(candidate)
        if object_margins is not None:
            rows["source_object_center_enclosure"] = object_margins[:, :4].ravel()
            if object_margins.shape[1] > 4:
                rows["source_object_head_enclosures"] = object_margins[:, 4:].ravel()
        if source_baseline is not None:
            baseline_errors, _ = self._source_key_observations(source_baseline)
            errors, _ = self._source_key_observations(candidate)
            if not len(baseline_errors):
                raise ValueError("materialized contract requires visible source observations")
            baseline_norm = np.linalg.norm(baseline_errors, axis=1)
            norm = np.linalg.norm(errors, axis=1)
            rows["source_pixel_peak"] = baseline_norm.max() - norm
            rows["source_pixel_rms"] = [
                np.sqrt(np.mean(baseline_norm**2)) - np.sqrt(np.mean(norm**2))]
        from .motion_placement import root_motion_quality
        roots = points[:, names.index("pelvis")]
        root_fps = candidate["fps"] * subdivisions
        root = root_motion_quality(np.tile(roots, (2, 1)), root_fps, scale)
        if not root["available"]:
            raise ValueError("root continuity unavailable")
        # The tiled playback maximum quantifies a conjunction. Keep the same
        # samples, including both sides of the wrap, visible to the separator:
        # a maximum-only derivative ignores the next failing root sample.
        root_curvature = np.diff(np.concatenate((roots[-1:], roots, roots[:1])),
                                 n=2, axis=0)
        rows["root_continuity"] = (
            root["limitMetersAt30Hz"]
            - np.linalg.norm(root_curvature, axis=1) * (root_fps / 30.)**2)
        rows["joint_floor"] = (
            points[:, :, 1] - candidate["renderFloorY"] + PLAYBACK_FLOOR_LIMIT_METERS)
        # Full shoe surfaces, not just heel/toe landmarks, own penetration.
        from .foot_geometry import validate_material_shoes
        vertex_margins = {}
        shoe_rows = {}
        shoes = validate_material_shoes(
            candidate, points, cursors, floor_limit=PLAYBACK_FLOOR_LIMIT_METERS,
            contact_limit=PLAYBACK_CONTACT_LIMIT_METERS, _sampled_geometry=geometry,
            vertex_margins_out=vertex_margins, dense_margins_out=shoe_rows)
        for side, margins in vertex_margins.items():
            # Exact conjunction for each playback sample, without building a
            # dense Jacobian column for every inactive vertex.
            rows[f"shoe_vertex_floor:{side}"] = margins.min(axis=1)
        if not shoes.get("evaluatedSides"):
            raise ValueError("material shoe contract unavailable")
        for label, margins in sorted(shoe_rows.items()):
            if label.startswith("materialShoeFloor:"):
                continue  # The vertex-derived floor row above already covers this sample.
            for sample in np.flatnonzero(~np.isnan(margins)):
                rows[f"dense:{label}:{sample}"] = margins[sample:sample + 1]
        if "inferredGrasp" in shared:
            clearance_rows = {}
            collision_options = dict(wrap=True, include_authorized_witnesses=False,
                                     dense_margins_out=clearance_rows)
            if surfaces is None:
                collision = sampled_grasp_collision(
                    candidate, points, names, cursors, **collision_options)
            else:
                collision = _sampled_grasp_collision_from_surfaces(
                    candidate, points, names, cursors, surfaces, **collision_options)
            for label, margins in clearance_rows.items():
                rows[f"dense:{label}"] = margins
            rows["hand_surface_penetration"] = [-collision["maximumUnpermittedPenetrationMeters"]]
            # Absence of witnesses is not a continuous-time certificate.
            rows["hand_continuous_certificate"] = [
                0. if collision["continuousTimeEstablished"] else -1.]
        self.hard_row_layout = tuple((name, np.asarray(row).size) for name, row in rows.items())
        offset, norm_indices, norm_values = 0, [], []
        for name, count in self.hard_row_layout:
            if name in norm_families:
                norm_indices.extend(range(offset, offset + count))
                norm_values.append(norm_families[name])
            offset += count
        # Exact production vectors and candidate-dependent bounds: object
        # nuisance/spacing remains source-bound inferred geometry, not observation.
        self.hard_norm_constraints = (
            np.asarray(norm_indices, dtype=int), np.concatenate(norm_values))
        result = np.concatenate([np.asarray(row).ravel() for row in rows.values()])
        if not np.isfinite(result).all():
            raise ValueError("nonfinite production hard margins")
        return result
