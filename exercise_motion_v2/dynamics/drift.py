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
MOVING_DEG = 20.  # an angle moving less than this in the video has no range to keep


def _to_image(inp) -> np.ndarray:
    cos, sin = inp.image_transform[:2]
    return np.array([[cos, -sin], [sin, cos]]) @ np.array([[1., 0, 0], [0, -1., 0]]) @ inp.camera


def image_drift(inp, joints: np.ndarray) -> dict[str, float]:
    """Per pair, the median distance ``joints`` (input frame) add to the reconstruction's, in seen trunk lengths."""
    to_image = _to_image(inp)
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


def video_ranges(inp, joints: np.ndarray) -> dict[str, tuple[float, float]]:
    """{joint: (range seen, range made)}, degrees, of each elbow, knee, shoulder and hip angle as the camera sees it,
    for those the detector follows and that move in the video. ``joints``: (T,24,3) in the fit's frame."""
    drawn = joints @ _to_image(inp).T
    window = np.r_[1, 2, 3, 2, 1] / 9  # detector jitter is not range
    index = SMPL_NAMES.index

    def angle(points, a, b, c):
        u, v = points[:, index(a)] - points[:, index(b)], points[:, index(c)] - points[:, index(b)]
        cosine = (u * v).sum(1) / np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-9)
        return np.degrees(np.arccos(np.clip(cosine, -1, 1)))

    out = {}
    for side in ("left", "right"):
        for chain in (("shoulder", "elbow", "wrist"), ("hip", "knee", "ankle"),
                      ("hip", "shoulder", "elbow"), ("shoulder", "hip", "knee")):
            a, b, c = (f"{side}_{part}" for part in chain)
            seen = np.min([inp.w[:, index(n)] for n in (a, b, c)], axis=0) > .5
            if seen.mean() < .6:
                continue
            video = sum(w * np.roll(angle(inp.u, a, b, c), s) for w, s in zip(window, range(-2, 3)))
            span = lambda x: float(np.percentile(x[seen], 97) - np.percentile(x[seen], 3))
            if span(video) >= MOVING_DEG:
                out[b] = span(video), span(angle(drawn, a, b, c))
    return out
