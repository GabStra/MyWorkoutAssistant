"""Support alignment: the supported torso keeps its structure relative to the support normal.

Port of the legacy features: pelvis heading, three spine lateral offsets, pelvis roll and pelvis lateral
offset, all measured in the support plane and compared with the reference pose. The error of each
feature is judged against its own limit; the gate value is the worst error as a fraction of its limit
(<= 1 passes).
"""
from __future__ import annotations

import numpy as np

from .geometry import joint_index

ANCHORS = ("pelvis", "left_hip", "right_hip", "left_shoulder", "right_shoulder")
SPINE = ("spine1", "spine2", "spine3")
ANGLE_SCALE_M = 0.2
LIMITS = np.array([np.deg2rad(3.) * ANGLE_SCALE_M, .005, .005, .005, np.deg2rad(1.) * ANGLE_SCALE_M, .001])


def applicable(names, normal: np.ndarray | None) -> bool:
    return normal is not None and set(ANCHORS + SPINE) <= set(names)


def features(points: np.ndarray, names, normal: np.ndarray) -> np.ndarray:
    """(T,6) alignment features in metres (angles scaled by ``ANGLE_SCALE_M``)."""
    ix = joint_index(names)
    at = lambda n: points[:, ix[n]]
    hips = (at("left_hip") + at("right_hip")) * .5
    shoulders = (at("left_shoulder") + at("right_shoulder")) * .5
    longitudinal = shoulders - hips
    longitudinal = longitudinal - (longitudinal @ normal)[:, None] * normal
    longitudinal = longitudinal / np.maximum(np.linalg.norm(longitudinal, axis=1, keepdims=True), 1e-12)
    lateral = np.cross(normal, longitudinal)
    hip_axis = at("right_hip") - at("left_hip")
    heading = np.arctan2(np.sum(hip_axis * longitudinal, axis=1), np.sum(hip_axis * lateral, axis=1))
    roll = np.arctan2(hip_axis @ normal, np.linalg.norm(hip_axis - (hip_axis @ normal)[:, None] * normal, axis=1))
    offsets = [np.sum((at(n) - hips) * lateral, axis=1) for n in SPINE]
    pelvis = np.sum((at("pelvis") - hips) * lateral, axis=1)
    return np.column_stack([heading * ANGLE_SCALE_M, *offsets, roll * ANGLE_SCALE_M, pelvis])


def errors(current: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """Per-frame feature error with the heading wrapped to (-pi, pi]."""
    delta = current - reference
    angle = delta[:, 0] / ANGLE_SCALE_M
    delta[:, 0] = np.arctan2(np.sin(angle), np.cos(angle)) * ANGLE_SCALE_M
    return delta


def fraction_of_limit(current: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """(T,) worst feature error per frame as a fraction of its limit."""
    return np.max(np.abs(errors(current, reference)) / LIMITS, axis=1)
