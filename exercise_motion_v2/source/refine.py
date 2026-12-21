"""Source-guided refinement: fit the reconstruction to the detector's 2D joints in one fixed camera."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..contracts import PoseTrack
from .articulation import FitReport, Problem, fit_articulation
from .projection import Camera, Pose2D, from_camera, observe, recentered, to_camera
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
                            *, max_evaluations: int = 80) -> tuple[PoseTrack, FitReport]:
    """Pure: bone-length-preserving fit to image observations. Returns the input track when not improved."""
    problem = build_problem(track, source_time_s, pose, camera)
    if len(track.times_s) < 5 or not problem.weights.any():
        return track, FitReport(False, 0, 0.0, 0.0)
    fitted, report = fit_articulation(problem, fps, max_evaluations=max_evaluations)
    if not report.applied:
        return track, report
    return replace(track, joints=from_camera(fitted, camera)), report
