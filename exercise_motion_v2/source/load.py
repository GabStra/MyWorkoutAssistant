"""Load a retained GVHMR-world reconstruction (motion.raw.json) into a validated ``RawClip``."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..contracts import PoseTrack


@dataclass(frozen=True)
class RawClip:
    """Reconstruction as loaded: joints (T,J,3) in a +y-up world plus source-clock provenance."""
    track: PoseTrack
    fps: float
    source_frame_index: np.ndarray  # (T,) parent-video frame ordinals
    source_time_s: np.ndarray       # (T,) parent-video seconds
    source_sha256: str              # byte hash of the loaded file: identity of the evidence
    coordinate_space: str
    inference_frame_index: np.ndarray
    parent_sha: str | None = None
    camera_rotation: np.ndarray | None = None
    selected_sha: str | None = None
    static_joints: dict | None = None
    spine_unavailable: str | None = None  # why the reconstruction kept the GVHMR spine


class SourceError(ValueError):
    """Raised when a reconstruction violates a source invariant (never silently repaired)."""


def load_raw_clip(path: str | Path, *, dt_tolerance: float = 0.02) -> RawClip:
    data = Path(path).read_bytes()
    doc = json.loads(data)
    frames, names = doc.get("frames") or [], tuple(doc.get("jointNames") or ())
    if len(frames) < 2 or not names:
        raise SourceError("reconstruction needs >=2 frames and joint names")
    space = (doc.get("source") or {}).get("coordinateSpace", "")
    if space != "world":
        raise SourceError(f"coordinateSpace must be 'world' (gravity-aligned, +y up), got {space!r}")
    try:
        joints = np.asarray([[f["joints"][n] for n in names] for f in frames], dtype=float)
        times = np.asarray([f["timeSec"] for f in frames], dtype=float)
    except (KeyError, TypeError) as exc:
        raise SourceError(f"frame missing joint or timeSec: {exc!r}") from exc
    if joints.shape[1:] != (len(names), 3) or not np.isfinite(joints).all() or not np.isfinite(times).all():
        raise SourceError("non-finite or mis-shaped joint data")
    dt = np.diff(times)
    if not np.all(dt > 0):
        raise SourceError("frame times must strictly increase")
    fps = float(doc.get("fps") or 1.0 / np.median(dt))
    if np.max(np.abs(dt * fps - 1.0)) > dt_tolerance * fps:
        raise SourceError(f"non-uniform sampling at {fps} fps (max dt error {np.max(np.abs(dt - 1 / fps)):.4f}s)")
    times = times - times[0]
    reconstruction = doc.get("metadata", {}).get("reconstruction", {})
    track = PoseTrack(times, joints, names, np.ones(joints.shape[:2]), gravity_measured=(
        reconstruction.get("cameraRegistration", {}).get("policy") == "upright_image_edges"))
    rotation = reconstruction.get("cameraRegistration", {}).get("rotationWorldToCamera")
    clock = reconstruction.get("sourceFrameClock", {})
    return RawClip(track, fps,
                   np.asarray([f.get("sourceFrameIndex", i) for i, f in enumerate(frames)], dtype=int),
                   np.asarray([f.get("sourceTimeSec", t) for f, t in zip(frames, times)], dtype=float),
                   hashlib.sha256(data).hexdigest(), space,
                   np.asarray([f.get("inferenceFrameIndex", i) for i, f in enumerate(frames)], dtype=int),
                   clock.get("sourceVideoSha256"),
                   None if rotation is None else np.asarray(rotation, float), clock.get("selectedVideoSha256"),
                   reconstruction.get("staticJoints"),
                   reconstruction.get("spineCurve", {}).get("unavailable"))
