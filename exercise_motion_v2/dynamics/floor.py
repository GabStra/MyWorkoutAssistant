"""One floor for every declared floor support, checked on the joints about to be simulated."""
from __future__ import annotations

from typing import Mapping

import numpy as np

from ..contacts import floor_supports
from ..source.support_tilt import MAX_RESIDUAL_M, resting_height


def fit_floor(joints: np.ndarray, names, rows, floor_y: float, planted: Mapping[str, np.ndarray] | None = None) -> float:
    """``floor_y`` when every support declared to bear on the floor all the time is within reach of it, else the one
    floor nearest to all of them. Raises ``declared_floor_supports_not_level`` when no floor reaches them all.

    ``planted`` gives the frames a stepping foot stands; the others stand in every frame.
    """
    names = list(names)
    index = {name: i for i, name in enumerate(names)}
    supports = {}  # joint -> (where it rests, the floor level it asks for)
    for joint, throughout in floor_supports(rows, joints, names).items():
        frames = (planted or {}).get(joint, slice(None))
        at = joints[:, index[joint]][frames]
        if throughout and len(at):
            where = np.median(at, axis=0)
            supports[joint] = where, float(where[1] - resting_height(joints, names, joint))

    def stacked(joint):
        """Lying on its opposite side rather than beside it (a side plank's upper foot): it asks nothing of the floor."""
        side, part = joint.split("_", 1)
        other = supports.get(f"{'right' if side == 'left' else 'left'}_{part}")
        if other is None:
            return False
        offset = supports[joint][0] - other[0]
        return offset[1] > np.linalg.norm(offset[[0, 2]])

    levels = {joint: level for joint, (_, level) in supports.items() if not stacked(joint)}
    if not levels or all(abs(level - floor_y) <= MAX_RESIDUAL_M for level in levels.values()):
        return floor_y
    fitted = (min(levels.values()) + max(levels.values())) / 2
    if max(levels.values()) - fitted > MAX_RESIDUAL_M:
        gaps = ", ".join(f"{joint} {100 * (level - floor_y):+.1f} cm" for joint, level in sorted(levels.items()))
        raise ValueError(f"declared_floor_supports_not_level: {gaps} from the floor; none reaches all of them "
                         f"within {100 * MAX_RESIDUAL_M:.0f} cm")
    return fitted
