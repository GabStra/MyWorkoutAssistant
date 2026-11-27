# Handoff — Jennifer 4-week A/B plan generation (2026-11-14)

State: **package regenerated with recurring A/B prescription metadata; actual-package load-history runtime validation and both app assemblies passed. No device import or live E2E performed.** The original paused-run details below are historical.

## Photo-corrected artifact (2026-11-15)

The current package and validation sidecar are `workouts/jennifer_4week_pdf_plan.json` and `.validation.json`. Photo review corrected the biceps curl to the hammer curl load (3.5 kg per hand / 7 kg pair; the old 8 kg mark is historical) and Weighted Crunch to one 3.5 kg dumbbell. The approximately 30-degree prone/chest-supported cue belongs to the row. W1A photo effort marks and clarified triceps movement are in exercise notes; uncertain handwriting and source limits are listed in `build/wod_session/photo_review/photo_review.md`.

The package is titled `4-week A/B training plan`, with four uniquely identified `Session A` and four `Session B` workouts. `prescriptionLabel` identifies Week 1–4 and `prescriptionOrdinal` gives the order. Each A/B template and exercise slot has a stable recurring ID; workout/global/component/exercise/set IDs remain unique per prescription. Loaded work uses `LAST_WORKING_LOAD`, while set-history overwrite stays false, progression stays OFF, and calibration stays disabled. Band Pallof has a stable slot ID with load policy `NONE`.

The current artifact passed builder schema/domain checks, independent source comparison, and original-PDF source-line replay (68/68). Current actual-package runtime validation passed: Week 1 A squat history carried 42.5 kg to Week 2 A while retaining the 9-rep prescription; same-definition A/B lateral slots remained isolated. Both mobile and Wear `assembleDebug` passed, along with 40 targeted recurrence/source/pipeline tests (not a full suite). No device import or live E2E was performed.

## Resumed result (2026-11-14)

- Import package: `workouts/jennifer_4week_pdf_plan.json`; validation/checksum summary: `workouts/jennifer_4week_pdf_plan.validation.json`.
- Eight ordered workouts, 68 PDF exercise occurrences, 24 supersets. All original RPE and rep/rest ranges remain in occurrence notes; week-four executable reps start at the lower bound with min/max preserved.
- PDF prescriptions were extracted into `build/wod_session/resume_audit/pdf_prescription.json` and assembled deterministically by `jennifer_package_builder.py` in that directory. The headless model conversation was not restarted.
- Photo re-review places the approximately 30-degree prone/chest-supported cue on the row, not the flat bench. The biceps curl uses the same 3.5 kg-per-hand load as the hammer curl (7 kg pair); the old 8 kg mark is historical. Weighted Crunch uses one 3.5 kg dumbbell. Week 1 A photo effort cues are retained in that session's exercise notes only.
- Retained band Pallof from the PDF, with the notebook dumbbell substitution as a historical note only. Created a single-dumbbell Dead Bug variation to avoid pair-total load ambiguity. The requested five-minute preparation bike remains additional to the PDF.
- Fixed generic zero-rest paired-side support across app execution, editor/display/export, and generator normalization/contracts. Null remains bilateral; zero executes both sides without inserting a rest; positive rest retains existing behavior. **Use the updated app build for this package.**
- Passed original-PDF line replay and independent data checks, actual Kotlin package parse/materialization/assembly test, 7 shared factory tests, 12 phone-renderer tests, and 3 focused generator regressions. Both `:mobile:compileDebugKotlin` and `:wearos:compileDebugKotlin` passed.
- No phone/Wear installation, device import, live E2E, or broad test suite was performed. Production changes remain uncommitted alongside pre-existing unrelated work.

## Goal

Turn the coach's 4-week upper/lower block (2 sessions per week, Allenamento A/B, weeks 1-4) plus the loads actually used in the two performed sessions (12/11 A, 14/11 B, transcribed from the paper notebook) into an app plan package with eight workouts.

## Artifacts (all under `build/wod_session/`)

| File | What it is |
|---|---|
| `request_2026-11-14_4week_AB.txt` | The exact first message for the generator: program verbatim, resolved rest values, recorded session loads, encoding rules. |
| `inputs.txt` | Headless driver script: `@file:` the request, then `@file:` `reply_requirements.txt`. |
| `reply_requirements.txt` | Operator facts that unblock the requirements tool: muscle list, allowed coverage roles, sessionsPerWeek 2, trainingDays [0,3], no volume floors. |
| `library_jennifer_2026-11-14.json` | Jennifer's library (324 definitions from the backup) plus three definitions created by the coverage pass → 327. |
| `coverage.log` | Coverage pass output; created `Chest Supported Dumbbell Row`, `Dumbbell Dead Bug`, `Dumbbell Pallof Press`. |
| `run1.log`, `run2.log`, `run3.log` | Successive generator attempts (run3 = current, stopped at the requirements stage). |

