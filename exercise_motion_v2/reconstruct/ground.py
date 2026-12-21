"""``ground.metadata.json`` content from a world PoseTrack (pure)."""
from __future__ import annotations

import numpy as np

from ..contracts import PoseTrack

CAPSULE_RADIUS_M = 0.046  # joint centre -> lowest rendered surface
SUPPORT = {"feet": ("left_foot", "right_foot", "left_ankle", "right_ankle"),
           "kneeling": ("left_knee", "right_knee"),
           "quadruped": ("left_hand", "right_hand", "left_knee", "right_knee")}
MULTI_SURFACE_SPREAD_M = 0.15


def support_points(track: PoseTrack, mode: str) -> np.ndarray:
    """(T,3) lowest support joint per frame; only observed-contact frames when the source reports them."""
    idx = [i for i, n in enumerate(track.joint_names) if n in SUPPORT[mode]]
    pts = track.joints[:, idx]
    low = pts[np.arange(len(pts)), pts[:, :, 1].argmin(axis=1)]
    seen = [m for n, m in (track.observed_contact or {}).items() if n in SUPPORT[mode]]
    mask = np.any(seen, axis=0) if seen else None
    if mask is not None and mask.any():
        low = low[mask]
    return low


def floor_height(heights: np.ndarray) -> float:
    """Median support surface, anchored to the lowest cluster when contacts span several surfaces."""
    if len(heights) >= 6 and np.ptp(np.quantile(heights, [0.1, 0.9])) > MULTI_SURFACE_SPREAD_M:
        floor = heights[heights <= np.quantile(heights, 0.1) + 0.08]
        if len(floor) >= 3:
            return float(np.median(floor))
    return float(np.median(heights))


def _plane(y: float, rms: float | None, space: str = "motion") -> dict:
    return {"space": space, "normal": [0.0, 1.0, 0.0], "offset": -y, **({} if rms is None else {"rmsError": rms})}


def ground_metadata(track: PoseTrack, mode: str = "feet", alignment: dict | None = None) -> dict:
    """Legacy-format ground document. ``alignment`` = applied camera floor ({modelName, framesUsed,
    sampleFrameSeconds, cameraGroundPlane}) from the depth/YOLO aligner, else None."""
    pts = support_points(track, mode)
    heights = pts[:, 1] - CAPSULE_RADIUS_M
    y = floor_height(heights)
    rms = float(np.sqrt(np.mean((heights - y) ** 2)))
    near = pts[np.abs(heights - y) <= max(0.06, 1.5 * rms)]
    anchor = np.median(near if len(near) else pts, axis=0)
    origin = {"space": "motion", "point": [float(anchor[0]), y, float(anchor[2])]}
    observed = bool(track.observed_contact)
    applied = bool(alignment)
    doc = {"motionGroundPlane": _plane(y, rms), "motionGroundOrigin": origin,
           "renderSource": ("video_depth_yolo_aligned_motion_contact" if applied else
                            "motion_contact_authoritative" if observed else "motion_bounds_only"),
           "unidepth": {"modelName": (alignment or {}).get("modelName"),
                        "framesUsed": (alignment or {}).get("framesUsed", 0),
                        "sampleFrameSeconds": (alignment or {}).get("sampleFrameSeconds", []),
                        "alignmentStatus": "video_depth_yolo_aligned" if applied else "motion_space_only"},
           "notes": ["Render floor is supported by recorded ground-contact episodes." if observed else
                     "Motion-space foot bounds do not establish an observed render floor."]}
    if applied and alignment.get("cameraGroundPlane"):
        doc["unidepth"]["cameraGroundPlane"] = alignment["cameraGroundPlane"]
    if observed or applied:
        doc.update(renderGroundPlane=_plane(y, rms), renderGroundOrigin=origin)
    return doc
