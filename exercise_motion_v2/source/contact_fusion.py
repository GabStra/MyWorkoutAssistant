"""Combine the visual support observation with measured FECO and GVHMR contact evidence.

Each source says per frame: touching, not touching, or nothing. Any "not touching" wins over any
"touching" (a recorded conflict), with one exception: FECO judges appearance frame by frame, so its "not
touching" cannot lift a foot that stays put near the floor while another source sees it touching. Nothing
stays unknown.

* visual (LLM support observation or retained foot patches): touching inside its spans, not touching
  elsewhere for the feet it covers;
* FECO (feet): touching if half of any sole region touches, not touching if no vertex does, else nothing;
* GVHMR (feet, wrists): it predicts "stationary", not "on the floor", so touching needs p >= 0.8 and the joint
  near the floor; not touching needs a foot clearly moving (p < 0.2) or well above the floor. Knees are
  not predicted.

A joint without a visual claim is reported only when the measured sources decide most frames; the short
remainder takes the neighbouring decision. Thresholds: standing feet in 68 cached clips (9432 frames) never
fell below p = 0.2. Wrists on the floor are not calibrated (no cached example).
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..contracts import digest
from .load import SourceError
from .projection import ContactSpan, SourceEvidence

STATIC_ON, STATIC_OFF = 0.8, 0.2
FOOT_NEAR_M, FOOT_AIR_M, WRIST_NEAR_M = 0.10, 0.20, 0.15
DECIDED_SHARE = 0.8
PLANTED_M = 0.03  # a foot this close to its resting position near the floor has not lifted
SIDES = ("left", "right")
UNKNOWN, OFF, ON = -1, 0, 1


def _gvhmr(static: dict, names, joints: np.ndarray) -> dict[str, np.ndarray]:
    probability = np.asarray(static["probability"], float)
    columns = {name: probability[:, k] for k, name in enumerate(static["jointNames"])}
    if probability.ndim != 2 or len(probability) != len(joints):
        raise SourceError("stationary-joint predictions do not match the reconstruction")
    at = {name: joints[:, list(names).index(name), 1] for name in columns}
    floor = np.percentile(np.minimum(at["left_foot"], at["right_foot"]), 2)
    states = {}
    for side in SIDES:
        p = np.maximum(columns[side + "_ankle"], columns[side + "_foot"])
        height = at[side + "_foot"] - floor
        state = np.full(len(p), UNKNOWN)
        state[(p >= STATIC_ON) & (height < FOOT_NEAR_M)] = ON
        state[(p < STATIC_OFF) | (height > FOOT_AIR_M)] = OFF
        states[side + "_foot"] = state
        wrist = side + "_wrist"
        states[wrist] = np.where((columns[wrist] >= STATIC_ON) & (at[wrist] - floor < WRIST_NEAR_M), ON, UNKNOWN)
    return states


def _feco(receipt: dict, pose_record: dict, parents, track_parents: np.ndarray, swapped: bool) -> dict:
    identity, result = receipt["identity"], receipt["result"]
    if (identity["sourceVideoSha256"] != pose_record["sourceVideoSha256"]
            or identity["poseSha256"] != digest(pose_record) or receipt["resultSha256"] != digest(result)):
        raise SourceError("FECO receipt belongs to another video or pose")
    states = {}
    for side in SIDES:
        rows = result["feet"][side]
        if len(rows) != len(parents):
            raise SourceError("FECO receipt does not cover the detector exposures")
        by_parent = {}
        for parent, row in zip(parents, rows):
            if row is None:
                continue
            share = [row[region] / size for region, size in result["regionSizes"].items()]
            by_parent[parent] = ON if max(share) >= 0.5 else OFF if max(share) == 0 else UNKNOWN
        target = SIDES[1 - SIDES.index(side)] if swapped else side
        states[target + "_foot"] = np.array([by_parent.get(int(i), UNKNOWN) for i in track_parents])
    return states


def _spans(joint: str, mask: np.ndarray) -> list[ContactSpan]:
    last = len(mask) - 1
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False].astype(int)))
    return [ContactSpan(joint, start / last, (stop - 1) / last) for start, stop in edges.reshape(-1, 2)]


def _planted(names, joints: np.ndarray) -> dict[str, np.ndarray]:
    """Per foot, frames where the reconstructed foot is near the floor and at its resting position."""
    feet = {side: joints[:, list(names).index(side + "_foot")] for side in SIDES}
    floor = np.percentile(np.minimum(feet["left"][:, 1], feet["right"][:, 1]), 2)
    return {side + "_foot": (p[:, 1] - floor < FOOT_NEAR_M)
            & (np.linalg.norm(p - np.median(p, axis=0), axis=1) < PLANTED_M) for side, p in feet.items()}


def fuse(evidence: SourceEvidence, *, names, joints: np.ndarray, track_parents: np.ndarray,
         static: dict | None = None, feco: dict | None = None, pose_record: dict | None = None,
         exposure_parents=None) -> tuple[SourceEvidence, dict]:
    """(evidence with combined contacts, provenance record). ``joints`` (T,J,3) is the +y-up reconstruction,
    ``track_parents`` its parent-frame ordinals and ``exposure_parents`` those of the detector frames."""
    count = len(joints)
    record: dict = {"sources": [], "conflicts": {}, "unavailable": {}}
    measured: dict[str, dict] = {}
    if static is None:
        record["unavailable"]["gvhmr"] = "reconstruction has no stationary-joint predictions"
    else:
        measured["gvhmr"] = _gvhmr(static, names, joints)
    if feco is None or "unavailable" in feco:
        record["unavailable"]["feco"] = (feco or {}).get("unavailable", "no FECO receipt")
    else:
        if pose_record is None or exposure_parents is None:
            raise SourceError("FECO evidence requires the detector exposure record")
        swapped = bool(evidence.camera and evidence.camera.swap_bilateral)
        measured["feco"] = _feco(feco, pose_record, exposure_parents, track_parents, swapped)
        record["license"] = feco.get("license")
    record["sources"] = sorted(measured)

    covered = set(evidence.covered_feet) | {span.joint for span in evidence.contacts}
    visual = {}
    for joint in covered:
        mask = np.zeros(count, bool)
        for span in evidence.contacts:
            if span.joint == joint:
                mask[round(span.start_ratio * (count - 1)):round(span.end_ratio * (count - 1)) + 1] = True
        visual[joint] = np.where(mask, ON, OFF)

    if "feco" in measured:
        planted = _planted(names, joints)
        for joint, state in measured["feco"].items():
            seen = np.logical_or.reduce([other[joint] == ON for other in (*measured.values(), visual)
                                         if joint in other])
            overruled = (state == OFF) & planted[joint] & seen
            if overruled.any():
                record.setdefault("overruled", {})[joint] = int(overruled.sum())
                measured["feco"][joint] = np.where(overruled, UNKNOWN, state)

    contacts = [span for span in evidence.contacts if span.joint not in {j for s in measured.values() for j in s}]
    claimed = set(evidence.covered_feet)
    for joint in sorted({j for s in measured.values() for j in s}):
        votes = [s[joint] for s in (*measured.values(), visual) if joint in s]
        on = np.logical_or.reduce([v == ON for v in votes])
        off = np.logical_or.reduce([v == OFF for v in votes])
        if (on & off).any():
            record["conflicts"][joint] = int((on & off).sum())
        state = np.where(off, OFF, np.where(on, ON, UNKNOWN))
        known = np.flatnonzero(state != UNKNOWN)
        if joint not in visual:
            if len(known) < DECIDED_SHARE * count or (joint.endswith("wrist") and not on.any()):
                continue
            nearest = known[np.abs(known[None, :] - np.arange(count)[:, None]).argmin(axis=1)]
            state = state[nearest]
        contacts += _spans(joint, state == ON)
        if joint.endswith("_foot"):
            claimed.add(joint)
    return replace(evidence, contacts=tuple(contacts), covered_feet=tuple(sorted(claimed))), record
