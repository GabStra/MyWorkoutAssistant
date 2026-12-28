"""Fixed scaled-orthographic camera and source-2D observations: world joints <-> image-plane targets.

Pure geometry. A ``Camera`` maps world points into a camera frame whose x/y are the image plane;
``Pose2D`` holds the detector's normalized image coordinates on the same clock as the reconstruction.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

CAMERA_FLIP = np.diag([1.0, -1.0, -1.0])  # OpenCV camera axes -> y-up camera frame used by the fit


@dataclass(frozen=True)
class Camera:
    rotation: np.ndarray        # (3, 3) world -> camera, as registered pre-cleanup
    transform: tuple[float, ...]  # (scale_cos, scale_sin, motion_x, motion_y, image_x, image_y)
    swap_bilateral: bool        # detector left/right is mirrored relative to the reconstruction

    @property
    def matrix(self) -> np.ndarray:
        return CAMERA_FLIP @ self.rotation


@dataclass(frozen=True)
class Pose2D:
    """Detector joints (T, K, 2): image xy in units of image height (x scaled by aspect); NaN where unobserved."""
    times_s: np.ndarray
    joints: np.ndarray
    confidence: np.ndarray
    names: tuple[str, ...]
    spine: np.ndarray | None = None  # (T, P, 3) spine polyline hip -> neck as x, y, confidence
    head: np.ndarray | None = None  # (T, 3) middle of the head as x, y, confidence (0 where unseen)


def to_camera(points: np.ndarray, camera: Camera) -> np.ndarray:
    return points @ camera.matrix.T


def from_camera(points: np.ndarray, camera: Camera) -> np.ndarray:
    return points @ camera.matrix


def image_to_motion_plane(xy: np.ndarray, transform) -> np.ndarray:
    """Invert the registered similarity: image coordinates -> camera-frame (x, y) with y flipped up."""
    scale_cos, scale_sin, motion_x, motion_y, image_x, image_y = transform
    determinant = scale_cos ** 2 + scale_sin ** 2
    dx, dy = xy[..., 0] - image_x, xy[..., 1] - image_y
    x = motion_x + (scale_cos * dx + scale_sin * dy) / determinant
    y = motion_y + (-scale_sin * dx + scale_cos * dy) / determinant
    return np.stack([x, -y], axis=-1)


def mirrored_name(name: str, swap: bool) -> str:
    if not swap:
        return name
    if name.startswith("left_"):
        return "right_" + name[5:]
    return "left_" + name[6:] if name.startswith("right_") else name


def recentered(camera: Camera, points_cam, names, pose: Pose2D, times_s, joints) -> Camera:
    """Absorb the constant whole-body image offset (placement, not pose) into the image translation.

    The retained registration predates scene placement; only translation is re-fit, as the median
    residual of proximal ``joints`` so time-varying drift stays measurable. Unchanged when under 6 samples.
    """
    scale_cos, scale_sin, motion_x, motion_y, image_x, image_y = camera.transform
    slot = {n: i for i, n in enumerate(pose.names)}
    residuals = []
    for joint in joints:
        k = slot.get(mirrored_name(joint, camera.swap_bilateral))
        if k is None or joint not in names:
            continue
        observed = np.stack([np.interp(times_s, pose.times_s, pose.joints[:, k, a]) for a in (0, 1)], axis=-1)
        p = points_cam[:, list(names).index(joint)]
        x, y = p[:, 0] - motion_x, -p[:, 1] - motion_y
        projected = np.stack([scale_cos * x - scale_sin * y + image_x, scale_sin * x + scale_cos * y + image_y], -1)
        residuals.append((projected - observed)[np.isfinite(observed).all(axis=-1)])
    residual = np.concatenate(residuals) if residuals else np.empty((0, 2))
    if len(residual) < 6:
        return camera
    shift = np.median(residual, axis=0)
    return replace(camera, transform=(scale_cos, scale_sin, motion_x, motion_y,
                                      image_x - float(shift[0]), image_y - float(shift[1])))


def observe(pose: Pose2D, camera: Camera, names, moved, times_s):
    """Image-plane targets and weights for ``moved`` joints at ``times_s``.

    Returns (targets (T, M, 2) in camera x/y, weights (T, M)). Weight is the interpolated detector
    confidence; it is 0 for unobserved joints and outside the measured time span (never extrapolated).
    """
    slot = {n: i for i, n in enumerate(pose.names)}
    targets = np.zeros((len(times_s), len(moved), 2))
    weights = np.zeros((len(times_s), len(moved)))
    inside = (times_s >= pose.times_s[0]) & (times_s <= pose.times_s[-1])
    for m, joint in enumerate(moved):
        k = slot.get(mirrored_name(names[joint], camera.swap_bilateral))
        if k is None:
            continue
        xy = np.stack([np.interp(times_s, pose.times_s, pose.joints[:, k, a]) for a in (0, 1)], axis=-1)
        confidence = np.interp(times_s, pose.times_s, pose.confidence[:, k])
        seen = inside & np.isfinite(xy).all(axis=-1)
        targets[:, m] = np.where(seen[:, None], image_to_motion_plane(np.nan_to_num(xy), camera.transform), 0.0)
        weights[:, m] = np.where(seen, confidence, 0.0)
    return targets, weights


@dataclass(frozen=True)
class ContactSpan:
    """Observed foot support: ``joint`` is planted over [start_ratio, end_ratio] of the clip's extent."""
    joint: str
    start_ratio: float
    end_ratio: float


@dataclass(frozen=True)
class SourceEvidence:
    """Independent source-video observations bound to one reconstruction (all optional)."""
    pose: Pose2D | None = None
    camera: Camera | None = None
    contacts: tuple[ContactSpan, ...] = ()
    # Covered feet with no positive observations still need an explicit empty mask.
    covered_feet: tuple[str, ...] = ()
    record: dict | None = None  # which contact sources were combined, conflicts and licence
