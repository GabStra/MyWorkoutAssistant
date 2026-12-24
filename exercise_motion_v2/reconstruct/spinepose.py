"""In-process SpinePose (SimSpine weights): video -> per-frame spine curve. Local model files only.

Person detection is not used: the box follows the previous frame's keypoints, starting from the whole image.
The models expect an upright torso (a lying person read up to 65 degrees of bend for a flat back), so every
frame is turned by the smoothed torso direction and the lifted points are turned back.
"""
from __future__ import annotations

import hashlib
import sys
import threading
from dataclasses import dataclass
from functools import lru_cache
from importlib import metadata
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

from ..resources import on_release, run_on_card

CARD_MIB = 1500  # both sessions with their arenas
REPO = "dfki-av/spinepose"
POSE_MODEL = "spinepose-l_32xb256-10e_simspine-256x192.onnx"
LIFTER_MODEL = "simspine/3d/onnx/spinepose_lifter_8xb256-90e_simspine-37x2.onnx"
CURVE = (19, 28, 18)  # hip, spine_03, neck: the points comparable to SMPL pelvis, spine2, neck
HIP, NECK = CURVE[0], CURVE[-1]
# The image points kept as evidence, hip to neck: spine_01 (L5), 02 (L3), 03 (T12/L1), 04 (T8), 05 (T3).
SPINE_2D = {"hip": 19, "spine_01": 26, "spine_02": 27, "spine_03": 28, "spine_04": 29, "spine_05": 30, "neck": 18}
LIFT_SCORE = 0.5  # the lifter treats points below this as unseen
SEARCH_SHARES = (1.0, 0.7, 0.5)  # central parts of the picture searched for a lost person
TURN_SMOOTH_FRAMES = 2.0  # gaussian sigma on the torso direction: ~1 degree of jitter removed, little lag
MIN_SCORE, MIN_BOX_POINTS = 0.3, 8
_LOCK = threading.Lock()  # one warm model pair serves every exercise of a batch


@lru_cache(maxsize=1)
def _models():
    """Raises when the package or a model file is absent; nothing is ever downloaded."""
    from huggingface_hub import hf_hub_download
    from spinepose.tools.pose_estimation.rtmpose import RTMPose
    from spinepose.tools.pose_lifting import DefaultPoseLifter
    pose, lifter = (hf_hub_download(REPO, name, local_files_only=True) for name in (POSE_MODEL, LIFTER_MODEL))
    gpu = _gpu()
    models = (RTMPose(pose, model_input_size=(192, 256), hardware_acceleration=gpu),
              DefaultPoseLifter(lifter, model_input_size=(37, 2), estimate_metric_scale=False,
                                hardware_acceleration=gpu))
    if gpu and "CUDAExecutionProvider" not in models[0].session.get_providers():
        print("SpinePose could not use the GPU; running on the CPU", file=sys.stderr)
    return models


@lru_cache(maxsize=1)
def _gpu() -> bool:
    """Whether ONNX Runtime can run on a card; torch's bundled CUDA libraries are loaded for it first."""
    try:
        import torch
        import onnxruntime
        if not torch.cuda.is_available() or "CUDAExecutionProvider" not in onnxruntime.get_available_providers():
            return False
        onnxruntime.preload_dlls()
    except (ImportError, AttributeError, OSError):
        return False
    return True


def _frames(video: Path):
    import cv2
    capture = cv2.VideoCapture(str(video))
    try:
        while True:
            ok, image = capture.read()
            if not ok:
                break
            yield image
    finally:
        capture.release()


def _turned(image, degrees: float):
    """``image`` rotated counter-clockwise on a canvas that keeps all of it, and the 2x3 pixel mapping."""
    import cv2
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), degrees, 1.0)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    size = int(height * sin + width * cos), int(height * cos + width * sin)
    matrix[:, 2] += (size[0] - width) / 2, (size[1] - height) / 2
    return cv2.warpAffine(image, matrix, size), matrix


def _detect(pose, image, degrees: float, previous):
    """Keypoints (in ``image`` pixels) and scores, detected with ``image`` turned by ``degrees``."""
    from spinepose.pose_tracker import pose_to_bbox
    turned, matrix = _turned(image, degrees)
    box = None if previous is None else pose_to_bbox(previous @ matrix[:, :2].T + matrix[:, 2])
    for _ in range(1 if box is not None else 2):  # from the whole image, refine once
        keypoints, scores = pose(turned, bboxes=[] if box is None else [box])
        seen = scores[0] >= MIN_SCORE
        box = pose_to_bbox(keypoints[0][seen]) if seen.sum() >= MIN_BOX_POINTS else None
    return (keypoints[0] - matrix[:, 2]) @ np.linalg.inv(matrix[:, :2]).T, scores[0]


def _followed(keypoints, scores):
    """The points that place the next frame's box, or None when the person was lost."""
    seen = scores >= MIN_SCORE
    return keypoints[seen] if seen.sum() >= MIN_BOX_POINTS else None


def _visible(scores) -> bool:
    return bool(scores[list(CURVE)].min() >= LIFT_SCORE)


