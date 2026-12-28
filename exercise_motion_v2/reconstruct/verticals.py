"""Gravity read from the upright lines of a fixed camera's picture (racks, walls, posts, door frames).

GVHMR infers gravity from the body, and a body that is not upright (kneeling forward, lying, bent over) can tip
its whole world by ten degrees or more, differently in every frame. The room does not move: its upright edges
meet at one vanishing point, which says where down is. That replaces GVHMR's gravity only when the picture
plainly contradicts it.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

SAMPLES = 9
STILL_CAMERA = 0.01         # median corner travel between sampled frames, share of the diagonal
UPRIGHT_DEG = 30.0          # a line this close to the picture's vertical may be an upright edge
MIN_LENGTH = 0.06           # of the picture's height
INLIER_DEG = 1.5
TRIALS = 1500
PRIOR_DEG = 3.0             # GVHMR's gravity settles what the lines leave open (pitch, mostly)
MIN_EXPLAINED = 2.0         # upright edges, in picture heights
CONTRADICTED = 0.5          # GVHMR's gravity accounts for less than this share of them
MIN_TILT_DEG = 5.0          # smaller differences are within what either reading is good for


def _frames(video: Path) -> list[np.ndarray]:
    import cv2
    capture = cv2.VideoCapture(str(video))
    try:
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        frames = []
        for index in np.linspace(0, max(count - 2, 0), SAMPLES).astype(int):
            capture.set(cv2.CAP_PROP_POS_FRAMES, int(index))
            ok, frame = capture.read()
            if ok:
                frames.append(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        return frames
    finally:
        capture.release()


def camera_travel(frames: list[np.ndarray]) -> float:
    """How far the background moves against the middle frame (median of the frame corners, share of the diagonal).

    The middle, because a video often opens on a black or title frame."""
    import cv2
    height, width = frames[0].shape
    orb, matcher = cv2.ORB_create(2000), cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    middle = len(frames) // 2
    first, features = orb.detectAndCompute(frames[middle], None)
    corners = np.float32([[0, 0], [width, 0], [width, height], [0, height]])[None]
    moves = []
    for frame in frames[:middle] + frames[middle + 1:]:
        points, described = orb.detectAndCompute(frame, None)
        matches = [] if features is None or described is None else matcher.match(features, described)
        shift = None
        if len(matches) >= 12:
            shift, _ = cv2.findHomography(np.float32([first[m.queryIdx].pt for m in matches]),
                                          np.float32([points[m.trainIdx].pt for m in matches]), cv2.RANSAC, 3.0)
        moves.append(np.inf if shift is None else float(
            np.linalg.norm(cv2.perspectiveTransform(corners, shift) - corners, axis=2).max() / np.hypot(width, height)))
    return float(np.median(moves)) if moves else np.inf


def upright_segments(frames: list[np.ndarray]) -> np.ndarray:
    """(N,4) near-vertical line segments of the background (the median frame removes what moves)."""
    import cv2
    background = np.median(np.stack(frames), axis=0).astype(np.uint8)
    lines = cv2.createLineSegmentDetector().detect(background)[0]
    if lines is None:
        return np.zeros((0, 4))
    segments = lines.reshape(-1, 4).astype(float)
    along = segments[:, 2:] - segments[:, :2]
    keep = ((np.linalg.norm(along, axis=1) > MIN_LENGTH * background.shape[0])
            & (np.abs(along[:, 0]) < np.abs(along[:, 1]) * np.tan(np.radians(UPRIGHT_DEG))))
    return segments[keep]


def fit_up(segments: np.ndarray, intrinsics: np.ndarray, prior: np.ndarray,
           height: int) -> tuple[np.ndarray, float, float] | None:
    """(up in camera axes, edge length it explains, length ``prior`` explains), in picture heights.

    ``prior`` is GVHMR's up. Camera axes are OpenCV's (x right, y down, z forward).
    """
    if len(segments) < 2:
        return None
    along = segments[:, 2:] - segments[:, :2]
    length = np.linalg.norm(along, axis=1)
    middle = (segments[:, :2] + segments[:, 2:]) / 2
    rays = [np.c_[end, np.ones(len(end))] @ np.linalg.inv(intrinsics).T for end in (segments[:, :2], segments[:, 2:])]
    normals = np.cross(*rays)  # of the plane each edge spans with the eye: upright edges' planes all contain up
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)

    def off(up):  # signed angle in the picture between each edge and the line to up's vanishing point
        point = intrinsics @ up
        toward = point[:2] - point[2] * middle
        return np.degrees(np.arctan((toward[:, 0] * along[:, 1] - toward[:, 1] * along[:, 0])
                                    / np.where((toward * along).sum(1) == 0, 1e-12, (toward * along).sum(1))))

    def explained(up):
        return float(length[np.abs(off(up)) < INLIER_DEG].sum() / height)

    rng, best, found = np.random.default_rng(0), 0.0, None
    for _ in range(TRIALS):
        first, second = rng.choice(len(segments), 2, replace=False, p=length / length.sum())
        up = np.cross(normals[first], normals[second])
        size = np.linalg.norm(up)
        if size < 1e-6:
            continue
        up = up / size if up[1] < 0 else -up / size
        if up[1] > -np.cos(np.radians(UPRIGHT_DEG)):
            continue  # a vanishing point of the floor, not of the uprights
        score = explained(up)
        if score > best:
            best, found = score, up
    if found is None:
        return None
    upright = np.abs(off(found)) < INLIER_DEG
    across = np.cross(prior, [0.0, 0.0, 1.0])
    across /= np.linalg.norm(across)
    turns = np.stack([across, np.cross(prior, across)])
    turned = lambda p: Rotation.from_rotvec(p @ turns).apply(prior)
    weight = np.sqrt(length[upright] / height)
    fit = least_squares(lambda p: np.r_[weight * off(turned(p))[upright], np.degrees(p) / PRIOR_DEG],
                        Rotation.align_vectors([found], [prior])[0].as_rotvec() @ turns.T, loss="soft_l1")
    up = turned(fit.x)
    return up, explained(up), explained(prior)


def image_gravity(video: Path, intrinsics: np.ndarray, prior: np.ndarray) -> tuple[np.ndarray | None, dict]:
    """(up in camera axes to use instead of ``prior``, or None; diagnostic record)."""
    frames = _frames(video)
    if len(frames) < 3:
        return None, {"applied": False, "reason": "too_few_frames"}
    travel = camera_travel(frames)
    if not travel < STILL_CAMERA:
        return None, {"applied": False, "reason": "camera_moves"}
    found = fit_up(upright_segments(frames), intrinsics, prior, frames[0].shape[0])
    if found is None:
        return None, {"applied": False, "reason": "no_upright_edges"}
    up, explained, by_prior = found
    record = {"explainedHeights": round(explained, 2), "explainedByReconstructionHeights": round(by_prior, 2),
              "tiltFromReconstructionDegrees": float(np.degrees(np.arccos(np.clip(up @ prior, -1, 1))))}
    applied = (explained >= MIN_EXPLAINED and by_prior < CONTRADICTED * explained
               and record["tiltFromReconstructionDegrees"] >= MIN_TILT_DEG)
    return (up if applied else None), {"applied": applied, **record}
