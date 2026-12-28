"""SMPL joints -> PoseTrack + source clock (pure). Forward kinematics runs at the edge."""
from __future__ import annotations

import re

import numpy as np
from scipy.spatial.transform import Rotation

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


def camera_registration(payload: dict, rotation_deg: float = 0.) -> dict | None:
    """Fixed orientation from all paired model roots before cropping. Root translations are not extrinsics."""
    if "camera_global_orient" not in payload:
        return None
    pose = np.asarray(payload["pose_world"], float)
    camera = np.asarray(payload["camera_global_orient"], float)
    if (pose.ndim != 2 or pose.shape[1] < 3 or len(pose) < 2 or camera.shape != (len(pose), 3)
            or not np.isfinite(camera).all() or not np.isfinite(pose[:, :3]).all()):
        raise ValueError("invalid paired world and camera roots")
    world = Rotation.from_rotvec(pose[:, :3]).as_matrix()
    rotations = Rotation.from_matrix(Rotation.from_rotvec(camera).as_matrix() @ world.transpose(0, 2, 1))
    fitted = rotations.mean()
    residual = (fitted.inv() * rotations).magnitude()
    matrix = fitted.as_matrix()
    if rotation_deg:
        # Output joints were rotated in world space. Undo that change of basis before projecting.
        matrix = matrix @ rotate_z(np.eye(3), rotation_deg)
    return {"rotationWorldToCamera": matrix.tolist(), "policy": "paired_reconstruction_roots_fixed_camera_fit",
            "p95AngularResidualDegrees": float(np.degrees(np.percentile(residual, 95)))}


def relevel(joints: np.ndarray, payload: dict, up_camera: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """World joints (T,24,3) with down taken from a fixed camera's picture, and its rotation world to camera.

    One camera that does not move has one rotation, so each frame's body is turned as that frame's camera-space
    root sees it (GVHMR's world wobbles with the pose); the root's path keeps one rigid rotation. Heading is kept.
    """
    camera = Rotation.from_rotvec(np.asarray(payload["camera_global_orient"], float))
    frames = camera * Rotation.from_rotvec(np.asarray(payload["pose_world"], float)[:, :3]).inv()
    mean = frames.mean()
    level = Rotation.align_vectors([[0.0, 1.0, 0.0]], [mean.inv().apply(up_camera)])[0]
    turns = (level * mean.inv() * frames).as_matrix()
    root = joints[:, :1]
    moved = level.apply(root[:, 0] - root[0, 0]) + root[0, 0]
    return moved[:, None] + (joints - root) @ turns.transpose(0, 2, 1), (mean * level.inv()).as_matrix()


def clock_identity(video_sha: str, fps: float, source: dict | None, selected: dict | None) -> dict:
    """Bind the model input and optional selected segment to the same parent before inference."""
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError("invalid inference frame rate")
    if source is None:
        if selected is not None:
            raise ValueError("selected clock requires an inference clock")
        return {"sourceVideoSha256": video_sha, "outputVideoSha256": video_sha}
    parent = source.get("sourceVideoSha256")
    if (not re.fullmatch("[0-9a-f]{64}", parent or "") or source.get("outputVideoSha256") != video_sha
            or source.get("outputFps", fps) != fps):
        raise ValueError("inference clock video or frame rate mismatch")
    identity = {"sourceVideoSha256": parent, "outputVideoSha256": video_sha}
    for receipt in (source, selected):
        if receipt is None:
            continue
        rows = receipt.get("frames")
        if (not isinstance(rows, list) or receipt.get("outputFrameCount", len(rows)) != len(rows)
                or any(row.get("outputFrameIndex") != i or type(row.get("sourceFrameIndex")) is not int
                       for i, row in enumerate(rows))):
            raise ValueError("invalid output clock coverage")
        clock_for_ids(np.arange(len(rows)), fps, rows)
    if selected is not None:
        if (selected.get("sourceVideoSha256") != parent
                or not re.fullmatch("[0-9a-f]{64}", selected.get("outputVideoSha256") or "")):
            raise ValueError("selected clock video mismatch")
        identity["selectedVideoSha256"] = selected["outputVideoSha256"]
    return identity


def selected_slice(clock: SourceClock, selected: dict) -> slice:
    """Require the exact ordered parent exposures. Retain every inference copy of a repeated exposure."""
    rows = selected["frames"]
    start = int(np.searchsorted(clock.frame_index, rows[0]["sourceFrameIndex"]))
    stop = int(np.searchsorted(clock.frame_index, rows[-1]["sourceFrameIndex"], side="right"))
    expected = [(r["sourceFrameIndex"], r["sourceTimeSec"]) for r in rows]
    actual = zip(clock.frame_index[start:stop], clock.time_s[start:stop], strict=True)
    if list(dict.fromkeys(actual)) != list(dict.fromkeys(expected)) or stop - start < 2:
        raise ValueError("inference clock does not cover selected parent exposures exactly")
    return slice(start, stop)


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


def raw_document(track: PoseTrack, clock: SourceClock, fps: float, source: dict, *,
                 inference_ids: np.ndarray | None = None) -> dict:
    """The external ``motion.raw.json`` format (schemaVersion 1) read by the source stage."""
    ids = np.rint(track.times_s * fps).astype(int) if inference_ids is None else inference_ids
    frames = [{"timeSec": float(t), "sourceTimeSec": float(clock.time_s[i]),
               "sourceFrameIndex": int(clock.frame_index[i]), "inferenceFrameIndex": int(ids[i]),
               "joints": {n: track.joints[i, k].tolist() for k, n in enumerate(track.joint_names)}}
              for i, t in enumerate(track.times_s)]
    return {"schemaVersion": 1, "fps": fps, "jointNames": list(track.joint_names), "frames": frames,
            "source": {"coordinateSpace": "world", **source},
            "metadata": {"upstream": source["extractor"].lower(),
                         "reconstruction": {"coordinateSpace": "world", "sourceFps": fps,
                                            "frameIds": ids.tolist()}}}
