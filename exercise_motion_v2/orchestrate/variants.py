"""Deterministic variant transforms and kinematic checks for derived exercise skeletons.

Handles ``weighted_vest``, ``single_arm``, ``combo`` and ``assisted`` movements from already-completed
canonical base skeletons while recording durable provenance and enforcing kinematic invariants.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

import numpy as np

from ..physics.vest import vest_objects

MAJOR_BONES = (
    ("left_shoulder", "left_elbow"),
    ("left_elbow", "left_wrist"),
    ("right_shoulder", "right_elbow"),
    ("right_elbow", "right_wrist"),
    ("left_hip", "left_knee"),
    ("left_knee", "left_ankle"),
    ("right_hip", "right_knee"),
    ("right_knee", "right_ankle"),
)


def _extract(payload: Mapping[str, Any]) -> tuple[list[str], np.ndarray]:
    frames = payload.get("frames") or []
    if not frames:
        raise ValueError("skeleton payload has no frames")
    names = list(frames[0]["joints"].keys())
    pts = np.array([[f["joints"][n] for n in names] for f in frames], dtype=float)
    return names, pts


def _write_frames(payload: dict[str, Any], names: list[str], pts: np.ndarray, fps: float | None = None) -> dict[str, Any]:
    out = copy.deepcopy(payload)
    rate = float(fps if fps is not None else (out.get("fps") or 30.0))
    out["frames"] = [
        {
            "timeSec": round(i / rate, 6),
            "joints": {name: [round(float(x), 6) for x in pts[i, j]] for j, name in enumerate(names)},
        }
        for i in range(len(pts))
    ]
    return out


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def attach_vest(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Overlay procedural weighted-vest plates onto a completed base skeleton."""
    out = copy.deepcopy(dict(payload))
    names, pts = _extract(out)
    vest_objs = vest_objects(pts, names, np.zeros(3))
    constraints = out.setdefault("equipmentConstraints", {})
    scene = constraints.setdefault("scene", {"version": 1, "provenance": "inferred", "objects": []})
    scene["objects"] = [o for o in scene.get("objects", []) if not o.get("worn")] + vest_objs
    return out


def derive_single_arm(payload: Mapping[str, Any], active_side: str = "right") -> dict[str, Any]:
    """Keep active arm motion, park idle arm at a relaxed hang (preserving segment lengths), keep 1 implement."""
    if active_side not in ("left", "right"):
        raise ValueError(f"active_side must be 'left' or 'right', got {active_side!r}")
    idle = "left" if active_side == "right" else "right"
    names, pts = _extract(payload)
    s_key, e_key, w_key = f"{idle}_shoulder", f"{idle}_elbow", f"{idle}_wrist"
    if all(k in names for k in (s_key, e_key, w_key)):
        si, ei, wi = names.index(s_key), names.index(e_key), names.index(w_key)
        upper = float(np.median(np.linalg.norm(pts[:, ei] - pts[:, si], axis=1)))
        fore = float(np.median(np.linalg.norm(pts[:, wi] - pts[:, ei], axis=1)))
        down = np.array([0.0, -1.0, 0.0])
        pts[:, ei] = pts[:, si] + down * upper
        pts[:, wi] = pts[:, ei] + down * fore

    out = _write_frames(dict(payload), names, pts)
    scene = (out.get("equipmentConstraints") or {}).get("scene") or {}
    objs = scene.get("objects")
    if isinstance(objs, list):
        kept = []
        dropped_one = False
        for obj in objs:
            kind = str(obj.get("kind") or obj.get("type") or "").upper()
            side = str(obj.get("side") or obj.get("hand") or "").lower()
            if kind in ("DUMBBELL", "HANDLE", "KETTLEBELL"):
                if side and side.startswith(idle):
                    continue
                if not side and dropped_one:
                    continue
                dropped_one = True
            kept.append(obj)
        scene["objects"] = kept
    return out


def compose_combo(payload_a: Mapping[str, Any], payload_b: Mapping[str, Any],
                  transition_frames: int = 8) -> dict[str, Any]:
    """Chain two completed base movements with pelvis-aligned horizontal continuity and cosine blend."""
    if transition_frames < 0:
        raise ValueError(f"transition_frames must be >= 0, got {transition_frames}")
    names_a, pts_a = _extract(payload_a)
    names_b, pts_b = _extract(payload_b)
    if names_a != names_b:
        raise ValueError("joint lists differ between part A and part B")

    pelvis_idx = names_a.index("pelvis") if "pelvis" in names_a else 0
    offset = pts_a[-1, pelvis_idx].copy() - pts_b[0, pelvis_idx].copy()
    offset[1] = 0.0  # preserve ground height
    pts_b_aligned = pts_b + offset[None, None, :]

    parts = [pts_a]
    if transition_frames > 0:
        t = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, transition_frames + 2)[1:-1]))
        mid = (1.0 - t[:, None, None]) * pts_a[-1][None] + t[:, None, None] * pts_b_aligned[0][None]
        parts.append(mid)
    parts.append(pts_b_aligned)
    combined = np.concatenate(parts, axis=0)
    return _write_frames(dict(payload_a), names_a, combined)


