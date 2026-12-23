"""Small SMPL-24 standing skeleton (+y up, facing +x, anatomical right on +z) for focused checks."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES

_REST = {"pelvis": (0, 1.0, 0), "spine1": (0, 1.12, 0), "spine2": (0, 1.24, 0), "spine3": (0, 1.36, 0),
         "neck": (0, 1.52, 0), "head": (0, 1.66, 0), "hip": (0, .95, .1), "knee": (0, .52, .1),
         "ankle": (0, .09, .1), "foot": (.13, .03, .12), "collar": (0, 1.46, .06), "shoulder": (0, 1.45, .2),
         "elbow": (0, 1.17, .22), "wrist": (0, .91, .23), "hand": (0, .83, .23)}


def standing(frames=30):
    row = []
    for name in SMPL_NAMES:
        side, _, part = name.partition("_")
        x, y, z = _REST[part or side]
        row.append((x, y, -z if side == "left" else z))
    return np.repeat(np.array(row, float)[None], frames, axis=0)


def at(name):
    return SMPL_NAMES.index(name)


def swing(points, joints, pivot, angles, axis=2):
    """Rotate ``joints`` about ``pivot`` by a per-frame angle (radians) about a world axis."""
    out = points.copy()
    a, b = [i for i in range(3) if i != axis]
    cos, sin = np.cos(angles), np.sin(angles)
    for name in joints:
        offset = points[:, at(name)] - points[:, at(pivot)]
        turned = offset.copy()
        turned[:, a] = cos * offset[:, a] - sin * offset[:, b]
        turned[:, b] = sin * offset[:, a] + cos * offset[:, b]
        out[:, at(name)] = points[:, at(pivot)] + turned
    return out


def bone_lengths(points):
    from exercise_motion_v2.contracts import SMPL_PARENTS
    return np.stack([np.linalg.norm(points[:, j] - points[:, p], axis=1)
                     for j, p in enumerate(SMPL_PARENTS) if p >= 0], axis=1)
