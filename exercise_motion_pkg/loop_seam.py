"""Shared geometric seam quantities for cyclic fitting and playback checks."""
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


def loop_motion_constraint_rows(points, names, reference, *, fps, scale):
    """Expose the actual seam/intra-clip detector margins on the knot clock.

    Uses the detector's coordination and source-vector branches, not a proxy
    right-leg speed cap or a stricter, absolute-only whole-body seam score.
    """
    from .temporal_quality import loop_motion_window, track_discontinuity_metrics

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
        constraint_out=constraints)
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
