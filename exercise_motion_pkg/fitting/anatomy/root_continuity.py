"""Evaluate dense root continuity on the physical clock."""
import numpy as np

ROOT_CONTINUITY_LIMIT_BODY_RATIO = 0.05


def _hinge(excess: float) -> float:
    """Zero while the gate passes; normalised excess when it does not."""
    return float(excess) if excess > 0. else 0.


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
