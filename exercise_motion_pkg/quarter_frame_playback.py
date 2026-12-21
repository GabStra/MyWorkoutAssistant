"""Shared quarter-frame playback residuals for the coupled fit objective.

The acceptance gates for a cyclic clip judge the *rendered playback* path:
the lowest rendered shoe vertex against the floor at every quarter frame
(``validate_material_shoes`` / ``_coupled_sole_clearance``) and the continuity
of the sampled motion (``root_motion_quality`` at the render rate and the
loop-seam velocity increments).  A plain least-squares objective diluted those
per-sample *maximum* gates over ~1e5 rows, so an 85 % drop in the summed
keyframe cost left every per-sample gate unchanged.

This module exposes the exact gate quantities as small, gate-normalised
residual rows.  Each row is a hinge that is zero while the gate passes and
grows with the normalised excess once it is violated, so the value is *not* a
relaxed threshold: the gate is unchanged and acceptance still reads the real
validator.  The rows depend only on a handful of local coordinates (the two
foot chains and the pelvis root), so their derivative is bounded and sparse.
"""
from __future__ import annotations

import numpy as np

from .rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
from .kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS

# Gate owners.  These are the same constants ``validate_material_shoes`` uses;
# they are read here only to normalise the residual, never to change a gate.
SOLE_PENETRATION_LIMIT_METERS = float(PLAYBACK_FLOOR_LIMIT_METERS)      # 2 mm
SOLE_SUPPORT_LIMIT_METERS = float(PLAYBACK_CONTACT_LIMIT_METERS)        # 3 mm
ROOT_CONTINUITY_LIMIT_BODY_RATIO = 0.05
SEAM_VELOCITY_LIMIT_BODY_RATIO = 0.25
SEAM_CURVATURE_BODY_RATIO = 0.01   # loop_seam.SEAM_EVENT_CURVATURE_BODY_LIMIT


def _hinge(excess: float) -> float:
    """Zero while the gate passes; normalised excess when it does not."""
    return float(excess) if excess > 0. else 0.


def sole_gate_rows(metrics, *, penetration_limit: float = SOLE_PENETRATION_LIMIT_METERS,
                   support_limit: float = SOLE_SUPPORT_LIMIT_METERS) -> np.ndarray:
    """Per-side normalised penalty of the rendered material-shoe gate.

    ``metrics`` is the ``metrics`` mapping returned by
    ``_coupled_sole_clearance`` (the same owner the playback validator reads).
    Returns ``[left_pen, left_support, right_pen, right_support]`` where each
    entry is ``max(0, value / limit - 1)``.
    """
    rows = []
    for side in ('left', 'right'):
        metric = (metrics or {}).get(side) or {}
        penetration = float(metric.get('maximumPenetrationMeters') or 0.)
        support = float(metric.get('maximumSupportErrorMeters') or 0.)
        rows.append(_hinge(penetration / penetration_limit - 1.)
                    if penetration_limit > 0 else 0.)
        rows.append(_hinge(support / support_limit - 1.)
                    if support_limit > 0 else 0.)
    return np.asarray(rows, dtype=float)


def native_height_gate_rows(metrics, *,
                            limit: float = SOLE_PENETRATION_LIMIT_METERS) -> np.ndarray:
    """Per-side normalised penalty of the production native height-only gate.

    Height-only feet are owned by the rendered material plane
    (``nativeHeightOnlyMaterialShoes.bySide``), measured against the same 2 mm
    floor limit as the penetration gate.  The legacy footer used the 3 mm
    support limit for this quantity and collapsed both sides into one scalar,
    which hid a real right-side violation.  Rows are ``[left, right]`` in
    normalised excess units.
    """
    by_side = ((metrics or {}).get('bySide') or {})
    rows = []
    for side in ('left', 'right'):
        metric = by_side.get(side) or {}
        error = float(metric.get('maximumErrorMeters') or 0.)
        rows.append(_hinge(error / limit - 1.) if limit > 0 else 0.)
    return np.asarray(rows, dtype=float)


