"""Shared dimensions and local-to-world rotations for rigid exercise implements."""
import numpy as np
from scipy.spatial.transform import Rotation

HANDLE_HALF_M = .075
HANDLE_RADIUS_M = .015


def equipment_kinds(equipment):
    """Keep the geometry declaration identical at input and export."""
    kinds = set(equipment)
    if (len(kinds) != len(equipment) or kinds - {"DUMBBELLS", "DUMBBELL", "BENCH"}
            or {"DUMBBELLS", "DUMBBELL"} <= kinds):
        raise ValueError("unsupported equipment declaration")
    return kinds


def grip_rotations(axis):
    """Align local X with the grip, transporting roll through near-vertical poses."""
    x = axis / np.linalg.norm(axis, axis=1, keepdims=True)
    z = np.cross(x, [0., 1., 0.])
    for i, direction in enumerate(x):
        if np.linalg.norm(z[i]) < .1:
            previous = z[i - 1] if i else np.array([0., 0., 1.])
            z[i] = previous - direction * (direction @ previous)
        if i and z[i] @ z[i - 1] < 0:
            z[i] *= -1
    norm = np.linalg.norm(z, axis=1, keepdims=True)
    if np.any(norm < 1e-7):
        raise ValueError("unresolved grip orientation")
    z /= norm
    return Rotation.from_matrix(np.stack((x, np.cross(z, x), z), axis=-1)).as_quat()
