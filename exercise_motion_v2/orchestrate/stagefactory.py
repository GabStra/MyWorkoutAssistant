"""Default ``--stages`` factory: adapts the real v2 stage packages to the driver's stage conventions.

Adapters only translate shapes (path -> track, report -> verdict); every calculation stays in its owner
package. Fit is pluggable (``fit=``): the default is ``exercise_motion_v2.fit``; ``legacy.retained_fit``
replays a retained legacy winner for parity runs. Cache identity: each stage's version is a hash of the
owner package's sources, so editing any v2 stage module invalidates exactly that stage and downstream.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from importlib import metadata as package_metadata
from pathlib import Path
from typing import Any, Callable, Mapping

import numpy as np

from .. import dynamics
from .. import physics as physics_pkg
from ..dynamics.evidence import fit_input
from ..dynamics.quality import gap_notes, pad_gaps, posture
from ..alternation import alternation_check
from ..hold import forearm_contacts, still_loop
from ..source.support_tilt import feet_above, level_on_supports
from ..contacts import floor_supports, holding_rows, hold_trunk, resolve_contacts, trunk_joints
from ..implements import held_implement
from ..source.clean import rigidify_bones
from ..contracts import (Artifact, Candidate, Check, DenseSamples, Evidence, Measure, PoseTrack, SourceClip,
                         SourceTargets, SupportPlan, Verdict)
from ..fit.arm_wrap import loop_motion_check
from ..source.heading import align_heading, heading_rotation
from ..source.registration import assign_sides
from ..source.repair_record import Repair
from ..source.refine import image_agreement
from .intent import working_side
from ..source.build import clean_track
from ..source.evidence import load_evidence
from ..stages import StageRunner
from ..physics.ground import runs
from ..fit.gates import fit_gate_measures, hold_weights
from ..render.gates import measure_playback
from ..validate.terminal import seam_checks, source_loop_check
from ..validate.decision import known_gaps
from ..render.camera import side_on_yaw
from ..render.payload import build_payload, center_xz, validate_payload
from ..physics.clearance import fit_drawn_rack
from ..render.equipment import equipment_constraints
from ..physics.vest import vest_objects
from ..frontal import SIDE_ON_COSINE, frontal_arms, frontal_legs, propped_forearms
from ..fit.canonical import feet_stay_down, plant_feet, plant_mirrored, planted_leg_checks, resting_feet, stretches, technique_target
from ..fit.stabilize import close_loop, close_seam
from ..physics.placement import place_on_pads, rest_on_pads
from ..physics.native_foot import native_foot_payload
from ..mannequin import CONTACT_JOINTS
from ..physics.torso import torso_shell
from ..physics.grip import palm_center
from ..rig_playback import fixed_rig
from ..render.rig_extras import frame_extras
from ..sampling import PLAYBACK_METHOD, dense_cursors, sample_playback
from ..source import Cycle, build_source, inferred_clock, load_raw_clip, mirrored_loop, slice_track
from ..validate import select as select_mod, validate_artifact
from ..validate.source_agreement import Observation, seen_straight_legs, source_agreement
from ..validate.intent import bearing_joints, intent_checks
from ..validate.technique import body_line_check, phase_metrics, technique_checks
from ..validate.policy import DENSE_SAMPLE_OFFSETS, DENSE_SUBDIVISIONS, SMPL_NAMES, SMPL_PARENTS
from .clips import source_paths
from .pipeline import StageSet

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
LOOP_GAPS = ("loop_restart_hitch:", "loop_bridge_step:", "loop_seam_step:")
FitFn = Callable[..., Any]
EvidenceFn = Callable[[Artifact], Evidence | None]  # optional legacy-parity override of native evidence

# Physical gate -> physics check that measures it (limit travels with the check). Gates absent here have no producer yet.
PHYSICS_GATES = {"contacts": "floor_penetration_m", "bodySupport": "pad_penetration_m", "jointRange": "hinge_range"}


def package_version(*packages: str) -> str:
    """Hash of every source file in the named v2 packages plus contracts (stage cache version)."""
    h = hashlib.sha256()
    # The stage functions live here and use the top-level modules, so a change to either must miss the cache.
    files = [*sorted(PACKAGE_ROOT.glob("*.py")), Path(__file__).resolve(), PACKAGE_ROOT / "orchestrate" / "clips.py"]
    for package in packages:
        files.extend(sorted((PACKAGE_ROOT / package).rglob("*.py")))
        files.extend(sorted((PACKAGE_ROOT / package / "assets").glob("*.json")))
    for f in files:
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:16]


def window_frames(clip: SourceClip, frames: int, fps: float) -> tuple[int, int]:
    """Frame window [i0, i1) of the retained reconstruction; a non-positive span means the full input."""
    if clip.end_s <= clip.start_s:
        return 0, frames
    return max(0, round(clip.start_s * fps)), min(frames, round(clip.end_s * fps))


def fps_of(pose: PoseTrack) -> float:
    return float((len(pose.times_s) - 1) / (pose.times_s[-1] - pose.times_s[0]))


NO_BENCH = "posterior bench orientation not supported by pose"


def bench_pads(points: np.ndarray, names, trunk: tuple = ()) -> list:
    """Infer the bench from the pose; a pose that is not lying on a bench (physics says so explicitly) has none.
    A definition that rests only the upper back on it (``trunk``) lies across a flat one.
    Any other inference failure (unresolved footprint, shell miss) propagates: a bench exercise never loses its pads silently."""
    if trunk == ("spine3",) and (across := physics_pkg.cross_bench(points, names)):
        return across
    try:
        return physics_pkg.infer_bench(points, names)
    except ValueError as exc:
        if str(exc) != NO_BENCH:
            raise
        return []


def body_of(points: np.ndarray, names, cyclic: bool = True):
    """The body the watch will draw for these joints."""
    return physics_pkg.drawn_body(points, names, frame_extras(np.asarray(points), tuple(names)), cyclic)


def cleared(pads: list, pose: PoseTrack, cyclic: bool = True) -> list:
    """Pads cut to the body of the pre-fit target. Never the fitted body: it is judged against them."""
    if not pads:
        return pads
    return physics_pkg.clear_pads(pads, body_of(pose.joints, pose.joint_names, cyclic))


def drawn_supports(pose: PoseTrack, cyclic: bool = True) -> list:
    """The supports of a bench exercise as exported and judged: the trunk's bench, or a block under limbs."""
    pads = bench_pads(pose.joints, pose.joint_names, pose.bench_trunk) or physics_pkg.resting_block(pose.joints, pose.joint_names)
    return cleared(pads, pose, cyclic)


