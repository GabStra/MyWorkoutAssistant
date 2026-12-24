"""Source-2D-guided articulation fit: rigid bones rotated per frame to meet image-plane observations.

Every bone keeps its length exactly (only its rotation is a variable). The image constrains camera
x/y only; depth keeps a weak reconstruction prior. Smoothness enters as hinge penalties on
root-relative speed, acceleration and jerk that never flatten motion already present in the source.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import csr_matrix, diags, eye, hstack, kron, vstack
from scipy.spatial.transform import Rotation

POSE_SCALE_RATIO = 0.02
DEPTH_PRIOR_WEIGHT = 0.05
ROTATION_PRIOR_WEIGHT = 0.03
CORE_DISTANCE_WEIGHT = 20.0
DIRECTION_SCALE = 0.2
SPEED_BODY_RATE, ACCEL_BODY_RATE, JERK_BODY_RATE = 0.03, 0.012, 1.0   # per 30 Hz frame, in body scale
LIMIT_MARGIN = 1.05
CORRECTION_CUTOFF_HZ = 3.0   # the motion bandwidth kept after the fit; anything faster is tracker jitter
INIT_SMOOTH_SECONDS = 0.10
HOLD_WEIGHT = 5.0   # per pose scale: how firmly a supported joint is kept within its slack of one place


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
    holds: tuple[tuple[int, np.ndarray], ...] = ()  # (joint, (T,) mask) that stays at one place over the mask
    slack: float = 0.0                              # how far a held joint may be from that place for free

    @property
    def moved(self):
        return [c for _, c in self.edges] + [self.root]

    @property
    def width(self):
        return 3 * len(self.edges) + 3

    @property
    def size(self):
        """Length of the solved vector: per-frame values, then the one place of each hold."""
        return len(self.points) * self.width + 3 * len(self.holds)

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
    params = values[:count * problem.width].reshape(count, problem.width)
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


def correction_stiffness(times):
    """Weight per second-difference that halves a correction varying at CORRECTION_CUTOFF_HZ.

    The image terms judge each frame alone, so without this the detector's jitter is copied into the motion.
    The reconstruction's own movement is untouched: only the change made to it is held smooth.
    """
    rate = 1.0 / float(np.median(np.diff(times)))
    half = 2.0 * np.sin(np.pi * min(CORRECTION_CUTOFF_HZ / rate, 0.4))
    return 1.0 / (half * half) / (rate * rate)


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
    stiffness = correction_stiffness(problem.times) / pose_scale
    motion, places = len(problem.points) * problem.width, _hold_origins(problem)

    def residual(values):
        p = decode(values, problem)
        velocity, acceleration, jerk = _derivatives(p[:, moved] - root_path, problem.times)
        pose = (p[:, moved] - problem.target[:, moved]) * sqrt_w / pose_scale
        pose[:, :, 2] = DEPTH_PRIOR_WEIGHT * (p[:, moved, 2] - problem.points[:, moved, 2]) / pose_scale
        correction = _derivatives(p[:, moved] - problem.points[:, moved], problem.times)[1]
        blocks = [pose.ravel(), ROTATION_PRIOR_WEIGHT * values[:motion], (stiffness * correction).ravel(),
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
        for (joint, mask), place, offset in zip(problem.holds, places, values[motion:].reshape(-1, 3)):
            blocks.append((HOLD_WEIGHT / pose_scale * _excess(p[mask, joint] - place - offset, problem.slack)[0]).ravel())
        return np.concatenate(blocks)
    return residual


def _hold_origins(problem):
    """Where each hold's place starts: the input's own mean over the held frames."""
    return [np.mean(problem.points[mask, joint], axis=0) for joint, mask in problem.holds]


def _excess(away, slack):
    """(residual, d residual / d away) for (N, 3) offsets from a place: the part beyond ``slack``."""
    length = np.maximum(_norm(away), 1e-12)
    keep = np.maximum(1.0 - slack / length, 0.0)
    unit = away / length[:, None]
    local = keep[:, None, None] * np.eye(3) + ((keep > 0) * slack / length)[:, None, None] * unit[:, :, None] * unit[:, None, :]
    return away * keep[:, None], local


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


def _skew(v):
    out = np.zeros((*v.shape[:-1], 3, 3))
    out[..., 0, 1], out[..., 0, 2] = -v[..., 2], v[..., 1]
    out[..., 1, 0], out[..., 1, 2] = v[..., 2], -v[..., 0]
    out[..., 2, 0], out[..., 2, 1] = -v[..., 1], v[..., 0]
    return out


def bone_derivatives(rotvecs, bones_):
    """d(exp(r) b)/dr = -R [b]x Jr(r) for (N, 3) rotation vectors and bones -> (N, 3, 3)."""
    angle = np.linalg.norm(rotvecs, axis=1)
    small = angle < 1e-3
    safe = np.where(small, 1.0, angle)
    first = np.where(small, 0.5 - angle ** 2 / 24, (1 - np.cos(safe)) / safe ** 2)
    second = np.where(small, 1 / 6 - angle ** 2 / 120, (safe - np.sin(safe)) / safe ** 3)
    cross = _skew(rotvecs)
    right = np.eye(3) - first[:, None, None] * cross + second[:, None, None] * (cross @ cross)
    return -Rotation.from_rotvec(rotvecs).as_matrix() @ _skew(bones_) @ right


def position_jacobian_function(problem):
    """values -> sparse d(points)/d(values), rows ordered (frame, joint, axis). The layout is built once."""
    count, joints, width = len(problem.points), problem.points.shape[1], problem.width
    n_edge, frames = len(problem.edges), np.arange(len(problem.points))
    chain, rooted = {problem.root: []}, {problem.root}
    for k, (parent, child) in enumerate(problem.edges):
        chain[child] = chain.get(parent, []) + [k]
        rooted.discard(child)
        if parent in rooted:
            rooted.add(child)
    links = [(j, k) for j, ks in chain.items() for k in ks]
    rows = [(frames[:, None, None] * joints * 3 + j * 3 + np.arange(3)[None, :, None] + np.zeros((1, 1, 3), int)).ravel()
            for j, _ in links]
    cols = [(frames[:, None, None] * width + 3 * k + np.arange(3)[None, None, :] + np.zeros((1, 3, 1), int)).ravel()
            for _, k in links]
    shift_rows = [frames * joints * 3 + j * 3 + a for j in rooted for a in (0, 1)]
    shift_cols = [frames * width + 3 * n_edge + a for j in rooted for a in (0, 1)]
    index = (np.concatenate(rows + shift_rows), np.concatenate(cols + shift_cols))
    ones = np.ones(count * 2 * len(rooted))
    edge_of_link = np.array([k for _, k in links])
    bones_ = problem.bones.reshape(-1, 3)

    def jacobian(values):
        rotvecs = values.reshape(count, width)[:, :3 * n_edge].reshape(-1, 3)
        local = bone_derivatives(rotvecs, bones_).reshape(count, n_edge, 3, 3)
        data = np.concatenate([local[:, edge_of_link].transpose(1, 0, 2, 3).ravel(), ones])
        return csr_matrix((data, index), shape=(count * joints * 3, count * width))
    return jacobian


def _rows_times(weights, source, rows):
    """Sparse matrix whose row i is sum_a weights[i, a] * source[rows[i, a]]."""
    n, k = weights.shape
    select = csr_matrix((weights.ravel(), rows.ravel(), np.arange(0, n * k + 1, k)), shape=(n, source.shape[0]))
    return select @ source


def _time_operators(times):
    count = len(times)

    def difference(n):
        return diags([-np.ones(n - 1), np.ones(n - 1)], (0, 1), shape=(n - 1, n))

    dt = np.diff(times)
    first = diags(1 / dt) @ difference(count)
    second = diags(1 / ((dt[:-1] + dt[1:]) * 0.5)) @ difference(count - 1) @ first
    third = diags(1 / ((times[3:] - times[:-3]) / 3)) @ difference(count - 2) @ second
    return first, second, third


def jacobian_function(problem):
    """Exact sparse Jacobian of ``residual_function``, block for block in the same row order."""
    count, joints, moved = len(problem.points), problem.points.shape[1], problem.moved
    scale, limits, pose_scale = problem.scale, motion_limits(problem), problem.scale * POSE_SCALE_RATIO
    positions = position_jacobian_function(problem)
    frames = np.arange(count)
    moved_rows = (frames[:, None, None] * joints * 3 + np.array(moved)[None, :, None] * 3 + np.arange(3)).ravel()
    root_path = problem.points[:, problem.root:problem.root + 1]
    axis_weight = np.ones((count, len(moved), 3)) * np.sqrt(problem.weights)[..., None] / pose_scale
    axis_weight[:, :, 2] = DEPTH_PRIOR_WEIGHT / pose_scale
    prior = ROTATION_PRIOR_WEIGHT * eye(count * problem.width, format="csr")
    time_ops = [kron(op, eye(3 * len(moved)), format="csr") for op in _time_operators(problem.times)]
    pairs = [(a, b) for a in problem.core for b in problem.core if a < b]
    directions = _direction_evidence(problem)
    motion = count * problem.width

    def joint_rows(joint, axes):
        return frames[:, None] * joints * 3 + joint * 3 + np.arange(axes)

    def hinge(matrix, vectors, limit, per_unit):
        length = _norm(vectors)
        gain = per_unit * (length > limit) / np.where(length > 0, length, 1.0)
        rows = np.arange(vectors.size).reshape(-1, 3)
        return _rows_times((vectors * gain[..., None]).reshape(-1, 3), matrix, rows)

    def jacobian(values):
        p = decode(values, problem)
        full = positions(values[:motion])
        chosen = full[moved_rows]
        derivs = _derivatives(p[:, moved] - root_path, problem.times)
        matrices = [op @ chosen for op in time_ops]
        velocity, acceleration, jerk = derivs
        stiffness = correction_stiffness(problem.times) / pose_scale
        blocks = [diags(axis_weight.ravel()) @ chosen, prior, stiffness * matrices[1],
                  hinge(matrices[0], velocity, limits.speed, 100 / (scale * SPEED_BODY_RATE * 30)),
                  hinge(matrices[1], acceleration, limits.acceleration, 100 / (scale * ACCEL_BODY_RATE * 30 ** 2)),
                  hinge(matrices[2], jerk, limits.jerk_rms[None, :], 1 / limits.jerk_rms[None, :]),
                  hinge(matrices[2], jerk, limits.local_jerk, 100 / limits.local_jerk)]
        for a, b in pairs:
            vector = p[:, a] - p[:, b]
            unit = vector / np.maximum(_norm(vector)[:, None], 1e-300) * (CORE_DISTANCE_WEIGHT / pose_scale)
            blocks.append(_rows_times(np.hstack([unit, -unit]), full,
                                      np.hstack([joint_rows(a, 3), joint_rows(b, 3)])))
        for a, b, _, evidence in directions:
            vector = p[:, b, :2] - p[:, a, :2]
            length = _norm(vector)
            clipped = np.maximum(length, 1e-12)
            unit = vector / clipped[:, None]
            tangent = np.eye(2) - unit[:, :, None] * unit[:, None, :] * (length >= 1e-12)[:, None, None]
            local = tangent * (evidence / (clipped * DIRECTION_SCALE))[:, None, None]
            rows = np.hstack([joint_rows(b, 2), joint_rows(a, 2)])
            blocks.append(_rows_times(np.concatenate([local, -local], axis=2).reshape(-1, 4), full,
                                      np.repeat(rows, 2, axis=0)))
        rows = vstack(blocks, format="csr")
        if not problem.holds:
            return rows
        columns = 3 * len(problem.holds)
        rows = hstack([rows, csr_matrix((rows.shape[0], columns))], format="csr")
        offsets, held = values[motion:].reshape(-1, 3), []
        for k, ((joint, mask), place) in enumerate(zip(problem.holds, _hold_origins(problem))):
            at = joint_rows(joint, 3)[mask]
            local = _excess(p[mask, joint] - place - offsets[k], problem.slack)[1] * (HOLD_WEIGHT / pose_scale)
            moved_by = _rows_times(local.reshape(-1, 3), full, np.repeat(at, 3, axis=0))
            anchor = csr_matrix((-local.ravel(), (np.repeat(np.arange(at.size), 3),
                                                  3 * k + np.tile(np.arange(3), at.size))), shape=(at.size, columns))
            held.append(hstack([moved_by, anchor]))
        return vstack([rows, *held], format="csr")
    return jacobian


def fit_articulation(problem, fps, *, max_evaluations=80, lsmr_iterations=100):
    """Solve the trajectory; returns (points (T, J, 3), FitReport). Unimproved fits return the input."""
    residual = residual_function(problem)
    zero = np.zeros(problem.size)
    initial_cost = float(np.sum(residual(zero) ** 2))
    start = np.concatenate([initial_guess(problem, fps), np.zeros(3 * len(problem.holds))])
    if float(np.sum(residual(start) ** 2)) > initial_cost:
        start = zero
    solved = least_squares(residual, start, jac=jacobian_function(problem), method="trf",
                           tr_solver="lsmr", max_nfev=max_evaluations, ftol=1e-5, xtol=None, gtol=1e-5,
                           tr_options={"maxiter": lsmr_iterations}, x_scale=1.0)
    final_cost = float(np.sum(solved.fun ** 2))
    report = FitReport(final_cost < initial_cost, int(solved.nfev), initial_cost, final_cost)
    return (decode(solved.x, problem) if report.applied else problem.points), report
