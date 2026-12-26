"""Source-guided refinement: fit the reconstruction to the detector's 2D joints in one fixed camera."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy.ndimage import gaussian_filter1d

from ..contracts import SUPPORT_SLIDE_BODY_RATIO, PoseTrack
from .articulation import FitReport, Problem, fit_articulation
from .contact import contact_masks, still_feet, trunk_length
from .projection import (Camera, Pose2D, from_camera, image_to_motion_plane, mirrored_name, observe, recentered,
                         to_camera)
from .skeleton import ALIGNMENT_JOINTS, ANGLE_CHAINS, CORE, ROOT, SPINE, bones, index_of


def projection_segments(names, moved):
    """Distinct consecutive joint pairs of the angle chains that are both free to move."""
    idx = index_of(names)
    pairs = dict.fromkeys((idx[a], idx[b]) for chain in ANGLE_CHAINS for a, b in zip(chain, chain[1:])
                          if a in idx and b in idx)
    return tuple(p for p in pairs if p[0] in moved and p[1] in moved)


def support_holds(names, masks, still):
    """[(joint index, mask)] for each unbroken support span; a foot seen still holds its ankle too."""
    masks = dict(masks)
    for foot, mask in still.items():
        for joint in (foot, foot.replace("foot", "ankle")):
            masks[joint] = masks.get(joint, False) | mask
    holds = []
    for joint, mask in masks.items():
        edges = np.flatnonzero(np.diff(np.concatenate([[False], mask, [False]])))
        for start, stop in edges.reshape(-1, 2):
            if stop - start > 1:
                span = np.zeros(len(mask), bool)
                span[start:stop] = True
                holds.append((names.index(joint), span))
    return tuple(holds)


def build_problem(track: PoseTrack, source_time_s, pose: Pose2D, camera: Camera, contacts=()) -> Problem:
    names, idx = track.joint_names, index_of(track.joint_names)
    points = to_camera(track.joints, camera)
    camera = recentered(camera, points, names, pose, source_time_s, ALIGNMENT_JOINTS)
    edges = tuple((p, c) for c, p in bones(names))
    moved = [c for _, c in edges] + [idx[ROOT]]
    seen_xy, weights = observe(pose, camera, names, moved, source_time_s)
    target = points.copy()
    for m, joint in enumerate(moved):
        target[:, joint, :2] = np.where(weights[:, m, None] > 0, seen_xy[:, m], points[:, joint, :2])
    observe_spine(pose, camera, names, moved, points, source_time_s, target, weights)
    holds = support_holds(list(names), contact_masks(contacts, names, len(track.times_s)),
                          still_feet(pose, camera, names, track.joints, source_time_s))
    return Problem(points, track.times_s, edges, idx[ROOT], target, weights,
                   tuple(idx[n] for n in CORE if n in idx), projection_segments(names, set(moved)), holds,
                   SUPPORT_SLIDE_BODY_RATIO * trunk_length(names, track.joints) / 2)


def observe_spine(pose: Pose2D, camera: Camera, names, moved, points, times_s, target, weights) -> None:
    """Give the spine joints image targets from the seen spine polyline; ``target`` and ``weights`` are updated.

    A vertebral point is not the body model's joint: it lies behind it, and at another height. So only the
    change of the spine's bow is observed. Each joint keeps its place along the reconstruction's pelvis->neck
    chord and its clip-median offset from it; across the chord it follows the polyline at that same height.
    Where the trunk points at the camera the chord is too short to say anything.
    """
    idx = index_of(names)
    if pose.spine is None or not {"pelvis", "neck"} <= set(idx):
        return
    xy = np.stack([np.stack([np.interp(times_s, pose.times_s, pose.spine[:, k, a]) for a in (0, 1)], -1)
                   for k in range(pose.spine.shape[1])], 1)
    seen = np.min([np.interp(times_s, pose.times_s, pose.spine[:, k, 2])
                   for k in range(pose.spine.shape[1])], axis=0)
    seen = seen * ((times_s >= pose.times_s[0]) & (times_s <= pose.times_s[-1]) & np.isfinite(xy).all(axis=(1, 2)))
    spine = image_to_motion_plane(np.nan_to_num(xy), camera.transform)

    def local(p, start, end):
        """(along, across) of points p (T, ..., 2) as shares of the start->end chord."""
        chord = end - start
        offset = p - start
        square = np.maximum(np.sum(chord * chord, axis=-1), 1e-12)
        return (np.sum(offset * chord, axis=-1) / square,
                (chord[..., 0] * offset[..., 1] - chord[..., 1] * offset[..., 0]) / square)

    pelvis, neck = points[:, idx["pelvis"], :2], points[:, idx["neck"], :2]
    chord = neck - pelvis
    trunk = float(np.median(np.linalg.norm(points[:, idx["neck"]] - points[:, idx["pelvis"]], axis=-1)))
    shorter = np.minimum(np.linalg.norm(spine[:, -1] - spine[:, 0], axis=-1), np.linalg.norm(chord, axis=-1))
    low, high = FULL_VIEW_RATIO
    trust = seen * np.clip((shorter / max(trunk, 1e-12) - low) / (high - low), 0.0, 1.0)
    used = trust > 0
    if not used.any():
        return
    along, across = local(spine, spine[:, :1], spine[:, -1:])
    normal = np.stack([-chord[:, 1], chord[:, 0]], -1)  # times a share across: metres
    for m, joint in enumerate(moved):
        if names[joint] not in SPINE:
            continue
        place, own = local(points[:, joint, :2], pelvis, neck)
        height = float(np.median(place[used]))
        bow = np.array([np.interp(height, np.maximum.accumulate(a), c) for a, c in zip(along, across)])
        bow -= np.median((bow - own)[used])
        target[:, joint, :2] = points[:, joint, :2] + np.where(used, bow - own, 0.0)[:, None] * normal
        weights[:, m] = trust


def refine_with_source_pose(track: PoseTrack, source_time_s, pose: Pose2D, camera: Camera, fps: float,
                            *, contacts=(), max_evaluations: int = 300) -> tuple[PoseTrack, FitReport]:
    """Pure: bone-length-preserving fit to image observations. Returns the input track when not improved.

    Supports stay where they are, within the published slide of a planted foot: the ``contacts`` given and
    the feet the video shows still.
    """
    problem = build_problem(track, source_time_s, pose, camera, contacts)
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


def bend_visibility(upper, lower, lengths, scale, confidence):
    """Trust an image angle only as far as both bones are visible at the camera scale."""
    ratio = np.minimum(*(np.linalg.norm(v, axis=-1) / max(scale * length, 1e-12)
                         for v, length in zip((upper, lower), lengths)))
    low, high = FULL_VIEW_RATIO
    return np.nan_to_num(np.clip((ratio - low) / (high - low), 0.0, 1.0) * confidence)


def _visible_bend(pose: Pose2D, camera: Camera, times_s, chain, lengths):
    """Image-plane flexion (T,) of a limb chain and how far to trust it, from the detector alone."""
    xy, seen = [], np.ones(len(times_s))
    for joint in chain:
        k = pose.names.index(mirrored_name(joint, camera.swap_bilateral))
        xy.append(np.stack([np.interp(times_s, pose.times_s, pose.joints[:, k, a]) for a in (0, 1)], -1))
        seen = np.minimum(seen, np.interp(times_s, pose.times_s, pose.confidence[:, k]))
    upper, lower = xy[1] - xy[0], xy[2] - xy[1]
    scale = np.hypot(*camera.transform[:2])
    trust = bend_visibility(upper, lower, lengths, scale, seen)
    bend = np.arccos(np.clip(np.sum(_unit(upper) * _unit(lower), axis=-1), -1.0, 1.0))
    return np.nan_to_num(bend), trust


def unseen_bend(points, names, source_time_s, pose: Pose2D, camera: Camera) -> float:
    """Mean radians elbows are bent beyond what the video shows, where it can show it."""
    names, excess = list(names), []
    for side in ("left", "right"):
        chain = [f"{side}_{part}" for part in ("shoulder", "elbow", "wrist")]
        if not all(n in names and mirrored_name(n, camera.swap_bilateral) in pose.names for n in chain):
            continue
        s, e, w = (points[:, names.index(n)] for n in chain)
        lengths = tuple(np.median(np.linalg.norm(v, axis=-1)) for v in (e - s, w - e))
        seen, trust = _visible_bend(pose, camera, source_time_s, chain, lengths)
        bend = np.arccos(np.clip(np.sum(_unit(e - s) * _unit(w - e), axis=-1), -1.0, 1.0))
        excess.append(np.mean(trust * np.maximum(bend - seen, 0.0)))
    return float(sum(excess))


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
