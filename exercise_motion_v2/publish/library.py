"""Bundle building and verification (pure). Wire format is the legacy ``wear_movement_bundle_json_v2``."""
from __future__ import annotations

import hashlib
import json
import math
import re

from ..contracts import Candidate

FORMAT, VERSION = "wear_movement_bundle_json_v2", 2
ROLES = frozenset({"primary", "left", "right", "alternating", "other"})
PLAYBACK = frozenset({"loop", "once", "hold"})
SHA = re.compile(r"[0-9a-f]{64}")


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def sha(value) -> str:
    return hashlib.sha256(value if isinstance(value, bytes) else canonical(value)).hexdigest()


def seal(body: dict, field: str = "receiptSha256") -> dict:
    """``body`` plus the digest of everything else."""
    return {**body, field: sha(body)}


def _sealed_ok(doc: dict, field: str = "receiptSha256") -> bool:
    digest = doc.get(field)
    return isinstance(digest, str) and bool(SHA.fullmatch(digest)) and sha({k: v for k, v in doc.items() if k != field}) == digest


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _digest(value) -> bool:
    return isinstance(value, str) and bool(SHA.fullmatch(value))


def _clock(payload: dict) -> tuple[list[int], list[float]]:
    """Read the actual parent exposures, allowing duplicate observations but no time reversal."""
    frames = payload.get("frames") if isinstance(payload, dict) else None
    if not isinstance(frames, list) or not frames or payload.get("frameCount", len(frames)) != len(frames):
        raise ValueError("invalid skeleton frame count")
    indices, seconds = [], []
    for i, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise ValueError("invalid skeleton frame")
        index, time = frame.get("sourceFrameIndex"), frame.get("sourceTimeSec")
        if (type(index) is not int or index < 0 or frame.get("frameIndex", i) != i
                or type(time) not in (int, float) or not math.isfinite(time)):
            raise ValueError("invalid skeleton frame clock")
        if i and (index < indices[-1] or time < seconds[-1] or (index == indices[-1]) != (time == seconds[-1])):
            raise ValueError("inconsistent skeleton frame clock")
        indices.append(index)
        seconds.append(time)
    source, loop = payload.get("source", {}), payload.get("loop", {})
    if (not isinstance(source, dict) or not isinstance(loop, dict)
            or source.get("frameCount", len(frames)) != len(frames)
            or source.get("activeStartFrame", indices[0]) != indices[0]
            or source.get("activeEndFrame", indices[-1]) != indices[-1]
            or loop.get("sourceStartFrame", indices[0]) != indices[0]
            or loop.get("sourceEndFrame", indices[-1]) != indices[-1]):
        raise ValueError("skeleton metadata disagrees with frame clock")
    return indices, seconds


def provenance(cand: Candidate) -> dict:
    """What produced and accepted this candidate; carried in the acceptance receipt, never hidden."""
    return {"exercise": cand.clip.exercise_key, "sourceVideoSha256": cand.meta["sourceVideoSha256"],
            "reconstructionSha256": cand.clip.video_sha,
            "registrationSha256": cand.clip.registration_sha, "contactSha256": cand.clip.contact_sha,
            "selectedClockSha256": cand.clip.clock_sha, "movement": cand.verdict.diagnostics,
            "checks": [{"name": c.name, "value": c.value, "limit": c.limit, "owner": c.owner, "passed": bool(c.passed)}
                       for c in cand.verdict.checks],
            "knownGaps": list(cand.verdict.known_gaps), "score": cand.score,
            "fit": {"objective": cand.fit.objective, "evaluations": cand.fit.evaluations, "budget": cand.fit.budget}}


def member(cand: Candidate, payload: dict, *, id: str, label: str, role: str, playback: str,
           contract: dict, exposures: tuple[int, ...] | None = None, policy: str = "v2",
           renderer: str = "exercise_motion_v2.render") -> dict:
    """One receipt-backed segment. Rejected candidates are never packaged."""
    if not cand.verdict.accepted:
        raise ValueError("refusing to publish a rejected candidate: " + ", ".join(
            c.name for c in cand.verdict.checks if not c.passed))
    if cand.clip.contract_sha is not None and cand.clip.contract_sha != sha(contract):
        raise ValueError("packaging contract differs from generation contract")
    if not _digest(cand.meta.get("sourceVideoSha256")):
        raise ValueError("missing parent video identity")
    indices, seconds = _clock(payload)
    expected_indices, expected_times, _ = cand.source_clock()
    if indices != expected_indices.tolist() or seconds != expected_times.tolist():
        raise ValueError("skeleton clock differs from accepted candidate")
    if "render" in cand.meta and payload is not cand.meta["render"] and canonical(payload) != canonical(cand.meta["render"]):
        raise ValueError("skeleton differs from accepted render")
    interval = [indices[0], indices[-1] + 1]
    skeleton = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    ident = {"segmentId": id, "role": role, "playback": playback, "skeletonSha256": sha(skeleton.encode()),
             "sourceVideoSha256": cand.meta["sourceVideoSha256"], "sourceIntervalHalfOpen": interval,
             "clockSha256": sha(seconds), "contractSha256": sha(contract),
             "roleExposures": [interval[0]] if exposures is None else list(exposures)}
    source = seal({k: ident[k] for k in ("sourceVideoSha256", "clockSha256", "sourceIntervalHalfOpen",
                                         "roleExposures", "contractSha256")}
                  | {"sourceReceipt": seal({**ident, "stage": "source_gate"}),
                     "acceptanceReceipt": seal({**ident, "stage": "final_gate", "status": "valid",
                                                "validationPassed": True, "policyVersion": policy,
                                                "rendererIdentity": renderer, "provenance": provenance(cand)})},
                 "sourceEvidenceSha256")
    return {"id": id, "label": label, "role": role, "playback": playback, "skeletonJson": skeleton,
            "skeletonSha256": ident["skeletonSha256"], "sourceEvidence": source}


