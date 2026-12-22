"""Default ``--stages`` factory: adapts the real v2 stage packages to the driver's stage conventions.

Adapters only translate shapes (path -> track, report -> verdict); every calculation stays in its owner
package. Fit is pluggable (``fit=``): the default is ``exercise_motion_v2.fit``; ``legacy.retained_fit``
replays a retained legacy winner for parity runs. Cache identity: each stage's version is a hash of the
owner package's sources, so editing any v2 stage module invalidates exactly that stage and downstream.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Callable, Mapping

import numpy as np

from .. import physics as physics_pkg
from ..contracts import (Artifact, Candidate, DenseSamples, Evidence, Measure, PoseTrack, SourceClip,
                         SourceTargets, SupportPlan, Verdict)
from ..fit.arm_wrap import loop_motion_check
from ..source.heading import align_heading
from ..stages import StageRunner
from ..physics.ground import runs
from ..fit.gates import fit_gate_measures, hold_weights
from ..render.gates import measure_playback
from ..render.payload import build_payload, center_xz, validate_payload
from ..render.equipment import equipment_constraints
from ..fit.canonical import technique_target
from ..physics.placement import place_on_pads
from ..physics.native_foot import native_foot_payload
from ..rig_playback import fixed_rig
from ..render.rig_extras import frame_extras
from ..sampling import PLAYBACK_METHOD, dense_cursors, sample_playback
from ..source import Cycle, build_source, load_raw_clip, slice_track
from ..validate import select as select_mod, validate_artifact
from ..validate.technique import phase_metrics, technique_checks
from ..validate.policy import DENSE_SAMPLE_OFFSETS, DENSE_SUBDIVISIONS, SMPL_NAMES, SMPL_PARENTS
from .clips import source_paths
from .pipeline import StageSet

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
FitFn = Callable[..., Any]
EvidenceFn = Callable[[Artifact], Evidence | None]  # optional legacy-parity override of native evidence

# Physical gate -> physics check that measures it (limit travels with the check). Gates absent here have no producer yet.
PHYSICS_GATES = {"contacts": "floor_penetration_m", "bodySupport": "pad_penetration_m", "jointRange": "hinge_range"}


def package_version(*packages: str) -> str:
    """Hash of every source file in the named v2 packages plus contracts (stage cache version)."""
    h = hashlib.sha256()
    files = [PACKAGE_ROOT / "contracts.py"]
    if {"physics", "render", "validate"}.intersection(packages):
        files.extend([PACKAGE_ROOT / "sampling.py", PACKAGE_ROOT / "rig_playback.py", PACKAGE_ROOT / "implements.py"])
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


def bench_pads(points: np.ndarray, names) -> list:
    """Infer the bench from the pose; a pose that is not lying on a bench (physics says so explicitly) has none.
    Any other inference failure (unresolved footprint, shell miss) propagates: a bench exercise never loses its pads silently."""
    try:
        return physics_pkg.infer_bench(points, names)
    except ValueError as exc:
        if str(exc) != NO_BENCH:
            raise
        return []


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


def payload_of(clip: SourceClip, pose: PoseTrack, fit, report, meta: dict, cyclic: bool) -> dict:
    """The one exported payload (viewer/validation/export share it): source clock + rig extras attached."""
    points, names = fit.joints, pose.joint_names
    extras = {**meta.get("export_extras", {}), "fixedRig": fixed_rig(center_xz(points), names)}
    extras["nativeFootGeometry"] = native_foot_payload()
    if pose.observed_joints is not None:
        extras["canonicalExecution"] = {k: v for k, v in asdict(pose.execution).items() if v is not None}
    if clip.equipment:
        handles = report.grip.handles if report.grip else {}
        pads = bench_pads(pose.joints, names) if "BENCH" in clip.equipment else []
        extras["equipmentConstraints"] = equipment_constraints(
            points, names, equipment=clip.equipment, handles=handles, pads=pads, floor_y=report.floor_y)
    meta = {**meta, "export_extras": extras, "renderFloorY": report.floor_y, "physics": report,
            "frame_extras": frame_extras(np.asarray(fit.joints), tuple(pose.joint_names))}
    payload = build_payload(Candidate(clip, pose, fit, Verdict(()), 0.0, meta), loop=cyclic)
    problems = validate_payload(payload)
    if problems:
        raise ValueError(f"render payload invalid: {problems[:3]}")
    return payload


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
    return {"sourceVideoSha256": raw.parent_sha,
            "sourceTimesSec": np.asarray(raw.source_time_s[i0:i1], dtype=float),
            "sourceFrameIndices": raw.source_frame_index[i0:i1],
            "inferenceFrameIndices": raw.inference_frame_index[i0:i1],
            "sourceStartFrame": int(raw.source_frame_index[i0])}


def build_stages(inputs: Mapping[str, str], *, fit: FitFn | None = None, evidence: EvidenceFn | None = None,
                 cyclic: bool = True, cache: StageRunner | None = None) -> StageSet:
    """``inputs`` maps SourceClip.video_sha (sha256 of the raw reconstruction bytes) -> its path."""
    sources: dict[tuple, Any] = {}

    def result_of(clip: SourceClip):
        paths = source_paths(clip, inputs)
        if paths not in sources:
            sources[paths] = build_source(*paths, cache=cache) if cache else build_source(*paths)
        return sources[paths]

    def clock_of(clip: SourceClip):
        return load_raw_clip(inputs[clip.video_sha])  # cheap: no cleaning, so warm runs skip the source stage

    def source(clip: SourceClip) -> PoseTrack:
        track = result_of(clip).track
        i0, i1 = window_frames(clip, len(track.times_s), clip.fps)
        window = track if (i0, i1) == (0, len(track.times_s)) else slice_track(track, Cycle(i0, i1, 0.0, 0.0))
        aligned = align_heading(window) if fit is None else window
        return replace(aligned, equipment=clip.equipment, acting_side=clip.acting_side)

    def target(pose, clip):
        return technique_target(pose, clip.execution)

    def pads_for(pose):
        return physics_pkg.infer_bench(pose.joints, pose.joint_names) if "BENCH" in pose.equipment else []

    def support(pose: PoseTrack) -> SupportPlan:
        return physics_pkg.evaluate(pose.joints, pose.joint_names, fps_of(pose), times_s=pose.times_s,
                                    pads=pads_for(pose), observed_contact=pose.observed_contact, loop=cyclic, dense=False).plan

    def initialize(pose: PoseTrack, plan: SupportPlan):
        from ..fit.initialization import initialize_joints
        from ..fit.solver import evaluate_seed
        if not any(chain.active.any() for chain in plan.chains):
            return None
        names, fps = pose.joint_names, fps_of(pose)
        pads = pads_for(pose)
        if pose.execution.legs == "mirrored":
            # Couple supports only in the projection. Validation keeps both observed masks.
            active = np.logical_or.reduce([chain.active for chain in plan.chains])
            plan = replace(plan, chains=tuple(replace(chain, active=active) for chain in plan.chains))

        def place(points):
            return place_on_pads(points, names, pads, plan, fps=fps)

        def ground(points):
            return physics_pkg.ground_legs(points, names, plan, fps=fps)

        grounded = initialize_joints(pose, place, ground, fps=fps, cyclic=cyclic)
        return evaluate_seed(pose, grounded, support_from(plan))

    def physics(pose: PoseTrack, fit_result):
        sides = ()
        if "DUMBBELLS" in pose.equipment:
            sides = ("left", "right")
        elif "DUMBBELL" in pose.equipment:
            if pose.acting_side not in ("left", "right"):
                raise ValueError("a single dumbbell requires acting_side left or right")
            sides = (pose.acting_side,)
        return physics_pkg.evaluate(fit_result.joints, pose.joint_names, fps_of(pose), times_s=pose.times_s,
                                    pads=pads_for(pose), observed_contact=pose.observed_contact,
                                    reference=pose.joints, loop=cyclic, dumbbell_sides=sides)

    def assess(pose, fit_result, report, playback, endpoints):
        art = to_artifact(pose, fit_result, cyclic, report.floor_y)
        targets = SourceTargets(pose.joints, hold_weights(pose.joints, art.names, art.fps))
        ev = evidence(art) if evidence else native_evidence(
            art, report, fit_gate_measures(pose, fit_result, pose.joints) + playback)
        verdict = validate_artifact(art, ev, targets=targets, seam=endpoints)
        loop_checks = (loop_motion_check(art.joints, art.names, art.reference, art.fps),) if cyclic else ()
        return Verdict(verdict.checks + report.checks + loop_checks, verdict.known_gaps + report.known_gaps)

    def validate(pose: PoseTrack, fit_result, report, clip: SourceClip, meta: dict) -> Verdict:
        """Judge against the immutable pre-fit technique reference and original contact clock."""
        payload = payload_of(clip, pose, fit_result, report, meta, cyclic)
        playback, diagnostics = measure_playback(payload, PLAYBACK_METHOD)
        v = assess(pose, fit_result, report, playback, diagnostics["endpoints"])
        names, policy = pose.joint_names, pose.execution
        technique = technique_checks(fit_result.joints, names, policy)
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
        return Verdict(v.checks + technique, v.known_gaps, review)

    def render(cand: Candidate) -> dict:
        return payload_of(cand.clip, cand.pose, cand.fit, cand.meta["physics"], cand.meta, cyclic)

    def score(verdict: Verdict) -> float:
        """Only accepted candidates reach scoring. Unmeasured components retain legacy defaults."""
        passed = sum(k.passed for k in verdict.checks) / max(1, len(verdict.checks))
        fidelity = verdict.diagnostics.get("sourceExcursionFidelity")
        components = select_mod.score_components(1.0, phase_complete=cyclic, source_fidelity=fidelity,
                                                  readability=None, kinematic=passed)
        return select_mod.selection_score(components, verdict.known_gaps)

    versions = {n: package_version(n) for n in ("source", "physics", "validate", "render", "fit")}
    versions["validate"] = package_version("validate", "render", "fit", "physics")
    versions["render"] = package_version("render", "physics")
    versions["initialize"] = package_version("fit", "physics")
    versions["target"] = versions["fit"]
    versions["source"] += "-aligned" if fit is None else "-replay"
    for name in ("initialize", "physics", "validate", "render"):
        versions[name] += "-loop" if cyclic else "-open"
    versions.update(select=versions["validate"], support=versions["physics"])
    return StageSet(source, fit or v2_fit, physics, validate, render, select_mod.select, score=score, gpu=frozenset(), versions=versions,
                    target=target if fit is None else None, initialize=initialize if fit is None else None,
                    support=support, meta=lambda clip: source_meta(clock_of(clip), clip))
