"""Source-guided refinement: fit the reconstruction to the detector's 2D joints in one fixed camera."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy.ndimage import gaussian_filter1d

from ..contracts import PoseTrack
from .articulation import FitReport, Problem, fit_articulation
from .projection import Camera, Pose2D, from_camera, mirrored_name, observe, recentered, to_camera
from .skeleton import ALIGNMENT_JOINTS, ANGLE_CHAINS, CORE, ROOT, bones, index_of


def projection_segments(names, moved):
    """Distinct consecutive joint pairs of the angle chains that are both free to move."""
    idx = index_of(names)
    pairs = dict.fromkeys((idx[a], idx[b]) for chain in ANGLE_CHAINS for a, b in zip(chain, chain[1:])
                          if a in idx and b in idx)
    return tuple(p for p in pairs if p[0] in moved and p[1] in moved)


def build_problem(track: PoseTrack, source_time_s, pose: Pose2D, camera: Camera) -> Problem:
    names, idx = track.joint_names, index_of(track.joint_names)
    points = to_camera(track.joints, camera)
    camera = recentered(camera, points, names, pose, source_time_s, ALIGNMENT_JOINTS)
    edges = tuple((p, c) for c, p in bones(names))
    moved = [c for _, c in edges] + [idx[ROOT]]
    seen_xy, weights = observe(pose, camera, names, moved, source_time_s)
    target = points.copy()
    for m, joint in enumerate(moved):
        target[:, joint, :2] = np.where(weights[:, m, None] > 0, seen_xy[:, m], points[:, joint, :2])
    return Problem(points, track.times_s, edges, idx[ROOT], target, weights,
                   tuple(idx[n] for n in CORE if n in idx), projection_segments(names, set(moved)))


def refine_with_source_pose(track: PoseTrack, source_time_s, pose: Pose2D, camera: Camera, fps: float,
                            *, max_evaluations: int = 300) -> tuple[PoseTrack, FitReport]:
    """Pure: bone-length-preserving fit to image observations. Returns the input track when not improved."""
    problem = build_problem(track, source_time_s, pose, camera)
    if len(track.times_s) < 5 or not problem.weights.any():
        return track, FitReport(False, 0, 0.0, 0.0)
    fitted, report = fit_articulation(problem, fps, max_evaluations=max_evaluations)
    if not report.applied:
        return track, report
    return replace(track, joints=from_camera(fitted, camera)), report


FULL_VIEW_RATIO = (0.7, 0.9)  # shorter-bone visibility: below, the image angle is not trusted; above, fully
VIEW_SMOOTH_SECONDS = 0.1
VIEW_SEAM_SECONDS = 0.3  # both clip ends get the same correction so a loop does not jump


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _visible_bend(pose: Pose2D, camera: Camera, times_s, chain, lengths):
    """Image-plane flexion (T,) of a limb chain and how far to trust it, from the detector alone."""
    xy, seen = [], np.ones(len(times_s))
    for joint in chain:
        k = pose.names.index(mirrored_name(joint, camera.swap_bilateral))
        xy.append(np.stack([np.interp(times_s, pose.times_s, pose.joints[:, k, a]) for a in (0, 1)], -1))
        seen = np.minimum(seen, np.interp(times_s, pose.times_s, pose.confidence[:, k]))
    upper, lower = xy[1] - xy[0], xy[2] - xy[1]
    scale = np.hypot(*camera.transform[:2])
    ratio = np.minimum(*(np.linalg.norm(v, axis=-1) / (scale * length) for v, length in zip((upper, lower), lengths)))
    low, high = FULL_VIEW_RATIO
    trust = np.nan_to_num(np.clip((ratio - low) / (high - low), 0.0, 1.0) * seen)
    bend = np.arccos(np.clip(np.sum(_unit(upper) * _unit(lower), axis=-1), -1.0, 1.0))
    return np.nan_to_num(bend), trust


def match_visible_extension(track: PoseTrack, source_time_s, pose: Pose2D, camera: Camera, fps: float) -> PoseTrack:
    """Open elbows that depth bends more than the video shows.

    Shoulder position and the shoulder-to-wrist direction are kept, as are bone lengths; only the
    reach grows. Nothing happens where the arm points toward the camera, and no elbow is bent further.
    """
    names, points = list(track.joint_names), track.joints.copy()
    for side in ("left", "right"):
        chain = [f"{side}_{part}" for part in ("shoulder", "elbow", "wrist")]
        if not all(n in names and mirrored_name(n, camera.swap_bilateral) in pose.names for n in chain):
            continue
        s, e, w = (names.index(n) for n in chain)
        upper, lower = points[:, e] - points[:, s], points[:, w] - points[:, e]
        a, b = np.linalg.norm(upper, axis=-1), np.linalg.norm(lower, axis=-1)
        bend = np.arccos(np.clip(np.sum(_unit(upper) * _unit(lower), axis=-1), -1.0, 1.0))
        seen_bend, trust = _visible_bend(pose, camera, source_time_s, chain, (np.median(a), np.median(b)))
        excess = gaussian_filter1d(trust * np.maximum(bend - seen_bend, 0.0), VIEW_SMOOTH_SECONDS * fps,
                                   mode="nearest")
        ends = min(excess[0], excess[-1])
        index = np.arange(len(excess))
        blend = np.clip(np.minimum(index, index[::-1]) / max(VIEW_SEAM_SECONDS * fps, 1.0), 0.0, 1.0)
        excess = ends + (excess - ends) * blend
        wanted = np.maximum(bend - excess, 0.0)
        reach = np.sqrt(np.maximum(a * a + b * b + 2 * a * b * np.cos(wanted), 0.0))
        along = _unit(points[:, w] - points[:, s])
        side_axis = _unit(upper - along * np.sum(upper * along, axis=-1, keepdims=True))
        projected = (a * a - b * b + reach * reach) / np.maximum(2 * reach, 1e-12)
        elbow = points[:, s] + along * projected[:, None] + side_axis * np.sqrt(
            np.maximum(a * a - projected * projected, 0.0))[:, None]
        wrist = points[:, s] + along * reach[:, None]
        changed = excess > 1e-6
        hand = f"{side}_hand"
        if hand in names:
            points[changed, names.index(hand)] += (wrist - points[:, w])[changed]
        points[changed, e], points[changed, w] = elbow[changed], wrist[changed]
    return replace(track, joints=points)


AGREEMENT_FLOOR_M = 0.02  # detector jitter: limbs closer to the image than this count alike
LIMB_CHAINS = (("shoulder", "elbow", "wrist"), ("hip", "knee", "ankle"))


def image_agreement(track: PoseTrack, source_time_s, pose: Pose2D, camera: Camera) -> dict[str, float]:
    """Per limb joint, how well the reconstruction's limb lands where the detector saw it, in (0, 1].

    Measured from the limb's own shoulder or hip, so a shifted body does not count against it, and one
    value per limb, so two sides are never mixed bone by bone. A share proportional to the fourth power of
    this value weighs two sides by their inverse squared errors.
    """
    names, idx = track.joint_names, index_of(track.joint_names)
    points = to_camera(track.joints, camera)
    camera = recentered(camera, points, names, pose, source_time_s, ALIGNMENT_JOINTS)
    result = {}
    for side in ("left", "right"):
        for chain in LIMB_CHAINS:
            joints = [f"{side}_{part}" for part in chain]
            if not all(j in idx for j in joints):
                continue
            ids = [idx[j] for j in joints]
            xy, seen = observe(pose, camera, names, ids, source_time_s)
            used = np.min(seen, axis=1) > 0
            if not used.any():
                continue
            offset = (xy - xy[:, :1]) - (points[:, ids, :2] - points[:, ids[:1], :2])
            error = float(np.sqrt(np.mean(np.median(np.sum(offset[used, 1:] ** 2, axis=-1), axis=0))))
            share = (AGREEMENT_FLOOR_M ** 2 / (AGREEMENT_FLOOR_M ** 2 + error ** 2)) ** 0.25
            result.update({joint: share for joint in joints[1:]})
    return result
