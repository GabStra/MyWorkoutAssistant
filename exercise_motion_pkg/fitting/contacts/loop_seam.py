"""Shared geometric seam quantities for cyclic fitting and playback checks."""
from dataclasses import dataclass

import numpy as np


# ~0.4% of leg length (~3–4 mm). Tighter 0.1% rejected otherwise-valid wraps
# with sub-centimeter hitch that boundary nudging or mild residual still fix.
MAX_STEP_EXCESS_BODY_RATIO = .004
MAX_VELOCITY_MISMATCH_BODY_RATIO = .25
# Body-relative per-frame wrap-step floor applied to distal joints by the
# playback seam-event gate (time-normalised velocity discontinuity). The
# neighbour-relative spatial excess alone hides fast-limb endpoint jumps at
# the wrap, so seam closure targets this authority directly.
SEAM_EVENT_STEP_BODY_LIMIT = .03
# Body-relative velocity-residual (curvature) floor paired with the step floor
# in the same gate: a short wrap step must also not depart abruptly from the
# neighbouring wrap-frame velocities, or the gate still rejects the loop.
SEAM_EVENT_CURVATURE_BODY_LIMIT = .01
# Reject source wraps that cannot become a continuous loop even with Stage-B.
# Stage-B's near-miss bound (~2×) is tighter and only decides whether to polish
# vs try another cycle after a fit; ranking must still surface complete returns
# whose raw support wrap is a few× over limit (often closed by boundary repair).
MAX_RANKED_SOURCE_WRAP_RATIO = 8.0


def seam_errors(points):
    """The last and first poses are adjacent samples, not duplicate endpoints."""
    step = points[0] - points[-1]
    incoming, outgoing = points[-1] - points[-2], points[1] - points[0]
    neighboring = np.maximum(np.linalg.norm(incoming, axis=-1), np.linalg.norm(outgoing, axis=-1))
    excess = np.maximum(np.linalg.norm(step, axis=-1) - 1.25 * neighboring, 0.)
    return step, excess, np.stack((step - incoming, outgoing - step))


def root_relative_seam_errors(points, root_index):
    """Seam rows in the coordinates the playback seam gate measures.

    The gate differentiates every track against the pelvis, so boundary root
    motion cannot fake closure and a root shift cannot hide a limb kink.
    """
    return seam_errors(np.asarray(points, dtype=float)
                       - np.asarray(points, dtype=float)[:, root_index:root_index + 1])


SEAM_EVENT_DISTAL_SUFFIXES = ('elbow', 'wrist', 'hand', 'ankle', 'foot')


def root_continuity_rows(roots, *, fps, scale):
    """Keep every periodic curvature vector under the production root policy."""
    from exercise_motion_pkg.motion_placement import root_motion_quality

    roots = np.asarray(roots, dtype=float)
    policy = root_motion_quality(np.tile(roots, (2, 1)), fps, scale)
    if not policy["available"]:
        raise ValueError("root continuity unavailable")
    curvature = np.diff(np.concatenate((roots[-1:], roots, roots[:1])),
                        n=2, axis=0)
    return (policy["limitMetersAt30Hz"]
            - np.linalg.norm(curvature, axis=1) * (fps / 30.)**2)


