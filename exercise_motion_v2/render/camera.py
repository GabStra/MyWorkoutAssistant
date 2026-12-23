"""Opening view of the apps' player, for bodies its fixed default cannot show."""
from __future__ import annotations

import numpy as np

from ..contacts import out_of_the_chest

APP_YAW_DEG = -28.0   # SkeletonMotionPreview's viewYawDegrees: camera at (sin yaw, cos yaw) in (x, z)
END_ON_DEG = 45.0     # further than this from side-on, a lying body is seen end first
QUARTER_DEG = 20.0    # keeps some depth instead of a flat profile


def side_on_yaw(points: np.ndarray, names: tuple[str, ...]) -> float | None:
    """Yaw that shows a horizontal trunk from the side, or None when the app default already does."""
    index = {n: i for i, n in enumerate(names)}
    if not {"pelvis", "neck", "left_hip", "right_hip"} <= set(index):
        return None
    mean = lambda name: np.asarray(points[:, index[name]], dtype=float).mean(axis=0)
    trunk = mean("neck") - mean("pelvis")
    if np.hypot(trunk[0], trunk[2]) <= abs(trunk[1]):
        return None
    across = np.array([-trunk[2], trunk[0]]) / np.hypot(trunk[0], trunk[2])
    yaw = np.radians(APP_YAW_DEG)
    default = np.array([np.sin(yaw), np.cos(yaw)])
    if abs(across @ default) >= np.cos(np.radians(END_ON_DEG)):
        return None
    chest = out_of_the_chest(mean("right_hip") - mean("left_hip"), trunk)
    side = chest[[0, 2]] @ across
    if abs(side) < 0.5 * np.linalg.norm(chest):  # face up or down: nearest side
        side = across @ default
    across = across if side >= 0 else -across
    return round(float(np.degrees(np.arctan2(across[0], across[1]))) - QUARTER_DEG, 1)
