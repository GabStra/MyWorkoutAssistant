"""Default ``--stages`` factory: adapts the real v2 stage packages to the driver's stage conventions.

Adapters only translate shapes (path -> track, report -> verdict); every calculation stays in its owner
package. Fit is pluggable (``fit=``): the default is ``exercise_motion_v2.fit``; ``legacy.retained_fit``
replays a retained legacy winner for parity runs. Cache identity: each stage's version is a hash of the
owner package's sources, so editing any v2 stage module invalidates exactly that stage and downstream.
"""
from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path
from typing import Any, Callable, Mapping

import numpy as np

from .. import physics as physics_pkg
from ..contracts import (Artifact, Candidate, DenseSamples, Evidence, Measure, PoseTrack, SourceClip,
                         SourceTargets, SupportPlan, Verdict)
from ..fit.gates import fit_gate_measures, hold_weights
from ..render.gates import measure_playback
from ..render.payload import build_payload, validate_payload
from ..render.rig_extras import frame_extras
from ..render.sampler import sample_many
from ..source import Cycle, build_source, load_raw_clip, slice_track
from ..validate import select as select_mod, validate_artifact
from ..validate.policy import DENSE_SAMPLE_OFFSETS, DENSE_SUBDIVISIONS, SMPL_NAMES, SMPL_PARENTS
from .pipeline import StageSet

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
FitFn = Callable[..., Any]
EvidenceFn = Callable[[Artifact], Evidence | None]  # optional legacy-parity override of native evidence

# Physical gate -> physics check that measures it (limit travels with the check). Gates absent here have no producer yet.
VIEWER_METHOD = "catmull"  # the viewer's rig Hermite; dense joints and playback gates must use the same sampler
PHYSICS_GATES = {"contacts": "floor_penetration_m", "bodySupport": "pad_penetration_m", "jointRange": "hinge_range"}


def package_version(*packages: str) -> str:
    """Hash of every source file in the named v2 packages plus contracts (stage cache version)."""
    h = hashlib.sha256()
    files = [PACKAGE_ROOT / "contracts.py"] + [f for p in packages for f in sorted((PACKAGE_ROOT / p).rglob("*.py"))]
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
    no scalar height; they stay physics-measured). Clearance is the median joint height over its sole."""
    from ..fit import Support
    if plan is None:
        return None
    surfaces = {"floor": plan.floor_y}
    clearance = {j: float(np.median(h)) for j, h in plan.joint_height_above_sole_m.items()}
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
    meta = {**meta, "renderFloorY": report.floor_y, "physics": report,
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
    """Joints from the production sampler (catmull = the viewer's rig Hermite) on the 16-subdivision grid;
    margin families come from physics (contact, shoe, support, equipment, supportAlignment, pads)."""
    span = len(art.joints) if art.cyclic else len(art.joints) - 1
    out = []
    for offset in DENSE_SAMPLE_OFFSETS:
        cursors = (np.arange(span * DENSE_SUBDIVISIONS) + offset) / DENSE_SUBDIVISIONS
        if not art.cyclic:
            cursors = np.append(cursors, len(art.joints) - 1.0)
        out.append(DenseSamples(offset, DENSE_SUBDIVISIONS, art.cyclic,
                                sample_many(art.joints, cursors, art.cyclic, VIEWER_METHOD),
                                report.margins.get(offset, {})))
    return tuple(out)


def native_evidence(art: Artifact, report, extra: tuple[Measure, ...] = ()) -> Evidence:
    return Evidence(art.digest, gate_measures(report, extra), dense_samples(art, report), None)


def source_meta(raw, clip: SourceClip) -> dict:
    """Source clock of the sliced window: parent-video frame ordinals and seconds (never reconstructed)."""
    i0, i1 = window_frames(clip, len(raw.track.times_s), clip.fps)
    return {"sourceTimesSec": np.asarray(raw.source_time_s[i0:i1], dtype=float),
            "sourceStartFrame": int(raw.source_frame_index[i0])}


def build_stages(inputs: Mapping[str, str], *, fit: FitFn | None = None, evidence: EvidenceFn | None = None,
                 cyclic: bool = True) -> StageSet:
    """``inputs`` maps SourceClip.video_sha (sha256 of the raw reconstruction bytes) -> its path."""
    sources: dict[str, Any] = {}

    def result_of(clip: SourceClip):
        if clip.video_sha not in sources:
            sources[clip.video_sha] = build_source(inputs[clip.video_sha])
        return sources[clip.video_sha]

    def clock_of(clip: SourceClip):
        return load_raw_clip(inputs[clip.video_sha])  # cheap: no cleaning, so warm runs skip the source stage

    def source(clip: SourceClip) -> PoseTrack:
        track = result_of(clip).track
        i0, i1 = window_frames(clip, len(track.times_s), clip.fps)
        return track if (i0, i1) == (0, len(track.times_s)) else slice_track(track, Cycle(i0, i1, 0.0, 0.0))

    def support(pose: PoseTrack) -> SupportPlan:
        return physics_pkg.evaluate(pose.joints, pose.joint_names, fps_of(pose), times_s=pose.times_s,
                                    pads=bench_pads(pose.joints, pose.joint_names), observed_contact=pose.observed_contact, loop=cyclic, dense=False).plan

    def physics(pose: PoseTrack, fit_result):
        return physics_pkg.evaluate(fit_result.joints, pose.joint_names, fps_of(pose), times_s=pose.times_s,
                                    pads=bench_pads(fit_result.joints, pose.joint_names), observed_contact=pose.observed_contact,
                                    reference=pose.joints, loop=cyclic)

    def validate(pose: PoseTrack, fit_result, report, clip: SourceClip, meta: dict) -> Verdict:
        """Targets are the source-cleaned joints: a documented stand-in until the source stage emits a
        separate fit target (so trajectoryFit/rootTravel measure fidelity to the cleaned source)."""
        art = to_artifact(pose, fit_result, cyclic, report.floor_y)
        playback, diagnostics = measure_playback(payload_of(clip, pose, fit_result, report, meta, cyclic), VIEWER_METHOD)
        targets = SourceTargets(pose.joints, hold_weights(pose.joints, art.names, art.fps))
        ev = evidence(art) if evidence else native_evidence(
            art, report, fit_gate_measures(pose, fit_result, pose.joints) + playback)
        v = validate_artifact(art, ev, targets=targets, seam=diagnostics["endpoints"])
        return Verdict(v.checks + report.checks, v.known_gaps + report.known_gaps)

    def render(cand: Candidate) -> dict:
        return payload_of(cand.clip, cand.pose, cand.fit, cand.meta["physics"], cand.meta, cyclic)

    def select(cands: list[Candidate]) -> Candidate:
        """Score = legacy weighted formula; unmeasured components take legacy defaults (1.0)."""
        scored = []
        for c in cands:
            passed = sum(k.passed for k in c.verdict.checks) / max(1, len(c.verdict.checks))
            comps = select_mod.score_components(1.0, phase_complete=cyclic, source_fidelity=None,
                                                readability=None, kinematic=passed)
            scored.append(dataclasses.replace(c, score=select_mod.selection_score(comps, c.verdict.known_gaps)))
        return select_mod.select(scored)

    versions = {n: package_version(n) for n in ("source", "physics", "validate", "render", "fit")}
    versions.update(select=versions["validate"], support=versions["physics"])
    return StageSet(source, fit or v2_fit, physics, validate, render, select, gpu=frozenset(), versions=versions,
                    support=support, meta=lambda clip: source_meta(clock_of(clip), clip))
