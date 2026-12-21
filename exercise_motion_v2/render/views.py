"""Front/side/top orthographic views of one deterministic framing (screen = (u, v), v up for
front/side, v = -z for top). One owner for the projection and the frustum fit used by every view."""
from __future__ import annotations

import numpy as np

# view -> (screen-u axis, screen-v axis, sign of v). Front looks along -z (u=x), side along -x
# (u=-z... kept as +z so the subject faces right), top looks down -y (u=x, v=-z).
VIEWS: dict[str, tuple[int, int, float]] = {"front": (0, 1, 1.0), "side": (2, 1, 1.0), "top": (0, 2, -1.0)}


def project(points: np.ndarray, view: str) -> np.ndarray:
    """(..., 3) world points to (..., 2) screen coordinates."""
    u, v, s = VIEWS[view]
    return np.stack([points[..., u], s * points[..., v]], axis=-1)


def frustum(all_points: np.ndarray, view: str, aspect: float = 1.0, margin: float = 1.12) -> dict:
    """Fixed per-clip frustum from every frame so the camera never moves between phases."""
    xy = project(all_points.reshape(-1, 3), view)
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    c, half = (lo + hi) / 2, (hi - lo) / 2 * margin
    half = np.maximum(half, 1e-6)
    if half[0] / half[1] < aspect:
        half[0] = half[1] * aspect
    else:
        half[1] = half[0] / aspect
    return {"left": float(c[0] - half[0]), "right": float(c[0] + half[0]),
            "bottom": float(c[1] - half[1]), "top": float(c[1] + half[1])}
