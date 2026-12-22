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


def patch_contacts(patch: dict, pose: dict, parent_indices: np.ndarray) -> tuple[ContactSpan, ...]:
    """Map visual foot anchors by exposure identity. Never stretch a sparse track over the clip."""
    exposures = pose["sourceFrameClockEvidence"]["exposures"]
    times = np.asarray(patch["sourceTimesSec"], float)
    if (patch["available"] is not True or patch["sourceVideoSha256"] != pose["sourceVideoSha256"]
            or patch["sourceFrameCount"] != len(exposures) or times.shape != (len(exposures),)
            or not np.allclose(times, [e["sourceTimeSec"] for e in exposures], atol=1e-6, rtol=0)):
        raise ValueError("foot patch identity or clock mismatch")
    spans = []
    last = len(parent_indices) - 1
    for side in ("left", "right"):
        anchors = {}
        previous = -1
        foot = patch["feet"][side]
        rows = foot["rayObservations"] if isinstance(foot, dict) else foot
        for row in rows:
            index = row["sourceFrameIndex"]
            if (type(index) is not int or not previous < index < len(times)
                    or not np.isclose(row["sourceTimeSec"], times[index], atol=1e-6, rtol=0)):
                raise ValueError("invalid foot exposure")
            previous = index
            group = row.get("stationaryAnchorGroupId")
            if row["state"] in ("toe_only", "full_sole", "heel_only") and group and 0 < row["confidence"] <= 1:
                anchors[exposures[index]["sourceParentFrameIndex"]] = group
        groups = [anchors.get(index) for index in parent_indices]
        start = 0
        for stop in range(1, len(groups) + 1):
            if stop == len(groups) or groups[stop] != groups[start]:
                if groups[start]:
                    spans.append(ContactSpan(side + "_foot", start / last, (stop - 1) / last))
                start = stop
    return tuple(spans)
