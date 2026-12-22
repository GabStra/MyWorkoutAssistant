"""SMPL joints -> PoseTrack + source clock (pure). Forward kinematics runs at the edge."""
from __future__ import annotations

import numpy as np

from ..contracts import PoseTrack
from .backend import SMPL_JOINTS, SourceClock


def select_subject(results: dict) -> tuple[object, dict]:
    """The tracked subject with the most frames (multi-track stitching is not implemented)."""
    if not results:
        raise ValueError("reconstruction contains no subjects")
    return max(results.items(), key=lambda kv: len(kv[1].get("pose_world", ())))


def rotate_z(joints: np.ndarray, degrees: float) -> np.ndarray:
    """Rotate x/y about z, the legacy ``outputRotationDegrees`` convention."""
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    return joints @ np.array([[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]])


def clock_for_ids(frame_ids: np.ndarray, fps: float, frames: list[dict] | None) -> SourceClock:
    """Source clock of inference frame ids: a verified frame-clock receipt, else the uniform ``id / fps``."""
    if (frame_ids.ndim != 1 or len(frame_ids) < 2 or frame_ids[0] < 0
            or np.any(np.diff(frame_ids) <= 0) or not np.isfinite(fps) or fps <= 0):
        raise ValueError("invalid inference frame clock")
    if frames is None:
        return SourceClock(frame_ids.copy(), frame_ids / fps)
    if frame_ids[-1] >= len(frames):
        raise ValueError("inference frame outside parent clock")
    rows = [frames[i] for i in frame_ids]
    if any(row.get("outputFrameIndex", i) != i for i, row in zip(frame_ids, rows, strict=True)):
        raise ValueError("parent clock ordinal mismatch")
    parent = np.array([r["sourceFrameIndex"] for r in rows], dtype=int)
    seconds = np.array([r["sourceTimeSec"] for r in rows], dtype=float)
    if (parent[0] < 0 or np.any(np.diff(parent) < 0) or not np.isfinite(seconds).all()
            or np.any(np.diff(seconds) < 0) or np.any((np.diff(parent) == 0) != (np.diff(seconds) == 0))):
        raise ValueError("inconsistent parent frame clock")
    return SourceClock(parent, seconds)


def to_track(joints: np.ndarray, frame_ids, fps: float, *, rotation_deg: float = 0.0,
             clock_frames: list[dict] | None = None) -> tuple[PoseTrack, SourceClock]:
    """World SMPL-24 joints (T,24,3, +y up) at inference frame ``ids`` -> track on the inference clock."""
    ids = np.asarray(frame_ids, dtype=int)
    if fps <= 0 or joints.shape != (len(ids), len(SMPL_JOINTS), 3) or not np.isfinite(joints).all():
        raise ValueError("invalid reconstruction joints or frame rate")
    if rotation_deg:
        joints = rotate_z(joints, rotation_deg)
    track = PoseTrack(ids / fps, joints.astype(np.float64), SMPL_JOINTS, np.ones(joints.shape[:2]))
    return track, clock_for_ids(ids, fps, clock_frames)


def raw_document(track: PoseTrack, clock: SourceClock, fps: float, source: dict) -> dict:
    """The external ``motion.raw.json`` format (schemaVersion 1) read by the source stage."""
    frames = [{"timeSec": float(t), "sourceTimeSec": float(clock.time_s[i]),
               "sourceFrameIndex": int(clock.frame_index[i]), "inferenceFrameIndex": int(round(t * fps)),
               "joints": {n: track.joints[i, k].tolist() for k, n in enumerate(track.joint_names)}}
              for i, t in enumerate(track.times_s)]
    return {"schemaVersion": 1, "fps": fps, "jointNames": list(track.joint_names), "frames": frames,
            "source": {"coordinateSpace": "world", **source},
            "metadata": {"upstream": source["extractor"].lower(),
                         "reconstruction": {"coordinateSpace": "world", "sourceFps": fps,
                                            "frameIds": [int(round(t * fps)) for t in track.times_s]}}}
