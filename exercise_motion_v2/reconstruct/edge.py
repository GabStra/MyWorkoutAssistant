"""The only I/O module: model adapters, retained-result loading, SMPL forward kinematics, file writing."""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

import numpy as np

from ..contracts import PoseTrack, digest
from ..resources import is_out_of_memory
from .backend import Backend, SMPL_JOINTS, SourceClock, reconstruction_key
from . import depth, verticals
from .convert import (camera_registration, clock_for_ids, clock_identity, raw_document, select_subject,
                      relevel, rotate_z, selected_slice, to_track)
from .container import static_joints
from .ground import ground_metadata
from .spine import fuse_spine
from .spinepose import SpinePose

CONTAINER_DIR = Path(__file__).with_name("container")


def _versions(*packages: str) -> dict[str, str]:
    out = {}
    for p in packages:
        try:
            out[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            out[p] = "absent"
    return out


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass(frozen=True)
class GvhmrDocker:
    """GVHMR in a pinned docker image; exports the world-frame result pickle (``pose_world``/``trans_world``)."""
    bridge_dir: Path  # holds gvhmr_inference.py and gvhmr_pkl_export.py
    image: str = "myworkoutassistant/gvhmr:torch2.3-cu121"
    gpus: str = "all"
    shm_size: str = "8g"
    static_camera: bool = False
    name: str = "gvhmr"
    export_version: str = "1"

    def deps(self) -> dict[str, str]:
        r = subprocess.run(["docker", "image", "inspect", "--format={{.Id}}", self.image],
                           capture_output=True, text=True, timeout=15, check=True)
        scripts = {name: sha256_file(self.bridge_dir / name)
                   for name in ("gvhmr_inference.py", "gvhmr_pkl_export.py")}
        scripts["static_joints.py"] = sha256_file(CONTAINER_DIR / "static_joints.py")
        return {"image": r.stdout.strip(), "static_camera": str(self.static_camera), **scripts, **_versions("joblib")}

    def infer(self, video: Path, out_dir: Path) -> Path:
        pkl = out_dir / video.stem / "reconstruction_output.pkl"
        if pkl.exists() and static_joints.attached(pkl):
            return pkl
        out_dir.mkdir(parents=True, exist_ok=True)
        demo = ["python", "/mwa/gvhmr_inference.py", "--video", f"/input/{video.name}", "--output_root",
                "/output/demo", *(["-s"] if self.static_camera else [])]
        export = ["python", "/mwa/gvhmr_pkl_export.py", "--results", f"/output/demo/{video.stem}/hmr4d_results.pt",
                  "--output-pkl", f"/output/{video.stem}/reconstruction_output.pkl"]
        user = ["--user", f"{os.getuid()}:{os.getgid()}", "--tmpfs", "/tmp:rw,nosuid,nodev,size=2g",
                "--env", "HOME=/tmp"] if os.name != "nt" else []
        attach = ["python", "/serve/static_joints.py", f"/output/demo/{video.stem}/hmr4d_results.pt",
                  f"/output/{video.stem}/reconstruction_output.pkl"]
        cmd = ["docker", "run", "--rm", *user, "--gpus", self.gpus, "--shm-size", self.shm_size,
               "-v", f"{CONTAINER_DIR}:/serve:ro",
               "-v", f"{video.parent.resolve()}:/input", "-v", f"{out_dir.resolve()}:/output",
               "-v", f"{Path(self.bridge_dir).resolve()}:/mwa", "-w", "/opt/gvhmr", self.image,
               "bash", "-lc", f"{shlex.join(demo)} && {shlex.join(export)} && {shlex.join(attach)}"]
        subprocess.run(cmd, check=True)
        return pkl


def smpl_world_joints(payload: dict, body_model_root: Path) -> np.ndarray:
    """SMPL-24 joints (T,24,3) in the world frame via smplx (float64, neutral)."""
    import inspect
    for alias, target in (("bool", bool), ("int", int), ("float", float), ("complex", complex),
                          ("object", object), ("unicode", str), ("str", str)):
        if alias not in vars(np):
            setattr(np, alias, target)  # chumpy-pickled SMPL models need the removed numpy aliases
    if not hasattr(inspect, "getargspec"):
        inspect.getargspec = inspect.getfullargspec  # type: ignore[attr-defined]
    import smplx
    import torch
    pose = torch.as_tensor(payload["pose_world"], dtype=torch.float64)
    trans = torch.as_tensor(payload["trans_world"], dtype=torch.float64)
    betas = torch.as_tensor(payload["betas"], dtype=torch.float64)
    if pose.ndim != 2 or pose.shape[1] != 72 or trans.shape != (len(pose), 3):
        raise ValueError("pose_world must be (T,72) and trans_world (T,3)")
    betas = betas.expand(len(pose), -1) if betas.ndim == 1 or len(betas) == 1 else betas
    model = smplx.create(model_path=str(body_model_root), model_type="smpl", gender="neutral",
                         batch_size=len(pose), dtype=torch.float64)
    with torch.no_grad():
        out = model(global_orient=pose[:, :3], body_pose=pose[:, 3:], betas=betas, transl=trans)
    return out.joints[:, :len(SMPL_JOINTS)].numpy()


@dataclass(frozen=True)
class Reconstruction:
    track: PoseTrack
    clock: SourceClock
    key: str
    raw_path: Path
    ground_path: Path


def reconstruct(video: Path, backend: Backend, work_dir: Path, *, body_model_root: Path, fps: float = 30.0,
                rotation_deg: float = 0.0, subject: str | None = None, source_frame_clock: dict | None = None,
                selected_clock: dict | None = None,
                spine: SpinePose | None = None, ground_mode: str = "feet") -> Reconstruction:
    """video -> ``<work>/<key>/{raw/motion.raw.json, cleaned/ground.metadata.json}`` and the in-memory track.

    Content-addressed: the directory name is the reconstruction identity, so reruns reuse retained results.
    """
    import joblib
    video_sha = sha256_file(video)
    identity = clock_identity(video_sha, fps, source_frame_clock, selected_clock)
    clock_frames = source_frame_clock["frames"] if source_frame_clock is not None else None
    inference_key = reconstruction_key(video_sha, rotation_deg, backend)
    inference = work_dir / inference_key[:16]
    pkl = backend.infer(video, inference / "model")
    results = joblib.load(pkl)
    by_id = {str(k): v for k, v in results.items()}
    sid, payload = (subject, by_id[subject]) if subject is not None else select_subject(by_id)
    ids = payload.get("frame_ids")
    ids = np.arange(len(payload["pose_world"])) if ids is None else np.asarray(ids, dtype=int)
    camera = camera_registration(payload, rotation_deg)
    cut = slice(None)
    if selected_clock is not None:
        cut = selected_slice(clock_for_ids(ids, fps, clock_frames), selected_clock)
    joints = smpl_world_joints(payload, body_model_root)
    if len(joints) != len(ids):
        raise ValueError("inference frame count differs from reconstructed joints")
    gravity = None
    if camera is not None and "camera_trajectory" in payload:
        unturned = np.asarray(camera_registration(payload)["rotationWorldToCamera"])
        intrinsics = np.median(np.asarray(payload["camera_trajectory"]["intrinsicsFullImage"], float), axis=0)
        up, gravity = verticals.image_gravity(video, intrinsics, unturned @ np.array([0.0, 1.0, 0.0]))
        if up is not None:
            joints, matrix = relevel(joints, payload, up)
            if rotation_deg:
                matrix = matrix @ rotate_z(np.eye(3), rotation_deg)
            camera = {**camera, "rotationWorldToCamera": matrix.tolist(), "policy": "upright_image_edges",
                      "p95AngularResidualDegrees": 0.0}
    ids = ids[cut]
    track, clock = to_track(joints[cut], ids, fps,
                            rotation_deg=rotation_deg, clock_frames=clock_frames)
    if selected_clock is not None:
        track = PoseTrack(track.times_s - track.times_s[0], track.joints, track.joint_names, track.confidence)
    spine_key, spine_curve = None, None
    if spine is not None:
        try:
            spine_key = reconstruction_key(video_sha, 0., spine)
            curves = spine.infer(video, work_dir / spine_key[:16] / "spinepose")
            track = fuse_spine(track, curves[ids])
            spine_curve = {"source": spine.name, "key": spine_key}
        except Exception as exc:  # optional evidence: keep the GVHMR spine and say so
            if is_out_of_memory(exc):  # would cache a result without it
                raise
            spine_key, spine_curve = None, {"unavailable": f"{type(exc).__name__}: {exc}"[:200]}
    # Reuse expensive inference across exports without overwriting another
    # subject, source clock, body model or ground estimate.
    pkl_sha = sha256_file(pkl)
    key = digest(inference_key, str(sid), fps, clock, track.joints, spine_key, ground_mode,
                 pkl_sha, identity, ids, camera)
    root = work_dir / key
    source = {"extractor": backend.name.upper(), "reconstructionResultsPkl": str(pkl),
              "reconstructionSha256": pkl_sha, "reconstructionKey": key, "subjectId": str(sid),
              "outputRotationDegrees": rotation_deg, "spinePose": spine_key is not None}
    raw, ground = root / "raw" / "motion.raw.json", root / "cleaned" / "ground.metadata.json"
    document = raw_document(track, clock, fps, source, inference_ids=ids)
    reconstruction = document["metadata"]["reconstruction"]
    reconstruction["sourceFrameClock"] = identity
    if camera is not None:
        reconstruction["cameraRegistration"] = camera
    if gravity is not None:
        reconstruction["imageGravity"] = gravity
    if spine_curve is not None:
        reconstruction["spineCurve"] = spine_curve
    static = static_joints.document(payload, cut)
    if static is not None:
        reconstruction["staticJoints"] = static
    alignment, reconstruction["videoDepth"] = depth.floor_evidence(video, video_sha, camera)
    for path, doc in ((raw, document), (ground, ground_metadata(track, ground_mode, alignment))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return Reconstruction(track, clock, key, raw, ground)
