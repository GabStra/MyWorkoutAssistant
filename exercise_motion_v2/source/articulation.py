"""Source-2D-guided articulation fit: rigid bones rotated per frame to meet image-plane observations.

Every bone keeps its length exactly (only its rotation is a variable). The image constrains camera
x/y only; depth keeps a weak reconstruction prior. Smoothness enters as hinge penalties on
root-relative speed, acceleration and jerk that never flatten motion already present in the source.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import diags, eye, kron, vstack
from scipy.spatial.transform import Rotation

POSE_SCALE_RATIO = 0.02
DEPTH_PRIOR_WEIGHT = 0.05
ROTATION_PRIOR_WEIGHT = 0.03
CORE_DISTANCE_WEIGHT = 20.0
DIRECTION_SCALE = 0.2
SPEED_BODY_RATE, ACCEL_BODY_RATE, JERK_BODY_RATE = 0.03, 0.012, 1.0   # per 30 Hz frame, in body scale
LIMIT_MARGIN = 1.05
INIT_SMOOTH_SECONDS = 0.10


@dataclass(frozen=True)
class FitReport:
    applied: bool
    evaluations: int
    initial_cost: float
    final_cost: float


@dataclass(frozen=True)
class Problem:
    """Camera-frame trajectory, its rigid bones and the image observations to meet."""
    points: np.ndarray            # (T, J, 3) reconstruction in camera frame
    times: np.ndarray             # (T,)
    edges: tuple[tuple[int, int], ...]   # (parent, child), parents before children
    root: int
    target: np.ndarray            # (T, J, 3) observed xy where seen, reconstruction elsewhere
    weights: np.ndarray           # (T, M) over moved = children of edges + root
    core: tuple[int, ...]         # joints whose mutual distances stay rigid
    segments: tuple[tuple[int, int], ...]  # joint pairs whose image direction is observed

    @property
    def moved(self):
        return [c for _, c in self.edges] + [self.root]

    @property
    def width(self):
        return 3 * len(self.edges) + 3

    @property
    def scale(self):
        spread = np.linalg.norm(self.points[:, :, None] - self.points[:, None], axis=-1)
        return max(float(np.median(spread.max(axis=(1, 2)))), 0.01)

    @property
    def bones(self):
        return np.stack([self.points[:, c] - self.points[:, p] for p, c in self.edges], axis=1)


def decode(values, problem):
    """Joint positions (T, J, 3) from per-frame bone rotation vectors and a root x/y offset."""
    count, n_bone = len(problem.points), 3 * len(problem.edges)
    params = values.reshape(count, problem.width)
    rotated = Rotation.from_rotvec(params[:, :n_bone].reshape(-1, 3)).apply(
        problem.bones.reshape(-1, 3)).reshape(problem.bones.shape)
    points = problem.points.copy()
    shift = params[:, n_bone:].copy()
    shift[:, 2] = 0.0  # depth is unobserved: keep the reconstruction prior on the optical axis
    points[:, problem.root] += shift
    for k, (parent, child) in enumerate(problem.edges):
        points[:, child] = points[:, parent] + rotated[:, k]
    return points


def _norm(v):
    return np.sqrt(np.einsum("...i,...i->...", v, v))


def _derivatives(points, times):
    dt = np.diff(times)
    velocity = np.diff(points, axis=0) / dt[:, None, None]
    acceleration = np.diff(velocity, axis=0) / ((dt[:-1] + dt[1:]) * 0.5)[:, None, None]
    jerk = np.diff(acceleration, axis=0) / ((times[3:] - times[:-3]) / 3)[:, None, None]
    return velocity, acceleration, jerk


@dataclass(frozen=True)
class Limits:
    speed: np.ndarray
    acceleration: np.ndarray
    jerk_rms: np.ndarray
    local_jerk: float


def motion_limits(problem):
    """Physical rate limits from the reconstruction's own motion (existing fast motion is not flattened)."""
    scale = problem.scale
    relative = problem.points[:, problem.moved] - problem.points[:, problem.root:problem.root + 1]
    # Legacy fits root translation, so the reference is the original root path (constant per frame).
    velocity, acceleration, jerk = _derivatives(relative, problem.times)
    return Limits(
        speed=np.maximum(_norm(velocity) * LIMIT_MARGIN, scale * SPEED_BODY_RATE * 30),
        acceleration=np.maximum(_norm(acceleration) * LIMIT_MARGIN, scale * ACCEL_BODY_RATE * 30 ** 2),
        jerk_rms=np.maximum(np.sqrt(np.mean(jerk ** 2, axis=(0, 2))), scale * JERK_BODY_RATE * 30),
        local_jerk=2 * 0.008 * scale * 30 ** 3)