@dataclass(frozen=True)
class SpatialMotionOperands:
    """Actual knot seam and dense root operands with candidate-owned stature.

    Neighbour selection and curvature norms are evaluated after interpolation
    of the operands, never by extrapolating their scalar margins.
    """

    knots: np.ndarray
    roots: np.ndarray
    names: tuple
    fps: float
    scale: float
    reference = None

    def __post_init__(self):
        knots = np.array(self.knots, dtype=float, copy=True)
        roots = np.array(self.roots, dtype=float, copy=True)
        names = tuple(self.names)
        if (knots.ndim != 3 or knots.shape[1:] != (len(names), 3)
                or len(knots) < 3 or roots.ndim != 2 or roots.shape[1:] != (3,)
                or len(roots) < 3 or len(set(names)) != len(names)
                or "pelvis" not in names or not np.isfinite(knots).all()
                or not np.isfinite(roots).all() or not np.isfinite(self.fps)
                or self.fps <= 0 or not np.isfinite(self.scale) or self.scale <= 0):
            raise ValueError("invalid spatial motion operands")
        knots.flags.writeable = roots.flags.writeable = False
        object.__setattr__(self, "knots", knots)
        object.__setattr__(self, "roots", roots)
        object.__setattr__(self, "names", names)

    def vector(self):
        return np.r_[self.knots.ravel(), self.roots.ravel(), self.scale]

    def evaluate(self, vector=None):
        values = self.vector() if vector is None else np.asarray(vector, dtype=float)
        if (values.shape != (self.knots.size + self.roots.size + 1,)
                or not np.isfinite(values).all() or values[-1] <= 0):
            raise ValueError("invalid spatial motion operand vector")
        knots = values[:self.knots.size].reshape(self.knots.shape)
        roots = values[self.knots.size:-1].reshape(self.roots.shape)
        scale = float(values[-1])
        rows = np.r_[MAX_STEP_EXCESS_BODY_RATIO * scale - seam_errors(knots)[1],
                     root_continuity_rows(roots, fps=self.fps, scale=scale)]
        return rows[:, None], ("seam_step_excess", "root_continuity")

    def curvature_guard_operands(self, floors):
        """Exact root-continuity cones, including periodic endpoints and scale.

        Root curvature has no branch selection or resampling: the affine
        vector norm is the production constraint itself. Seam-neighbour
        selection still requires the complete nonlinear operand replay.
        """
        from scipy.sparse import csr_matrix
        from exercise_motion_pkg.motion_placement import root_motion_quality

        floors = np.asarray(floors, dtype=float)
        if (floors.shape != (len(self.names) + len(self.roots), 1)
                or not np.isfinite(floors).all()):
            raise ValueError("invalid spatial curvature guard floors")
        # Obtain the scale coefficient from the owning production policy.
        limit = root_motion_quality(
            np.zeros((3, 3)), self.fps, 1.)["limitMetersAt30Hz"]
        rows, columns, entries = [], [], []
        count = len(self.roots)
        for sample in range(count):
            rows.append(4*sample)
            columns.append(len(self.vector())-1)
            entries.append(limit)
            for component in range(3):
                for offset, coefficient in ((-1, 1.), (0, -2.), (1, 1.)):
                    rows.append(4*sample+1+component)
                    columns.append(self.knots.size + ((sample+offset) % count)*3 + component)
                    entries.append(coefficient*(self.fps/30.)**2)
        operator = csr_matrix((entries, (rows, columns)),
                              shape=(4*count, len(self.vector())))
        guards = (operator @ self.vector()).reshape(-1, 4)
        guards[:, 0] -= floors[len(self.names):, 0]
        return guards, operator


