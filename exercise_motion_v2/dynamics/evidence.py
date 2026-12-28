"""What one accepted candidate gives the generator: rebuilt source joints, detections, camera and spine points.

Everything comes from the pipeline's own artifacts; the source stage supplies them (``stagefactory``)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .scene import BIKE_CLEARANCE_M, hanging_floor
from .smooth import FitInput

_CORE = ("pelvis", "neck", "left_hip", "right_hip", "left_shoulder", "right_shoulder", "left_knee", "right_knee",
         "left_elbow", "right_elbow")


@dataclass(frozen=True)
class SeenFitInput(FitInput):
    face: np.ndarray | None = None  # (T, 3) image point of the face and its confidence


def fit_input(candidate, window, seen, detector_pose, camera, report) -> FitInput:
    """``window``: the rebuilt source track of the candidate's clip. ``seen``: detector joints with sides assigned.
    ``detector_pose``: the same detections as read, holding the spine points. ``report``: the fit's physics report."""
    pose, meta, clip = candidate.pose, candidate.meta, candidate.clip
    names = list(pose.joint_names)
    length = len(pose.times_s)
    reference = pose.observed_joints if pose.observed_joints is not None else pose.joints
    # the world rotation the pipeline applied after registration, measured from the trunk rather than assumed
    core = [names.index(n) for n in _CORE]
    x, y = window.joints[:, core], reference[:, core]
    x, y = ((v - v.mean(1, keepdims=True)).reshape(-1, 3) for v in (x, y))
    u, _, vt = np.linalg.svd(x.T @ y)
    turn = (u @ np.diag([1, 1, np.sign(np.linalg.det(u @ vt))]) @ vt).T
    target = window.joints @ turn.T
    if len(target) != length:
        raise ValueError(f"rebuilt source has {len(target)} frames, the candidate {length}")
    target = target + reference[:, core].mean((0, 1)) - target[:, core].mean((0, 1))

    seconds = np.asarray(meta["sourceTimesSec"], float)
    observed = meta.get("observedFrames", length) if clip.held_limbs else length
    uv, weight = np.zeros((length, len(names), 2)), np.zeros((length, len(names)))
    seen_names = list(seen.names)
    for j, name in enumerate(names):
        other = name.replace("left_", "~").replace("right_", "left_").replace("~", "right_")
        label = other if camera.swap_bilateral else name
        if label not in seen_names:
            continue
        k = seen_names.index(label)
        xy = np.stack([np.interp(seconds, seen.times_s, seen.joints[:, k, a]) for a in (0, 1)], -1)
        confidence = np.interp(seconds, seen.times_s, seen.confidence[:, k])
        ok = np.isfinite(xy).all(-1) & (np.arange(length) < observed)
        uv[:, j] = np.nan_to_num(xy)
        weight[:, j] = np.where(ok, np.nan_to_num(confidence), 0)

    spine_uv, spine_w = _spine(detector_pose, seconds, observed)
    grip = report.grip
    floor = float(report.floor_y)
    contacts = tuple((c.joint, c.surface, c.start, c.end) for c in candidate.fit.contacts)
    if set(pose.equipment) & {"PULLUP_BAR", "BIKE"}:  # held off the ground: nothing stands, the floor is the machine's
        joints = np.asarray(candidate.fit.joints, float)
        floor = (hanging_floor(joints, names) if "PULLUP_BAR" in pose.equipment
                 else float(joints[..., 1].min()) - BIKE_CLEARANCE_M)
        contacts = tuple(c for c in contacts if c[1] != "floor")
    return SeenFitInput(face=_face(detector_pose, seconds, observed), candidate=candidate, target=target, current=np.asarray(candidate.fit.joints, float),
                    floor=floor, times=np.asarray(pose.times_s, float), u=uv, w=weight,
                    camera=camera.matrix @ turn.T, image_transform=tuple(camera.transform),
                    spine_uv=spine_uv, spine_w=spine_w,
                    contacts=contacts,
                    handles=tuple(grip.handles) if grip else (), equipment=tuple(pose.equipment), hold=bool(pose.hold))


def _face(detector_pose, seconds: np.ndarray, observed: int) -> np.ndarray:
    """(T, 3) image point of the face seen and its confidence on the candidate's exposures; zero where unseen. Not one
    of the joints the smoothing fits: a few centimetres of image noise would turn a head by tens of degrees."""
    face = np.zeros((len(seconds), 3))
    head = detector_pose.head
    if head is None:
        return face
    times, known = detector_pose.times_s, head[:, 2] > 0
    for a in (0, 1):
        face[:, a] = np.interp(seconds, times[known], head[known, a])
    face[:, 2] = np.where(np.arange(len(seconds)) < observed, np.interp(seconds, times, head[:, 2]), 0)
    return face


def _spine(detector_pose, seconds: np.ndarray, observed: int) -> tuple[np.ndarray, np.ndarray]:
    """Seen hip, mid spine (spine_03) and neck on the candidate's exposures, with their lowest confidence."""
    length = len(seconds)
    uv, weight = np.zeros((length, 3, 2)), np.zeros(length)
    if detector_pose.spine is None:
        return uv, weight
    times, points = detector_pose.times_s, detector_pose.spine[:, [0, 3, 6]]
    seen = np.isfinite(points).all((1, 2))
    confidence = np.where(seen, np.min(points[:, :, 2], 1), 0)
    for k in range(3):
        ok = np.isfinite(points[:, k, :2]).all(1)
        if not ok.any():
            return uv, weight
        for a in (0, 1):
            uv[:, k, a] = np.interp(seconds, times[ok], points[ok, k, a])
    weight = np.interp(seconds, times, confidence) * ((seconds >= times[0] - .05) & (seconds <= times[-1] + .05))
    weight[int(observed):] = 0
    return uv, weight
