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


_LIMB_CHAINS = (
    ("left_shoulder", "left_elbow", "left_wrist"),
    ("right_shoulder", "right_elbow", "right_wrist"),
    ("left_hip", "left_knee", "left_ankle"),
    ("right_hip", "right_knee", "right_ankle"),
)


def _retarget_chain_lengths(pts: np.ndarray, names: list[str], ref_pts: np.ndarray) -> np.ndarray:
    """Match overall trunk scale (pelvis-anchored) and limb segment lengths to ``ref_pts``."""
    out = pts.copy()
    if all(j in names for j in ("pelvis", "left_shoulder", "right_shoulder")):
        pi = names.index("pelvis")
        sl, sr = names.index("left_shoulder"), names.index("right_shoulder")
        ref_trunk = float(np.median(np.linalg.norm(0.5 * (ref_pts[:, sl] + ref_pts[:, sr]) - ref_pts[:, pi], axis=1)))
        cur_trunk = float(np.median(np.linalg.norm(0.5 * (out[:, sl] + out[:, sr]) - out[:, pi], axis=1)))
        if cur_trunk > 1e-4 and ref_trunk > 1e-4:
            scale = float(np.clip(ref_trunk / cur_trunk, 0.75, 1.35))
            if abs(scale - 1.0) > 0.01:
                anchor = out[:, pi:pi + 1, :]
                out = anchor + (out - anchor) * scale
    for chain in _LIMB_CHAINS:
        if not all(j in names for j in chain):
            continue
        for parent, child in zip(chain[:-1], chain[1:]):
            pi, ci = names.index(parent), names.index(child)
            ref_len = float(np.median(np.linalg.norm(ref_pts[:, ci] - ref_pts[:, pi], axis=1)))
            vec = out[:, ci] - out[:, pi]
            norms = np.linalg.norm(vec, axis=1, keepdims=True)
            safe = np.where(norms > 1e-8, vec / np.maximum(norms, 1e-8), np.array([0.0, -1.0, 0.0]))
            out[:, ci] = out[:, pi] + safe * ref_len
    return out


def compose_combo(payload_a: Mapping[str, Any], payload_b: Mapping[str, Any],
                  transition_frames: int = 8) -> dict[str, Any]:
    """Chain two completed base movements with pelvis-aligned continuity and bone-length retargeting."""
    if transition_frames < 0:
        raise ValueError(f"transition_frames must be >= 0, got {transition_frames}")
    names_a, pts_a = _extract(payload_a)
    names_b, pts_b = _extract(payload_b)
    if names_a != names_b:
        raise ValueError("joint lists differ between part A and part B")

    # Retarget Part B onto Part A's median bone lengths so differently scaled lifters never stretch limbs.
    pts_b_ret = _retarget_chain_lengths(pts_b, names_a, pts_a)

    pelvis_idx = names_a.index("pelvis") if "pelvis" in names_a else 0
    offset = pts_a[-1, pelvis_idx].copy() - pts_b_ret[0, pelvis_idx].copy()
    offset[1] = 0.0  # preserve ground height
    pts_b_aligned = pts_b_ret + offset[None, None, :]

    parts = [pts_a]
    if transition_frames > 0:
        steps = transition_frames
        # Auto-widen transition length when joining distant end/start poses so steps stay smooth.
        while True:
            t = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, steps + 2)[1:-1]))
            mid = (1.0 - t[:, None, None]) * pts_a[-1][None] + t[:, None, None] * pts_b_aligned[0][None]
            mid = _retarget_chain_lengths(mid, names_a, pts_a)
            seq = np.concatenate([pts_a[-1:], mid, pts_b_aligned[:1]], axis=0)
            peak = float(np.max(np.linalg.norm(np.diff(seq, axis=0), axis=2)))
            if peak <= 0.12 or steps >= 40:
                break
            steps += 8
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


_STRIP_MODIFIERS = (
    "weighted vest", "single-arm", "single arm", "one-arm", "one arm", "two-handed",
    "two handed", "right-arm", "left-arm", "ring-assisted", "rack-assisted",
    "with one-hand ring support", "with lateral step", "with feet in rings",
    "standing", "seated", "kneeling", "half-kneeling", "incline bench", "flat bench",
    "elevated", "bent-over", "hook-lying", "under bar", "palms-up", "ipsilateral",
    "single-dumbbell", "single-leg", "dumbbell", "barbell", "cable", "rope", "ring", "rings",
    "incline", "decline", "flat", "roman chair", "spin bike", "high", "low", "wide",
)


def _core_tokens(text: str) -> set[str]:
    import re
    s = re.sub(r"[^a-z0-9]+", " ", (text or "").lower())
    for mod in _STRIP_MODIFIERS:
        s = re.sub(rf"\b{re.escape(mod)}\b", " ", s)
    return {tok for tok in s.split() if len(tok) >= 3}


