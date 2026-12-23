"""Align the horizontal torso heading with the production review axes."""
from dataclasses import replace

import numpy as np
from scipy.spatial.transform import Rotation

from ..contacts import out_of_the_chest
from ..contracts import PoseTrack


LYING = .7    # vertical share of the trunk below which the body is lying rather than upright
STACKED = .7  # vertical share of the left-to-right axis above which one side is on top of the other


def heading_rotation(track: PoseTrack) -> np.ndarray:
    """The single yaw that puts the body's left-to-right axis on world +z (identity when unobservable).

    A body lying on its side holds that axis upright, so it says nothing about heading; the chest does,
    and is turned to +z, which lays the body across the view like any other lying one.

    The axis is the one the body frame is built on: hips, square to the trunk, leveled. Every
    degree of residual shows as a skew in the front and top views, so no small angle is ignored.
    """
    names, points = track.joint_names, track.joints
    if not all(f"{side}_{part}" in names for side in ("left", "right") for part in ("hip", "shoulder")):
        return np.eye(3)

    def joint(name):
        return points[:, names.index(name)]

    def unit(v):
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    across = joint("right_hip") - joint("left_hip")
    trunk = unit((joint("left_shoulder") + joint("right_shoulder")) - (joint("left_hip") + joint("right_hip")))
    axis = across - np.sum(across * trunk, axis=1, keepdims=True) * trunk
    lying = np.abs(trunk[:, 1]) < LYING
    if np.median(lying & (np.abs(unit(axis)[:, 1]) > STACKED)):
        chest = unit(out_of_the_chest(axis, trunk))
        yaw = np.arctan2(-np.median(chest[:, 0]), np.median(chest[:, 2]))
        return Rotation.from_euler("y", yaw).as_matrix()
    valid = np.hypot(axis[:, 0], axis[:, 2]) > 1e-5
    if not valid.any():
        return np.eye(3)
    yaw = np.median(np.unwrap(np.arctan2(-axis[valid, 0], axis[valid, 2])))
    return np.eye(3) if abs(yaw) < 1e-9 else Rotation.from_euler("y", yaw).as_matrix()


def align_heading(track: PoseTrack) -> PoseTrack:
    """A single yaw preserves tilt and asymmetry."""
    points, rotation = track.joints, heading_rotation(track)
    if np.array_equal(rotation, np.eye(3)):
        return track
    pivot = .5 * (points.max(axis=(0, 1)) + points.min(axis=(0, 1)))
    return replace(track, joints=(points - pivot) @ rotation.T + pivot)
