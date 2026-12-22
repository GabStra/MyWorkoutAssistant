"""Render-owned gate measures: playback continuity and the loop seam, from the exported payload.

Limits and definitions are ported from the legacy policy (fitting/contacts/playback_measurements.py,
loop_seam.py, rig_interpolation.py). The seam is only measured: nothing here edits keys or smooths.
"""
from __future__ import annotations

import numpy as np

from exercise_motion_v2.contracts import Measure
from exercise_motion_v2.render.payload import validate_payload
from exercise_motion_v2.render.sampler import seam_metrics
from ..sampling import sample_joints

OWNER = "render"
C1_VELOCITY_JUMP_BODY_RATIO = 0.001     # rendered velocity jump limit when playback is C1 (rig Hermite / Catmull-Rom)
SEAM_VELOCITY_BODY_RATIO = 0.25         # loop_seam.MAX_VELOCITY_MISMATCH_BODY_RATIO: limit for non-C1 (linear) sampling
SEAM_STEP_EXCESS_BODY_RATIO = 0.004     # loop_seam.MAX_STEP_EXCESS_BODY_RATIO (stored-sample proxy, diagnostic)
NEIGHBOUR_STEP_FACTOR = 1.25            # loop_seam.seam_errors: wrap step may exceed neighbouring steps by this factor
DERIVATIVE_EPSILON = 1e-4               # rig_interpolation.frame_boundary_velocity_jumps


def body_scale(points: np.ndarray, names: tuple[str, ...] | list[str]) -> float:
    """Median hip-knee-ankle chain length (first complete side), else the largest per-frame joint extent."""
    index = {n: i for i, n in enumerate(names)}
    for side in ("left", "right"):
        chain = [f"{side}_{part}" for part in ("hip", "knee", "ankle")]
        if all(n in index for n in chain):
            hip, knee, ankle = (points[:, index[n]] for n in chain)
            return max(0.01, float(np.median(np.linalg.norm(knee - hip, axis=1) + np.linalg.norm(ankle - knee, axis=1))))
    return max(0.01, float(np.max(np.ptp(points, axis=1))))


def knot_velocity_jumps(sample_at, knots: np.ndarray, fps: float) -> np.ndarray:
    """|outgoing - incoming| one-sided velocity at each knot, per joint: (len(knots), J). Smooth curvature does not count."""
    offsets = np.array([-2.0, -1.0, 0.0, 1.0, 2.0]) * DERIVATIVE_EPSILON
    poses = sample_at((knots[:, None] + offsets).ravel()).reshape(len(knots), 5, -1, 3)  # (K, 5, J, 3)
    before2, before, centre, after, after2 = np.moveaxis(poses, 1, 0)
    incoming = 3 * centre - 4 * before + before2
    outgoing = -3 * centre + 4 * after - after2
    return np.linalg.norm((outgoing - incoming) * fps / (2 * DERIVATIVE_EPSILON), axis=-1)


def seam_proxies(points: np.ndarray, scale: float) -> dict:
    """Stored-sample seam proxies (legacy ``seam_errors``): last and first poses are adjacent samples."""
    step = points[0] - points[-1]
    incoming, outgoing = points[-1] - points[-2], points[1] - points[0]
    neighbouring = np.maximum(np.linalg.norm(incoming, axis=-1), np.linalg.norm(outgoing, axis=-1))
    excess = np.maximum(np.linalg.norm(step, axis=-1) - NEIGHBOUR_STEP_FACTOR * neighbouring, 0.0)
    return {"seamPositionJumpMeters": float(np.linalg.norm(step, axis=-1).max()),
            "seamStepExcessMeters": float(excess.max()), "seamStepExcessLimitMeters": SEAM_STEP_EXCESS_BODY_RATIO * scale,
            "seamVelocityMismatchMetersPerSecond": float(np.linalg.norm(np.stack((step - incoming, outgoing - step)), axis=-1).max())}


def measure_playback(payload: dict, method: str = "linear") -> tuple[tuple[Measure, ...], dict]:
    """Measures for the playback and loopSeam gates plus never-gating diagnostics.

    ``method`` is the sampler the production viewer uses: "catmull" is C1 (like the rig Hermite),
    "linear" is not, so (as in legacy) knot velocity continuity is not asserted and the seam uses the
    looser stored-proxy velocity limit. Measures pass iff value <= limit.
    """
    names = tuple(payload["jointNames"])
    keys = np.array([[f["joints"][n] for n in names] for f in payload["frames"]], dtype=np.float64)
    count, fps, wrap = len(keys), float(payload["fps"]), bool(payload.get("loop", {}).get("enabled", True))
    scale = body_scale(keys, names)
    problems = validate_payload(payload)
    measures = [Measure("renderPayload", float(len(problems)), 0.0, OWNER)]
    diagnostics: dict = {"bodyScale": scale, "payloadProblems": problems, "method": method,
                         "endpoints": seam_metrics(keys, names)}
    if "fixedRig" in payload:
        from ..rig_playback import sample_rig
        diagnostics["method"] = payload["fixedRig"]["interpolation"]
        sampler = lambda cursors: sample_rig(payload["fixedRig"], cursors, wrap)
        c1 = True
    else:
        sampler = lambda cursors: sample_joints(keys, names, cursors, wrap, method)
        c1 = method == "catmull"
    knots = np.arange(count) if wrap else np.arange(1, count - 1)
    if c1 and len(knots):
        jumps = knot_velocity_jumps(sampler, knots, fps)
        measures.append(Measure("playback", float(jumps.max()), C1_VELOCITY_JUMP_BODY_RATIO * scale, OWNER))
    if wrap:
        seam = knot_velocity_jumps(sampler, np.array([0]), fps)
        limit = (C1_VELOCITY_JUMP_BODY_RATIO if c1 else SEAM_VELOCITY_BODY_RATIO) * scale
        measures.append(Measure("loopSeam", float(seam.max()), limit, OWNER))
        diagnostics["seam"] = seam_proxies(keys, scale)
        diagnostics["seamJointStepsOverAllInCycle"] = _seam_outlier_joints(keys, names)
    return tuple(measures), diagnostics


def _seam_outlier_joints(keys: np.ndarray, names: tuple[str, ...]) -> dict[str, float]:
    """Joints whose wrap step exceeds every in-cycle step (e.g. the lateral wrist seam), in metres."""
    wrap_step = np.linalg.norm(keys[0] - keys[-1], axis=-1)
    in_cycle = np.linalg.norm(np.diff(keys, axis=0), axis=-1).max(axis=0)
    return {names[j]: float(wrap_step[j]) for j in np.flatnonzero(wrap_step > in_cycle)}
