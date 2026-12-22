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
from .backend import Backend, SMPL_JOINTS, SourceClock, reconstruction_key
from . import depth
from .convert import (camera_registration, clock_for_ids, clock_identity, raw_document, select_subject,
                      selected_slice, to_track)
from .container import static_joints
from .ground import ground_metadata
from .spine import fuse_spine

CONTAINER_DIR = Path(__file__).with_name("container")

SPINE_POINTS, SPINE_FULL_INDICES, FULL_KEYPOINTS = 9, (19, 26, 27, 28, 29, 30, 18, 35, 36), 37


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


@dataclass(frozen=True)
class SpinePose:
    """SpinePose CLI producing per-frame OpenPose JSON (3D spine lifting) in ``out_dir``."""
    command: str = "spinepose"
    mode: str = "medium"
    model_version: str = "v2"
    cpu: bool = False
    name: str = "spinepose"
    export_version: str = "1"

    def deps(self) -> dict[str, str]:
        return {"mode": self.mode, "model": self.model_version, **_versions("spinepose")}

    def infer(self, video: Path, out_dir: Path) -> Path:
        if not any(out_dir.glob("*.json")):
            out_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run([self.command, "--input_path", str(video), "--save-path", str(out_dir / "spine.json"),
                            "--mode", self.mode, "--model-version", self.model_version,
                            "--no-hardware-acceleration" if self.cpu else "--hardware-acceleration",
                            "--enable-lifting", "--no-lifting-panel", "--spine-only", "--max-detections", "1"],
                           check=True)
        return out_dir


def load_spine_curves(json_dir: Path, frames: int) -> np.ndarray:
    """(frames, 9, 3) spine points hip->neck; missing detections repeat the previous frame."""
    out: list[np.ndarray] = []
    for f in sorted(Path(json_dir).glob("*.json"))[:frames]:
        people = json.loads(f.read_text()).get("people") or [{}]
        raw = np.asarray(people[0].get("pose_keypoints_3d") or [], dtype=float).reshape(-1, 4)[:, :3]
        if len(raw) >= FULL_KEYPOINTS:
            raw = raw[list(SPINE_FULL_INDICES)]
        out.append(raw if len(raw) == SPINE_POINTS else (out[-1] if out else None))
    if not out or out[0] is None or len(out) < frames:
        raise ValueError(f"SpinePose output in {json_dir} does not cover {frames} frames")
    return np.stack(out)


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
    ids = ids[cut]
    track, clock = to_track(joints[cut], ids, fps,
                            rotation_deg=rotation_deg, clock_frames=clock_frames)
    if selected_clock is not None:
        track = PoseTrack(track.times_s - track.times_s[0], track.joints, track.joint_names, track.confidence)
    spine_key = None
    if spine is not None:
        spine_key = reconstruction_key(video_sha, 0., spine)
        curves = load_spine_curves(spine.infer(video, work_dir / spine_key[:16] / "spinepose"), int(ids[-1]) + 1)
        track = fuse_spine(track, curves[ids])
    # Reuse expensive inference across exports without overwriting another
    # subject, source clock, body model or ground estimate.
    pkl_sha = sha256_file(pkl)
    key = digest(inference_key, str(sid), fps, clock, track.joints, spine_key, ground_mode,
                 pkl_sha, identity, ids, camera)
    root = work_dir / key
    source = {"extractor": backend.name.upper(), "reconstructionResultsPkl": str(pkl),
              "reconstructionSha256": pkl_sha, "reconstructionKey": key, "subjectId": str(sid),
              "outputRotationDegrees": rotation_deg, "spinePose": spine is not None}
    raw, ground = root / "raw" / "motion.raw.json", root / "cleaned" / "ground.metadata.json"
    document = raw_document(track, clock, fps, source, inference_ids=ids)
    reconstruction = document["metadata"]["reconstruction"]
    reconstruction["sourceFrameClock"] = identity
    if camera is not None:
        reconstruction["cameraRegistration"] = camera
    static = static_joints.document(payload, cut)
    if static is not None:
        reconstruction["staticJoints"] = static
    alignment, reconstruction["videoDepth"] = depth.floor_evidence(video, video_sha, camera)
    for path, doc in ((raw, document), (ground, ground_metadata(track, ground_mode, alignment))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return Reconstruction(track, clock, key, raw, ground)