def _locate(pose, image, turns, previous):
    """Follow the previous box under the first turn; when the person is lost, search turns and regions."""
    if previous is not None:
        found = _detect(pose, image, turns[0], previous)
        if _visible(found[1]):
            return found, turns[0]
    height, width = image.shape[:2]
    centre = np.array([width / 2, height / 2])
    corners = np.array([[-1, -1], [1, -1], [-1, 1], [1, 1]]) * centre
    tries = [(_detect(pose, image, turn, None if share == 1. else centre + corners * share), turn)
             for turn in turns for share in SEARCH_SHARES]
    return max(tries, key=lambda t: t[0][1].mean())


def _fill(values: np.ndarray, seen: np.ndarray) -> np.ndarray:
    """Rows of ``values`` where not ``seen``, interpolated from the seen rows."""
    at = np.flatnonzero(seen)
    flat = values.reshape(len(values), -1)
    full = np.stack([np.interp(np.arange(len(flat)), at, column[at]) for column in flat.T], axis=1)
    return full.reshape(values.shape)


def _torso_turns(pose, video: Path) -> np.ndarray:
    """Per frame, the degrees the torso leans clockwise from image up (unwrapped and smoothed)."""
    angles, previous, angle = [], None, 0.
    for image in _frames(video):
        turns = (angle,) if previous is not None else (0., 90., 180., 270.)
        (keypoints, scores), _ = _locate(pose, image, turns, previous)
        previous = _followed(keypoints, scores)
        if _visible(scores):
            torso = keypoints[NECK] - keypoints[HIP]
            angle = float(np.degrees(np.arctan2(torso[0], -torso[1])))
            angles.append(angle)
        else:
            previous = None
            angles.append(np.nan)
    angles = np.asarray(angles, float)
    seen = np.isfinite(angles)
    if not seen.any():
        return np.zeros_like(angles)
    angles[seen] = np.unwrap(angles[seen], period=360.)
    return gaussian_filter1d(_fill(angles, seen), TURN_SMOOTH_FRAMES, mode="nearest")


def _curves(video: Path) -> tuple[np.ndarray, np.ndarray]:
    """(lifted curve (frames,3,3), image points (frames,len(SPINE_2D),3) as x, y pixels and score)."""
    pose, lifter = _models()
    out, image_points, seen, previous = [], [], [], None
    for image, degrees in zip(_frames(video), _torso_turns(pose, video)):
        (keypoints, scores), _ = _locate(pose, image, (degrees,), previous)
        previous = _followed(keypoints, scores)
        seen.append(_visible(scores))
        index = list(SPINE_2D.values())
        image_points.append(np.column_stack([keypoints[index], scores[index] * seen[-1]]))  # lost: score 0
        # Lift the upright view as the same camera would see it, then roll the result back.
        height, width = image.shape[:2]
        centre = np.array([width / 2, height / 2])
        roll = _roll(degrees)
        lifter.estimate_intrinsics(width=width, height=height, override=True)
        points = lifter(((keypoints - centre) @ roll.T + centre)[None], scores[None])[0, list(CURVE)]
        points[:, :2] = points[:, :2] @ roll
        out.append(points)
    if not out:
        raise ValueError(f"no frames could be read from {video}")
    # A lost person lifts to a constant made-up curve: bridge short losses, refuse a mostly unseen clip.
    if 2 * sum(seen) < len(seen):
        raise ValueError(f"the spine was seen in only {sum(seen)} of {len(seen)} frames")
    return _fill(np.asarray(out, float), np.asarray(seen)), np.asarray(image_points, float)


def _roll(degrees: float) -> np.ndarray:
    """The 2x2 pixel rotation ``_turned`` applies (counter-clockwise on screen, rows down)."""
    a = np.radians(degrees)
    return np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])


def _on_card(video: Path) -> tuple[np.ndarray, np.ndarray]:
    if not _gpu():
        return _curves(video)

    def job():
        on_release("spinepose", lambda card: _models.cache_clear())
        return _curves(video)

    return run_on_card("spinepose", job, CARD_MIB)


@dataclass(frozen=True)
class SpinePose:
    """(frames, 3, 3) lifted hip, mid-spine and neck points in camera space, stored in ``out_dir``."""
    name: str = "spinepose"
    export_version: str = "3"

    def deps(self) -> dict[str, str]:
        out = {"pose": POSE_MODEL, "lifter": LIFTER_MODEL,
               "code": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        for package in ("spinepose", "onnxruntime-gpu"):
            try:
                out[package] = metadata.version(package)
            except metadata.PackageNotFoundError:
                out[package] = "absent"
        return out

    def infer(self, video: Path, out_dir: Path) -> np.ndarray:
        path = out_dir / "spine_curve.npy"
        with _LOCK:
            if not path.exists():
                curves, points = _on_card(video)
                out_dir.mkdir(parents=True, exist_ok=True)
                _save(out_dir / "spine_2d.npy", points)
                _save(path, curves)  # last: its presence marks both complete
        return np.load(path)

    def image_points(self, video: Path, out_dir: Path) -> np.ndarray:
        """(frames, len(SPINE_2D), 3): where each spine point was seen, as x, y pixels and score."""
        self.infer(video, out_dir)
        return np.load(out_dir / "spine_2d.npy")


def _save(path: Path, values: np.ndarray) -> None:
    partial = path.with_name(f"{path.stem}.part.npy")
    np.save(partial, values)
    partial.replace(path)
