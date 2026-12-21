"""Transform a placed candidate reference back into the fitting coordinate system."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation


def _unplace_candidate_reference(values, candidate):
    """Return candidate reference values in fit gauge (inverse scene placement)."""
    placement = candidate.get('scenePlacement') or {}
    if not placement:
        return values
    if placement.get('version') != 1:
        raise ValueError('immutable candidate scene placement is unsupported')
    rotation_vector = np.asarray(placement.get('rotationVector'), dtype=float)
    origin = np.asarray(placement.get('originAfterRotation'), dtype=float)
    if (rotation_vector.shape != (3,) or origin.shape != (3,)
            or not np.isfinite(rotation_vector).all()
            or not np.isfinite(origin).all()):
        raise ValueError('immutable candidate scene placement is malformed')
    inverse = Rotation.from_rotvec(rotation_vector).inv()
    return inverse.apply(
        (values.reshape(-1, 3) + origin)).reshape(values.shape)