def root_continuity_excess(root_track, *, fps: float, scale: float,
                           limit_body_ratio: float = ROOT_CONTINUITY_LIMIT_BODY_RATIO) -> float:
    """Normalised excess of the shared ``root_motion_quality`` gate.

    ``root_track`` is a ``(samples, 3)`` world root position sequence sampled on
    the render clock.  Mirrors ``motion_placement.root_motion_quality``: the
    second difference scaled to 30 Hz against ``0.05 * body scale``.
    """
    root = np.asarray(root_track, dtype=float)
    if root.ndim != 2 or root.shape[0] < 3 or not np.isfinite(root).all() or scale <= 0 or fps <= 0:
        return 0.
    acceleration = np.linalg.norm(np.diff(root, n=2, axis=0), axis=-1) * (float(fps) / 30.) ** 2
    limit = float(limit_body_ratio) * float(scale)
    return _hinge(float(np.max(acceleration, initial=0.)) / limit - 1.)


def seam_velocity_excess(key_points, *, fps: float, scale: float,
                         limit_body_ratio: float = SEAM_VELOCITY_LIMIT_BODY_RATIO) -> float:
    """Normalised excess of the stored seam velocity gate.

    Mirrors ``loop_seam.seam_errors`` + ``seam_quality_metrics``: the largest
    junction increment around the wrap, expressed as a velocity and compared to
    ``MAX_VELOCITY_MISMATCH_BODY_RATIO * scale``.
    """
    points = np.asarray(key_points, dtype=float)
    if points.ndim != 3 or len(points) < 3 or scale <= 0 or fps <= 0:
        return 0.
    step = points[0] - points[-1]
    incoming, outgoing = points[-1] - points[-2], points[1] - points[0]
    increments = np.stack((step - incoming, outgoing - step))
    velocity = float(np.max(np.linalg.norm(increments, axis=-1), initial=0.)) * float(fps)
    limit = float(limit_body_ratio) * float(scale)
    return _hinge(velocity / limit - 1.)


def dense_playback_grid(key_points, subframe_points=None, subframe_cursors=None, *,
                        cyclic: bool):
    """Combine keys and quarter subframes on the render clock (optionally wrapped).

    Returns ``(cursors, points)`` ordered by cursor.  For a cyclic clip the
    first keyframe is appended at ``count`` so the wrap seam is a real sample
    of the second-difference stencil rather than an artificial stop.
    """
    key_points = np.asarray(key_points, dtype=float)
    count = len(key_points)
    pieces = [(np.arange(count, dtype=float), key_points)]
    if subframe_points is not None and subframe_cursors is not None:
        sub = np.asarray(subframe_points, dtype=float)
        cursors = np.asarray(subframe_cursors, dtype=float).reshape(-1)
        if sub.shape[0] == cursors.size and sub.shape[1:] == key_points.shape[1:]:
            pieces.append((np.mod(cursors, count) if cyclic else cursors, sub))
    cursors = np.concatenate([piece[0] for piece in pieces])
    points = np.concatenate([piece[1] for piece in pieces], axis=0)
    order = np.argsort(cursors, kind='stable')
    cursors, points = cursors[order], points[order]
    if cyclic and len(points):
        cursors = np.concatenate([cursors, [float(count)]])
        points = np.concatenate([points, key_points[:1]], axis=0)
    return cursors, points


