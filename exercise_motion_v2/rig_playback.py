"""SMPL joint keys to local rotations and production limited quaternion Hermite playback."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from .contracts import SMPL_NAMES, SMPL_PARENTS

INTERPOLATION = "limited_quaternion_hermite_v2"


def _norm(x):
    return np.linalg.norm(x, axis=-1, keepdims=True)


def _dot(a, b):
    return np.sum(a * b, axis=-1, keepdims=True)


def _swing(directions):
    """Shortest swings from a common rest axis, chosen away from antipodal samples."""
    mean = np.mean(directions, axis=0)
    candidates = np.vstack([mean / max(np.linalg.norm(mean), 1e-12), np.eye(3), -np.eye(3)])
    axis = candidates[np.argmax(np.min(directions @ candidates.T, axis=0))]
    if np.linalg.norm(axis) < .99:
        axis = directions[0]
    q = np.column_stack((np.cross(axis, directions), 1 + directions @ axis))
    if np.any(_norm(q) < 1e-10):
        raise ValueError("ambiguous antipodal rig rotation")
    return axis, Rotation.from_quat(q)


def fixed_rig(points: np.ndarray, names) -> dict:
    """Encode fitted keys without estimating twist from unobserved rotations."""
    if tuple(names) != SMPL_NAMES or not len(points) or not np.isfinite(points).all():
        raise ValueError("expected finite SMPL-24 keys")
    offsets = np.zeros_like(points[0], dtype=float)
    world = [Rotation.identity(len(points))]
    coordinates = [points[:, 0]]
    for j, parent in enumerate(SMPL_PARENTS[1:], 1):
        bone = points[:, j] - points[:, parent]
        lengths = _norm(bone)
        if lengths.min() < 1e-9 or np.ptp(lengths) > 1e-9:
            raise ValueError(f"non-rigid playback bone: {names[j]}")
        axis, rotation = _swing(bone / lengths)
        offsets[j] = axis * lengths[0]
        world.append(rotation)
        coordinates.append((world[parent].inv() * rotation).as_rotvec())
    return dict(version=1, jointNames=list(names), parents=list(SMPL_PARENTS),
                order=list(range(len(names))), offsets=offsets.tolist(), interpolation=INTERPOLATION,
                rotationJointNames=list(names[1:]), coordinates=np.column_stack(coordinates).tolist())


def _tangents(track, wrap, quaternion):
    prev, nxt = np.roll(track, 1, axis=0), np.roll(track, -1, axis=0)
    if not wrap:
        prev[0], nxt[-1] = track[0], track[-1]
    if quaternion:
        prev *= np.where(_dot(prev, track) < 0, -1, 1)
        nxt *= np.where(_dot(nxt, track) < 0, -1, 1)
    a, b = track - prev, nxt - track
    if quaternion:
        a -= _dot(a, track) * track
        b -= _dot(b, track) * track
    mean = (a + b) * .5
    x, y = _norm(a), _norm(b)
    limit = np.minimum(1, 2 * np.minimum(x, y) / np.maximum(_norm(mean), 1e-12))
    alignment = np.clip(_dot(a, b) / np.maximum(x * y, 1e-12), 0, 1)
    return mean * limit * alignment


def _hermite(track, cursors, wrap, quaternion=False):
    pos = cursors % len(track) if wrap else np.clip(cursors, 0, len(track) - 1)
    i = np.floor(pos).astype(int)
    j = (i + 1) % len(track) if wrap else np.minimum(i + 1, len(track) - 1)
    t = (pos - i).reshape((-1,) + (1,) * (track.ndim - 1))
    tangent = _tangents(track, wrap, quaternion)
    sign = np.where(_dot(track[i], track[j]) < 0, -1, 1) if quaternion else 1
    out = ((2*t**3 - 3*t**2 + 1) * track[i] + (t**3 - 2*t**2 + t) * tangent[i]
           + sign * ((3*t**2 - 2*t**3) * track[j] + (t**3 - t**2) * tangent[j]))
    return out / _norm(out) if quaternion else out


def _neck_socket(points):
    """Match the production viewer's collar-relative neck projection, keeping head offset intact."""
    neck, head, left, right, parent = (SMPL_NAMES.index(n) for n in
                                      ("neck", "head", "left_collar", "right_collar", "spine3"))
    across = points[:, right] - points[:, left]
    width = _norm(across)
    lateral = across / np.maximum(width, 1e-12)
    center = _dot((points[:, left] + points[:, right]) * .5 - points[:, parent], lateral)
    bone = points[:, neck] - points[:, parent]
    component = _dot(bone, lateral)
    limit = .0599 * width
    length = _norm(bone)
    corrected = np.clip(center + np.clip(component - center, -limit, limit), -length, length)
    other = bone - component * lateral
    if np.any((_norm(other) < 1e-12) & (np.abs(component - center) > limit)):
        raise ValueError("degenerate neck socket")
    target = other * np.sqrt(np.maximum(0, length**2 - corrected**2)) / np.maximum(_norm(other), 1e-12)
    shift = target + corrected * lateral - bone
    points[:, neck] += shift
    points[:, head] += shift


def sample_rig(rig: dict, cursors: np.ndarray, wrap: bool) -> np.ndarray:
    """Evaluate native v2 tracks. Never silently ignore legacy contact or phase bindings."""
    if (rig["interpolation"] != INTERPOLATION or tuple(rig["jointNames"]) != SMPL_NAMES
            or tuple(rig["parents"]) != SMPL_PARENTS or tuple(rig["rotationJointNames"]) != SMPL_NAMES[1:]
            or any(key in rig for key in ("materialPhaseTrack", "materialFrames", "contactFootTracks"))):
        raise ValueError("unsupported fixed rig binding")
    coords = np.asarray(rig["coordinates"])
    roots = _hermite(coords[:, :3], cursors, wrap)
    local = Rotation.from_rotvec(coords[:, 3:].reshape(-1, 3)).as_quat().reshape(len(coords), -1, 4)
    quats = _hermite(local, cursors, wrap, quaternion=True)
    offsets = np.asarray(rig["offsets"])
    world = [Rotation.identity(len(cursors))]
    points = [roots]
    for j, parent in enumerate(SMPL_PARENTS[1:], 1):
        world.append(world[parent] * Rotation.from_quat(quats[:, j - 1]))
        points.append(points[parent] + world[j].apply(offsets[j]))
    result = np.stack(points, axis=1)
    _neck_socket(result)
    return result
