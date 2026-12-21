"""Anatomical limits: hinge range and bone-length constancy."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .geometry import angle_between, joint_index

HINGES = {"left_elbow": ("left_shoulder", "left_wrist"), "right_elbow": ("right_shoulder", "right_wrist"),
          "left_knee": ("left_hip", "left_ankle"), "right_knee": ("right_hip", "right_ankle")}
BONES = (("left_shoulder", "left_elbow"), ("left_elbow", "left_wrist"), ("right_shoulder", "right_elbow"),
         ("right_elbow", "right_wrist"), ("left_hip", "left_knee"), ("left_knee", "left_ankle"),
         ("right_hip", "right_knee"), ("right_knee", "right_ankle"))
MIN_INTERIOR_RAD = np.deg2rad(5.0)    # a hinge folded tighter than this is not anatomical
BONE_DRIFT_LIMIT = 0.05               # max relative deviation from median bone length


@dataclass(frozen=True)
class ArticulationReport:
    interior_rad: dict[str, np.ndarray]   # hinge -> (T,) interior angle
    bone_drift: float                     # worst relative bone-length deviation
    violations: tuple[str, ...]


def hinge_angles(points: np.ndarray, names) -> dict[str, np.ndarray]:
    ix = joint_index(names)
    return {h: angle_between(points[:, ix[p]] - points[:, ix[h]], points[:, ix[d]] - points[:, ix[h]])
            for h, (p, d) in HINGES.items() if {h, p, d} <= ix.keys()}


def bone_drift(points: np.ndarray, names) -> float:
    ix = joint_index(names)
    drifts = [np.abs(length / np.median(length) - 1.0).max()
              for a, b in BONES if {a, b} <= ix.keys()
              for length in [np.linalg.norm(points[:, ix[a]] - points[:, ix[b]], axis=1)]]
    return float(max(drifts, default=0.0))


def check_articulation(points: np.ndarray, names) -> ArticulationReport:
    angles = hinge_angles(points, names)
    folded = [h for h, a in angles.items() if a.min() < MIN_INTERIOR_RAD]
    drift = bone_drift(points, names)
    return ArticulationReport(angles, drift, tuple(folded + (["bone_length"] if drift > BONE_DRIFT_LIMIT else [])))