def dense_root_continuity_samples(cursors, root_track, *, fps, scale,
                                  period=None,
                                  limit_body_ratio=ROOT_CONTINUITY_LIMIT_BODY_RATIO):
    """Per-stencil dense-root second differences on the physical clock.

    Returns one entry per second-difference stencil with the original-clock
    ``cursor`` of its centre sample, the measured ``secondDifferenceMetersAt30Hz``
    and its normalized ``excess`` (zero while the gate passes).  This is the
    single owner of the dense-root clock; :func:`timed_root_continuity_excess`
    and the root-clock stencil basis both read it, so a proposal direction is
    derived from exactly the samples the production gate judges.
    """
    cursors = np.asarray(cursors, dtype=float).reshape(-1)
    root = np.asarray(root_track, dtype=float)
    if (root.shape != (cursors.size, 3) or cursors.size < 3
            or not np.isfinite(root).all() or not np.isfinite(cursors).all()
            or not np.isfinite([fps, scale, limit_body_ratio]).all()
            or fps <= 0 or scale <= 0 or limit_body_ratio <= 0):
        raise ValueError("root continuity requires finite positions and a positive physical clock")
    if period is not None:
        if not np.isfinite(period) or period <= 0:
            raise ValueError("cyclic period must be positive")
        if cursors[-1] == period:
            if not np.allclose(root[-1], root[0], rtol=0., atol=1e-12):
                raise ValueError("cyclic endpoint must equal the first root")
            cursors, root = cursors[:-1], root[:-1]
        if cursors[0] != 0 or cursors[-1] >= period:
            raise ValueError("cyclic cursors must start at zero and precede the period")
        cursors = np.concatenate(([cursors[-1] - period], cursors,
                                  [period]))
        root = np.concatenate((root[-1:], root, root[:1]))
    dt = np.diff(cursors) / float(fps)
    if np.any(dt <= 0):
        raise ValueError("playback cursors must be strictly increasing")
    velocity = np.diff(root, axis=0) / dt[:, None]
    acceleration = 2. * np.diff(velocity, axis=0) / (dt[:-1] + dt[1:])[:, None]
    at_30hz = np.linalg.norm(acceleration, axis=-1) / 900.
    limit = float(limit_body_ratio) * float(scale)
    samples = []
    for index, value in enumerate(at_30hz):
        centre = float(cursors[index + 1])
        if period is not None:
            centre = float(np.mod(centre, float(period)))
        samples.append({
            'cursor': centre,
            'secondDifferenceMetersAt30Hz': float(value),
            'excess': _hinge(float(value) / limit - 1.),
        })
    return samples


def timed_root_continuity_excess(cursors, root_track, *, fps, scale,
                                 period=None,
                                 limit_body_ratio=ROOT_CONTINUITY_LIMIT_BODY_RATIO):
    """Second differences on physical time, including both cyclic seam stencils.

    Cursors are in keyframe units. For uniform quarter frames this is exactly
    the gate owner's second difference at ``4 * fps``; nonuniform spacing uses
    the three-point second derivative rather than inventing an average clock.
    The optional endpoint at ``period`` duplicates zero and is removed before
    wrapping the stencil.
    """
    samples = dense_root_continuity_samples(
        cursors, root_track, fps=fps, scale=scale, period=period,
        limit_body_ratio=limit_body_ratio)
    return max((sample['excess'] for sample in samples), default=0.)


def quarter_frame_playback_rows(*, sole_metrics, key_points, subframe_points=None,
                                subframe_cursors=None, root_index: int, fps: float,
                                scale: float, cyclic: bool,
                                dense_scale=None, rendered_seam_velocity=None,
                                rendered_seam_limit=None,
                                native_height_metrics=None,
                                penetration_limit: float = SOLE_PENETRATION_LIMIT_METERS,
                                support_limit: float = SOLE_SUPPORT_LIMIT_METERS,
                                root_limit_body_ratio: float = ROOT_CONTINUITY_LIMIT_BODY_RATIO,
                                seam_limit_body_ratio: float = SEAM_VELOCITY_LIMIT_BODY_RATIO
                                ) -> np.ndarray:
    """The complete shared quarter-frame playback residual block.

    Row order is fixed: ``[left_pen, left_support, right_pen, right_support,
    key_root, dense_root, seam, left_native_height, right_native_height]``.
    Every row is zero while its gate passes. Production callers supply the
    measured dense body scale, rendered seam velocity/limit and the
    ``nativeHeightOnlyMaterialShoes`` metrics; the last two rows are zero when
    that gate is not applicable. Without rendered seam values the seam row is
    the stored proxy (diagnostics only, never production admission).
    """
    sole = sole_gate_rows(sole_metrics, penetration_limit=penetration_limit,
                          support_limit=support_limit)
    key_points = np.asarray(key_points, dtype=float)
    root = key_points[:, int(root_index), :]
    key_root = root_continuity_excess(root, fps=fps, scale=scale,
                                      limit_body_ratio=root_limit_body_ratio)
    if subframe_points is not None and subframe_cursors is not None:
        cursors, dense = dense_playback_grid(
            key_points, subframe_points, subframe_cursors, cyclic=cyclic)
        dense_root = timed_root_continuity_excess(
            cursors, dense[:, int(root_index), :], fps=fps,
            scale=scale if dense_scale is None else dense_scale,
            period=len(key_points) if cyclic else None,
            limit_body_ratio=root_limit_body_ratio)
    else:
        dense_root = 0.
    seam = (seam_velocity_excess(key_points, fps=fps, scale=scale,
                                 limit_body_ratio=seam_limit_body_ratio)
            if cyclic else 0.)
    if cyclic and rendered_seam_velocity is not None:
        if rendered_seam_limit is None or rendered_seam_limit <= 0:
            raise ValueError("rendered seam velocity requires its production limit")
        seam = _hinge(float(rendered_seam_velocity) / float(rendered_seam_limit) - 1.)
    native = (native_height_gate_rows(native_height_metrics)
              if native_height_metrics is not None
              else np.zeros(2, dtype=float))
    return np.concatenate([sole, [key_root, dense_root, seam], native])


