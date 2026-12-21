# Publication / library packaging (exercise_motion_v2/publish)

Scope: accepted `Candidate` + render payload -> receipt-backed library artifact in the existing `wear_movement_bundle_json_v2` wire format, with provenance, plus a verifiable on-disk library. Imports: `contracts` only (payloads arrive as plain dicts from render via the orchestrator). `library.py` pure; `store.py` the only I/O.

## Behaviour
- `member(cand, payload, id, label, role, playback, contract)`: refuses a rejected Verdict. skeletonJson = canonical payload JSON; interval = `[first sourceFrameIndex, last+1)`; clock hash = digest of payload `sourceTimeSec`; source and acceptance receipts are sealed (`receiptSha256`), evidence sealed (`sourceEvidenceSha256`). The acceptance receipt carries `provenance`: exercise, video sha, every check (value/limit/owner), `knownGaps` (kept visible), score, fit budget.
- `bundle(contract, required_roles, members)`: builds and self-verifies. `verify(doc, contract=None)` returns problem strings: format, skeleton hash, all digests, receipt/member identity, exposures inside interval, duplicate ids, required roles, parent contract hash. Output validates under the legacy `validate_bundle` (tested).
- `write_library` / `read_library`: `bundle.json` (canonical), `manifest.json` (sha256 of every file), and `raw/motion.raw.json` + `cleaned/ground.metadata.json` copied byte-for-byte. Atomic writes; read re-hashes then re-verifies.

## Not done / replaced
- Legacy `verify_producer_receipts` (trusted external producer-record index) is not ported: v2 receipts are self-sealed, so they prove integrity, not independent trust. The orchestrator's store must supply that boundary.
- Legacy `physics_sim` (852) and `physics_bundle` (263) (kinematic refinement, loop-seam trimming, reference targets): replaceable by physics/render stages; not ported here and not claimed.
- v2 size: 167 lines (3 files), 12 functions, 41 branch nodes; largest function `library.member` (27 lines) and `_member_problems`.
Legacy for reference: `publication/*` 1192 lines + `contracts/demonstration_bundle.py` 176.
