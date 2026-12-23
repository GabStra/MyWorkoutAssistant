"""Source analysis and reconstruction: retained reconstruction + source evidence -> cleaned PoseTrack + cycles."""
from .repetition import alternating_spans, measured_complete, MARGIN_S, MAX_UNMEASURED_S, longest_shot, mirrored_parts, repetition_span, repetition_spans, shots
from .articulation import FitReport
from .build import SourceResult, analyze, clean_track, slice_track
from .cycle import Cycle, closest_repetition, covering_cycles, matched_repetition, propose_alternating_cycles, propose_cycles, whole_clip_cycle
from .edge import build_source
from .inferred_side import find_clean_side, inferred_clock, mirrored_loop
from .evidence import load_evidence
from .load import RawClip, SourceError, load_raw_clip
from .projection import Camera, ContactSpan, Pose2D, SourceEvidence

__all__ = ["find_clean_side", "inferred_clock", "mirrored_loop", "measured_complete", "Camera", "ContactSpan", "Cycle", "FitReport", "Pose2D", "RawClip", "SourceError",
           "SourceEvidence", "SourceResult", "analyze", "build_source", "covering_cycles", "clean_track", "load_evidence",
           "load_raw_clip", "propose_alternating_cycles", "propose_cycles", "slice_track", "whole_clip_cycle", "longest_shot", "shots"]
