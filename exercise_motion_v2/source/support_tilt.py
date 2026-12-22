"""Level a kneeling or quadruped reconstruction against the floor its contacts define.

Monocular gravity is weak when the body is not upright. When the video shows knees or hands planted, those
joints (with any planted feet) must lie on one level floor. One rigid rotation for the whole clip aligns that
plane with +y; articulation and every inter-joint distance are unchanged. Feet alone never trigger it.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ..implements import BODY_CONTACT_HEIGHT_M
from .projection import ContactSpan, Pose2D
from .repair_record import Repair
from .skeleton import index_of

# Joint centre height above the floor when that part carries weight.
RADIUS_M = {"knee": BODY_CONTACT_HEIGHT_M["left_knee"], "wrist": BODY_CONTACT_HEIGHT_M["left_wrist"],
            "hand": 0.025, "ankle": 0.07, "foot": 0.025}
MIN_SPREAD_M = 0.15                  # second principal extent: below this the contacts are nearly a line
MIN_TILT_DEG, MAX_TILT_DEG = 8.0, 100.0
MAX_RESIDUAL_M = 0.05


def body_contacts(observation: dict, pose: Pose2D) -> tuple[ContactSpan, ...]:
    """Spans for knees and hands reported continuously on the ground and still in the detector track.

    Keys per side: ``<side>Knee`` / ``<side>Hand`` in ("on_ground", "off_ground", "not_visible") and
    ``<side>KneeContactContinuity`` / ``<side>HandContactContinuity``. A claim the track does not
    support yields no span.
    """
    height = float(np.median(np.nanmax(pose.joints[:, :, 1], axis=1) - np.nanmin(pose.joints[:, :, 1], axis=1)))
    length = float(np.nanmax(np.linalg.norm(np.nanmax(pose.joints, axis=1) - np.nanmin(pose.joints, axis=1), axis=-1)))
    spans = []
    for side in ("left", "right"):
        for part, joint in (("Knee", "knee"), ("Hand", "wrist")):
            key, name = side + part, f"{side}_{joint}"
            if (observation.get(key) != "on_ground" or observation.get(key + "ContactContinuity") != "continuous"
                    or name not in pose.names):
                continue
            k = list(pose.names).index(name)
            travel = np.linalg.norm(np.ptp(pose.joints[:, k], axis=0))
            if np.all(pose.confidence[:, k] > 0) and travel <= 0.055 * max(height, length):
                spans.append(ContactSpan(name, 0.0, 1.0))
    return tuple(spans)


def _plane(points):
    """(centroid, unit normal, second principal extent) of (N, 3)."""
    centre = points.mean(axis=0)
    _, singular, basis = np.linalg.svd(points - centre, full_matrices=False)
    return centre, basis[2], float(2 * singular[1] / np.sqrt(len(points)))


def level_on_supports(points: np.ndarray, names, contacts: dict) -> tuple[np.ndarray, tuple[Repair, ...]]:
    """``contacts`` maps joint name to a (T,) planted mask."""
    idx = index_of(names)
    masks = {n: np.asarray(m, bool) for n, m in (contacts or {}).items()
             if n in idx and n.split("_")[-1] in RADIUS_M and np.any(m)}
    if not any(n.endswith(("_knee", "_wrist", "_hand")) for n in masks):
        return points, ()
    support = np.array([np.median(points[m, idx[n]], axis=0) for n, m in masks.items()])
    radius = np.array([RADIUS_M[n.split("_")[-1]] for n in masks])
    if len(support) < 3:
        return points, (Repair("support_tilt", "body", 0.0, 0.0, False, "fewer than three planted joints"),)
    centre, normal, spread = _plane(support)
    if spread < MIN_SPREAD_M:
        return points, (Repair("support_tilt", "body", 0.0, 0.0, False, "planted joints are nearly collinear"),)
    body = points.reshape(-1, 3).mean(axis=0)
    if (body - centre) @ normal < 0:              # the body is on the supported side of its floor
        normal = -normal
    tilt = float(np.degrees(np.arccos(np.clip(normal[1], -1.0, 1.0))))
    if tilt < MIN_TILT_DEG:
        return points, ()
    turn = np.cross(normal, [0.0, 1.0, 0.0])
    if tilt > MAX_TILT_DEG or np.linalg.norm(turn) < 1e-9:
        return points, (Repair("support_tilt", "body", tilt, tilt, False, "tilt exceeds the bound"),)
    rotation = Rotation.from_rotvec(turn / np.linalg.norm(turn) * np.radians(tilt))
    out = rotation.apply(points.reshape(-1, 3) - centre).reshape(points.shape) + centre

    def residual(clip):
        rest = np.array([np.median(clip[m, idx[n], 1]) for n, m in masks.items()]) - radius
        floor = float(np.median(rest))
        sunk = max(0.0, floor - float(np.percentile(clip[:, :, 1].min(axis=1), 50)))
        return float(np.abs(rest - floor).max()), sunk

    (old_error, old_sunk), (new_error, new_sunk) = residual(points), residual(out)
    reason = ("contacts still do not share a level floor" if new_error > MAX_RESIDUAL_M or new_error > 0.5 * old_error
              else "more of the body would go through the floor" if new_sunk > old_sunk + 0.02 else "")
    record = Repair("support_tilt", "body", old_error, new_error, not reason, reason)
    return (out if not reason else points), (record,)
