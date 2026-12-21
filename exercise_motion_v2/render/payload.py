"""Candidate -> legacy-compatible ``wearPreviewSkeleton`` payload (schemaVersion 1).

Owns exactly: key names/shapes the Android/Wear loader reads, frame clock, bounds, loop block.
Does not own: fixed-rig FK/contact sampling, boneSides/shoeOrientation, foot geometry; those are
produced by fit/physics and attached verbatim through ``Candidate.meta['export_extras']``
(top level) and ``Candidate.meta['frame_extras']`` (per frame list). Provenance/gates are not
exported here: validation evidence lives in the Verdict and is attached by orchestrate.
"""
from __future__ import annotations

import numpy as np

from exercise_motion_v2.contracts import Candidate

REQUIRED_TOP = ("schemaVersion", "kind", "fps", "jointNames", "bounds", "frames")
_FRAME_EXTRAS_FORBIDDEN = {"joints", "timeSec", "frameIndex"}


def _fps(times: np.ndarray, fallback: float) -> float:
    return float((len(times) - 1) / (times[-1] - times[0])) if len(times) > 1 else float(fallback)


def bounds_of(joints: np.ndarray) -> dict:
    """Axis-aligned bounds over all joints and frames (the Android ``bounds`` object)."""
    lo, hi = joints.reshape(-1, 3).min(axis=0), joints.reshape(-1, 3).max(axis=0)
    return {"minX": float(lo[0]), "minY": float(lo[1]), "minZ": float(lo[2]),
            "maxX": float(hi[0]), "maxY": float(hi[1]), "maxZ": float(hi[2]),
            "center": ((lo + hi) / 2).tolist(), "size": (hi - lo).tolist()}


def center_xz(joints: np.ndarray) -> np.ndarray:
    """Centre the scene on the bounds midpoint in x/z only; y stays floor-referenced."""
    flat = joints.reshape(-1, 3)
    shift = (flat.min(axis=0) + flat.max(axis=0)) / 2
    shift[1] = 0.0
    return joints - shift


def _frames(cand: Candidate, joints: np.ndarray, start_frame: int, extras: list) -> list[dict]:
    names, times, clip = cand.pose.joint_names, cand.pose.times_s, cand.clip
    # The source stage owns the true (possibly 29.97 fps) clock; default to a uniform offset.
    source_times = cand.meta.get("sourceTimesSec", clip.start_s + times - times[0])
    out = []
    for i in range(len(joints)):
        frame = {"frameIndex": i, "sourceFrameIndex": start_frame + i,
                 "timeSec": float(times[i] - times[0]),
                 "sourceTimeSec": float(source_times[i]),
                 "joints": {n: joints[i, k].tolist() for k, n in enumerate(names)}}
        if extras:
            bad = _FRAME_EXTRAS_FORBIDDEN & set(extras[i])
            if bad:
                raise ValueError(f"frame_extras may not override {sorted(bad)}")
            frame.update(extras[i])
        out.append(frame)
    return out


def build_payload(cand: Candidate, *, title: str | None = None, loop: bool = True, center: bool = True) -> dict:
    """Export a Candidate. Pure and deterministic: equal inputs give byte-equal JSON."""
    joints = np.asarray(cand.fit.joints, dtype=np.float64)
    if joints.shape != cand.pose.joints.shape:
        raise ValueError(f"fit joints {joints.shape} != pose joints {cand.pose.joints.shape}")
    if not np.isfinite(joints).all():
        raise ValueError("non-finite joints cannot be exported")
    names, meta, clip = cand.pose.joint_names, cand.meta, cand.clip
    if center:
        joints = center_xz(joints)
    t = cand.pose.times_s
    fps = _fps(t, clip.fps)
    n = len(joints)
    start_frame = int(meta.get("sourceStartFrame", round(clip.start_s * clip.fps)))
    extras = list(meta.get("frame_extras", ()))
    if extras and len(extras) != n:
        raise ValueError("frame_extras length must equal frame count")
    span = float(t[-1] - t[0]) if n > 1 else 0.0
    payload = {
        "schemaVersion": 1, "kind": "wearPreviewSkeleton",
        "title": title or meta.get("title", clip.exercise_key),
        "source": {"fps": fps, "frameCount": n, "activeStartFrame": start_frame,
                   "activeEndFrame": start_frame + n - 1},
        "fps": fps, "frameCount": n, "jointNames": list(names),
        "rootJoint": meta.get("rootJoint", "pelvis" if "pelvis" in names else names[0]),
        "groundContactMode": meta.get("groundContactMode", "none"),
        "renderFloorY": meta.get("renderFloorY", 0.0),
        "renderFloorSource": meta.get("renderFloorSource"),
        "elevatedSupportSurfaces": list(meta.get("elevatedSupportSurfaces", ())),
        "bakedPreviewConfiguration": {"canonicalWorldUp": True, "invertScene": False,
                                      "selectedLoopIndex": 0 if loop else -1},
        "loop": {"enabled": bool(loop), "sourceStartFrame": start_frame,
                 "sourceEndFrame": start_frame + n - 1, "durationSec": span,
                 "periodSec": n / fps, "transition": "continuous", "restartFadeMillis": 0},
        "bounds": bounds_of(joints),
        "frames": _frames(cand, joints, start_frame, extras),
    }
    clash = set(meta.get("export_extras", {})) & set(payload)
    if clash:
        raise ValueError(f"export_extras may not override {sorted(clash)}")
    payload.update(meta.get("export_extras", {}))
    return payload


def validate_payload(p: dict) -> list[str]:
    """Structural check mirroring what the Android loader requires. Returns problems (empty = ok)."""
    bad = [f"missing {k}" for k in REQUIRED_TOP if k not in p]
    if bad:
        return bad
    names = p["jointNames"]
    for k in ("minX", "maxX", "minY", "maxY", "minZ", "maxZ"):
        if k not in p["bounds"]:
            bad.append(f"bounds.{k}")
    for i, f in enumerate(p["frames"]):
        if set(f.get("joints", ())) != set(names):
            bad.append(f"frame {i} joint set differs from jointNames")
        elif any(len(v) != 3 or not np.isfinite(v).all() for v in f["joints"].values()):
            bad.append(f"frame {i} has a non-3 or non-finite joint")
    if p.get("kind") != "wearPreviewSkeleton" or p.get("schemaVersion") != 1:
        bad.append("kind/schemaVersion")
    return bad
