"""Align the horizontal torso heading with the production review axes."""
from dataclasses import replace

import numpy as np
from scipy.spatial.transform import Rotation

from ..contracts import PoseTrack


def align_heading(track: PoseTrack) -> PoseTrack:
    """Match preview's robust bilateral normal. A single yaw preserves tilt and asymmetry."""
    names, points = track.joint_names, track.joints
    axes = np.zeros_like(points[:, 0], dtype=float)
    for part, weight in (("shoulder", 2.), ("collar", 1.5), ("hip", 1.8)):
        left, right = f"left_{part}", f"right_{part}"
        if left not in names or right not in names:
            continue
        vector = points[:, names.index(right)] - points[:, names.index(left)]
        length = np.linalg.norm(vector, axis=1, keepdims=True)
        axes += weight * np.divide(vector, length, out=np.zeros_like(axes), where=length > 1e-5)
    norms = np.linalg.norm(axes, axis=1)
    valid = norms > 1e-5
    if not valid.any():
        return track
    normal = np.median(axes[valid] / norms[valid, None], axis=0)
    if np.hypot(normal[0], normal[2]) <= 1e-5 * np.linalg.norm(normal):
        return track
    yaw = np.arctan2(-normal[0], normal[2])
    if abs(yaw) < np.deg2rad(.5):
        return track
    pivot = .5 * (points.max(axis=(0, 1)) + points.min(axis=(0, 1)))
    rotation = Rotation.from_euler("y", yaw).as_matrix()
    return replace(track, joints=(points - pivot) @ rotation.T + pivot)
