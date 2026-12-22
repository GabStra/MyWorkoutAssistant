"""Pure source analysis: loaded reconstruction (+ optional source evidence) -> cleaned PoseTrack."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from ..contracts import PoseTrack
from .articulation import FitReport
from .clean import ONE_EURO, enforce_anatomy, repair_isolated_outliers, smooth_root_xz
from .contact import contact_masks, slice_masks
from .cycle import Cycle, propose_cycles, whole_clip_cycle
from .head import keep_head_plausible
from .load import RawClip
from .phase import source_phase_signal
from .projection import SourceEvidence
from .refine import refine_with_source_pose

REPAIRED_CONFIDENCE = 0.5


@dataclass(frozen=True)
class SourceResult:
    track: PoseTrack                  # cleaned joints (+ observed contact), full input extent
    raw: RawClip                      # untouched evidence (identity via raw.source_sha256)
    cycles: tuple[Cycle, ...]         # ranked repetition candidates on the cleaned joints
    repaired_joints: int
    fit: FitReport | None             # 2D-guided refinement outcome; None when no 2D evidence was given
    phase: np.ndarray | None          # source phase signal (metres) used for cycle ranking, if any


def clean_track(raw: PoseTrack) -> tuple[PoseTrack, int]:
    """Outlier repair -> root x/z smoothing. Pure function of ``raw``."""
    points, repaired = repair_isolated_outliers(raw.joints, raw.joint_names)
    points = smooth_root_xz(points, raw.joint_names, raw.times_s, **ONE_EURO)
    confidence = np.where(repaired, REPAIRED_CONFIDENCE, raw.confidence)
    return replace(raw, joints=points, confidence=confidence), int(repaired.sum())


def analyze(raw: RawClip, evidence: SourceEvidence | None = None, *, max_evaluations: int = 80,
            input_is_one_repetition: bool = False) -> SourceResult:
    """Clean, refine against 2D evidence when present, make anatomically consistent, rank cycles.

    ``input_is_one_repetition`` is an upstream authority (verified source cut): the whole clip is then the
    first cycle candidate, ahead of ranked sub-intervals.
    """
    evidence = evidence or SourceEvidence()
    track, repaired = clean_track(raw.track)
    fit = phase = None
    if evidence.pose is not None and evidence.camera is not None:
        track, fit = refine_with_source_pose(track, raw.source_time_s, evidence.pose, evidence.camera,
                                             raw.fps, max_evaluations=max_evaluations)
        phase = source_phase_signal(evidence.pose, evidence.camera, raw.source_time_s)
    head_ok = keep_head_plausible(track.joints, track.joint_names, track.times_s)
    track = replace(track, joints=enforce_anatomy(head_ok, track.joint_names))
    cycles = propose_cycles(track.joints, track.joint_names, raw.fps, phase=phase)
    if input_is_one_repetition:
        cycles = [whole_clip_cycle(track.joints, track.joint_names, raw.fps), *cycles]
    return with_contacts(SourceResult(track, raw, tuple(cycles), repaired, fit, phase), evidence)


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
    return PoseTrack(track.times_s[s] - track.times_s[cycle.start], track.joints[s], track.joint_names,
                     track.confidence[s], contact)