_HOLD_WORDS = ("hold", "plank", "l-sit", "isometric", "static")


def _is_hold_name(name: str) -> bool:
    low = (name or "").lower()
    return any(w in low for w in _HOLD_WORDS)


def motion_span_m(payload: Mapping[str, Any]) -> float:
    """Maximum per-joint axis excursion across the sequence (meters)."""
    _, pts = _extract(payload)
    return float(np.max(np.ptp(pts, axis=0))) if len(pts) > 1 else 0.0


def _is_hold_definition(definition: Mapping[str, Any]) -> bool:
    mode = str(definition.get("completionMode") or "").lower()
    if mode:
        return mode == "stable_hold"
    return _is_hold_name(str(definition.get("name") or ""))


def _best_base_match(target: Mapping[str, Any], candidates: list[Mapping[str, Any]],
                     query_text: str | None = None,
                     is_static_base=None) -> Mapping[str, Any] | None:
    """Select the closest completed canonical base using core movement tokens + muscle overlap.

    When ``is_static_base(cand_id)`` is provided, rejects bases whose measured skeleton motion
    is static/frozen when deriving a dynamic (non-hold) target.
    """
    target_name = query_text if query_text is not None else str(target.get("name") or "")
    t_is_hold = _is_hold_definition(target) if query_text is None else _is_hold_name(target_name)
    t_core = _core_tokens(target_name)
    t_muscles = {str(m) for m in (target.get("muscleGroups") or [])}
    t_eq = str(target.get("equipmentId") or "")
    best_score = 0.0
    best: Mapping[str, Any] | None = None
    for cand in candidates:
        if cand.get("id") == target.get("id"):
            continue
        if not t_is_hold:
            if _is_hold_definition(cand):
                continue
            if is_static_base is not None and is_static_base(str(cand.get("id") or "")):
                continue  # measured skeleton is static/frozen (catches mis-cut dynamic names too)
        c_core = _core_tokens(str(cand.get("name") or ""))
        if not t_core or not c_core:
            continue
        inter = len(t_core & c_core)
        if inter == 0:
            continue
        union = len(t_core | c_core)
        token_sim = inter / union
        c_muscles = {str(m) for m in (cand.get("muscleGroups") or [])}
        m_sim = (len(t_muscles & c_muscles) / len(t_muscles | c_muscles)) if (t_muscles and c_muscles) else 0.0
        eq_bonus = 0.15 if (t_eq and t_eq == str(cand.get("equipmentId") or "")) else 0.0
        score = 0.65 * token_sim + 0.20 * m_sim + eq_bonus
        if score > best_score:
            best_score = score
            best = cand
    return best if best_score >= 0.35 else None


def infer_motion_variant(definition: Mapping[str, Any],
                         completed: list[Mapping[str, Any]],
                         is_static_base=None) -> dict[str, Any] | None:
    """Automatically infer a ``motionVariant`` spec from completed canonical bases.

    Handles ``weighted_vest``, ``combo`` ('X to Y'), ``single_arm``, and closest canonical ``assisted``
    match using core movement tokens, primary muscle overlap, and optional measured motion checks.
    """
    import re
    name = str(definition.get("name") or "")
    nl = name.lower()
    if not name or not completed:
        return None
    if name.startswith("Weighted Vest "):
        base = _best_base_match(definition, completed, name.removeprefix("Weighted Vest "), is_static_base)
        if base:
            return {"kind": "weighted_vest", "baseId": base["id"]}
    if " to " in nl and "to the " not in nl:
        part_a, part_b = [p.strip() for p in re.split(r"\s+to\s+", name, maxsplit=1, flags=re.I)]
        ma = _best_base_match(definition, completed, part_a, is_static_base)
        mb = _best_base_match(definition, completed, part_b, is_static_base)
        if ma and mb and ma["id"] != mb["id"]:
            return {"kind": "combo", "partAId": ma["id"], "partBId": mb["id"], "transitionFrames": 8}
    if any(k in nl for k in ("single-arm", "one-arm", "right-arm", "left-arm")):
        stripped = " ".join(re.sub(r"\b(single-arm|one-arm|right-arm|left-arm)\s+", "", name, flags=re.I).split())
        base = _best_base_match(definition, completed, stripped, is_static_base)
        if base:
            return {"kind": "single_arm", "baseId": base["id"], "activeSide": "left" if "left-arm" in nl else "right"}
    base = _best_base_match(definition, completed, is_static_base=is_static_base)
    if base:
        return {"kind": "assisted", "baseId": base["id"]}
    return None
