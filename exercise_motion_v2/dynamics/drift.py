"""What the video shows, held against what a stage made of it.

A limb is compared with the detector points relative to the joint it hangs from (and the two feet with each other), in
the image, so neither the camera's distance nor the body's place in it counts. Only what a motion adds to the
reconstruction's own distance from the detections is drift: depth the camera cannot see, and whatever the detector
and the reconstruction already disagree on, cost nothing.
"""
from __future__ import annotations

import numpy as np

from ..contracts import SMPL_NAMES

PAIRS = tuple((f"{side}_{end}", f"{side}_{root}") for side in ("left", "right")
              for end, root in (("wrist", "shoulder"), ("elbow", "shoulder"), ("knee", "hip"), ("ankle", "hip"))
              ) + (("left_ankle", "right_ankle"),)
TRUNK = ("left_shoulder", "right_shoulder", "left_hip", "right_hip")


def image_drift(inp, joints: np.ndarray) -> dict[str, float]:
    """Per pair, the median distance ``joints`` (input frame) add to the reconstruction's, in seen trunk lengths."""
    cos, sin = inp.image_transform[:2]
    to_image = np.array([[cos, -sin], [sin, cos]]) @ np.array([[1., 0, 0], [0, -1., 0]]) @ inp.camera
    sl, sr, hl, hr = (SMPL_NAMES.index(n) for n in TRUNK)
    u, w = inp.u, inp.w
    trunk = np.percentile(np.linalg.norm(u[:, sl] + u[:, sr] - u[:, hl] - u[:, hr], axis=1) / 2, 90)
    out = {}
    for end, root in PAIRS:
        a, b = SMPL_NAMES.index(end), SMPL_NAMES.index(root)
        seen = np.minimum(w[:, a], w[:, b]) > .5
        if seen.mean() <= .25:
            continue
        miss = lambda p: np.median(np.linalg.norm((p[:, a] - p[:, b]) @ to_image.T - (u[:, a] - u[:, b]), axis=1)[seen])
        out[end if not root.endswith("ankle") else "feet"] = float((miss(joints) - miss(inp.target)) / trunk)
    return out
