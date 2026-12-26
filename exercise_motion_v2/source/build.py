"""Pure source analysis: loaded reconstruction (+ optional source evidence) -> cleaned PoseTrack."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from ..contracts import PoseTrack
from .articulation import FitReport
from .bend_repair import repair_bend_bursts
from .clean import ONE_EURO, enforce_anatomy, repair_isolated_outliers, smooth_root_xz
from .contact import contact_masks, slice_masks
from .cycle import Cycle, propose_cycles, whole_clip_cycle
from .faults import (head_implausibility, hinge_jerk, implausible_turnout, leg_asymmetry,
                     skeleton_inconsistency, spine_kink)
from .foot_mirror import repair_mirrored_feet
from .. import guard  # a module import: guard reads this package, so its names are not there yet
from ..leg_symmetry import mirror_legs_seen_alike
from .head import keep_head_plausible
from .load import RawClip
from .phase import source_phase_signal
from .projection import SourceEvidence, mirrored_name
from .refine import match_visible_extension, refine_with_source_pose, unseen_bend
from .registration import assign_sides
from .repair_record import Repair
from .spine_fold import repair_spine_fold
from .stepping import steps_of

REPAIRED_CONFIDENCE = 0.5


@dataclass(frozen=True)
class SourceResult:
    track: PoseTrack                  # cleaned joints (+ observed contact), full input extent
    raw: RawClip                      # untouched evidence (identity via raw.source_sha256)
    cycles: tuple[Cycle, ...]         # ranked repetition candidates on the cleaned joints
    repaired_joints: int
    fit: FitReport | None             # 2D-guided refinement outcome; None when no 2D evidence was given
    phase: np.ndarray | None          # source phase signal (metres) used for cycle ranking, if any
    repairs: tuple[Repair, ...] = ()  # source repair decisions, applied or not


def clean_track(raw: PoseTrack) -> tuple[PoseTrack, int]:
    """Outlier repair -> root x/z smoothing. Pure function of ``raw``."""
    points, repaired = repair_isolated_outliers(raw.joints, raw.joint_names)
    points = smooth_root_xz(points, raw.joint_names, raw.times_s, **ONE_EURO)
    confidence = np.where(repaired, REPAIRED_CONFIDENCE, raw.confidence)
    return replace(raw, joints=points, confidence=confidence), int(repaired.sum())


def analyze(raw: RawClip, evidence: SourceEvidence | None = None, *, max_evaluations: int = 300,
            input_is_one_repetition: bool = False, visible_extension: bool = True) -> SourceResult:
    """Clean, refine against 2D evidence when present, make anatomically consistent, rank cycles.

    ``input_is_one_repetition`` is an upstream authority (verified source cut): the whole clip is then the
    first cycle candidate, ahead of ranked sub-intervals.
    """
    evidence = evidence or SourceEvidence()
    cleaned, repaired = clean_track(raw.track)
    seeing = evidence.pose is not None and evidence.camera is not None
    if seeing:
        # Every later step reads the detector through the same left/right labelling.
        evidence = replace(evidence, pose=assign_sides(replace(raw, track=cleaned), evidence.pose, evidence.camera))
    names = raw.track.joint_names
    judge = guard.Judge(raw.track, raw.source_time_s, raw.fps, evidence.pose, evidence.camera, evidence.contacts)
    repairs: list[Repair] = []

    def guarded(step, before, after, fault, records=()):
        """``after``, recording what the step decided and what the guard found it made worse."""
        joints, verdict = judge.judge(step, before, after, fault)
        repairs.extend(records)
        if verdict is not None:
            repairs.append(verdict)
        return joints

    moving = [names.index(n) for n in guard.MOVING_JOINTS if n in names]
    joints = guarded("clean", raw.track.joints, cleaned.joints, lambda p: guard.jerk_m(p, moving))
    if joints is raw.track.joints:
        cleaned, repaired = raw.track, 0
    track = replace(cleaned, joints=joints)
    fit = phase = None
    if seeing:
        refined, fit = refine_with_source_pose(track, raw.source_time_s, evidence.pose, evidence.camera,
                                               raw.fps, contacts=evidence.contacts,
                                               max_evaluations=max_evaluations)
        joints = guarded("refine", track.joints, refined.joints,
                         lambda p: np.mean(list(judge.image(p).values()) or [0.0]))
        if fit.applied and joints is track.joints:
            fit = replace(fit, applied=False)
        track = replace(track, joints=joints)
        phase = source_phase_signal(evidence.pose, evidence.camera, raw.source_time_s)
    joints = guarded("head", track.joints, keep_head_plausible(track.joints, names, track.times_s),
                     lambda p: head_implausibility(p, names, track.times_s))
    joints = guarded("anatomy", joints, enforce_anatomy(joints, names), lambda p: skeleton_inconsistency(p, names))
    unbent, bends = repair_bend_bursts(joints, names, track.times_s)
    joints = guarded("bends", joints, unbent, lambda p: hinge_jerk(p, names),
                     [Repair("bend_flip", b.joint, b.deviation_deg, 0.0 if b.applied else b.deviation_deg,
                             b.applied, b.reason) for b in bends])
    track = replace(track, joints=joints)
    if visible_extension and seeing:
        opened = match_visible_extension(track, raw.source_time_s, evidence.pose, evidence.camera, raw.fps)
        joints = guarded("extension", joints, opened.joints,
                         lambda p: unseen_bend(p, names, raw.source_time_s, evidence.pose, evidence.camera))
    unfolded, records = repair_spine_fold(joints, names)
    joints = guarded("spine", joints, unfolded, lambda p: spine_kink(p, names), records)
    masks = contact_masks(evidence.contacts, names, len(track.times_s))
    if evidence.camera is not None:
        turned, records = repair_mirrored_feet(joints, names, evidence.camera.matrix[2], masks)
        joints = guarded("feet", joints, turned, lambda p: implausible_turnout(p, names), records)
    if seeing:
        alike, records = mirror_legs_seen_alike(joints, names, raw.source_time_s, evidence.pose, evidence.camera)
        joints = guarded("legs", joints, alike, lambda p: leg_asymmetry(p, names), records)
    repairs = tuple(repairs)
    track = replace(track, joints=joints)
    cycles = propose_cycles(track.joints, track.joint_names, raw.fps, phase=phase)
    if input_is_one_repetition:
        cycles = [whole_clip_cycle(track.joints, track.joint_names, raw.fps), *cycles]
    return with_contacts(SourceResult(track, raw, tuple(cycles), repaired, fit, phase, repairs), evidence)


def with_contacts(result: SourceResult, evidence: SourceEvidence) -> SourceResult:
    """Bind the current observation masks after contact-independent refinement."""
    track = result.track
    masks = contact_masks(evidence.contacts, track.joint_names, len(track.times_s))
    for joint in evidence.covered_feet:
        if joint not in track.joint_names:
            raise ValueError(f"missing observed joint {joint}")
        masks.setdefault(joint, np.zeros(len(track.times_s), dtype=bool))
    stepping = []
    pose, camera = evidence.pose, evidence.camera
    steps = None if pose is None or camera is None else steps_of(pose.times_s, pose.joints, pose.names)
    if steps is not None:  # a foot seen stepping is down exactly while it stands, whatever else was concluded
        for k, side in enumerate(("left", "right")):
            joint = mirrored_name(f"{side}_foot", camera.swap_bilateral)
            if steps.planted[:, k].all() or joint not in track.joint_names:
                continue
            masks[joint] = np.interp(result.raw.source_time_s, pose.times_s, steps.planted[:, k]) > .5
            stepping.append(joint)
    return replace(result, track=replace(track, observed_contact=masks or None, stepping=tuple(sorted(stepping))))


def slice_track(track: PoseTrack, cycle: Cycle) -> PoseTrack:
    """The cycle's frames, re-zeroed in time, with contact masks cut to the same frames."""
    s = slice(cycle.start, cycle.stop)
    contact = slice_masks(track.observed_contact, cycle.start, cycle.stop) if track.observed_contact else None
    stepping = tuple(joint for joint in track.stepping if contact and not contact[joint].all())
    return replace(track, times_s=track.times_s[s] - track.times_s[cycle.start], joints=track.joints[s],
                   stepping=stepping,
                   confidence=track.confidence[s], observed_contact=contact,
                   observed_joints=None if track.observed_joints is None else track.observed_joints[s])