def support_from(plan: SupportPlan | None):
    """Physics SupportPlan -> fit.Support. Only floor contacts are constrained in the fit (pad contacts have
    no scalar height; they stay physics-measured). Preserve source pitch through per-frame ankle and foot clearances."""
    from ..fit import Support
    if plan is None:
        return None
    surfaces = {"floor": plan.floor_y}
    clearance = plan.joint_height_above_sole_m
    return Support(tuple(c for c in plan.contacts if c.surface in surfaces), surfaces, clearance)


def v2_fit(pose: PoseTrack, plan: SupportPlan | None = None, attempt: int = 0, budget_s: float = 0.0):
    """Default fit. Retries add a finer basis stage; the evaluation budget is never lowered. ``budget_s`` is
    the wall clock the driver grants (it already kept the finalization reserve), so the Deadline has no reserve."""
    from ..fit import DEFAULT_BUDGET, Deadline, fit_pose_track
    from ..fit.solver import DEFAULT_STAGES
    stages = DEFAULT_STAGES + tuple(DEFAULT_STAGES[-1] * 2 ** k for k in range(1, attempt + 1))
    deadline = Deadline.start(budget_s, 0.0) if budget_s > 0 else None
    return fit_pose_track(pose, support_from(plan), budget=DEFAULT_BUDGET, stages=stages, deadline=deadline)


def to_artifact(pose: PoseTrack, fit, cyclic: bool, floor_y: float = 0.0) -> Artifact:
    names = tuple(pose.joint_names)
    if names != SMPL_NAMES:
        raise ValueError("validation topology is SMPL-24 only; got a different joint set")
    return Artifact(names, SMPL_PARENTS, names.index("pelvis"), fps_of(pose), cyclic, np.asarray(fit.joints),
                    np.asarray(pose.joints), floor_y)


# Trunk parts a definition may rest on the floor, and the joint whose nearby body surface touches it.
RESTING = {"hip": "pelvis", "lower_back": "spine1", "front_torso": "spine2", "upper_back": "spine3"}


def trunk_surface_heights(points, names, floor_y: float) -> dict[str, list[float]]:
    """{part: [median, 95th percentile]} height over the floor of the lowest trunk surface under each part."""
    names = list(names)
    anchors = ("pelvis", "spine1", "spine2", "spine3", "neck")
    if not all(j in names for j in (*anchors, "left_hip", "right_hip", "left_shoulder", "right_shoulder")):
        return {}
    points = np.asarray(points, float)
    shell = torso_shell(points, names)
    nearest = np.stack([np.linalg.norm(shell - points[:, names.index(a)][:, None], axis=-1)
                        for a in anchors], -1).argmin(-1)
    out = {}
    for part, joint in RESTING.items():
        height = np.where(nearest == anchors.index(joint), shell[..., 1], np.inf).min(axis=1)
        height = height[np.isfinite(height)] - floor_y
        if len(height):
            out[part] = [float(np.median(height)), float(np.percentile(height, 95))]
    return out


def payload_of(clip: SourceClip, pose: PoseTrack, fit, report, meta: dict, cyclic: bool) -> dict:
    """The one exported payload (viewer/validation/export share it): source clock + rig extras attached."""
    points, names = fit.joints, pose.joint_names
    extras = {**meta.get("export_extras", {}), "fixedRig": fixed_rig(center_xz(points), names)}
    extras["nativeFootGeometry"] = native_foot_payload()
    if pose.observed_joints is not None:
        extras["canonicalExecution"] = {k: v for k, v in asdict(pose.execution).items() if v is not None}
    if clip.equipment:
        handles = report.grip.handles if report.grip else {}
        pads = drawn_supports(pose, cyclic) if "BENCH" in clip.equipment else []
        if motion := meta.get("motion"):  # draw the supports the body was simulated on
            pads = dynamics.drawn_pads(pads, motion)
        # A bench nothing rests on has nothing to draw; validation records that it is missing.
        drawn = tuple(k for k in clip.equipment if k != "BENCH" or pads)
        if drawn:
            extras["equipmentConstraints"] = equipment_constraints(
                points, names, equipment=drawn, handles=handles, pads=pads, floor_y=report.floor_y,
                vest=vest_objects,
                palms=[palm_center(points, names, side) for side in ("left", "right")]
                if getattr(report.grip, "cupped", False) else None)
    if (yaw := side_on_yaw(points, names)) is not None:
        extras["wearDisplay"] = {"viewYawDegrees": yaw}
    if clip.ground_contact:
        meta = {**meta, "groundContactMode": clip.ground_contact}
    meta = {**meta, "export_extras": extras, "renderFloorY": report.floor_y, "physics": report,
            "frame_extras": frame_extras(np.asarray(fit.joints), tuple(pose.joint_names))}
    payload = build_payload(Candidate(clip, pose, fit, Verdict(()), 0.0, meta), loop=cyclic)
    problems = validate_payload(payload)
    if problems:
        raise ValueError(f"render payload invalid: {problems[:3]}")
    if motion := meta.get("motion"):
        dynamics.draw(payload, motion, center_xz(points)[0, 0] - points[0, 0])
    fit_drawn_rack(payload)
    payload["trunkSurfaceHeightM"] = trunk_surface_heights(
        [[frame["joints"][n] for n in payload["jointNames"]] for frame in payload["frames"]],
        payload["jointNames"], payload["renderFloorY"])
    return payload


def plain(value):
    """``value`` as plain JSON types, non-finite numbers as null (receipts are canonical JSON)."""
    text = json.dumps(value, default=lambda v: v.tolist() if isinstance(v, (np.ndarray, np.generic)) else repr(v))
    return json.loads(text, parse_constant=lambda _: None)


def gate_measures(report, extra: tuple[Measure, ...]) -> tuple[Measure, ...]:
    """Physics gates (native) + the three physics checks that measure gates by name + other producers' rows."""
    by_name = {c.name: c for c in report.checks}
    named = tuple(Measure(gate, c.value, c.limit, c.owner) for gate, name in PHYSICS_GATES.items()
                  if (c := by_name.get(name)) is not None)
    return report.measures + named + extra


