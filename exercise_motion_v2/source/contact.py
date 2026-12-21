"""Observed foot contact: source-video support spans -> per-frame boolean masks on a clip."""
from __future__ import annotations

import numpy as np

from .projection import ContactSpan


def contact_masks(spans, joint_names, frame_count) -> dict[str, np.ndarray]:
    """{joint: (T,) bool} for each span's joint present in ``joint_names``; spans of one joint are unioned.

    A span [start_ratio, end_ratio] covers frames round(ratio*(T-1)) inclusive, matching how the
    source evidence is indexed over the clip's extent.
    """
    masks: dict[str, np.ndarray] = {}
    for span in spans:
        if span.joint not in joint_names:
            continue
        mask = masks.setdefault(span.joint, np.zeros(frame_count, bool))
        first = round(span.start_ratio * (frame_count - 1))
        last = round(span.end_ratio * (frame_count - 1))
        mask[first:last + 1] = True
    return masks


def slice_masks(masks, start, stop):
    return {joint: mask[start:stop].copy() for joint, mask in masks.items()}
