# Prompt: write the movement definition in the exercise generator

Work in the existing MyWorkoutAssistant checkout. Answer in English. Read `AGENTS.md`, then run
`bash scripts/handoff_motion_definitions.sh`.

## Goal
The exercise generator owns how an exercise is performed. It writes that once, when the exercise is created, and
the movement generator (`exercise_motion_v2`) only reads it. No step needs the user.

## Today
- The generator stores text cues in `planningProfile` (`setupCue`, `executionCue`, `jointAction`, `support`,
  `bench`, `limbMode`).
- `exercise_motion_v2/discovery/definition.py` asks a small local model to turn them into structured fields.
  A run on 2026-12-27 showed faults: a position code (`seated_hinged`) in the `validStartState` sentence, a bench
  press with no hand or foot contact, a good morning with an `upper_back` contact "on body". Drafts are in
  `/var/tmp/v2-default-proof.42Zf9R/defs` (temporary).

## What to build
1. Add an optional `movementDefinition` object to each exercise definition. It is exactly the reply that
   `draft_schema(exercise)` describes; the script prints the schema. `build_contract(exercise, reply)` in the same
   file validates it and builds the contract.
2. Fill it from what the generator already knows (position, supports, joint actions, laterality, equipment) in
   code wherever that determines the value. Ask the model only to choose among enum values for the rest.
3. Validate with `build_contract` and reject or retry invalid output. Do not loosen its checks. If the schema
   cannot express an exercise, report that exercise instead of forcing a value.
4. Fill existing definitions once (backfill), including the plan the script reads.
5. Verify the field survives the generator's own read/write paths, the plan digests (`planningProfile.binding`)
   and the phone app's plan round trip.

Generic rules only: no per-exercise branches or name lookups.

## Ownership
- Yours: `exercise_library_generator_pkg/`, `workout_generator_pkg/`, their tests and the plan backfill.
- Not yours: `exercise_motion_v2/`, `scripts/run_exercise_motion_*`, `docs/motion_v2/progress.md` and
  `replacement.md`. Another session is changing them, including the reader of `movementDefinition`. Report any
  change you need there instead of making it.
- The checkout has uncommitted work. Keep it. Do not commit, push or delete files without authorization.

## Done when
Every exercise of the plan has a `movementDefinition` that `build_contract` accepts, a new exercise gets one
without user input, focused tests pass, and you report which exercises you could not express and why.