def dense_samples(art: Artifact, report) -> tuple[DenseSamples, ...]:
    """Joints from the production sampler (limited quaternion Hermite) on the 16-subdivision grid;
    margin families come from physics (contact, shoe, support, equipment, supportAlignment, pads)."""
    out = []
    for offset in DENSE_SAMPLE_OFFSETS:
        cursors = dense_cursors(len(art.joints), DENSE_SUBDIVISIONS, offset, art.cyclic)
        out.append(DenseSamples(offset, DENSE_SUBDIVISIONS, art.cyclic,
                                sample_playback(art.joints, art.names, cursors, art.cyclic),
                                report.margins.get(offset, {})))
    return tuple(out)


def native_evidence(art: Artifact, report, extra: tuple[Measure, ...] = ()) -> Evidence:
    return Evidence(art.digest, gate_measures(report, extra), dense_samples(art, report), None)


def source_meta(raw, clip: SourceClip) -> dict:
    """Source clock of the sliced window: parent-video frame ordinals and seconds (never reconstructed)."""
    i0, i1 = window_frames(clip, len(raw.track.times_s), clip.fps)
    meta = {"sourceVideoSha256": raw.parent_sha,
            "sourceTimesSec": np.asarray(raw.source_time_s[i0:i1], dtype=float),
            "sourceFrameIndices": raw.source_frame_index[i0:i1],
            "inferenceFrameIndices": raw.inference_frame_index[i0:i1],
            "sourceStartFrame": int(raw.source_frame_index[i0])}
    return inferred_clock(meta) if clip.held_limbs else meta


def divergence_deg(points, names, seconds, raw) -> dict[str, float]:
    """Median elbow and knee angle difference between the exported figure and the reconstruction."""
    track = raw.track
    out = {}
    for side in ("left", "right"):
        for joint, chain in (("elbow", ("shoulder", "elbow", "wrist")), ("knee", ("hip", "knee", "ankle"))):
            chain = [f"{side}_{part}" for part in chain]
            if not all(j in names and j in track.joint_names for j in chain):
                continue
            ours = [points[:, names.index(j)] for j in chain]
            theirs = [np.stack([np.interp(seconds, raw.source_time_s, track.joints[:, track.joint_names.index(j), a])
                                for a in range(3)], -1) for j in chain]
            bends = []
            for a, b, c in (ours, theirs):
                u, v = a - b, c - b
                cosine = (u * v).sum(-1) / np.maximum(np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1), 1e-9)
                bends.append(np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0))))
            out[f"{side}_{joint}"] = float(np.median(np.abs(bends[0] - bends[1])))
    return out


def supported(pose, clip):
    """Declared contacts merged into the observed ones, then the floor levelled from the declared floor supports.

    A knee, wrist or elbow the video only saw staying still (a hand on a handlebar) is not on the floor."""
    names = tuple(pose.joint_names)
    still = hold_trunk(pose.joints, names, clip.contacts)
    pose = replace(pose, joints=still)
    above = feet_above(pose.joints, names, floor_supports(clip.contacts, pose.joints, names)) \
        if pose.gravity_measured else 0.0
    rows = holding_rows(clip.contacts, bool(above))
    floor, soles, unenforced = resolve_contacts(rows, pose.joints, names)
    declared = floor_supports(rows, pose.joints, names)
    if above:
        lost = (Repair("support_claim", "feet", above, 0.0, True, "held above the measured floor"),)
    claims = {**{joint: mask for joint, mask in (pose.observed_contact or {}).items()
                 if joint not in CONTACT_JOINTS or joint in declared}, **{
        joint: np.full(len(pose.times_s), bears) for joint, bears in floor.items() if joint not in pose.stepping}}
    joints, levelled, repairs = level_on_supports(
        pose.joints, names, {joint: mask for joint, mask in claims.items() if joint in declared},
        level=not pose.gravity_measured)
    claims.update(levelled)
    if above:
        claims = {joint: mask for joint, mask in claims.items()
                  if joint.split("_")[-1] not in ("foot", "ankle") or joint in pose.stepping}
        repairs += lost
    return replace(pose, joints=joints, observed_contact=claims or None, resting=tuple(soles.items()),
                   raised_feet=bool(above),
                   bench_trunk=trunk_joints(clip.contacts, ("bench_or_box",)),
                   unenforced_contacts=unenforced), repairs


