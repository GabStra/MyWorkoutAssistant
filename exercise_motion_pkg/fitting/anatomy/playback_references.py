"""Reference sampling and numerical tolerances for rig playback."""
from __future__ import annotations

import numpy as np

from ...anatomy_constraints import angles


# The shifted 127@0.5 playback holdout interpolates ~0.08mm below the nominal
# 2mm floor limit. Solver rows demand 0.2mm clearance inside that limit;
# validation limits remain unchanged.
PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS = 2e-4
RIG_NUMERICAL_CONSISTENCY_METERS = 1e-9


def playback_reference_samples(articulation, first, last, alpha, names):
    """Return time-aligned articulation and enclosing-frame anatomy references."""
    articulation = np.asarray(articulation, dtype=float)
    first = np.asarray(first, dtype=int)
    last = np.asarray(last, dtype=int)
    amount = np.asarray(alpha, dtype=float).reshape((-1, 1, 1))
    reference_samples = (articulation[first] * (1. - amount)
                         + articulation[last] * amount)
    anatomy_reference_samples = articulation[first].copy()
    index = {name: i for i, name in enumerate(names)}
    if all(name in index for name in ('left_hip', 'right_hip', 'spine1', 'neck')):
        def torso_angles(points):
            hips = .5 * (points[:, index['left_hip']] + points[:, index['right_hip']])
            return angles(hips, points[:, index['spine1']], points[:, index['neck']])

        first_torso = torso_angles(articulation[first])
        last_torso = torso_angles(articulation[last])
        use_last = last_torso < first_torso
        anatomy_reference_samples = np.where(
            use_last[:, None, None], articulation[last], anatomy_reference_samples)
    return reference_samples, anatomy_reference_samples