Created definition ids (needed if the plan is imported and the ids are checked): `Chest Supported Dumbbell Row 8a0387ab-0b46-568c-ab88-2a5c8552a828` (Dumbbell Pair + Adjustable Bench), `Dumbbell Dead Bug 8d3a66e3-b1cb-5ec1-a4fd-57b7c491e880` (Dumbbell Pair), `Dumbbell Pallof Press e70f8680-af8c-51ff-9a20-731d3b0bc64f` (single Dumbbell).

Input backup: `C:\Users\gabri\Downloads\workout_store_backup_generator_jennifer_2026-11-14_17-54-46.json` (profile Jennifer, 62.5 kg, 56 workouts, 324 definitions, **no history at all**).

## Exact command

```
python scripts/generate_wod_headless.py --inputs-file build/wod_session/inputs.txt -- \
  --history-backup-file "C:/Users/gabri/Downloads/workout_store_backup_generator_jennifer_2026-11-14_17-54-46.json" \
  --exercise-library-file build/wod_session/library_jennifer_2026-11-14.json
```

Endpoint is OpenCode Go (`https://opencode.ai/zen/go/v1`, `deepseek-v4.1-flash`, key `LLM_API_KEY` in `.env`) — confirmed in the log line `LLM model: deepseek-v4.1-flash @ https://opencode.ai/zen/go/v1`. Nothing to change there.

## Code change made (uncommitted)

`workout_generator_pkg/constants.py`: `DEEPSEEK_CHAT_MAX_TOKENS` 8000 → 32000. Reason: the chat endpoint counts reasoning tokens against `max_tokens` even with thinking disabled, so run 2 died with `TruncatedResponseError: Response truncated at the 8192-token non-thinking budget` while submitting requirements. 32000 verified accepted by the endpoint (65536 also accepted).

## Blockers found, with evidence

1. **Requirements tool rejects an empty muscle list** — `set_workout_requirements` fails with `/exerciseSelection/muscles: [] should be non-empty` (also `minItems`). A coach text that states no muscle targets cannot satisfy the schema on its own; the operator has to supply the muscle list. Handled by `reply_requirements.txt`.
2. **Execution rules must reference declared coverage keys** — run 1 looped on `Coverage keys not declared in requiredCoverage: ['knee_dominant']` with `allowedCoverageKeys: []`. Either declare the role in `requiredCoverage` or drop the rule. Roles available: `MOVEMENT_COVERAGE_ROLES` in `workout_generator_pkg/muscle_roles.py` (knee_dominant, hip_dominant, posterior_chain, horizontal_push/pull, vertical_push/pull, lateral_delt, rear_delt, elbow_flexion/extension, core, calves, planes, unilateral, lateral_movement, rotational_core).
3. **Missing movements** — the library had no chest-supported row, no dead bug, no dumbbell Pallof. Fixed in the library via `workout_importer_pkg.generators.ensure_workout_coverage` (audit → emit → muscle/feasibility review). The generator cannot create definitions itself (`set_workout_requirements`, `search_exercise_library`, `get_exercise_candidates`, `select_exercises`, `audit_workout_plan` are its whole toolset), so a missing movement has to be fixed in the library first or the run stops and asks.
4. **Budget** — see the constant above.

## What the run had reached

Run 3 consumed both input lines, was mid-requirements (second extraction after my facts, 481 KB of log), and had not yet shown the approval question. Latest conversation: `workouts/conversation_sessions/253c0f8f-5b09-405c-810a-1119bb6ee9e3/messages.json`.

## Next steps, in order

1. Restart with the same command. `inputs.txt` replays both lines from the top, so the model gets the program and the requirement facts immediately.
2. When the requirements preview appears, answer `CONFIRM REQUIREMENTS`. If it asks about the three created movements, they now exist in the library — answer by name.
3. Expect the eight-workout draft, then `audit_workout_plan`; fix findings via its repair prompts (do not weaken rest values or the load anchors), then `CONFIRM GENERATE`.
4. Export writes to `workouts/`; importing to the phone is a separate, manual step.

## Assumptions baked into the prompt (overrule if wrong)

- Dual-DB loads are stored as pair totals (`8 kg` per hand → 16 kg pair) where that load applies. The biceps curl is 3.5 kg per hand (7 kg pair), matching the hammer curl; the old 8 kg mark is historical.
- Week 4 rep ranges resolve to their lower bound (8, 10, 12, 10).
- Rest ranges resolve to one exact value: 90 s (superset B), 75 s (C/D supersets), 60 s (E, triceps, Pallof), 120 s (squat, RDL), 90 s (hip thrust).
- Pallof Press remains the PDF's anchored resistance band; the notebook dumbbell substitution is history-only and does not quantify band resistance.
- No per-set RIR field is used. The W1A photo annotations are qualitative effort guidance, not training-history observations.
- Body mass comes from the backup profile (62.5 kg), not from the note in the deleted intro block.