def sparse_local_jacobian(section_fn, coordinates, column_indices, *, step,
                          clock=None):
    """Bounded central-difference derivative over a small column subset.

    ``section_fn(coordinates)`` returns the shared residual block.  Only the
    columns named in ``column_indices`` (the local foot chains / root) are
    probed, so the cost is ``rows x 2 x len(column_indices)`` evaluations rather
    than a full-coordinate pattern.  Returns ``(jacobian, column_indices)``.
    """
    columns = np.asarray(sorted(set(int(c) for c in column_indices)), dtype=int)
    q0 = np.asarray(coordinates, dtype=float).reshape(-1)
    base = np.asarray(section_fn(q0), dtype=float).reshape(-1)
    jacobian = np.zeros((base.size, columns.size), dtype=float)
    for position, column in enumerate(columns):
        q = q0.copy()
        q[column] += float(step)
        plus = np.asarray(section_fn(q), dtype=float).reshape(-1)
        q[column] = q0[column] - float(step)
        minus = np.asarray(section_fn(q), dtype=float).reshape(-1)
        jacobian[:, position] = (plus - minus) / (2. * float(step))
    return jacobian, columns


def root_stencil_basis(frame_count, coordinate_width, event_cursors, *,
                       sample_spacing, cyclic):
    """Root translations in the dependency closure of failing dense stencils.

    A second difference reads three physical samples. Each Hermite sample
    reads the two interval endpoints and their neighbouring tangent keys.
    Keep precisely that conservative support instead of one broad root bump
    whose curvature cannot independently correct neighbouring root defects.
    These are proposal coordinates, not bounds or new motion authority.
    """
    if (frame_count < 3 or coordinate_width < 3
            or not np.isfinite(sample_spacing) or sample_spacing <= 0):
        raise ValueError("invalid root stencil dimensions or spacing")
    events = np.asarray(event_cursors, dtype=float).reshape(-1)
    if not np.isfinite(events).all():
        raise ValueError("nonfinite root event cursor")
    frames = set()
    for cursor in events:
        for sample in cursor + sample_spacing * np.array([-1., 0., 1.]):
            first = int(np.floor(sample))
            for key in range(first - 1, first + 3):
                if cyclic:
                    frames.add(key % frame_count)
                elif 0 <= key < frame_count:
                    frames.add(key)
    frames = sorted(frames)
    columns = [frame * coordinate_width + component
               for frame in frames for component in range(3)]
    basis = np.zeros((frame_count * coordinate_width, len(columns)))
    basis[columns, np.arange(len(columns))] = 1.
    return basis, frames


def foot_chain_columns(rig, frame_count: int, frames, sides=('left', 'right')):
    """Local coordinate columns that can move a foot/root playback row.

    Uses the rig's own slots and parent chain (never joint-name hardcoding
    beyond the anatomical ``<side>_<part>`` suffixes) so the same helper is
    correct for any rig layout.
    """
    width = int(rig.width)
    columns = set()
    frames = [int(frame) % int(frame_count) for frame in frames]
    for frame in frames:
        columns.update((frame * width, frame * width + 1, frame * width + 2))
        for side in sides:
            for part in ('knee', 'ankle', 'foot'):
                name = f'{side}_{part}'
                if name not in rig.names:
                    continue
                joint = rig.names.index(name)
                slot = rig.slots.get(joint)
                if slot is not None:
                    columns.update((frame * width + slot + component)
                                   for component in range(3))
    return sorted(columns)