def build_stages(inputs: Mapping[str, str], *, fit: FitFn | None = None, evidence: EvidenceFn | None = None,
                 cyclic: bool = True, cache: StageRunner | None = None, motion: str = "physics") -> StageSet:
    """``inputs`` maps SourceClip.video_sha (sha256 of the raw reconstruction bytes) -> its path.

    ``motion``: "physics" delivers the simulated movement of the winning candidate (``dynamics``), "kinematic" the
    fitted one. A replayed ``fit`` is always delivered as fitted."""
    sources: dict[tuple, Any] = {}

    def result_of(clip: SourceClip):
        paths = source_paths(clip, inputs)
        if paths not in sources:
            sources[paths] = build_source(*paths, cache=cache) if cache else build_source(*paths)
        return sources[paths]

    def clock_of(clip: SourceClip):
        return load_raw_clip(inputs[clip.video_sha])  # cheap: no cleaning, so warm runs skip the source stage

    def window_of(clip: SourceClip) -> PoseTrack:
        track = result_of(clip).track
        i0, i1 = window_frames(clip, len(track.times_s), clip.fps)
        window = track if (i0, i1) == (0, len(track.times_s)) else slice_track(track, Cycle(i0, i1, 0.0, 0.0))
        return mirrored_loop(window, clip.held_limbs) if clip.held_limbs else window

    def labelled(clip: SourceClip, evidence):
        """The detector with left and right as source/build.py read it."""
        raw = clock_of(clip)
        return assign_sides(replace(raw, track=clean_track(raw.track)[0]), evidence.pose, evidence.camera)

    def against_source(clip: SourceClip, payload: dict, meta: dict):
        """Exported joints versus the raw detector in the source camera, bypassing the fit target."""
        unavailable = {"available": False}, ("source_agreement_unavailable:no_detector_camera",)
        if not clip.registration_sha:
            return unavailable
        paths = source_paths(clip, inputs)
        evidence = load_evidence(paths[1], paths[2], raw=clock_of(clip),
                                 clock_path=paths[3] if len(paths) > 3 else None)
        seen, camera = evidence.pose, evidence.camera
        if seen is None or camera is None:
            return unavailable
        # a side view exchanges the legs for long stretches, which would be judged as the figure's movement
        seen = labelled(clip, evidence)
        yaw = heading_rotation(window_of(clip)) if fit is None else np.eye(3)
        if motion := meta.get("motion"):  # the simulated figure was turned square to the world after the source was
            yaw = motion.turn @ yaw
        observation = Observation(seen.times_s, seen.joints, seen.confidence, tuple(seen.names),
                                  camera.matrix @ yaw.T, tuple(camera.transform[:2]), camera.swap_bilateral,
                                  head=seen.head)
        names = payload["jointNames"]
        points = np.array([[frame["joints"][n] for n in names] for frame in payload["frames"]], float)
        seconds = meta["sourceTimesSec"]
        if clip.held_limbs:  # only the measured half has footage to disagree with
            points, seconds = points[:meta["observedFrames"]], seconds[:meta["observedFrames"]]
        report, gaps = source_agreement(points, names, seconds, observation)
        report["videoMatch"]["reconstructionDivergenceDeg"] = divergence_deg(points, names, seconds, clock_of(clip))
        if evidence.record:
            report = {**report, "contactEvidence": evidence.record}
        return report, gaps

    def source(clip: SourceClip) -> PoseTrack:
        window = window_of(clip)
        aligned = align_heading(window) if fit is None else window
        aligned, repairs = supported(aligned, clip)
        if (view := view_axis(clip)) is not None:
            aligned = propped_forearms(aligned, view / np.linalg.norm(view))
        if clip.completion_mode == "stable_hold":
            names = tuple(aligned.joint_names)
            joints = rigidify_bones(still_loop(aligned.joints, aligned.times_s), names)
            aligned = replace(aligned, joints=joints, observed_joints=None, hold=True, observed_contact={
                **(aligned.observed_contact or {}), **forearm_contacts(joints, names)})
        side = clip.acting_side
        if "DUMBBELL" in clip.equipment and side in ("left", "right", "auto"):
            side = working_side(aligned.joints, aligned.joint_names, side)
        return replace(aligned, equipment=clip.equipment, acting_side=side, visibility=visibility(clip),
                       straight_legs=straight_legs(clip, aligned), unseen_lateral=side_on(clip),
                       anchor=(clip.anchor_side, clip.anchor_level), bar_position=clip.bar_position,
                       grip=clip.grip, cable_handle=clip.cable_handle, hands_apart=cupped_hands(clip, aligned), body_line=clip.body_line,
                       source_repairs=result_of(clip).repairs + repairs)

    def cupped_hands(clip, aligned) -> float | None:
        """Which way both hands hold one dumbbell, from how far apart the footage shows them."""
        if not ("DUMBBELL" in clip.equipment and clip.acting_side == physics_pkg.SHARED and clip.registration_sha):
            return None
        paths = source_paths(clip, inputs)
        evidence = load_evidence(paths[1], paths[2], raw=clock_of(clip),
                                 clock_path=paths[3] if len(paths) > 3 else None)
        if evidence.pose is None or (depth := view_axis(clip)) is None:
            return None
        seen = labelled(clip, evidence)
        rows = [list(seen.names).index(f"{side}_{joint}") for joint in ("wrist", "shoulder")
                for side in ("left", "right")]
        points, confidence = seen.joints[:, rows], seen.confidence[:, rows].min(axis=1)
        names = list(aligned.joint_names)
        across = aligned.joints[:, names.index("right_shoulder")] - aligned.joints[:, names.index("left_shoulder")]
        width = np.linalg.norm(across, axis=1)
        lateral = (across / width[:, None]).mean(axis=0)
        lateral, depth = lateral / np.linalg.norm(lateral), depth / np.linalg.norm(depth)
        in_view = float(np.sqrt(max(0., 1. - float(lateral @ depth) ** 2)))
        return physics_pkg.cupped_gap(physics_pkg.seen_hand_gap(
            points[:, :2], points[:, 2:], confidence, float(np.median(width)), in_view))

    def visibility(clip) -> tuple:
        """How much the footage vouches for each joint: detector confidence, less where the reconstruction
        lands elsewhere in the image (depth it guessed wrong shows there)."""
        if not clip.registration_sha:
            return ()
        paths = source_paths(clip, inputs)
        raw = clock_of(clip)
        evidence = load_evidence(paths[1], paths[2], raw=raw, clock_path=paths[3] if len(paths) > 3 else None)
        if evidence.pose is None:
            return ()
        seen = evidence.pose if evidence.camera is None else labelled(clip, evidence)
        seconds = source_meta(raw, clip)["sourceTimesSec"]
        clip_frames = (seen.times_s >= min(seconds) - 1e-6) & (seen.times_s <= max(seconds) + 1e-6)
        names = list(seen.names)
        if evidence.camera is not None and evidence.camera.swap_bilateral:
            names = [n.replace("left_", "~").replace("right_", "left_").replace("~", "right_") for n in names]
        if not clip_frames.any():
            return ()
        confidence = dict(zip(names, np.median(seen.confidence[clip_frames], axis=0).tolist()))
        if evidence.camera is not None:
            track = result_of(clip).track
            i0, i1 = window_frames(clip, len(track.times_s), clip.fps)
            agreement = image_agreement(slice_track(track, Cycle(i0, i1, 0.0, 0.0)), raw.source_time_s[i0:i1],
                                        seen, evidence.camera)
            for joint, share in agreement.items():
                if joint in confidence:
                    confidence[joint] *= share
        return tuple(confidence.items())

    def straight_legs(clip, pose) -> tuple[str, ...]:
        """Legs the footage shows straight throughout, judged side-on against the detector."""
        if not clip.registration_sha or clip.held_limbs:  # an inferred half has no footage of its own
            return ()
        paths = source_paths(clip, inputs)
        raw = clock_of(clip)
        evidence = load_evidence(paths[1], paths[2], raw=raw, clock_path=paths[3] if len(paths) > 3 else None)
        if evidence.pose is None or evidence.camera is None:
            return ()
        camera = evidence.camera
        seen = labelled(clip, evidence)
        yaw = heading_rotation(window_of(clip)) if fit is None else np.eye(3)
        observation = Observation(seen.times_s, seen.joints, seen.confidence, tuple(seen.names),
                                  camera.matrix @ yaw.T, tuple(camera.transform[:2]), camera.swap_bilateral)
        seconds = np.asarray(source_meta(raw, clip)["sourceTimesSec"], float)
        if len(seconds) != len(pose.times_s):
            return ()
        return seen_straight_legs(pose.joints, list(pose.joint_names), seconds, observation)

    def side_on(clip) -> bool:
        """The camera looked along the hip line, so it saw nothing of left and right."""
        view = view_axis(clip)
        return view is not None and bool(abs(view[2]) >= SIDE_ON_COSINE)

    def view_axis(clip):
        """The direction the camera could not measure, in the pose's own axes."""
        if not clip.registration_sha:
            return None
        paths = source_paths(clip, inputs)
        evidence = load_evidence(paths[1], paths[2], raw=clock_of(clip),
                                 clock_path=paths[3] if len(paths) > 3 else None)
        if evidence.camera is None:
            return None
        yaw = heading_rotation(window_of(clip)) if fit is None else np.eye(3)
        return (evidence.camera.matrix @ yaw.T)[2]

    def target(pose, clip):
        if cyclic and clip.completion_mode == "return_to_start":
            # A repetition ends where it began. Judge the fit against that loop, closed as the fit will be:
            # drift left in the reference asks for range that no loop can keep.
            pose = replace(pose, joints=close_loop(pose.joints, tuple(pose.joint_names),
                                                   {f"{side}_foot" for side in ("left", "right")
                                                    if np.any((pose.observed_contact or {}).get(f"{side}_foot", False))}))
        aimed = technique_target(frontal_legs(pose), clip.execution)
        if pose.unseen_lateral:  # later stages compare with what was reconstructed, not with the prior
            aimed = replace(aimed, observed_joints=pose.joints)
        aimed = replace(aimed, joints=anchored(aimed, aimed.joints))
        aimed = frontal_arms(aimed)
        aimed = replace(aimed, joints=anchored(aimed, holding(aimed, aimed.joints)))
        if "BENCH" not in aimed.equipment:
            return lifted(aimed)
        if aimed.execution.torso != "sagittal":
            return aimed
        points, names = aimed.joints, aimed.joint_names
        rested = rest_on_pads(points, names, bench_pads(points, names, aimed.bench_trunk), fps=fps_of(aimed))
        rested = replace(aimed, joints=rested)
        return replace(rested, joints=plant_feet(rested.joints, names, standing(rested)))

    def lifted(pose):
        """A lying body clear of the floor on every frame, as the fit will be held."""
        names = tuple(pose.joint_names)
        floor = physics_pkg.infer_floor(pose.joints, names, fps_of(pose), physics_pkg.load_native_feet(),
                                        pose.observed_contact)
        joints = physics_pkg.lift_off_floor(pose.joints, names, floor, fps_of(pose), loop=cyclic)
        if joints is pose.joints:
            return pose
        seen = pose.observed_joints if pose.observed_joints is not None else pose.joints
        return replace(pose, joints=joints, observed_joints=seen)

    def standing(pose) -> tuple[str, ...]:
        """Feet to hold still while a bench shifts or turns the trunk; mirrored legs keep their exact rule."""
        return () if pose.execution.legs == "mirrored" or "BENCH" not in pose.equipment else resting_feet(pose)

    def anchored(pose, joints):
        """Declared resting soles on one anchor. Run after every pass that moves the body they stand under."""
        feet = {joint.removesuffix("_foot"): where for joint, where in pose.resting if joint.endswith("_foot")}
        if not feet:
            return joints
        names = tuple(pose.joint_names)
        if pose.execution.legs == "mirrored" and list(feet.values()) == ["floor", "floor"]:
            return plant_mirrored(joints, names, pose.execution, rigid=rigidify_bones)
        raised = tuple(side for side, where in feet.items() if where == "surface")
        return rigidify_bones(plant_feet(joints, names, tuple(feet), raised, stretches=stretches(pose)), names)

    def holding(pose, joints):
        """Hands where a rigid bar, cable attachment or hanging rings allow them."""
        family = held_implement(pose.equipment)
        if "DUMBBELLS" in pose.equipment:
            return physics_pkg.separate_dumbbells(joints, tuple(pose.joint_names), fps_of(pose), loop=cyclic,
                                                 grip=pose.grip)
        if "DUMBBELL" in pose.equipment and pose.acting_side == physics_pkg.SHARED:
            held = physics_pkg.hold_weight(joints, tuple(pose.joint_names), fps_of(pose), loop=cyclic,
                                           apart=pose.hands_apart)
            return remirrored(pose, held)
        if family == "RINGS":
            return physics_pkg.hold_rings(joints, tuple(pose.joint_names))
        if family is None:
            return joints
        rest = pose.bar_position if family == "BARBELL" and pose.bar_position != "in_hands" else None
        single_hand = pose.acting_side in ("left", "right", "auto")
        held = physics_pkg.hold_bar(joints, tuple(pose.joint_names), fps_of(pose), loop=cyclic, kind=family,
                                    anchor=pose.anchor if family == "CABLE" else (),
                                    rest=rest, clasped=(pose.cable_handle == "single" and not single_hand))
        return remirrored(pose, held) if rest else held

    def remirrored(pose, held):
        if pose.execution.arms != "mirrored":
            return held
        # Reaching each arm on its own leaves micrometre differences; restore the approved exact mirroring.
        from ..fit.canonical import bilateral_reference
        names = tuple(pose.joint_names)
        return rigidify_bones(bilateral_reference(held, names, pose.execution, pose.visibility), names)

    def pads_for(pose):
        """The bench inferred from the reference and cleared of the reference's own body."""
        pads = bench_pads(pose.joints, pose.joint_names, pose.bench_trunk) if "BENCH" in pose.equipment else []
        return cleared(pads, pose, cyclic)

    def support(pose: PoseTrack) -> SupportPlan:
        return physics_pkg.evaluate(pose.joints, pose.joint_names, fps_of(pose), times_s=pose.times_s,
                                    pads=pads_for(pose), observed_contact=pose.observed_contact, loop=cyclic, dense=False).plan

    def initialize(pose: PoseTrack, plan: SupportPlan):
        from ..fit.initialization import initialize_joints
        from ..fit.solver import evaluate_seed
        names, fps = pose.joint_names, fps_of(pose)
        if not (any(chain.active.any() for chain in plan.chains)
                or any(c.joint in CONTACT_JOINTS for c in plan.contacts)):
            # Nothing to stand on: the reference itself (a lying trunk rested on the floor) is a candidate too,
            # judged by the same gates. Only the optimiser's outputs were, and it trims the root's travel.
            return evaluate_seed(pose, physics_pkg.ground_legs(pose.joints, names, plan, fps=fps), support_from(plan))
        pads = pads_for(pose)
        if pose.execution.legs == "mirrored":
            # Couple supports only in the projection. Validation keeps both observed masks.
            active = np.logical_or.reduce([chain.active for chain in plan.chains])
            plan = replace(plan, chains=tuple(replace(chain, active=active) for chain in plan.chains))
        feet = standing(pose)
        # A standing foot stays down through gaps in its contact evidence; validation keeps the observed mask.
        plan = replace(plan, chains=tuple(replace(chain, active=np.ones_like(chain.active))
                                          if chain.side in feet else chain for chain in plan.chains))

        def place(points):
            return place_on_pads(points, names, pads, plan, fps=fps)

        def ground(points):
            return physics_pkg.ground_legs(plant_feet(points, names, feet), names, plan, fps=fps)

        grounded = initialize_joints(pose, place, ground, fps=fps, cyclic=cyclic)
        return evaluate_seed(pose, grounded, support_from(plan))

    def physics(pose: PoseTrack, fit_result):
        sides = ()
        if "DUMBBELLS" in pose.equipment:
            sides = ("left", "right")
        elif "DUMBBELL" in pose.equipment:
            if pose.acting_side not in ("left", "right", physics_pkg.SHARED):
                raise ValueError("a single dumbbell requires acting_side left or right, or both hands")
            sides = (pose.acting_side,)
        held_kind = held_implement(pose.equipment)
        return physics_pkg.evaluate(fit_result.joints, pose.joint_names, fps_of(pose), times_s=pose.times_s,
                                    pads=pads_for(pose), observed_contact=pose.observed_contact,
                                    reference=pose.joints, loop=cyclic, dumbbell_sides=sides,
                                    held=held_kind,
                                    anchor_side=pose.anchor[0], anchor_level=pose.anchor[1],
                                    grip_stated=pose.grip, hands_apart=pose.hands_apart,
                                    single_hand=(held_kind == "CABLE" and pose.acting_side in ("left", "right", "auto")))

    def assess(pose, fit_result, report, playback, endpoints):
        art = to_artifact(pose, fit_result, cyclic, report.floor_y)
        targets = SourceTargets(pose.joints, hold_weights(pose.joints, art.names, art.fps))
        ev = evidence(art) if evidence else native_evidence(
            art, report, fit_gate_measures(pose, fit_result, pose.joints) + playback)
        verdict = validate_artifact(art, ev, targets=targets, seam=endpoints)
        loop_checks = (loop_motion_check(art.joints, art.names, art.reference, art.fps),) if cyclic else ()
        floored = tuple(joint.removesuffix("_foot") for joint, where in pose.resting
                        if where == "floor" and joint.endswith("_foot"))
        if not floored and (pose.execution.stance == "stationary_bilateral" or feet_stay_down(pose)):
            floored = ("left", "right")  # planted by the stance, not by a declared contact
        leg_checks = planted_leg_checks(art.joints, list(art.names), floored) if floored else ()
        return Verdict(verdict.checks + report.checks + loop_checks + leg_checks, verdict.known_gaps + report.known_gaps)

    def validate(pose: PoseTrack, fit_result, report, clip: SourceClip, meta: dict) -> Verdict:
        """Judge against the immutable pre-fit technique reference and original contact clock."""
        payload = payload_of(clip, pose, fit_result, report, meta, cyclic)
        playback, diagnostics = measure_playback(payload, PLAYBACK_METHOD)
        v = assess(pose, fit_result, report, playback, diagnostics["endpoints"])
        names, policy = pose.joint_names, pose.execution
        technique = technique_checks(fit_result.joints, names, policy,
                                     pose.joints if pose.observed_joints is None else pose.observed_joints)
        review = {"execution": asdict(policy), "fitted": phase_metrics(fit_result.joints, names, policy),
                  "target": phase_metrics(pose.joints, names, policy)}
        if report.grip:
            review["gripDegrees"] = report.grip.angle_deg
            review["denseGripClearanceMeters"] = min(float(row["dumbbellClearance"].min())
                                                       for row in report.margins.values())
        if pose.observed_joints is not None:
            # Keep the original cleaned-source comparison next to the explicit technique target.
            raw = replace(pose, joints=pose.observed_joints, observed_joints=None)
            review["observed"] = phase_metrics(raw.joints, names, policy)
            baseline = assess(raw, fit_result, physics(raw, fit_result), playback, diagnostics["endpoints"])
            review["observedReferenceFailures"] = [asdict(c) for c in baseline.checks if not c.passed]
        else:
            review["observed"] = review["target"]
        review["sourceExcursionFidelity"] = select_mod.source_excursion_fidelity(review)
        review["footSupport"] = {
            foot.side: {
                "observedRuns": None if foot.observed_contact is None else runs(foot.observed_contact),
                "geometricRuns": runs(foot.geometric_contact),
                "maxContactErrorMeters": (float(np.max(np.abs(foot.sole_height_m[foot.in_contact])))
                                          if foot.in_contact.any() else None),
            } for foot in report.feet}
        review["sourceAgreement"], source_gaps = against_source(clip, payload, meta)
        if clock_of(clip).spine_unavailable:
            source_gaps = (*source_gaps, "spine_curve_unavailable:gvhmr_spine_kept")
        if policy.stance == "stationary_bilateral" and not all(
                name in (pose.observed_contact or {}) for name in ("left_foot", "right_foot")):
            source_gaps = (*source_gaps, "foot_contact_assumed_from_approved_stance")
        source_gaps = (*source_gaps, *(f"contact_not_enforced:{row}" for row in pose.unenforced_contacts))
        if clip.held_limbs:
            review["inferredSide"] = {"heldLimbs": list(clip.held_limbs), "observedWindowSec": [clip.start_s, clip.end_s],
                                      "method": "mirrored_observed_repetition"}
            source_gaps = (*source_gaps, f"inferred_side:{'+'.join(clip.held_limbs)}:second_repetition_mirrored")
        if pose.source_repairs:
            review["sourceRepairs"] = [asdict(r) for r in pose.source_repairs]
            source_gaps = (*source_gaps, *dict.fromkeys(
                f"source_step_worse:{r.target}" if r.kind == "step_worse" else f"source_defect_kept:{r.kind}:{r.target}"
                for r in pose.source_repairs if r.kind == "step_worse" or not r.applied))
        if "BENCH" in pose.equipment and not pads_for(pose):
            # A bench that only carries a hand or knee has no trunk pose to place it from.
            source_gaps = [*source_gaps, "bench_contact_not_gated:drawn_under_resting_parts"
                           if physics_pkg.resting_block(pose.joints, names) else
                           "bench_not_modelled:nothing_rests_on_it"]
        technique += output_checks(clip, pose, fit_result.joints, payload)
        return Verdict(v.checks + technique, v.known_gaps + tuple(source_gaps), review)

    def output_checks(clip: SourceClip, pose: PoseTrack, joints, payload: dict, motion=None) -> tuple[Check, ...]:
        """What is judged on the movement itself, not by comparison with the kinematic reference."""
        names = pose.joint_names
        checks = (alternation_check(joints, names),) if clip.completion_mode == "alternating_pair" else ()
        if "BENCH" in pose.equipment:  # the supports as drawn: the trunk's bench, or a block under limbs
            pads = drawn_supports(pose, cyclic)
            if motion:  # the supports where the body was simulated on them, as the payload draws them
                pads = dynamics.drawn_pads(pads, motion)
            depth = physics_pkg.limb_penetration(joints, names, pads)
            limit = physics_pkg.LIMB_PENETRATION_LIMIT_M
            checks += (Check("limb_support_penetration_m", depth <= limit, depth, limit, "physics.support"),)
        if pose.body_line:
            checks += (body_line_check(joints, list(names)),)
        bearing = bearing_joints(names, holding_rows(clip.contacts, pose.raised_feet), pose.observed_contact,
                                 pose.joints, pose.stepping)
        planted = {joint: pose.observed_contact[joint] for joint in pose.stepping}
        return checks + physics_pkg.drawn_checks(payload) + intent_checks(
            joints, names, fps_of(pose), bearing, planted=planted, cyclic=cyclic,
            lateral_step=clip.lateral_step and bool(pose.stepping))

    def generated(cand: Candidate) -> Candidate:
        """The chosen candidate's movement as simulated, accepted or rejected on the simulation's own checks and the
        checks of the output itself. The kinematic gates, which compare with the reference, are only reported."""
        clip, pose = cand.clip, cand.pose
        paths = source_paths(clip, inputs)
        evidence = load_evidence(paths[1], paths[2], raw=clock_of(clip),
                                 clock_path=paths[3] if len(paths) > 3 else None) if clip.registration_sha else None
        if evidence is None or evidence.pose is None or evidence.camera is None:
            raise ValueError("physics motion needs the detector pose and camera of the source (registration)")
        made = dynamics.generate(fit_input(cand, window_of(clip), labelled(clip, evidence), evidence.pose,
                                           evidence.camera, cand.meta["physics"]))
        fit_result = replace(cand.fit, joints=made.joints)
        # Compare in one frame. Keep the candidate's original pose intact for the source export and replay.
        observed = pose.observed_joints
        reference = replace(pose, joints=pose.joints @ made.turn.T,
                            observed_joints=None if observed is None else observed @ made.turn.T)
        report = replace(physics(reference, fit_result), floor_y=made.floor_y)
        meta = {**cand.meta, "physics": report, "motion": made}
        payload = payload_of(clip, pose, fit_result, report, meta, cyclic)
        made.metrics.update(dynamics.bench_metrics(made, payload))
        names = list(pose.joint_names)
        measures = {"output": posture(made.joints), "smooth": posture(made.smooth)}
        gaps = pad_gaps(payload)
        _, playback = measure_playback(payload, PLAYBACK_METHOD)
        own = output_checks(clip, pose, made.joints, payload, made) + physics_pkg.required_support_checks(
            payload, clip.required_supports) + tuple(seam_checks(
            to_artifact(pose, fit_result, cyclic, made.floor_y), playback["endpoints"]))
        if cyclic:
            own += (source_loop_check(pose.joints),)
        decided = {c.name for c in own}
        try:  # for information only
            refused = [c.name for c in validate(reference, fit_result, report, clip=clip, meta=meta).checks
                       if not c.passed and c.name not in decided]
        except ValueError as exc:  # the gates re-infer supports from the joints and cannot always
            refused = [f"not_evaluated: {exc}"]
        # The review reads how the movement matches the video: of the one published, not of the kinematic seed.
        agreement, mismatches = against_source(clip, payload, meta)
        # What is measured on the movement is measured again on the simulated one, not carried over from the seed.
        seed_gaps = tuple(g for g in cand.verdict.known_gaps if not g.startswith(("video_mismatch:", *LOOP_GAPS)))
        loop_gaps = known_gaps(to_artifact(pose, fit_result, cyclic, made.floor_y), playback["endpoints"])
        notes = (*mismatches, *dynamics.notes(made), *gap_notes(gaps, measures["output"], measures["smooth"]),
                 *(f"kinematic_gate_on_physics_motion:{name}" for name in refused),
                 *(f"kinematic_seed_rejected:{c.name}" for c in cand.verdict.checks if not c.passed))
        diagnostics = {**cand.verdict.diagnostics, "sourceAgreement": agreement,
                       "motionGenerator": "physics", "physicsMotion": plain(
            {"metrics": made.metrics, "smooth": made.smooth_info, "posture": measures, "supportGapsCm": gaps,
             "kinematicGatesFailed": refused, "jointNames": names})}
        verdict = Verdict(dynamics.checks(made) + own,
                          tuple(dict.fromkeys((*seed_gaps, *report.known_gaps, *loop_gaps, *notes))), diagnostics)
        ranked = cand.score if cand.verdict.accepted or not verdict.accepted else score(verdict)
        return Candidate(clip, pose, fit_result, verdict, ranked, {**meta, "render": payload})

    def render(cand: Candidate) -> dict:
        return payload_of(cand.clip, cand.pose, cand.fit, cand.meta["physics"], cand.meta, cyclic)

    def score(verdict: Verdict) -> float:
        """Only accepted candidates reach scoring. Unmeasured components retain legacy defaults."""
        passed = sum(k.passed for k in verdict.checks) / max(1, len(verdict.checks))
        fidelity = verdict.diagnostics.get("sourceExcursionFidelity")
        components = select_mod.score_components(1.0, phase_complete=cyclic, source_fidelity=fidelity,
                                                  readability=None, kinematic=passed)
        return select_mod.selection_score(components, verdict.known_gaps)

    versions = {n: package_version(n) for n in ("source", "physics", "validate", "render")}
    versions["source"] = package_version("source", "validate")  # straight legs are judged in the source stage
    versions["physics"] = package_version("physics", "render")  # pads are cleared of the drawn body (render extras)
    versions["fit"] = package_version("fit", "physics", "source", "render")
    versions["validate"] = package_version("validate", "render", "fit", "physics")
    versions["render"] = package_version("render", "physics")
    versions["initialize"] = package_version("fit", "physics", "source", "render")
    versions["target"] = versions["restart"] = versions["initialize"]
    versions["source"] += "-aligned" if fit is None else "-replay"
    for name in ("initialize", "physics", "validate", "render"):
        versions[name] += "-loop" if cyclic else "-open"
    versions["fit"] += "-loop" if cyclic else "-open"  # final smoothing crosses the seam
    versions.update(select=versions["validate"], support=versions["physics"])
    versions["generate"] = (package_version("dynamics", "physics", "render", "fit", "source", "validate")
                            + "".join(f"-{name}{package_metadata.version(name)}" for name in ("mujoco", "proxsuite"))
                            if motion == "physics" and fit is None else "")

    def smoothed(pose: PoseTrack, result):
        """Final low-pass for both the support seed and the fit; supported joints keep their positions."""
        from ..fit.canonical import bilateral_reference
        from ..fit.stabilize import stabilize
        from ..source.clean import rigidify_bones
        if result is None:
            return None
        supported = {c.joint for c in result.contacts} | {
            name for name, mask in (pose.observed_contact or {}).items() if np.any(mask)}
        if "BENCH" in pose.equipment:
            supported |= {"pelvis", "head"}
        smooth = stabilize(result.joints, tuple(pose.joint_names), pose.times_s, cyclic=cyclic, supported=supported)
        # Also when nothing was filtered: the optimiser does not keep the approved mirroring by itself.
        return replace(result, joints=restored(pose, smooth.joints if smooth.applied else result.joints))

    def restored(pose: PoseTrack, joints):
        """Filtering and seam closing break exact mirroring by fractions of a millimetre; restore the approved rule."""
        from ..fit.canonical import bilateral_reference
        names = tuple(pose.joint_names)
        joints = rigidify_bones(bilateral_reference(joints, names, pose.execution), names)  # exact playback lengths
        if feet_stay_down(pose):  # last, and length preserving: no later step may move the mirrored legs
            joints = plant_mirrored(joints, names, pose.execution, rigid=rigidify_bones)
        return joints

    def finished(pose: PoseTrack, result):
        """Smoothing, then the bar: grounding and filtering both move the body the bar has to clear."""
        result = smoothed(pose, result)
        if result is not None and pose.hold:
            result = replace(result, joints=held_still(pose, result.joints))
        return None if result is None else replace(result, joints=over_floor(pose, anchored(
            pose, holding(pose, result.joints))))

    def restarted(pose: PoseTrack, result):
        """The same fit with a smoother loop restart, or None when there is nothing to smooth."""
        if not cyclic or pose.hold:
            return None
        planted = {f"{side}_foot" for side in ("left", "right")
                   if np.any((pose.observed_contact or {}).get(f"{side}_foot", False))}
        healed = close_seam(result.joints, tuple(pose.joint_names), planted)
        if healed is result.joints:
            return None
        return replace(result, joints=over_floor(pose, anchored(pose, holding(pose, restored(pose, healed)))))

    def over_floor(pose: PoseTrack, joints):
        """The floor as physics will infer it from these joints; the head must not end up under it."""
        names = tuple(pose.joint_names)
        floor = physics_pkg.infer_floor(joints, names, fps_of(pose), physics_pkg.load_native_feet(),
                                        pose.observed_contact)
        if "BENCH" not in pose.equipment:
            joints = physics_pkg.lift_off_floor(joints, names, floor, fps_of(pose), loop=cyclic)
        if pose.hold:
            joints = physics_pkg.level_prop(joints, body_of(joints, names, cyclic), floor)
        return physics_pkg.keep_head_above_floor(joints, names, floor)

    def held_still(pose: PoseTrack, joints):
        """Fit jitter is larger than a hold's own motion: keep only the slow part, mirrored if approved."""
        from ..fit.canonical import bilateral_reference
        names = tuple(pose.joint_names)
        return rigidify_bones(bilateral_reference(still_loop(joints, pose.times_s), names, pose.execution), names)

    def stable_seed(pose: PoseTrack, plan: SupportPlan | None = None):
        return finished(pose, initialize(pose, plan))

    def stable_fit(pose: PoseTrack, plan: SupportPlan | None = None, attempt: int = 0, budget_s: float = 0.0):
        # A hold has no motion to optimise: the optimiser only adds some (17 cm at the feet of a side plank).
        if pose.hold:
            return stable_seed(pose, plan)
        return finished(pose, v2_fit(pose, plan, attempt, budget_s))

    return StageSet(source, fit or stable_fit, physics, validate, render, select_mod.select, score=score, gpu=frozenset(), versions=versions,
                    target=target if fit is None else None, initialize=stable_seed if fit is None else None,
                    support=support, restart=restarted if fit is None else None,
                    generate=generated if motion == "physics" and fit is None else None, meta=lambda clip: source_meta(clock_of(clip), clip))
