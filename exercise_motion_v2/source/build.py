"""Pure source analysis: loaded reconstruction (+ optional source evidence) -> cleaned PoseTrack."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from ..contracts import PoseTrack
from .articulation import FitReport
from .bend_repair import repair_bend_bursts
from .repair_record import Repair
from .clean import ONE_EURO, enforce_anatomy, repair_isolated_outliers, smooth_root_xz
from .contact import contact_masks, slice_masks
from .cycle import Cycle, propose_cycles, whole_clip_cycle
from .foot_mirror import repair_mirrored_feet
from ..leg_symmetry import mirror_legs_seen_alike
from .head import keep_head_plausible
from .load import RawClip
from .phase import source_phase_signal
from .projection import SourceEvidence
from .refine import match_visible_extension, refine_with_source_pose
from .registration import assign_sides
from .repair_record import Repair
from .spine_fold import repair_spine_fold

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
    track, repaired = clean_track(raw.track)
    fit = phase = None
    if evidence.pose is not None and evidence.camera is not None:
        # Every later step reads the detector through the same left/right labelling.
        evidence = replace(evidence, pose=assign_sides(replace(raw, track=track), evidence.pose, evidence.camera))
        track, fit = refine_with_source_pose(track, raw.source_time_s, evidence.pose, evidence.camera,
                                             raw.fps, max_evaluations=max_evaluations)
        phase = source_phase_signal(evidence.pose, evidence.camera, raw.source_time_s)
    head_ok = keep_head_plausible(track.joints, track.joint_names, track.times_s)
    track = replace(track, joints=enforce_anatomy(head_ok, track.joint_names))
    unbent, bends = repair_bend_bursts(track.joints, track.joint_names, track.times_s)
    track = replace(track, joints=unbent)
    if visible_extension and evidence.pose is not None and evidence.camera is not None:
        track = match_visible_extension(track, raw.source_time_s, evidence.pose, evidence.camera, raw.fps)
    joints, repairs = repair_spine_fold(track.joints, track.joint_names)
    masks = contact_masks(evidence.contacts, track.joint_names, len(track.times_s))
    if evidence.camera is not None:
        joints, feet = repair_mirrored_feet(joints, track.joint_names, evidence.camera.matrix[2], masks)
        repairs += feet
    if evidence.pose is not None and evidence.camera is not None:
        joints, legs = mirror_legs_seen_alike(joints, track.joint_names, raw.source_time_s, evidence.pose,
                                              evidence.camera)
        repairs += legs
    repairs = tuple(Repair("bend_flip", b.joint, b.deviation_deg, 0.0 if b.applied else b.deviation_deg,
                           b.applied, b.reason) for b in bends) + tuple(repairs)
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
    return replace(result, track=replace(track, observed_contact=masks or None))


def slice_track(track: PoseTrack, cycle: Cycle) -> PoseTrack:
    """The cycle's frames, re-zeroed in time, with contact masks cut to the same frames."""
    s = slice(cycle.start, cycle.stop)
    contact = slice_masks(track.observed_contact, cycle.start, cycle.stop) if track.observed_contact else None
    return replace(track, times_s=track.times_s[s] - track.times_s[cycle.start], joints=track.joints[s],
                   confidence=track.confidence[s], observed_contact=contact,
                   observed_joints=None if track.observed_joints is None else track.observed_joints[s])
