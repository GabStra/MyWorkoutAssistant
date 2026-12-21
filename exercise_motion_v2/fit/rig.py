"""Fixed-length kinematic tree: the only owner of forward kinematics and bone lengths.

Pose parameters per frame: three columns per joint at slot 3*j. The root's slot is its position;
every other slot is a free offset vector from the parent. The offset is normalised and scaled by the bone length, so bone lengths stay rigid while
the parameterisation stays smooth (no angle singularities, no twist DOF the data cannot observe).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

_PARENT_NAME = {
    "left_hip": "pelvis", "right_hip": "pelvis", "spine1": "pelvis",
    "left_knee": "left_hip", "right_knee": "right_hip", "spine2": "spine1",
    "left_ankle": "left_knee", "right_ankle": "right_knee", "spine3": "spine2",
    "left_foot": "left_ankle", "right_foot": "right_ankle", "neck": "spine3",
    "left_collar": "spine3", "right_collar": "spine3", "head": "neck",
    "left_shoulder": "left_collar", "right_shoulder": "right_collar",
    "left_elbow": "left_shoulder", "right_elbow": "right_shoulder",
    "left_wrist": "left_elbow", "right_wrist": "right_elbow",
    "left_hand": "left_wrist", "right_hand": "right_wrist",
}


@dataclass(frozen=True)
class Rig:
    names: tuple[str, ...]
    parents: tuple[int, ...]  # -1 for the root; parents always precede children
    lengths: np.ndarray       # (J,), 0 for the root

    @property
    def root(self) -> int:
        return self.parents.index(-1)

    @property
    def dof(self) -> int:
        return 3 * len(self.names)

    def dof_of(self, joint: int) -> slice:
        """Parameter columns that place ``joint`` (root: position; others: offset from parent)."""
        return slice(3 * joint, 3 * joint + 3)


def mirror_pairs(rig: Rig) -> list[tuple[int, int]]:
    """(left, right) joint index pairs whose names differ only by the side prefix."""
    return [(i, rig.names.index("right_" + n[5:])) for i, n in enumerate(rig.names)
            if n.startswith("left_") and "right_" + n[5:] in rig.names]


def parents_for(names: tuple[str, ...]) -> tuple[int, ...]:
    index = {n: i for i, n in enumerate(names)}
    parents = tuple(index[_PARENT_NAME[n]] if n in _PARENT_NAME else -1 for n in names)
    if parents.count(-1) != 1 or any(p >= i for i, p in enumerate(parents) if p >= 0):
        raise ValueError("joint names must contain one root and list parents before children")
    return parents


def build_rig(joints: np.ndarray, names: tuple[str, ...]) -> Rig:
    """Rig whose bone lengths are the per-bone temporal median, averaged across left/right pairs."""
    parents = parents_for(names)
    lengths = np.zeros(len(names))
    for j, p in enumerate(parents):
        if p >= 0:
            lengths[j] = np.median(np.linalg.norm(joints[:, j] - joints[:, p], axis=1))
    rig = Rig(names, parents, lengths)
    for left, right in mirror_pairs(rig):
        lengths[left] = lengths[right] = 0.5 * (lengths[left] + lengths[right])
    return rig


def observed_params(joints: np.ndarray, rig: Rig) -> np.ndarray:
    """(T, dof) parameters that reproduce observed bone directions and the observed root."""
    params = np.zeros((joints.shape[0], rig.dof))
    for j, p in enumerate(rig.parents):
        if p < 0:
            params[:, rig.dof_of(j)] = joints[:, j]
        else:
            params[:, rig.dof_of(j)] = joints[:, j] - joints[:, p]
    return params


def forward(params: np.ndarray, rig: Rig) -> np.ndarray:
    """(T, dof) parameters -> (T, J, 3) joint positions with rigid bone lengths."""
    out = np.empty((params.shape[0], len(rig.names), 3))
    for j, p in enumerate(rig.parents):
        if p < 0:
            out[:, j] = params[:, rig.dof_of(j)]
            continue
        v = params[:, rig.dof_of(j)]
        norm = np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
        out[:, j] = out[:, p] + rig.lengths[j] * v / norm
    return out


def joint_jacobian(params: np.ndarray, rig: Rig) -> np.ndarray:
    """(T, J, 3, dof): d joint position / d parameter, by the chain rule through normalised offsets.

    A bone offset v contributes ``L (I - u u^T) / |v|`` to every descendant; the root slot is identity.
    """
    frames, dof = params.shape[0], rig.dof
    jac = np.zeros((frames, len(rig.names), 3, dof))
    for j, p in enumerate(rig.parents):
        if p >= 0:
            jac[:, j] = jac[:, p]
        slot = rig.dof_of(j)
        if p < 0:
            jac[:, j, :, slot] = np.eye(3)
            continue
        v = params[:, slot]
        norm = np.maximum(np.linalg.norm(v, axis=1), 1e-9)
        u = v / norm[:, None]
        jac[:, j, :, slot] = rig.lengths[j] * (np.eye(3) - u[:, :, None] * u[:, None, :]) / norm[:, None, None]
    return jac