@dataclass(frozen=True)
class LoopMotionOperands:
    """Rendered vectors, not tangents of already-selected scalar branches.

    The vector includes stature because the production row owner derives it
    from the candidate. Reference, clock and joint identities remain fixed.
    Evaluation delegates all resampling, coordination, norms and seam/intra
    disjunctions to the production owners below.
    """

    points: np.ndarray
    names: tuple
    reference: np.ndarray | None
    fps: float
    scale: float

    def __post_init__(self):
        points = np.array(self.points, dtype=float, copy=True)
        names = tuple(self.names)
        reference = (None if self.reference is None
                     else np.array(self.reference, dtype=float, copy=True))
        if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
                or len(points) < 3 or "pelvis" not in names
                or len(set(names)) != len(names)
                or not np.isfinite(points).all()
                or not np.isfinite(self.fps) or self.fps <= 0
                or not np.isfinite(self.scale) or self.scale <= 0
                or (reference is not None and
                    (reference.shape != points.shape or not np.isfinite(reference).all()))):
            raise ValueError("invalid loop motion operands")
        points.flags.writeable = False
        if reference is not None:
            reference.flags.writeable = False
        object.__setattr__(self, "points", points)
        object.__setattr__(self, "names", names)
        object.__setattr__(self, "reference", reference)

    def vector(self):
        return np.r_[self.points.ravel(), self.scale]

    def evaluate(self, vector=None, *, branch_out=None):
        values = self.vector() if vector is None else np.asarray(vector, dtype=float)
        if (values.shape != (self.points.size + 1,)
                or not np.isfinite(values).all() or values[-1] <= 0):
            raise ValueError("invalid loop motion operand vector")
        return loop_motion_constraint_rows(
            values[:-1].reshape(self.points.shape), self.names, self.reference,
            fps=self.fps, scale=float(values[-1]), branch_out=branch_out)

    def curvature_guard_operands(self, floors):
        """Sufficient exact cones for currently selected curvature branches.

        This affine construction applies only on the native detector clock.
        Below 30 Hz the production PCHIP resampler is nonlinear; do not pretend
        that an interpolation matrix represents that path. Other OR branches
        remain the responsibility of complete detector replay.
        """
        from scipy.sparse import csr_matrix

        branches = {}
        current, labels = self.evaluate(branch_out=branches)
        floors = np.asarray(floors)
        if floors.shape != current.shape or not np.isfinite(floors).all():
            raise ValueError("invalid curvature guard floors")
        if self.fps < 30.:
            return np.empty((0, 4)), csr_matrix((0, len(self.vector())))
        rows, columns, entries = [], [], []
        count, joint_count, _ = self.points.shape
        root = self.names.index("pelvis")
        guard = 0
        for joint_column, label in enumerate(labels):
            name = label.removeprefix("loop_motion:")
            joint = self.names.index(name)
            branch = branches[name]
            selected = (
                (branch["seam"] & (branch["absoluteBranch"] == 1))
                | (branch["intra"] & (
                    (branch["introducedBranch"] == 0) if branch["referenceEnabled"]
                    else (branch["absoluteBranch"] == 1))))
            for sample in np.flatnonzero(selected):
                key = branch["locations"][sample]
                rows.append(4*guard)
                columns.append(self.points.size)
                entries.append((.01-floors[key, joint_column])/(self.fps/30.)**3)
                for component in range(3):
                    for offset, coefficient in enumerate((.5, -1.5, 1.5, -.5)):
                        frame = (sample+offset) % count
                        for member, sign in ((joint, 1.), (root, -1.)):
                            rows.append(4*guard+1+component)
                            columns.append((frame*joint_count+member)*3+component)
                            entries.append(sign*coefficient)
                guard += 1
        operator = csr_matrix((entries, (rows, columns)),
                              shape=(4*guard, len(self.vector())))
        return (operator @ self.vector()).reshape(-1, 4), operator


def loop_motion_constraint_rows(points, names, reference, *, fps, scale, branch_out=None):
    """Expose the actual seam/intra-clip detector margins on the knot clock.

    Uses the detector's coordination and source-vector branches, not a proxy
    right-leg speed cap or a stricter, absolute-only whole-body seam score.
    """
    from exercise_motion_pkg.motion_metrics import loop_motion_window, track_discontinuity_metrics

    doubled = np.concatenate((points, points), axis=0)
    tracks = {name: doubled[:, i] for i, name in enumerate(names)}
    reference_tracks = None
    if reference is not None:
        repeated = np.concatenate((reference, reference, reference[:1]), axis=0)
        reference_tracks = {name: repeated[:, i] for i, name in enumerate(names)}
    constraints = {}
    metrics = track_discontinuity_metrics(
        tracks, root_joint='pelvis', fps=fps, body_height=scale,
        reference_tracks=reference_tracks, reference_fps=fps,
        constraint_out=constraints, constraints_only=True)
    if not metrics['available']:
        raise ValueError('loop constraint detector unavailable')
    seam_time, tolerance = loop_motion_window(len(points), fps, metrics['evaluationFps'])
    columns = []
    labels = []
    for name, constraint in constraints.items():
        times = constraint['times']
        seam = abs(times-seam_time) <= tolerance
        intra = times < seam_time-tolerance
        rows = np.ones(len(points))
        locations = np.rint(times*fps).astype(int) % len(points)
        np.minimum.at(rows, locations[seam], constraint['absolute'][seam])
        np.minimum.at(rows, locations[intra], constraint['introduced'][intra])
        columns.append(rows)
        labels.append('loop_motion:' + name)
        if branch_out is not None:
            branch_out[name] = dict(
                locations=locations.copy(), seam=seam.copy(), intra=intra.copy(),
                coordinated=constraint['coordinated'].copy(),
                absoluteBranch=constraint['absoluteBranch'].copy(),
                introducedBranch=constraint['introducedBranch'].copy(),
                referenceEnabled=constraint['referenceEnabled'])
    return np.column_stack(columns), labels


