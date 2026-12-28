# Exercise library planning profiles

The generation CLI and the MCP's missing-exercise path use the same publication step after muscle, equipment and deterministic review. An exercise definition is still a reusable movement, not an individual prescription. This extension is for the Python planner; it does not depend on Android retaining extra JSON fields.

## Review an existing schema-v2 library

From the repository root in PowerShell, with the input and output filenames set to distinct paths:

```powershell
python .\exercise_library_review.py --checkpoint-file $inputLibrary --output-file $outputLibrary --evidence-only
python .\exercise_library_review.py --checkpoint-file $inputLibrary --output-file $outputLibrary --planning-only --batch-size 5
```

These are alternative modes. Evidence-only refreshes local facts and preserves matching reviewed hints. Planning-only also proposes and reviews missing hints using the configured model endpoint. A second request evaluates fields independently of the proposal call; this is **not** independent scientific verification. Only movement descriptors and gear names go into this classification pass, not workout history, user goals, identifiers, or the inventory's numeric weights. The CLI writes a sibling `.planning-progress.json` after each reviewed batch. Reuse the same input and destination to resume. Never use a full multi-profile backup as a flat library.

## Evidence contract

- `planningProfile.derived`: anatomy (including for timed exercises), declared equipment, and selectable load summary where available. Pair totals use app accounting. These are not recommended working weights.
- `sourced`: existing reviewed annotations resolved by definition identity. The workout generator loads its own authoritative annotations rather than trusting a profile's source claims.
- `inferred`: qualitative model suggestions retained after review. The planner receives these as advisory context, not hard movement qualifications, muscle credit, progression rules or proven setup facts. An inferred family label does not merge identities or transfer loads.
- `unresolved`: missing or rejected attributes. Missing support or load information is not evidence that a movement is easier.
- `planningReview.conflicts`: normalized naming/configuration collisions in an existing catalog, for manual review. A new collision prevents generation from publishing it. Existing definitions are never merged by this review.
- Reviewed descriptions carry a revision covering the definition binding, instructions, planning evidence and required capabilities. Display-only equipment renames preserve eligibility. Missing linked equipment or required capabilities exclude the movement. When an attachment or configuration cannot be established, the profile conservatively depends on the declared alternatives.
- Older profiles with instructions and no matching revision require a planning refresh before import. Use the planning-only command above with a separate output. Evidence-only refresh does not approve old instructions. Libraries without profiles still use the legacy path. The revision detects stale content and does not authenticate the file's author. IDs, existing names, movements, prescriptions, and historical records are not rewritten by the profile pass.
