# Exercise library discovery

Preview catalogue matches and unmet equipment requirements offline from the project root.

```bash
.venv-linux/bin/python exercise_library_generator.py \
  --equipment-file exercise_libraries/exercise_library_2026-10-14_163235.json \
  --preview-catalogue
```

Generate a library with the configured model and an optional local cache.

```bash
.venv-linux/bin/python exercise_library_generator.py \
  --equipment-file exercise_libraries/exercise_library_2026-10-14_163235.json \
  --inventory-cache-dir ~/.cache/myworkoutassistant/exercises
```

Full discovery starts from the repetition-based rules in `exercise_library_generator_pkg/movement_catalogue.py`. Each primary must supply its own capabilities. Each support slot must match a distinct accessory. An adjustable bench supplies flat and incline positions. Names alone provide no capability evidence. Use `--capabilities-file` for additional approved declarations.

The model proposes further setups, including timed exercises and cardio. The audit sees the combined inventory. A nonempty `--request`, explicit `--no-catalogue`, unscoped imports and named prescriptions bypass automatic inclusion. The existing alphabetical `--max-definitions` cap applies after merging. Bodyweight percentages in the catalogue are estimates.

The sibling `.coverage.json` records matches, exclusions, rejected proposals, filtered aliases, capped names, cache hits, failures, review discards and publication. Catalogue counts measure matched setups, not the fraction of all possible exercises. An excluded setup may have a feasible alternative. Failed runs with discovery data write diagnostics next to the review checkpoint.

## Regenerate reviewed movements

Use `--movement-inventory reviewed.json` with full discovery to regenerate approved setups alongside new discoveries. The input is a reviewed schema-v2 subset with its original equipment records and complete, independently reviewed planning profiles. Include only approved rows. The caller chooses that subset explicitly. The generator does not treat an unfiltered generation as a list of approvals.

```bash
.venv-linux/bin/python exercise_library_generator.py \
  --equipment-file equipment.json --movement-inventory reviewed.json \
  --structured-discovery --output-file fresh.json
```

Add `--preview-catalogue` to inspect matches and holds offline. The coverage file records eligible targets, missing equipment and review holds under `movementInventory`. The generator looks for a matching `reviewed.coverage.json`. Use repeatable `--inventory-archive path/to/library.coverage.json` for older runs. Keep the original library beside a legacy coverage file so conventional proposals can be matched to the reviewed row. Check `planReuse` for restored plans and rejection reasons. A missing plan leaves the reviewed movement eligible for replanning. Use `--base-library` to retain existing definitions unchanged.

Both planning paths validate working joint actions. Solver plans retain their compiled cues. Conventional plans constrain the new wording. The generator checks ordered phases against a separate reading of the final instructions. This adds a batched model call when no cached reading or catalogue audit is available. Inspect `movementCycles` for missing evidence, contradictions and ambiguous endpoints. The final gate records exclusions in `publicationHolds` and ambiguous duplicate links in `publicationReview`. Retained rows keep their IDs.

The cue reader tracks one actor across the repetition. Its path uses the shared transition vocabulary. Grip ownership at setup and each phase distinguishes one hand, both hands sharing one implement and two independent implements. A moving actor can reverse while a joint holds still. An unobserved direction cannot establish a reversal. Legacy traces remain readable without inventing directions.

Run the frozen candidate and mutation benchmark from the repository root with `PYTHONPATH=. .venv-linux/bin/python benchmarks/exercise_generalization/physical_publication.py`. The replay verifies the audit and cue order, then augments archived phases with separate cue-only readings from `physical_paths_400.txt`. Each line contains the input ordinal, grip, actor and one path per phase. A single grip persists across phases. Use `>` for changes and `?` for unknowns. Input ordinals differ from shuffled audit numbers. The matched comparison hides only the path and keeps identical controls. These scores measure the comparator conditional on the supplied evidence.

Add `--opencode` to replay the saved OpenCode Go readings instead. The provider run used the shared workout client settings and the exercise catalogue's non-thinking audit call. Only the cue reader was rerun. The other catalogue decisions and independent labels are frozen. The receipt records separate retry cohorts because the extraction instructions changed during investigation. Missing readings count as publication holds and cannot serve as mutation controls.

The current CLI uses the workout generator's configured client and a strict result schema for physical readings. Each reading receives only the two cues. A failed reading can use a second schema that assigns a single role to each muscle. Independent verification checks physical conflicts before exclusion. A controlled descent can precede a lift. Only a stated resisted direction establishes a contradiction with an assisting force.

Check `publicationDecisions` in the coverage report. PASS rows can publish. REVIEW rows remain outside the library with their definitions and reasons in `reviewQueue`. REJECT rows have a confirmed conflict or duplicate decision. The earlier selection and minimum-retention safeguards still apply. Use `--structured` on the replay command above for the [new comparison](../exercise_libraries/constraint_replay_20261228/README.md).

