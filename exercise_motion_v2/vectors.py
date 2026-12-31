"""Vector helpers shared across stages."""
from __future__ import annotations

import numpy as np


def unit_strict(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    if not np.isfinite(n) or n < 1e-6:
        raise ValueError("indeterminate direction")
    return v / n
