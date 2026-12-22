"""Source analysis and reconstruction: retained reconstruction + source evidence -> cleaned PoseTrack + cycles."""
from .repetition import MARGIN_S, repetition_span, repetition_spans
from .articulation import FitReport
from .build import SourceResult, analyze, clean_track, slice_track
from .cycle import Cycle, covering_cycles, propose_alternating_cycles, propose_cycles, whole_clip_cycle
from .edge import build_source
from .evidence import load_evidence
from .load import RawClip, SourceError, load_raw_clip
from .projection import Camera, ContactSpan, Pose2D, SourceEvidence

__all__ = ["Camera", "ContactSpan", "Cycle", "FitReport", "Pose2D", "RawClip", "SourceError",
           "SourceEvidence", "SourceResult", "analyze", "build_source", "covering_cycles", "clean_track", "load_evidence",
           "load_raw_clip", "propose_alternating_cycles", "propose_cycles", "slice_track", "whole_clip_cycle"]
