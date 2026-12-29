# Workout generator MCP

This is separate from the read-only history connector. Codex launches
`workout_generator_mcp.py` over stdio on demand. Use the same Python environment
as the workout generator, with `mcp[cli]>=1.27,<2` and `filelock>=3.13`.
To register from another checkout, run in PowerShell from the repository root:

```powershell
codex mcp add workout_generator -- (Get-Command python).Source (Resolve-Path .\workout_generator_mcp.py).Path
```

In a new Codex chat, try: “Use workout_generator to list my available backups and
exercise libraries. Ask me which to use, then plan three days per week. Show
me each clarification and preview before proceeding.”

1. `list_workout_inputs` lists likely JSON files in Downloads. Set
   `MYWORKOUT_INPUT_DIR` to change the directory. Provide filenames, not paths.
2. `prepare_workout` starts a session with a request plus an exercise library,
   a history backup, or both. Optional equipment is a separate JSON file.
   The library overrides the backup's exercise definitions, not its training
   history. Use an AppBackup with WorkoutStore and SetHistories; a backup
   lacking definitions needs a separate library. Inline `exercise_definitions`
   and `backup_json` accept actual app data, not a list of names. Prefer files
   for large inputs. Keep files unchanged for the duration of a session.
3. Save the session ID and poll `get_generation_status` while running. Show the
   user the preview and question. Use `resume_generation` with the latest
   turn ID and their answer. Option 1 on an approval question is consent,
   not a default. Only send it when explicitly selected. The generator handles
   final confirmation and export; there is no unchecked generate command.
4. Use the completed filepath or page through `get_generated_workout`.
   Each turn is limited to one hour. After interruption check the saved
   status before continuing; the latest in-flight work may not be saved.

### History before requirements

For a new block, on the phone choose **Save backup → Export for workout MCP**
under the intended profile. Copy the resulting `workout_mcp_*.json` to the
computer's configured input directory and pass that filename as `history_backup`.
This is not a restore file. It contains the profile identifier/name, library,
equipment, linked workout versions, finished sessions and performed sets,
including timings and running summaries. It excludes motion assets and captures,
raw sensor streams, routes, free-text workout notes, settings, credentials and logs.
Use a fresh export after training; the server does not read the phone directly.

The roadmap, block dates, constraints and accepted reviews live in
`workouts/mcp/plans/<plan_id>/plan.json`. The active session links to the
exported prescription in `workouts/mcp/<session_id>/`. Conversation chat is
not the source of truth. Use `list_training_plans` to reconnect.

For a full export, call `list_backup_profiles(history_backup)`
and pass the chosen profile name or ID as `profile`. Multiple profiles require a choice,
even if the file names an active profile. The planner uses shared catalogs and only
that profile's records. Rolling generation and review reuse the plan's selected source;
supply a newer file for new training. The same full-backup profile ID must still exist.
Planning exports and single-profile AppBackups with a ProfileId bind to that ID.
Older files without a profile ID cannot establish profile identity.
No directory-wide latest-file search, background device sync or automatic approval is performed.

The planner receives a compact evidence summary even before requirements approval.
Use `inspect_training_history(plan_id=...)` or `inspect_training_history(history_backup=..., profile=...)`
for a read-only inspection; optional `exercise` filters by a substring of the recorded name.
Counts distinguish confirmed completed sessions from performed work, single-set sessions,
active dates and weeks, and recent strength, timed and running exposures. Mixed sessions can
appear in several categories. Timed activity can include preparation. Historical work without
resolvable exercise identities is kept in exposure totals, not used as movement-specific evidence.
Recent gaps do not imply detraining. A same-load rep comparison is not a forecast or authorization
to set working weights. The generator still checks exact configurations after exercise selection.

### Rolling training plans

Start with `create_training_plan` (roadmap only). Example arguments:

```json
{
  "spec": {
    "goals": ["General strength", "Aerobic endurance"],
    "start_date": "2030-01-07",
    "weeks": 12,
    "block_weeks": 3,
    "sessions_per_week": 2,
    "maximum_session_seconds": 2700,
    "constraints": "Use available equipment.",
    "external_sessions": [{"activity": "club practice", "weekday": 6, "intensity": "variable"}]
  }
}
```

Use `get_training_calendar(plan_id)` to inspect dated sessions, recovery weeks and event conflicts. The optional `first_week` and `last_week` select an inclusive range. Pass the current `review_id` to see proposed changes before accepting a review. A new review replaces that preview.

