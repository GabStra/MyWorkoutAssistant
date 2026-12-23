"""Residual terms of the fit with lazy analytic Jacobians. Pure functions of arrays.

``Kinematics`` carries joints (T, J, 3) and ``jac`` (T, J, 3, N): d joint / d rig parameter of that frame.
A term returns ``(residual (R,), jacobian_fn)``; ``jacobian_fn()`` builds the per-frame row groups of
``fit.normal`` only when the solver accepts a step. An inapplicable term returns zero rows. Terms whose sigma is 0 are off.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import Callable

import numpy as np

from exercise_motion_v2.fit.body import body_basis, body_relative, hold_weights, settling_speed

# Values below come from the legacy fitting/anatomy package (anatomy_constraints.py, articulation_bounds.py):
HINGE_TOLERANCE_RAD = {"knee": np.deg2rad(10.0), "elbow": np.deg2rad(15.0)}  # ARTICULATIONS tolerances
SPAN_SUFFIXES = ("hip", "shoulder")      # SPAN_JOINT_PAIRS
SPAN_TOLERANCE_RATIO, SPAN_TOLERANCE_M = 0.12, 0.03  # SPAN_TOLERANCE_RATIO / SPAN_TOLERANCE_METERS
SPAN_ACTIVATION = 0.8                    # SPAN_FIT_ACTIVATION_FRACTION
SETTLING_GROWTH, SETTLING_FLOOR = 1.1, 0.003  # settling_limit = max(1.1 * source, .003)
TORSO_JOINTS = ("spine1", "spine2", "spine3", "neck", "head")


@dataclass(frozen=True)
class Weights:
    sigma_data_m: float = 0.01         # observation noise scale
    sigma_accel_m: float = 0.05        # tolerated second difference of a joint position
    sigma_contact_m: float = 0.001     # hinge strictness for penetration / gap
    sigma_hold_m: float = 0.005        # tolerated horizontal drift of a joint inside one contact span
    sigma_mirror: float = 0.0          # >0 softly ties left/right bone elevation (mirrored canonical rigs)
    sigma_bend_rad: float = 0.02       # hinge envelope strictness (0 = off)
    sigma_span_m: float = 0.005        # span stability strictness (0 = off)
    settling_weight: float = 50.0      # legacy settling row weight (0 = off)
    sigma_sagittal_m: float = 0.0      # >0 pulls the spine/neck/head into the sagittal plane (0 = off)


class Kinematics:
    """Joint positions plus a Jacobian that is built on first use (residual-only trials never pay for it)."""

    def __init__(self, joints: np.ndarray, jac_fn: Callable[[], np.ndarray], unknowns: int):
        self.joints, self.unknowns, self._jac_fn = joints, unknowns, jac_fn

    @cached_property
    def jac(self) -> np.ndarray:
        return self._jac_fn()


@dataclass(frozen=True)
class Constraints:
    """Index sets and source-derived targets for the structural terms (built once per fit)."""
    hinges: np.ndarray        # (H, 3) parent, joint, child indices
    bend_range: np.ndarray    # (H, 2) allowed bend angle [lo, hi]: source envelope widened by the hinge tolerance
    span_pairs: np.ndarray    # (S, 2) left, right joint indices
    span_targets: np.ndarray  # (S,) source median distance
    torso: np.ndarray         # joint indices
    root: int
    normals: np.ndarray       # (T, 3) source sagittal-plane normals (hip axis)
    names: tuple[str, ...]
    holds: np.ndarray         # (T-1, J, 1) source quiet-interval weights
    settling_scale: float     # 1 / (limit * sqrt(3 * sum(holds))): legacy settling row normalisation


Term = tuple[np.ndarray, Callable[[], np.ndarray]]


def _part(kin: Kinematics, frames: np.ndarray, block: np.ndarray):
    """``block`` (F, ..., N) on ``frames`` (F,) as flat rows with their frame indices."""
    return np.repeat(frames, int(np.prod(block.shape[1:-1]))), block.reshape(-1, kin.unknowns)


def _term(kin: Kinematics, res: np.ndarray, jac_fn: Callable[[], np.ndarray]) -> Term:
    """One row group whose residual frames are the Jacobian frames."""
    return res.ravel(), lambda: [[_part(kin, np.arange(len(res)), jac_fn())]]


def _none(kin: Kinematics) -> Term:
    return np.zeros(0), lambda: []


def _unit(v):
    norm = np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)
    return v / norm, norm[..., 0]


def _bend(points: np.ndarray, hinges: np.ndarray) -> np.ndarray:
    """(T, H) angle between the parent->joint and joint->child directions (0 = straight)."""
    p, h, c = hinges.T
    cosine = np.sum(_unit(points[:, h] - points[:, p])[0] * _unit(points[:, c] - points[:, h])[0], axis=-1)
    return np.arccos(np.clip(cosine, -1.0, 1.0))


def build_constraints(observed: np.ndarray, names: tuple[str, ...], parents: tuple[int, ...], fps: float) -> Constraints:
    """Derive structural index sets and source-relative targets from the observation; no exercise knowledge."""
    index = {n: i for i, n in enumerate(names)}
    hinge_list = [(parents[j], j, c) for j, n in enumerate(names) if n.endswith(tuple(HINGE_TOLERANCE_RAD))
                  for c in [next((k for k, p in enumerate(parents) if p == j), None)] if c is not None and parents[j] >= 0]
    hinges = np.array(hinge_list, dtype=int).reshape(-1, 3)
    tolerance = np.array([HINGE_TOLERANCE_RAD[names[j].rsplit("_", 1)[-1]] for j in hinges[:, 1]])
    bend = _bend(observed, hinges) if len(hinges) else np.zeros((len(observed), 0))
    bend_range = np.stack([np.maximum(bend.min(axis=0) - tolerance, 0.0), bend.max(axis=0) + tolerance], axis=1)
    pair_arr = np.array([(index[n], index["right_" + n[5:]]) for n in names
                         if n.startswith("left_") and n.endswith(SPAN_SUFFIXES) and "right_" + n[5:] in index],
                        dtype=int).reshape(-1, 2)
    targets = np.median(np.linalg.norm(observed[:, pair_arr[:, 0]] - observed[:, pair_arr[:, 1]], axis=2), axis=0)
    hip = (index["right_hip"], index["left_hip"]) if "left_hip" in index and "right_hip" in index else None
    normals = _unit(observed[:, hip[0]] - observed[:, hip[1]])[0] if hip else np.zeros((len(observed), 3))
    holds = hold_weights(observed, names, fps)
    limit = max(settling_speed(observed, names, fps, holds) * SETTLING_GROWTH, SETTLING_FLOOR)
    return Constraints(hinges, bend_range, pair_arr, targets,
                       np.array([index[n] for n in TORSO_JOINTS if n in index], dtype=int), parents.index(-1), normals,
                       names, holds, 1.0 / (limit * np.sqrt(max(3.0 * holds.sum(), 1.0))))


def data_term(kin: Kinematics, observed, confidence, w: Weights) -> Term:
    """Confidence-weighted distance to the observed joints."""
    scale = confidence / w.sigma_data_m
    return _term(kin, (kin.joints - observed) * scale[..., None], lambda: kin.jac * scale[..., None, None])


def smoothness_term(kin: Kinematics, w: Weights) -> Term:
    """Second temporal difference of every joint (nothing for fewer than three frames)."""
    if kin.joints.shape[0] < 3:
        return _none(kin)
    j = kin.joints

    def jac():
        frames = np.arange(len(j) - 2)
        return [[_part(kin, frames + k, kin.jac[k:len(j) - 2 + k] * (factor / w.sigma_accel_m))
                 for k, factor in enumerate((1.0, -2.0, 1.0))]]
    return ((j[2:] - 2 * j[1:-1] + j[:-2]) / w.sigma_accel_m).ravel(), jac


def _contact_blocks(kin: Kinematics, c, joint: int, height: float | np.ndarray, w: Weights):
    """(residual, row-group fn) blocks for one contact: penetration, gap and horizontal hold."""
    span = kin.joints[c.start:c.end + 1, joint]
    target = height[c.start:c.end + 1] if np.ndim(height) else height
    above, sigma = span[:, 1] - target, w.sigma_contact_m
    frames = np.arange(c.start, c.end + 1)
    d = lambda: kin.jac[c.start:c.end + 1, joint]

    def vertical(active):
        return lambda: [_part(kin, frames, active[:, None] * d()[:, 1] / sigma)]

    def hold():
        moved = d()[:, [0, 2]] / w.sigma_hold_m
        anchor = np.broadcast_to(-moved[0], moved[1:].shape)
        return [_part(kin, frames[1:], moved[1:]), _part(kin, np.full(len(frames) - 1, c.start), anchor)]
    return [(np.minimum(above, 0.0) / sigma, vertical(above < 0)),
            (np.maximum(above - c.max_gap_m, 0.0) / sigma, vertical(above > c.max_gap_m)),
            ((span - span[0])[1:, [0, 2]].ravel() / w.sigma_hold_m, hold)]


def contact_term(kin: Kinematics, contacts, names, surfaces, clearance, w: Weights) -> Term:
    """Hinges keep a joint inside [surface + clearance, +max_gap]; x/z hold it still over the span."""
    blocks = []
    for c in contacts:
        surface = surfaces[c.surface]
        target = surface + clearance.get(c.joint, 0.0)
        blocks.extend(_contact_blocks(kin, c, names.index(c.joint), target, w))
        # A toe height alone leaves shoe pitch free to drive the heel through the floor.
        # Track the ankle vertically without pinning its horizontal motion.
        ankle = c.joint.removesuffix("_foot") + "_ankle"
        if c.surface == "floor" and c.joint.endswith("_foot") and ankle in clearance:
            blocks.extend(_contact_blocks(kin, c, names.index(ankle), surface + clearance[ankle], w)[:2])
    if not blocks:
        return _none(kin)
    return (np.concatenate([b[0] for b in blocks]), lambda: [b[1]() for b in blocks])


def _elevation(kin: Kinematics, joint: int, parent: int):
    """Bone elevation (unit-direction y, per frame) and a function giving its derivative."""
    unit, norm = _unit(kin.joints[:, joint] - kin.joints[:, parent])

    def derivative():
        db = kin.jac[:, joint] - kin.jac[:, parent]
        along = np.einsum("tx,txn->tn", unit, db)
        return (db[:, 1] - unit[:, 1:2] * along) / norm[:, None]
    return unit[:, 1], derivative


def mirror_term(kin: Kinematics, parents, pairs, w: Weights) -> Term:
    """Left/right bone elevation difference. Off unless ``sigma_mirror`` > 0 (real asymmetry is kept)."""
    usable = [(l, r) for l, r in pairs if parents[l] >= 0 and parents[r] >= 0]
    if w.sigma_mirror <= 0 or not usable:
        return _none(kin)
    parts = [(_elevation(kin, l, parents[l]), _elevation(kin, r, parents[r])) for l, r in usable]
    res = np.concatenate([(a[0] - b[0]) / w.sigma_mirror for a, b in parts])
    frames = np.arange(len(kin.joints))
    return res, lambda: [[_part(kin, frames, (a[1]() - b[1]()) / w.sigma_mirror)] for a, b in parts]


def _unit_derivative(a: np.ndarray, da: np.ndarray) -> np.ndarray:
    """d(a/|a|) for vectors ``a`` (T,H,3) with derivative ``da`` (T,H,3,N)."""
    unit, norm = _unit(a)
    along = np.einsum("thx,thxn->thn", unit, da)
    return (da - unit[..., None] * along[:, :, None, :]) / norm[..., None, None]


def bend_term(kin: Kinematics, c: Constraints, w: Weights) -> Term:
    """Hinge flexion stays inside the source envelope widened by the legacy knee/elbow tolerance."""
    if w.sigma_bend_rad <= 0 or not len(c.hinges):
        return _none(kin)
    p, h, ch = c.hinges.T
    j = kin.joints
    ua, ub = _unit(j[:, h] - j[:, p])[0], _unit(j[:, ch] - j[:, h])[0]
    cosine = np.clip(np.sum(ua * ub, axis=-1), -1 + 1e-9, 1 - 1e-9)
    theta = np.arccos(cosine)
    low, high = c.bend_range[:, 0], c.bend_range[:, 1]
    excess = np.maximum(theta - high, 0.0) - np.maximum(low - theta, 0.0)  # signed, 0 inside the envelope

    def jac():
        d = kin.jac
        dua = _unit_derivative(j[:, h] - j[:, p], d[:, h] - d[:, p])
        dub = _unit_derivative(j[:, ch] - j[:, h], d[:, ch] - d[:, h])
        dcos = np.einsum("thx,thxn->thn", ub, dua) + np.einsum("thx,thxn->thn", ua, dub)
        return (excess != 0)[..., None] * (-dcos / np.sqrt(1 - cosine ** 2)[..., None]) / w.sigma_bend_rad
    return _term(kin, excess / w.sigma_bend_rad, jac)


def span_term(kin: Kinematics, c: Constraints, w: Weights) -> Term:
    """Bilateral spans (hips, shoulders) may drift only to a fraction of their tolerance from the source."""
    if w.sigma_span_m <= 0 or not len(c.span_pairs):
        return _none(kin)
    left, right = c.span_pairs.T
    offset = kin.joints[:, left] - kin.joints[:, right]
    unit, span = _unit(offset)
    free = SPAN_ACTIVATION * np.maximum(SPAN_TOLERANCE_M, SPAN_TOLERANCE_RATIO * c.span_targets)
    error = span - c.span_targets
    excess = np.maximum(np.abs(error) - free, 0.0)
    jac = lambda: (np.sign(error) * (excess > 0))[..., None] * np.einsum(
        "tsx,tsxn->tsn", unit, kin.jac[:, left] - kin.jac[:, right]) / w.sigma_span_m
    return _term(kin, excess / w.sigma_span_m, jac)


def sagittal_term(kin: Kinematics, c: Constraints, w: Weights) -> Term:
    """Torso joints stay in the source sagittal plane through the root (optional canonical constraint)."""
    if w.sigma_sagittal_m <= 0 or not len(c.torso):
        return _none(kin)
    offset = kin.joints[:, c.torso] - kin.joints[:, c.root][:, None]
    res = np.einsum("tx,tjx->tj", c.normals, offset) / w.sigma_sagittal_m
    jac = lambda: np.einsum("tx,tjxn->tjn", c.normals, kin.jac[:, c.torso] - kin.jac[:, c.root][:, None]) / w.sigma_sagittal_m
    return _term(kin, res, jac)


def _body_jacobian(jac: np.ndarray, c: Constraints, basis, relative):
    """Differentiate the moving torso frame as well as root-relative positions. ``jac``, ``basis`` and
    ``relative`` cover the same frames."""
    frames, joints, _, width = jac.shape
    delta = jac - jac[:, c.root:c.root + 1]
    flat = delta.transpose(0, 2, 1, 3).reshape(frames, 3, joints * width)
    local = (basis.transpose(0, 2, 1) @ flat).reshape(frames, 3, joints, width).transpose(0, 2, 1, 3)
    if not all(n in c.names for n in ("pelvis", "left_hip", "right_hip", "neck")):
        return local

    # In local coordinates the hip vector lies on X and the neck lies in XY.
    # Their derivatives determine the three angular components of the basis.
    left, right, neck = (c.names.index(n) for n in ("left_hip", "right_hip", "neck"))
    hips = local[:, right] - local[:, left]
    span = np.maximum(relative[:, right, 0] - relative[:, left, 0], 1e-12)[:, None]
    wy, wz = -hips[:, 2] / span, hips[:, 1] / span
    height = np.maximum(relative[:, neck, 1:2], 1e-12)
    wx = (local[:, neck, 2] + relative[:, neck, 0:1] * wy) / height
    wx, wy, wz = wx[:, None], wy[:, None], wz[:, None]
    x, y, z = (relative[:, :, i, None] for i in range(3))
    local[:, :, 0] -= wy * z - wz * y  # local -= omega x relative
    local[:, :, 1] -= wz * x - wx * z
    local[:, :, 2] -= wx * y - wy * x
    return local


def settling_term(kin: Kinematics, c: Constraints, fps: float, w: Weights) -> Term:
    """Penalize the same body-relative velocity the settling gate measures."""
    if w.settling_weight <= 0:
        return _none(kin)
    basis = body_basis(kin.joints, c.names)
    relative = body_relative(kin.joints, c.names, basis)
    scale = c.holds * (w.settling_weight * c.settling_scale * fps)
    active = c.holds[..., 0] > 0
    residual = (np.diff(relative, axis=0) * scale)[active]

    def jacobian():
        rows, joint = np.nonzero(active)
        frames = np.union1d(rows, rows + 1)  # only frames inside a quiet interval carry a derivative
        jac = _body_jacobian(kin.jac[frames], c, basis[frames], relative[frames])
        at, factor = np.searchsorted(frames, rows), scale[rows, joint][..., None]
        return [[_part(kin, rows + 1, jac[at + 1, joint] * factor), _part(kin, rows, -jac[at, joint] * factor)]]

    return residual.ravel(), jacobian
