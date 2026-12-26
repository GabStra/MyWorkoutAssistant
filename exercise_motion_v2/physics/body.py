"""Floor support other than planted soles: a lying trunk and knees or hands that carry weight.

A lying body rests its trunk on the floor. Observed knee and hand contacts put those joints at their own
resting height. Feet stay with ``ground_legs``; nothing here knows exercise names.
"""
from __future__ import annotations

import numpy as np

from .geometry import joint_index
from ..mannequin import CONTACT_JOINTS, contact_height
from .torso import REQUIRED, torso_shell

LYING_UP = .35              # |vertical part| of the trunk direction: within about 20 degrees of level
LYING_PELVIS_M = .30        # pelvis this close to the lowest foot; a bench or a standing hinge is higher


def body_masks(observed, frames: int) -> dict[str, np.ndarray]:
    """Observed knee and wrist floor contacts with at least one planted frame."""
    out = {}
    for name in CONTACT_JOINTS:
        if observed and name in observed:
            mask = np.asarray(observed[name], dtype=bool)
            if mask.shape != (frames,):
                raise ValueError(f"observed contact for {name} must have shape ({frames},)")
            if mask.any():
                out[name] = mask
    return out


def lying(points: np.ndarray, names) -> bool:
    ix = joint_index(names)
    if not all(name in ix for name in REQUIRED):
        return False  # no torso surface to rest on
    trunk = points[:, ix["neck"]] - points[:, ix["pelvis"]]
    level = np.all(np.abs(trunk[:, 1]) < LYING_UP * np.linalg.norm(trunk, axis=1))
    feet = np.min([points[:, ix[f"{s}_{j}"], 1] for s in ("left", "right") for j in ("ankle", "foot")], axis=0)
    return bool(level and np.median(points[:, ix["pelvis"], 1] - feet) < LYING_PELVIS_M)


def trunk_underside(points: np.ndarray, names) -> float:
    """Clip median of the lowest trunk surface height."""
    return float(np.median(torso_shell(points, names)[:, :, 1].min(axis=1)))


def joint_floor(points: np.ndarray, names, masks: dict[str, np.ndarray]) -> float:
    """Floor level implied by the weight-bearing joints."""
    ix = joint_index(names)
    return float(np.median(np.concatenate(
        [points[mask, ix[name], 1] - contact_height(points, names, name) for name, mask in masks.items()])))


def contact_error(points: np.ndarray, names, floor_y: float, masks: dict[str, np.ndarray]) -> float:
    ix = joint_index(names)
    return max((float(np.abs(points[mask, ix[name], 1] - floor_y - contact_height(points, names, name)).max())
                for name, mask in masks.items()), default=0.0)