def _direction_evidence(problem):
    """Observed image direction and evidence of each projected segment: [(a, b, unit (T,2), evidence (T,))]."""
    slot = {j: m for m, j in enumerate(problem.moved)}
    span = np.max(np.ptp(problem.target[:, problem.moved, :2], axis=1), axis=-1)
    found = []
    for a, b in problem.segments:
        vector = problem.target[:, b, :2] - problem.target[:, a, :2]
        length = np.linalg.norm(vector, axis=-1)
        evidence = np.sqrt(np.minimum(problem.weights[:, slot[a]], problem.weights[:, slot[b]]) * (length > span * 0.07))
        found.append((a, b, vector / np.maximum(length[:, None], 1e-12), evidence))
    return found


def residual_function(problem):
    """Closure values -> concatenated residual vector (cost = its squared norm)."""
    scale, limits = problem.scale, motion_limits(problem)
    moved, pose_scale = problem.moved, problem.scale * POSE_SCALE_RATIO
    root_path = problem.points[:, problem.root:problem.root + 1]
    sqrt_w = np.sqrt(problem.weights)[..., None]
    pairs = [(a, b) for a in problem.core for b in problem.core if a < b]
    rigid = [np.linalg.norm(problem.points[:, a] - problem.points[:, b], axis=-1) for a, b in pairs]
    directions = _direction_evidence(problem)

    def residual(values):
        p = decode(values, problem)
        velocity, acceleration, jerk = _derivatives(p[:, moved] - root_path, problem.times)
        pose = (p[:, moved] - problem.target[:, moved]) * sqrt_w / pose_scale
        pose[:, :, 2] = DEPTH_PRIOR_WEIGHT * (p[:, moved, 2] - problem.points[:, moved, 2]) / pose_scale
        blocks = [pose.ravel(), ROTATION_PRIOR_WEIGHT * values,
                  (100 * np.maximum(_norm(velocity) - limits.speed, 0) / (scale * SPEED_BODY_RATE * 30)).ravel(),
                  (100 * np.maximum(_norm(acceleration) - limits.acceleration, 0) / (scale * ACCEL_BODY_RATE * 30 ** 2)).ravel(),
                  (np.maximum(_norm(jerk) - limits.jerk_rms[None, :], 0) / limits.jerk_rms[None, :]).ravel(),
                  (100 * np.maximum(_norm(jerk) - limits.local_jerk, 0) / limits.local_jerk).ravel()]
        blocks += [CORE_DISTANCE_WEIGHT * (np.linalg.norm(p[:, a] - p[:, b], axis=-1) - ref) / pose_scale
                   for (a, b), ref in zip(pairs, rigid)]
        for a, b, unit, evidence in directions:
            vector = p[:, b, :2] - p[:, a, :2]
            now = vector / np.maximum(_norm(vector)[:, None], 1e-12)
            blocks.append(((now - unit) * evidence[:, None] / DIRECTION_SCALE).ravel())
        return np.concatenate(blocks)
    return residual


def _smooth_rotations(rotations, radius):
    """Gaussian-weighted quaternion mean over +/-radius frames (no +/-pi branch cuts)."""
    out = []
    for i in range(len(rotations)):
        lo, hi = max(0, i - radius), min(len(rotations), i + radius + 1)
        offsets = np.arange(lo, hi) - i
        out.append(rotations[lo:hi].mean(weights=np.exp(-0.5 * (offsets / max(radius / 2.0, 1.0)) ** 2)).as_quat())
    return Rotation.from_quat(out)