def check_kinematics(payload: Mapping[str, Any], *, max_bone_drift_m: float = 0.01,
                     max_joint_step_m: float = 0.25, min_y_m: float = -0.02) -> tuple[bool, dict[str, Any], list[str]]:
    """Verify basic physical integrity of a derived skeleton payload."""
    names, pts = _extract(payload)
    reasons: list[str] = []
    finite = bool(np.isfinite(pts).all())
    if not finite:
        reasons.append("non_finite_joint")
        return False, {"frames": len(pts), "finite": False}, reasons

    min_y = float(np.min(pts[:, :, 1]))
    if min_y < min_y_m:
        reasons.append(f"floor_penetration:{min_y:.4f}m")

    max_step = float(np.max(np.linalg.norm(np.diff(pts, axis=0), axis=2))) if len(pts) > 1 else 0.0
    if max_step > max_joint_step_m:
        reasons.append(f"joint_step_jump:{max_step:.4f}m")

    max_drift = 0.0
    worst_bone = ""
    for a, b in MAJOR_BONES:
        if a in names and b in names:
            lens = np.linalg.norm(pts[:, names.index(b)] - pts[:, names.index(a)], axis=1)
            drift = float(np.ptp(lens))
            if drift > max_drift:
                max_drift = drift
                worst_bone = f"{a}->{b}"
    if max_drift > max_bone_drift_m:
        reasons.append(f"bone_length_drift:{worst_bone}:{max_drift:.4f}m")

    metrics = {
        "frames": len(pts),
        "finite": finite,
        "minY": round(min_y, 5),
        "maxJointStepM": round(max_step, 5),
        "maxBoneDriftM": round(max_drift, 5),
        "worstBone": worst_bone,
    }
    return (not reasons), metrics, reasons


def build_variant_receipt(kind: str, base_ids: list[str], base_shas: list[str],
                          skeleton_path: Path, skeleton_bytes: bytes,
                          metrics: Mapping[str, Any]) -> dict[str, Any]:
    """Produce a durable generate-plan-compatible receipt for a derived movement."""
    return {
        "status": "completed",
        "source": f"derived:{kind}",
        "skeleton": str(skeleton_path),
        "skeletonSha256": sha256_bytes(skeleton_bytes),
        "visualReview": "pending",
        "provenance": {
            "kind": kind,
            "baseIds": list(base_ids),
            "baseSha256s": list(base_shas),
            "metrics": dict(metrics),
        },
    }


def derive_variant(spec: Mapping[str, Any], load_base) -> tuple[dict[str, Any], dict[str, Any]]:
    """Transform a ``motionVariant`` spec into ``(payload, metrics)`` after strict kinematic checks.

    ``load_base(base_id) -> (payload_dict, sha256_str)``. Raises ``ValueError`` if invalid.
    """
    kind = str(spec.get("kind") or "").lower()
    if kind in ("weighted_vest",):
        base_id = str(spec["baseId"])
        base_pay, base_sha = load_base(base_id)
        payload = attach_vest(base_pay)
        base_ids, base_shas = [base_id], [base_sha]
    elif kind == "single_arm":
        base_id = str(spec["baseId"])
        base_pay, base_sha = load_base(base_id)
        payload = derive_single_arm(base_pay, str(spec.get("activeSide") or "right"))
        base_ids, base_shas = [base_id], [base_sha]
    elif kind == "assisted":
        base_id = str(spec["baseId"])
        base_pay, base_sha = load_base(base_id)
        payload = copy.deepcopy(base_pay)
        base_ids, base_shas = [base_id], [base_sha]
    elif kind == "combo":
        a_id, b_id = str(spec["partAId"]), str(spec["partBId"])
        pay_a, sha_a = load_base(a_id)
        pay_b, sha_b = load_base(b_id)
        payload = compose_combo(pay_a, pay_b, int(spec.get("transitionFrames", 8)))
        base_ids, base_shas = [a_id, b_id], [sha_a, sha_b]
    else:
        raise ValueError(f"unsupported motionVariant kind: {kind!r}")

    ok, metrics, reasons = check_kinematics(payload)
    if not ok:
        raise ValueError(f"derived variant failed kinematic checks: {', '.join(reasons)}")

    payload["provenance"] = {"kind": kind, "baseIds": base_ids, "baseSha256s": base_shas, "metrics": metrics}
    return payload, metrics
