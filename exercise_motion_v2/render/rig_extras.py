"""Foot axes derived from joints alone: the fallback for ``boneSides`` / ``shoeOrientation``.

Physics owns the true material frame (it can tilt the side axis, as in lateral raise); this
fallback is exact only when the shoe side axis is horizontal. Output plugs into
``Candidate.meta['frame_extras']`` (per-frame dicts).
"""
from __future__ import annotations

import numpy as np

UP = np.array([0.0, 1.0, 0.0])


def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else np.array([0.0, 0.0, 1.0])


def foot_axes(ankle: np.ndarray, foot: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(forward, side) unit axes for one foot at one frame."""
    forward = _unit(foot - ankle)
    return forward, _unit(np.cross(forward, UP))


def frame_extras(joints: np.ndarray, names: tuple[str, ...]) -> list[dict]:
    """Per-frame ``boneSides`` and ``shoeOrientation`` for both feet from (T, J, 3) joints."""
    index = {n: i for i, n in enumerate(names)}
    frames = []
    for pose in joints:
        sides, shoes = {}, {}
        for side in ("left", "right"):
            forward, lateral = foot_axes(pose[index[f"{side}_ankle"]], pose[index[f"{side}_foot"]])
            sides[f"{side}_ankle->{side}_foot"] = lateral.tolist()
            shoes[side] = {"forward": forward.tolist(), "side": lateral.tolist()}
        frames.append({"boneSides": sides, "shoeOrientation": shoes})
    return frames