def _down_rotation(vectors):
    """Shortest rotation from the -y axis onto each vector."""
    direction = vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    down = np.broadcast_to([0.0, -1.0, 0.0], direction.shape)
    cross = np.cross(down, direction)
    sine = np.linalg.norm(cross, axis=1)
    axes = cross / np.maximum(sine[:, None], 1e-12)
    cosine = np.clip(np.sum(down * direction, axis=1), -1.0, 1.0)
    axes[(sine < 1e-9) & (cosine < 0)] = [1.0, 0.0, 0.0]
    return Rotation.from_rotvec(axes * np.arctan2(sine, cosine)[:, None])


def initial_guess(problem, fps):
    """Per-bone rotation taking each reconstruction bone onto its observed direction, held where unobserved."""
    bones, rotations = problem.bones, []
    for k, (parent, child) in enumerate(problem.edges):
        wanted = problem.target[:, child] - problem.target[:, parent]
        quats = (_down_rotation(wanted) * _down_rotation(bones[:, k]).inv()).as_quat()
        seen = np.flatnonzero(problem.weights[:, k] > 0)
        if len(seen):
            for i in np.flatnonzero(problem.weights[:, k] == 0):
                quats[i] = quats[seen[np.argmin(abs(problem.times[seen] - problem.times[i]))]]
        else:
            quats[:] = [0.0, 0.0, 0.0, 1.0]
        rotations.append(_smooth_rotations(Rotation.from_quat(quats), max(1, round(fps * INIT_SMOOTH_SECONDS))).as_rotvec())
    return np.column_stack([np.stack(rotations, axis=1).reshape(len(problem.points), -1),
                            np.zeros((len(problem.points), 3))]).ravel()


def _ancestor_mask(problem, joint):
    """Variable columns a joint's position depends on: its ancestor bones and the root offset."""
    parent_edge = {c: (p, k) for k, (p, c) in enumerate(problem.edges)}
    mask = np.zeros(problem.width)
    mask[3 * len(problem.edges):] = 1
    while joint in parent_edge:
        joint, k = parent_edge[joint]
        mask[3 * k:3 * k + 3] = 1
    return mask


def jacobian_sparsity(problem):
    """Row blocks in the exact order of ``residual_function``; each row lists the variables it reads."""
    count = len(problem.points)
    masks = np.array([_ancestor_mask(problem, j) for j in problem.moved])

    def band(order, spatial):
        temporal = diags([np.ones(count - order)] * (order + 1), range(order + 1), shape=(count - order, count))
        return kron(temporal, spatial, format="csr")

    pair_masks = [np.maximum(_ancestor_mask(problem, a), _ancestor_mask(problem, b))[None, :]
                  for a in problem.core for b in problem.core if a < b]
    blocks = [band(0, np.repeat(masks, 3, axis=0)), band(0, eye(problem.width)),
              band(1, masks), band(2, masks), band(3, masks), band(3, masks)]
    blocks += [band(0, m) for m in pair_masks]
    blocks += [band(0, np.tile(np.maximum(_ancestor_mask(problem, a), _ancestor_mask(problem, b)), (2, 1)))
               for a, b in problem.segments]
    return vstack(blocks, format="csr")


def fit_articulation(problem, fps, *, max_evaluations=80, lsmr_iterations=100):
    """Solve the trajectory; returns (points (T, J, 3), FitReport). Unimproved fits return the input."""
    residual = residual_function(problem)
    zero = np.zeros(len(problem.points) * problem.width)
    initial_cost = float(np.sum(residual(zero) ** 2))
    start = initial_guess(problem, fps)
    if float(np.sum(residual(start) ** 2)) > initial_cost:
        start = zero
    solved = least_squares(residual, start, jac_sparsity=jacobian_sparsity(problem), method="trf",
                           tr_solver="lsmr", max_nfev=max_evaluations, ftol=1e-5, xtol=None, gtol=1e-5,
                           tr_options={"maxiter": lsmr_iterations}, x_scale=1.0)
    final_cost = float(np.sum(solved.fun ** 2))
    report = FitReport(final_cost < initial_cost, int(solved.nfev), initial_cost, final_cost)
    return (decode(solved.x, problem) if report.applied else problem.points), report
