"""Stability, symmetry and support-contact measures of a finished motion. Reported as evidence; they gate nothing."""
from __future__ import annotations

import numpy as np

from ..physics.clearance import _carried
from ..physics.drawn_body import _surface_samples, load_movement
from .rig import I

PAD_GAP_M = .01    # a carried part further than this from its pad is reported
SHIN_DEG = 5.      # a shin leaning sideways this much more than in the smooth input is reported


def posture(joints: np.ndarray) -> dict[str, float]:
    """Symmetry about the body's sagittal plane, trunk roll/twist, knee and shin alignment and how still the feet and
    pelvis are, for (T,24,3) joints with y up."""
    g = lambda n: joints[:, I(n)]
    x = np.median(g("left_hip") - g("right_hip") + g("left_shoulder") - g("right_shoulder"), 0) * [1, 0, 1]
    x /= np.linalg.norm(x)
    y = np.array([0, 1., 0])
    f = np.cross(x, y)
    frame = np.stack([x, y, f])
    out = {}
    for root, limbs in (("shoulder", ("elbow", "wrist")), ("hip", ("knee", "ankle"))):
        origin = (g("left_" + root) + g("right_" + root)) / 2
        for joint in limbs:
            left = (g("left_" + joint) - origin) @ frame.T
            right = (g("right_" + joint) - origin) @ frame.T * [-1, 1, 1]
            out[f"mismatch_{joint}_cm"] = 100 * np.percentile(np.linalg.norm(left - right, axis=1), 95)
    for name in ("shoulder", "hip"):
        v = g("left_" + name) - g("right_" + name)
        out[f"{name}_roll_deg"] = np.degrees(np.percentile(np.abs(np.arcsin(v[:, 1] / np.linalg.norm(v, axis=1))), 95))
    a, b = g("left_shoulder") - g("right_shoulder"), g("left_hip") - g("right_hip")
    twist = np.degrees(np.arctan2(a @ f, a @ x) - np.arctan2(b @ f, b @ x))
    out["twist_deg"] = np.percentile(np.abs((twist + 180) % 360 - 180), 95)
    for side, sign in (("left", 1), ("right", -1)):
        hip, knee, ankle = (g(f"{side}_{n}") for n in ("hip", "knee", "ankle"))
        u, v = np.linalg.norm(knee - hip, axis=1), np.linalg.norm(ankle - knee, axis=1)
        out[f"{side}_knee_offplane_cm"] = 100 * np.median((((knee - hip) - (ankle - hip) * (u / (u + v))[:, None]) @ x) * sign)
        shin = ankle - knee
        out[f"{side}_shin_sideways_deg"] = np.degrees(np.median(np.arctan2((shin @ x) * sign, np.abs(shin @ y) + 1e-9)))
        out[f"{side}_ankle_travel_cm"] = 100 * np.percentile(np.linalg.norm(ankle - np.median(ankle, 0), axis=1), 95)
    pelvis = g("pelvis")
    out["pelvis_travel_cm"] = 100 * np.percentile(np.linalg.norm(pelvis - np.median(pelvis, 0), axis=1), 95)
    return {k: round(float(v), 2) for k, v in out.items()}


def pad_gaps(payload: dict) -> dict[str, dict]:
    """Gap (+) or sinking (-), cm, between each drawn part a pad carries and that pad's top face, over all frames."""
    if not any(o.get("kind") == "BENCH" for o in
               ((payload.get("equipmentConstraints") or {}).get("scene") or {}).get("objects", ())):
        return {}
    body, _, pads = load_movement(payload)
    rows = {}
    for index, pad in enumerate(pads):
        if not pad.support_joints:
            continue
        low, high = np.array([pad.low[0], -.3, pad.low[2]]), np.array([pad.high[0], .3, pad.high[2]])
        for part in _carried(pad):
            gaps = []
            for t in range(len(body)):
                if part not in body.frame(t):
                    continue
                v, faces = body.frame(t)[part]
                s = _surface_samples(((v - pad.center[t]) @ pad.axes[t])[faces])
                s = s[np.all((s > low) & (s < high), axis=1)]
                gaps.append(100 * (s[:, 1].min() - pad.high[1]) if len(s) else np.inf)  # inf: not over the pad
            g = np.array(gaps)
            over = g[np.isfinite(g)]
            if not len(g):
                continue
            rows[f"pad{index}:{part}"] = dict(
                off_pad_frames=round(float(1 - len(over) / len(g)), 2),
                median_cm=round(float(np.median(over)), 1) if len(over) else None,
                min_cm=round(float(over.min()), 1) if len(over) else None,
                max_cm=round(float(over.max()), 1) if len(over) else None)
    return rows


def gap_notes(contacts: dict, output: dict, smooth: dict) -> list[str]:
    """Known-gap lines for the measures that are out of tolerance."""
    notes = [f"support_gap:{key}:{row['median_cm']}cm" for key, row in contacts.items()
             if row["median_cm"] is not None and abs(row["median_cm"]) > 100 * PAD_GAP_M]
    notes += [f"support_part_off_pad:{key}" for key, row in contacts.items() if row["median_cm"] is None]
    for side in ("left", "right"):
        key = f"{side}_shin_sideways_deg"
        if abs(output[key] - smooth[key]) > SHIN_DEG:
            notes.append(f"shin_lean_added:{side}:{output[key] - smooth[key]:.0f}deg")
    return notes