def seam_closure_acceptance_score(points, names, *, scale):
    """Worst defect the playback seam-event gate rejects absolutely at a wrap.

    Seam closure must be accepted on the quantity the gate measures: the
    neighbour-relative spatial excess plus, per distal joint, the paired
    root-relative wrap-step and junction-curvature ratios — a joint is a
    defect only when both exceed their body-relative floors (the gate's
    ``steps > limit`` AND ``changes > .01`` absolute-candidate rule). Scoring
    either row alone reverts valid repairs (a fast continuous limb trips the
    step floor without ever producing a seam event) or hides real ones (a
    planted foot kinks with a small raw step).
    """
    points = np.asarray(points, dtype=float)
    _, excess, _ = seam_errors(points)
    step_limit = MAX_STEP_EXCESS_BODY_RATIO * float(scale)
    spatial = float(np.max(excess, initial=0.)) / step_limit if step_limit > 0 else 0.
    distal = np.flatnonzero([str(name).endswith(SEAM_EVENT_DISTAL_SUFFIXES)
                             for name in names])
    event = 0.
    step_floor = SEAM_EVENT_STEP_BODY_LIMIT * float(scale)
    curvature_floor = SEAM_EVENT_CURVATURE_BODY_LIMIT * float(scale)
    if distal.size and step_floor > 0 and curvature_floor > 0:
        root = list(names).index('pelvis') if 'pelvis' in names else 0
        step, _, increments = root_relative_seam_errors(points, root)
        step_ratio = np.linalg.norm(step[distal], axis=-1) / step_floor
        curvature_ratio = (np.linalg.norm(increments[:, distal], axis=-1)
                           / curvature_floor).max(axis=0)
        event = float(np.max(np.minimum(step_ratio, curvature_ratio), initial=0.))
    return max(spatial, event)


def seam_quality_metrics(points, *, fps, scale, rendered_velocity_jump=None,
                         rendered_velocity_limit=None):
    """Keep sample proxies for ranking; use rendered derivatives for playback."""
    step, excess, increments = seam_errors(points)
    step_excess = float(np.max(excess))
    velocity = float(np.max(np.linalg.norm(increments, axis=-1))) * fps
    step_limit = MAX_STEP_EXCESS_BODY_RATIO * scale
    velocity_limit = MAX_VELOCITY_MISMATCH_BODY_RATIO * scale
    proxy_continuous = step_excess < step_limit and velocity < velocity_limit
    if rendered_velocity_limit is None:
        rendered_velocity_limit = .001 * scale
    # Stored spacing is a ranking proxy. Production playback owns the rendered
    # path's continuity, contact constraints and local motion discontinuities.
    seam_continuous = (
        rendered_velocity_jump < rendered_velocity_limit
        if rendered_velocity_jump is not None else proxy_continuous
    )
    return {
        'seamPositionJumpMeters': float(np.max(np.linalg.norm(step, axis=-1))),
        'seamStepExcessMeters': step_excess,
        'seamStepExcessLimitMeters': float(step_limit),
        'seamVelocityMismatchMetersPerSecond': velocity,
        'seamVelocityMismatchLimitMetersPerSecond': float(velocity_limit),
        'seamProxyContinuous': bool(proxy_continuous),
        'seamRenderedVelocityJumpMetersPerSecond': (
            None if rendered_velocity_jump is None else float(rendered_velocity_jump)),
        'seamRenderedVelocityJumpLimitMetersPerSecond': float(rendered_velocity_limit),
        'seamVerdictSource': 'rendered_interpolation' if rendered_velocity_jump is not None
        else 'stored_sample_proxy',
        'seamContinuous': bool(seam_continuous),
    }