def bundle(contract: dict, required_roles: list[str], members: list[dict]) -> dict:
    out = {"format": FORMAT, "version": VERSION,
           "contract": {"sha256": sha(contract), "policyVersion": contract.get("contractPolicyVersion")},
           "requiredRoles": list(dict.fromkeys(required_roles)), "segments": members}
    problems = verify(out, contract)
    if problems:
        raise ValueError("; ".join(problems))
    return out


def _acceptance_ok(receipt: dict, video: str) -> bool:
    proof = receipt.get("provenance", {})
    checks = proof.get("checks")
    gaps = proof.get("knownGaps")
    return (receipt.get("stage") == "final_gate" and receipt.get("status") == "valid"
            and receipt.get("validationPassed") is True
            and _text(receipt.get("policyVersion")) and _text(receipt.get("rendererIdentity"))
            and proof.get("sourceVideoSha256") == video and _text(proof.get("exercise"))
            and _digest(proof.get("reconstructionSha256"))
            and isinstance(gaps, list) and all(_text(gap) for gap in gaps)
            and all(proof.get(key) is None or _digest(proof[key]) for key in ("registrationSha256", "contactSha256", "selectedClockSha256"))
            and isinstance(checks, list) and bool(checks)
            and all(_text(c.get("name")) and _text(c.get("owner")) and c.get("passed", True) is True
                    and "value" in c and "limit" in c for c in checks))


def _member_problems(m: dict, contract_sha: str) -> list[str]:
    ev, name = m["sourceEvidence"], m["id"]
    src, acc = ev["sourceReceipt"], ev["acceptanceReceipt"]
    if not _text(name) or not _text(m.get("label")) or m["role"] not in ROLES or m["playback"] not in PLAYBACK:
        return ["invalid member identity, role or playback"]
    if not (_sealed_ok(ev, "sourceEvidenceSha256") and _sealed_ok(src) and _sealed_ok(acc)):
        return [f"{name}: receipt digest invalid"]
    video = ev["sourceVideoSha256"]
    if not _digest(video) or src.get("stage") != "source_gate" or not _acceptance_ok(acc, video):
        return [f"{name}: invalid source or acceptance provenance"]
    skeleton = m["skeletonJson"]
    if not isinstance(skeleton, str) or m["skeletonSha256"] != sha(skeleton.encode()):
        return [f"{name}: skeleton hash mismatch"]
    payload = json.loads(skeleton)
    indices, seconds = _clock(payload)
    if "enabled" in payload.get("loop", {}) and payload["loop"]["enabled"] is not (m["playback"] == "loop"):
        return [f"{name}: playback disagrees with skeleton loop"]
    interval, exposures = ev["sourceIntervalHalfOpen"], ev["roleExposures"]
    if (interval != [indices[0], indices[-1] + 1] or any(type(i) is not int for i in interval)
            or ev["clockSha256"] != sha(seconds)):
        return [f"{name}: source interval or clock mismatch"]
    if (not isinstance(exposures, list) or not exposures or any(type(i) is not int for i in exposures)
            or len(set(exposures)) != len(exposures) or not set(exposures).issubset(indices)):
        return [f"{name}: invalid role exposures"]
    expected = {"segmentId": name, "role": m["role"], "playback": m["playback"],
                "skeletonSha256": m["skeletonSha256"], "contractSha256": contract_sha,
                "sourceVideoSha256": video, "clockSha256": ev["clockSha256"],
                "sourceIntervalHalfOpen": interval, "roleExposures": exposures}
    if ev["contractSha256"] != contract_sha or any(
            canonical({k: r[k] for k in expected}) != canonical(expected) for r in (src, acc)):
        return [f"{name}: receipts do not match member identity"]
    return []


def _bundle_problems(doc: dict, contract: dict | None) -> list[str]:
    if doc.get("format") != FORMAT or doc.get("version") != VERSION or "frames" in doc:
        return ["not a wear movement bundle v2"]
    segments, roles, parent = doc["segments"], doc["requiredRoles"], doc["contract"]
    if not isinstance(segments, list) or not segments:
        return ["bundle has no segments"]
    if not isinstance(roles, list) or not roles or not set(roles).issubset(ROLES):
        return ["invalid required roles"]
    if not _digest(parent["sha256"]) or contract is not None and (
            parent["sha256"] != sha(contract) or parent.get("policyVersion") != contract.get("contractPolicyVersion")):
        return ["parent contract identity mismatch"]
    intent = (contract or {}).get("demonstrationMembers")
    if intent:
        specs = intent["members"]
        if (intent.get("semantics") != "performer_relative" or len(segments) != len(specs)
                or any(m[key] != spec[key] for m, spec in zip(segments, specs) for key in ("id", "role", "playback"))):
            return ["bundle differs from approved demonstration members"]
    ids, intervals = set(), set()
    for m in segments:
        problems = _member_problems(m, parent["sha256"])
        if problems:
            return problems
        ev = m["sourceEvidence"]
        interval = (ev["sourceVideoSha256"], ev["clockSha256"], *ev["sourceIntervalHalfOpen"])
        if m["id"] in ids or interval in intervals:
            return ["duplicate segment id or source interval"]
        ids.add(m["id"])
        intervals.add(interval)
    return [f"missing required role {r}" for r in set(roles) - {m["role"] for m in segments}]


def verify(doc: dict, contract: dict | None = None) -> list[str]:
    """Report wire or receipt errors for untrusted bundle data without raising on malformed fields."""
    try:
        return _bundle_problems(doc, contract)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
        return [f"malformed bundle: {exc}"]
