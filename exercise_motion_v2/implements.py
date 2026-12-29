"""Shared dimensions and local-to-world rotations for rigid exercise implements."""
import numpy as np
from scipy.spatial.transform import Rotation

MAX_AXIS_DEG = 25.  # farther from every axis is a real diagonal
HANDLE_HALF_M = .075
HANDLE_RADIUS_M = .015
DUMBBELL_HEAD_M = HANDLE_HALF_M + .012 + .034   # along the handle, centre of each drawn head
DUMBBELL_HEAD_RADIUS_M = .078
BAR_RADIUS_M = .020
# Declared equipment kind -> held implement family solved by physics and drawn by render.
HELD_KINDS = {"BARBELL": "BARBELL", "PLATELOADEDCABLE": "CABLE", "CABLE": "CABLE", "RINGS": "RINGS"}
FREE_WEIGHTS = ("DUMBBELLS", "DUMBBELL")
# Worn mass and supports fixed to the room. They take no hand-held geometry; physics builds them from the body.
WORN = ("WEIGHTVEST",)
FIXED = ("PULLUP_BAR", "ANKLE_ANCHOR", "BIKE", "AB_WHEEL")
# Words naming a generic accessory's geometry. An accessory matching none stays unmapped.
ACCESSORY_WORDS = (("bench", "BENCH"), ("rack", "RACK"), ("ring", "RINGS"), ("pull-up", "PULLUP_BAR"),
                   ("pull up", "PULLUP_BAR"), ("chin", "PULLUP_BAR"), ("nordic", "ANKLE_ANCHOR"),
                   ("ankle anchor", "ANKLE_ANCHOR"), ("ab wheel", "AB_WHEEL"), ("core roller", "AB_WHEEL"))


def square_to_axis(direction) -> np.ndarray:
    """Yaw that squares a near-axis direction to the room, preserving tilt and real diagonals."""
    x, _, z = direction
    yaw = np.degrees(np.arctan2(x, z))
    turn = round(yaw / 90) * 90 - yaw
    if abs(turn) > MAX_AXIS_DEG or np.hypot(x, z) <= 1e-6:
        return np.eye(3)
    return Rotation.from_euler("y", turn, degrees=True).as_matrix()


def accessory_kind(name) -> str | None:
    label = str(name or "").lower()
    return next((kind for word, kind in ACCESSORY_WORDS if word in label), None)


def primary_kind(primary) -> str:
    """The primary equipment's geometry kind. A cardio machine is named by what it is: only a bike is known."""
    kind = primary["type"]
    name = str(primary.get("name") or "").lower()
    return "BIKE" if kind == "CARDIO_MACHINE" and ("bike" in name or "cycle" in name) else kind


def equipment_kinds(equipment):
    """Keep the geometry declaration identical at input and export."""
    kinds = set(equipment)
    if (len(kinds) != len(equipment) or kinds - {*FREE_WEIGHTS, *HELD_KINDS, *WORN, *FIXED, "BENCH", "RACK"}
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