For a cable station, declare `HIGH_PULLEY` and `LOW_PULLEY` separately when verified. `ADJUSTABLE_PULLEY` only establishes variable height. An attachment has to be present on the same station. A single handle establishes one grip.

## Update an existing library

For an additive live update, give the generator a base library and an equipment export. The base can also serve as the equipment file when the gym has not changed.

```bash
.venv-linux/bin/python exercise_library_generator.py \
  --equipment-file equipment.json --base-library previous.json \
  --output-file updated.json --inventory-cache-dir .cache/exercise-library
```

To reconcile two already reviewed libraries without calling a model, add `--merge-reviewed other.json`. The optional `--aliases-file names.json` accepts a one-to-one JSON object mapping a base name to a reviewed alternative, for example `{"L-Sit Hang":"Hanging L-Sit"}`. Only map labels you have checked. The comparison never substitutes a different primary implement. The base retains its movement assets. The other file contributes definitions only.

Compatible base definitions keep their IDs, muscle maps and bodyweight estimates. The report lists omitted equipment, proposed metadata differences, and conflicts in tracking or supports. A new label on another implement that would collide with an existing name is held for review. Reviewed aliases persist in the output library. Temporarily unsupported reviewed definitions stay in `inactiveDefinitions` and cannot enter planning. Supplying the updated library as the next base restores compatible archived definitions with their original IDs. Explicit workout equipment takes precedence over library equipment, even when the supplied list is empty. With no explicit inventory the workout loader uses the library inventory. No history or workout references are migrated. Use separate input and output paths. The optional request and definition cap apply only to new discoveries.

The local cache contains inventory and exercise data. Keys include the model endpoint, prompts, visible equipment and request. Successful muscle reviews and confirmed feasibility passes are reusable per definition and linked equipment. A rejected setup does not become an acceptance on retry. Deterministic validation still runs. Omit the cache flag for a fresh run.

Planning reviews run up to `--max-workers` batches at a time. Completed batches are checkpointed serially. Pass `--resume-planning-from saved-checkpoint.json` to reuse completed profiles with matching inputs. New checkpoints also freeze the exact selected candidates and their physical plans before emission. A matching resume bypasses discovery. Changed inputs or a changed selection invalidate that snapshot. Older checkpoints without a snapshot can resample discovery. Keep the adjacent coverage report for reuse of bound plans and movement evidence. For a planning-only refresh see [planning profiles](exercise_library_planning_profiles.md). Use the same inventory cache for an interrupted generation to reuse previous work.

### Revisiting a reviewed setup

Keep the base library and its sibling `.coverage.json` together. For structured discovery with a base, repeat `--discovery-archive path/to/library.json` to include earlier libraries and their coverage files. A library alone cannot recover prior unresolved reviews. Plans must match the source binding, reviewed cues and setup. Conflicting plan copies are excluded from reuse.

The coverage report records setup-specific `rejectionHistory`, unresolved `priorConcerns` and current `instructionConcerns`. A changed label or a generic approval cannot resolve a physical conflict. Unknown historical reasons require review. The publication gate checks starts, loading routes and relevant movement distinctions against the actual cues. Missing evidence stays in review. Equivalent candidates are considered in a stable order using agreement between planned and observed working actions. A withheld candidate cannot displace a viable one.

See the [frozen publication replay](../exercise_libraries/additive_20261228/diagnosis/benchmark.md) for the comparison and its limits.

### Physical movement registry

Structured discovery reads bound plans from the base coverage file and reviewed discovery archives before opening equipment scopes. Keep each library beside its coverage file. The existing base remains authoritative for retained IDs. Only a solver plan whose candidate, linked equipment, tracking and recompiled instructions match the retained definition closes a search option automatically. Less complete plans remain available for independent comparison. No audit labels participate in selection.

The coverage file stores physical fingerprints keyed by definition ID under `movementRegistry.records`. The bound plan and the reviewed profile remain the source of truth. `movementRegistry.offers` counts prior offers of a physical task on an implement. Counts influence ordering only. Reimporting the same archive cannot increase them. New discovery snapshots include the counts in their integrity check so a planning retry cannot advance the search twice.

The solver enumerates configurations allowed by the current action and equipment rules. It filters unsupported transfers, groups equivalent setups, removes verified matches, then prioritizes the least visited options within each equipment scope. An offered option still needs selection, rendering and review. A conventional proposal can cover movements outside this finite set. Do not interpret exhausted pages as complete coverage of all possible exercises.

[Registry audit and controlled replay](../exercise_libraries/additive_20261228/diagnosis/registry.md)
