"""Bundle building and verification (pure). Wire format is the legacy ``wear_movement_bundle_json_v2``."""
from __future__ import annotations

import hashlib
import json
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


def provenance(cand: Candidate) -> dict:
    """What produced and accepted this candidate; carried in the acceptance receipt, never hidden."""
    return {"exercise": cand.clip.exercise_key, "sourceVideoSha256": cand.meta["sourceVideoSha256"],
            "reconstructionSha256": cand.clip.video_sha,
            "registrationSha256": cand.clip.registration_sha, "contactSha256": cand.clip.contact_sha,
            "movement": cand.verdict.diagnostics,
            "checks": [{"name": c.name, "value": c.value, "limit": c.limit, "owner": c.owner}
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
    if not SHA.fullmatch(cand.meta.get("sourceVideoSha256") or ""):
        raise ValueError("missing parent video identity")
    frames = payload["frames"]
    interval = [int(frames[0]["sourceFrameIndex"]), int(frames[-1]["sourceFrameIndex"]) + 1]
    skeleton = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    ident = {"segmentId": id, "role": role, "playback": playback, "skeletonSha256": sha(skeleton.encode()),
             "sourceVideoSha256": cand.meta["sourceVideoSha256"], "sourceIntervalHalfOpen": interval,
             "clockSha256": sha([f["sourceTimeSec"] for f in frames]), "contractSha256": sha(contract),
             "roleExposures": list(exposures or (interval[0],))}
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


def _member_problems(m: dict, contract_sha: str) -> list[str]:
    ev, name = m["sourceEvidence"], m.get("id")
    src, acc = ev.get("sourceReceipt", {}), ev.get("acceptanceReceipt", {})
    bad = []
    if m.get("role") not in ROLES or m.get("playback") not in PLAYBACK:
        bad.append(f"{name}: unsupported role or playback")
    if m["skeletonSha256"] != sha(m["skeletonJson"].encode()):
        bad.append(f"{name}: skeleton hash mismatch")
    if not (_sealed_ok(ev, "sourceEvidenceSha256") and _sealed_ok(src) and _sealed_ok(acc)):
        bad.append(f"{name}: receipt digest invalid")
    expected = {"segmentId": name, "role": m.get("role"), "playback": m.get("playback"),
                "skeletonSha256": m["skeletonSha256"], "contractSha256": contract_sha,
                **{k: ev.get(k) for k in ("sourceVideoSha256", "clockSha256", "sourceIntervalHalfOpen", "roleExposures")}}
    if any(r.get(k) != v for r in (src, acc) for k, v in expected.items()) or acc.get("status") != "valid":
        bad.append(f"{name}: receipts do not match member identity")
    lo, hi = ev.get("sourceIntervalHalfOpen", (0, 0))
    if not ev.get("roleExposures") or any(not lo <= e < hi for e in ev["roleExposures"]):
        bad.append(f"{name}: exposures outside source interval")
    return bad


def verify(doc: dict, contract: dict | None = None) -> list[str]:
    """Problems in a bundle: wire format, digests, receipt/member identity, role coverage, parent contract."""
    if doc.get("format") != FORMAT or doc.get("version") != VERSION:
        return ["not a wear movement bundle v2"]
    segments, c_sha = doc.get("segments") or [], doc.get("contract", {}).get("sha256", "")
    bad = [] if segments else ["bundle has no segments"]
    if contract is not None and c_sha != sha(contract):
        bad.append("parent contract identity mismatch")
    ids = [m.get("id") for m in segments]
    bad += ["duplicate segment id"] * (len(ids) != len(set(ids)))
    for m in segments:
        bad += _member_problems(m, c_sha)
    bad += [f"missing required role {r}" for r in set(doc.get("requiredRoles") or ()) - {m.get("role") for m in segments}]
    return bad