Automatic plans accept `recovery_every_weeks` and `taper_weeks`. For example, a cadence of four places recovery in weeks 4, 8 and so on. The final event taper takes precedence. With custom phases, specify recovery and taper directly. See the [six-month example and adaptive rules](workout_generator_week_constraints.md#six-month-calendar).

- Goals are ordered. External sessions are separate from generated frequency; one per occurrence, ISO weekdays 1–7 or omit for variable timing. They inform the generator's recovery planning, not automatic set credit. Report actual outside load during review.
- Default phases establish, develop and reassess as the horizon permits. Optional `event_date` reserves a final taper week. Custom `phases` must cover the horizon exactly: each has `weeks`, `focus`, optional `mode` (establish/develop/maintain/recover/taper/assess), and optional `weekly_strength_sets` and `weekly_timed_seconds` preferences. No future exercises or loads are pre-generated.
- Use `list_training_plans` to reconnect and `get_training_plan(plan_id)` to read the current revision, active session or next proposal. Use its revision for mutations. Show the proposal, then call `generate_next_block` with that ID, revision and selected JSON inputs as for `prepare_workout`. Use a fresh history backup when available. Poll, clarify, review and approve exactly as above. Show `block_review` and any differences before approval. Targets are advisory; approved requirements and the native audit take precedence. Alternatively `use_existing_block` links an explicitly chosen completed generator session, without modifying or regenerating it. `detach_training_block` unlinks an unused non-running session without deleting its files.
- Training uses a recurring week until the inclusive block end or an early review. `review_training_progress` takes plan ID, revision, `feedback` (e.g. `{"through":"2030-01-27","completed_sessions":5,"performance":"stable","fatigue":"normal","external_load":"usual"}`). Instead of a manual count, use the bound history or supply an updated `history_backup` or `backup_json`. Only matching workout IDs or versions sharing a global ID in the date window count. No name matching. Unmatched records are unknown, not zero. Rep trends compare recorded best reps at the same load for weighted exercises with comparable equipment; they are signals, not measured strength or recovery. Partial-week expected attendance is prorated and rounded up. Supply `next_spec` to revise future planning, keeping the original start date.
- High reported fatigue proposes a short recovery block. Default recovery/taper volume is 70% of the previous normal weekly volume, configurable with `recovery_volume_percent`; this is a planning heuristic, not a medical threshold. Timed volume is prescribed timed work, not total elapsed time or distance. A block counts as complete at 80% of its planned sessions; below that, or with elevated outside load, demand is held. After recovery or taper the next block returns to the earlier volume, unless fatigue is high, performance or comparable lifts are declining, outside load is elevated or attendance is below 80%; unknown feedback alone does not hold it back. Actual load progression remains app-owned. A review does not modify any prescription.
- Show the review, discrepancies and proposed next block. Only after explicit acceptance call `adapt_training_plan(plan_id, revision, review_id)`. Only the newest preview can be committed. Start the next block separately. `compare_training_blocks` compares two reviewed block numbers. A finished roadmap stops automatically.
- The server stores local plan and review state in `workouts/mcp/plans/<plan_id>/`. Previews, feedback and exercise summaries may contain personal data. This is a review-driven workflow, not a background scheduler or a change to the app's import schema.

### Timed coaching

Use `shortCue` for starting instructions. Add optional `timedCues` to a timer
or run in the draft or deterministic block slot for prompts during the effort.

```json
{"timedCues":[{"elapsedSeconds":120,"text":"Relax your shoulders."},{"elapsedSeconds":540,"text":"One minute to go."}]}
```

This example assumes a ten-minute set. Cue times count active seconds from
each set start, including on countdowns. They must increase and fall before
the shortest timed set in every week. For distance or open-ended goals, use
prompts that still make sense if the workout finishes before a cue.
The preview shows elapsed minutes and seconds. Timed cues do not change
the prescription or progress the load.

### Prescribed PDF (direct import)

For an already-prescribed document, use a filename from `list_workout_inputs.pdf_files`
instead of pasting its contents into the planning conversation. For example:

```json
{"pdf_file":"training.pdf","exercise_library":"my_exercise_library.json",
 "exercise_mappings":{"BACK SQUAT":"Barbell Back Squat"}}
```

Calling `prepare_workout` this way requests direct compilation, not a proposal for a
new program. Do not mix it with a free-text request. The server snapshots the PDF,
runs the prescribed-plan compiler and the native package checks, and returns a
session to poll as above. It does not answer any interactive approval question.
Use `/continue` to retry an interrupted run.

### Equipment review

Use `unavailable_equipment` on `prepare_workout` or `generate_next_block` to exclude
gear by name or ID for this session, even if an old backup lists it. This does
not modify the backup. For example, `["Resistance Band"]` excludes band setups.
The MCP checks equipment links, accessories and recognizable implements before
requesting definitions. For supported PDF load notation it checks selectable
weights too. An unlisted implement is unverified, not proof the user lacks it.

On an equipment question, show the preview and all options. Relay the user's
explicit option number to `resume_generation` with the current turn ID. For PDFs,
the chosen substitution covers every occurrence of the printed name, retaining
the dose and rest but requiring fresh resistance calibration. The last option
stops without export. If no compatible match exists, correct the inventory and
start again. Interactive requests still go through normal requirements and
generation review. Never use an alias mapping to assume a substitution.

### Automatic exercise-library completion

The MCP checks the supplied catalog first. For PDFs it resolves explicit mappings
before looking for missing definitions. In interactive planning it checks required
names explicitly present in user messages, not suggestions invented by the planner.
Use `exercise_mappings` for PDF aliases so a different spelling doesn't create a
second definition. A missing mapped name requests creation under that name.

Only missing movements go to the configured model for classification using the
available equipment. The library generator emits definitions, reviews muscle
semantics and physical feasibility, and validates the results before the workout
compiler uses them. These requests may incur provider charges even for a locally
parsed PDF. Missing equipment, ambiguous matches and failed reviews do not
authorize substitutions or a partial export. Correct the inputs and start a new
session for changed equipment. Interactive approvals still apply.

`get_generation_status` returns `generated_exercises` and `library_file` when
definitions were added. The session keeps the augmented library across turns
without changing the original files. To reuse it elsewhere, copy the returned
library to the configured input directory and pass its filename as `exercise_library`.

### PDF layout support

Italian weekly tables headed `SETTIMANA 1 - ALLENAMENTO …` with lettered
blocks and `SETT 2 SETT 3 …` columns are parsed locally. An explicitly confirmed
gram-to-kilogram typo can be specified as `load_unit_corrections` keyed by
printed exercise name. Suggested starting loads and RPE are instructions,
not fixed weights. A timed hold without a progression table repeats its base
duration, flagged in the notes. Other layouts use the existing source extractor
and may require provider access or clarification. Scanned images require OCR
before import.

The local server uses the generator's existing LLM configuration. Starting
planning may send relevant data to that provider and incur charges. Private
session files, logs, inline inputs and exports remain under workouts/mcp/
until removed. File inputs are referenced, not copied.

For a **local** HTTP client, run `python .\workout_generator_mcp.py --http`
and connect to http://127.0.0.1:8011/mcp. There is no remote authentication.
Do not publish this endpoint or tunnel it directly. ChatGPT remote access
requires an authenticated HTTPS deployment and separate connector registration.

### Short weeks, other training and revisions

- For a new `prepare_workout` request or rolling `PlanSpec`, set
  `workload_priority: "time_efficiency"` to compare shorter straight-set weeks.
  The default is `balanced`. This is a bounded search, not proof of a minimum
  training dose. It tests reductions against the current audit, allocation floors
  and time bounds without shortening prescribed rest intervals. On programs with
  explicit volume goals it can also test dropping repeated isolation slots.
  Without volume goals, specify minimum sets deliberately: the planner cannot
  infer an effective minimum from attendance alone.
- `external_sessions` uses ISO weekdays (Monday = 1). Example:
  `[{"activity":"rowing","weekday":7,"intensity":"variable","demands":["back","hamstrings"]}]`.
  Use library muscle or support keys, not exercise names. Empty demands use a
  general overlap estimate. Unknown weekdays have no placement preference.
  Overlap is cumulative, including across Sunday/Monday, and variable intensity
  is an estimate. It is not measured fatigue or muscle-volume credit.
- These preferences offer explicit tradeoff review at new requirements intake
  when a resolution policy was not already supplied. Strict policies remain
  strict. For programming choices show the complete `preview` table alongside
  the question. Selecting an option never confirms export.
- For a single same-type straight-set revision, relay an explicit instruction
  like `Replace Wide Push-Up with Push-Up on Friday.` Use unique library names.
  An entire replacement schedule can start with `Use the exact weekly schedule.`
  followed by weekday labels and semicolon-separated `Exercise 2 x 8-10` entries
  for every approved training day. Full revisions bind order, sets, reps and
  specified side rests. Reviews, capability checks and fixed workouts still apply.
  After a failed turn, `diagnostics` reports current audit findings if available;
  `previous_review` is read-only, not an approval token.
- Rolling reviews compare daily best load × (1 + reps/30) for recorded weighted
  straight work sets of 1–12 reps. Compare block medians only with at least two
  dates per block and matching definition, equipment, accessories, load convention
  and side rest. The 3% band and breadth of decline are heuristics, not tests of
  strength or recovery. Missing evidence is unknown. The app owns progression.
