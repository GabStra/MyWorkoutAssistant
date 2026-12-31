"""Where the fixed rack frame stands. Shared: rendering places it, physics re-places and checks it."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

RACK_CLEARANCE_M = .05  # free space beyond the entire moving envelope


def rack_gaps(rack, bar, body):
    """Signed clearances along rack depth. A separating plane covers every post, foot and cup."""
    pose, = rack["poses"]
    direction = Rotation.from_quat(pose["quaternionXYZW"]).apply([0., 0., 1.])
    front = np.dot(pose["translation"], direction) + min(
        min(p["start"][2], p["end"][2]) - (0. if p["shape"] == "box" else p["radius"])
        for p in rack["parts"])
    if hasattr(body, "frame"):  # a drawn body
        reach = max(float((vertices @ direction).max()) for t in range(len(body))
                    for vertices, _ in body.frame(t).values())
    else:  # provisional joint track before playback has generated shoe and grip frames
        reach = float((body @ direction).max())
    centers = np.array([p["translation"] for p in bar["poses"]])
    axis = Rotation.from_quat([p["quaternionXYZW"] for p in bar["poses"]]).apply([1., 0., 0.])
    projection = axis @ direction
    radial = np.sqrt(np.maximum(0., 1. - projection ** 2))
    extent = np.maximum.reduce([projection * p[end][0] + radial * p["radius"]
                                for p in bar["parts"] for end in ("start", "end")])
    return direction, float(front - reach), float(front - np.max(centers @ direction + extent))


def place_rack(rack, bar, body):
    """Move only the fixed frame, using the worst clearance over the whole repetition."""
    direction, athlete, implement = rack_gaps(rack, bar, body)
    pose, = rack["poses"]
    pose["translation"] = (pose["translation"] + direction * (RACK_CLEARANCE_M - min(athlete, implement))).tolist()
