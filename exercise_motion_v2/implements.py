"""Shared dimensions and local-to-world rotations for rigid exercise implements."""
import numpy as np
from scipy.spatial.transform import Rotation

HANDLE_HALF_M = .075
HANDLE_RADIUS_M = .015
DUMBBELL_HEAD_M = HANDLE_HALF_M + .012 + .034   # along the handle, centre of each drawn head
DUMBBELL_HEAD_RADIUS_M = .078
BAR_RADIUS_M = .020
# Joint centre height above the floor when a knee or hand carries weight.
BODY_CONTACT_HEIGHT_M = {"left_knee": .06, "right_knee": .06, "left_wrist": .035, "right_wrist": .035,
                         "left_elbow": .045, "right_elbow": .045}
# Declared equipment kind -> held implement family solved by physics and drawn by render.
HELD_KINDS = {"BARBELL": "BARBELL", "PLATELOADEDCABLE": "CABLE", "CABLE": "CABLE", "RINGS": "RINGS"}
FREE_WEIGHTS = ("DUMBBELLS", "DUMBBELL")


def equipment_kinds(equipment):
    """Keep the geometry declaration identical at input and export."""
    kinds = set(equipment)
    if (len(kinds) != len(equipment) or kinds - {*FREE_WEIGHTS, *HELD_KINDS, "BENCH", "RACK"}
            or len(kinds & {*FREE_WEIGHTS, *HELD_KINDS}) > 1 or ("RACK" in kinds and "BARBELL" not in kinds)):
        raise ValueError("unsupported equipment declaration")
    return kinds


def held_implement(equipment) -> str | None:
    """The bar, cable or ring family physics must solve, if the declaration has one."""
    return next((family for kind, family in HELD_KINDS.items() if kind in equipment), None)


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
