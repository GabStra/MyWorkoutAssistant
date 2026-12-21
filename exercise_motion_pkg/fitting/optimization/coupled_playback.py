"""Timing and reach-aware playback shared by trajectory and derivative probes."""

import numpy as np


def _physical_acceleration(values, times, *, cyclic, period):
    """Centered velocity differences on interval-midpoint times."""
    values, times = np.asarray(values), np.asarray(times)
    dt = np.diff(np.r_[times, times[0]+period])
    shape = (-1,) + (1,)*(values.ndim-1)
    velocity = (np.roll(values, -1, axis=0)-values)/dt.reshape(shape)
    acceleration = ((velocity-np.roll(velocity, 1, axis=0))
                    / ((dt+np.roll(dt, 1))/2).reshape(shape))
    if not cyclic:
        acceleration[[0, -1]] = 0.
    return acceleration


def _sample_playback_domain(payload, cursors, *, cyclic, contact_reach_out=None):
    """Keep useful reach derivatives for invalid probes without admitting them.

    Production playback raises outside its two-bone reach domain. Sample the
    valid subset unchanged; pre-IK geometry on invalid rows is diagnostic only,
    and an explicit negative reach margin makes every such proposal inadmissible.
    """
    from exercise_motion_pkg.contact_sampling import ContactFootIKUnreachable
    from exercise_motion_pkg.rig_sampling import sample_rig

    try:
        points, axes = sample_rig(
            payload, cursors, wrap=cyclic, return_side_axes=True,
            _contact_reach_out=contact_reach_out)
        return points, axes, np.ones(len(cursors))
    except ContactFootIKUnreachable as error:
        initial_failure = error
        if contact_reach_out is not None:
            # A failed playback may stop before the second side is measured.
            # Preserve the standalone full-clock diagnostic on invalid probes.
            contact_reach_out.clear()
        raw = {key: value for key, value in payload.items() if key != "contactFootTracks"}
        points, axes = sample_rig(raw, cursors, wrap=cyclic, return_side_axes=True)
    remaining = np.arange(len(cursors))
    reach = np.ones(len(cursors))
    failure = initial_failure
    while len(remaining):
        # Consume the failed batch we already sampled. Retrying that identical
        # batch cannot restore reach and doubles the most expensive invalid
        # probe before the optimizer has changed a single coordinate.
        if failure.query_indexes is None:
            raise failure
        failed = failure.query_indexes[failure.samples]
        if (not len(failed) or len(np.unique(failed)) != len(failed)
                or np.any(failed < 0) or np.any(failed >= len(remaining))):
            raise ValueError("invalid production reach failure batch mapping") from failure
        deficits = np.maximum(
            failure.minimum[failure.samples]-failure.distance[failure.samples],
            failure.distance[failure.samples]-failure.maximum[failure.samples])
        if not np.isfinite(deficits).all():
            raise ValueError("nonfinite production reach failure") from failure
        reach[remaining[failed]] = -np.maximum(deficits, 1e-8)
        remaining = np.delete(remaining, failed)
        if not len(remaining):
            break
        try:
            valid, valid_axes = sample_rig(
                payload, cursors[remaining], wrap=cyclic, return_side_axes=True)
            points[remaining] = valid
            for side in axes:
                axes[side][remaining] = valid_axes[side]
            break
        except ContactFootIKUnreachable as error:
            failure = error
    return points, axes, reach
