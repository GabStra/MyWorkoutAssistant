"""Resolve renderer side axes from the supplied frames."""
from __future__ import annotations

import numpy as np


def resolved_foot_side_axes(points, names, frames=None):
    """Resolve current renderer bone sides without inventing a global-up frame."""
    from ...render_geometry import rendered_leg_sides
    points = np.asarray(points, dtype=float)
    names = list(names)
    if frames is None:
        frames = [{'joints': dict(zip(names, row.tolist()))} for row in points]
    if len(frames) != len(points):
        raise ValueError('foot side-axis frames must match current points')
    rendered = rendered_leg_sides(frames)
    axes = {}
    for side in ('left', 'right'):
        key = f'{side}_ankle->{side}_foot'
        rows = []
        for index, frame in enumerate(frames):
            axis = (frame.get('boneSides') or {}).get(key)
            if axis is None:
                axis = rendered[index].get(key)
            if axis is None:
                raise ValueError(f'{side} pose-aware foot side axis is unavailable')
            rows.append(axis)
        value = np.asarray(rows, dtype=float)
        if value.shape != (len(points), 3) or not np.isfinite(value).all():
            raise ValueError(f'{side} pose-aware foot side axis is malformed')
        axes[side] = value
    return axes
