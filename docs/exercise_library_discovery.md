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

## Update an existing library

For an additive live update, give the generator a base library and an equipment export. The base can also serve as the equipment file when the gym has not changed.

```bash
.venv-linux/bin/python exercise_library_generator.py \
  --equipment-file equipment.json --base-library previous.json \
  --output-file updated.json --inventory-cache-dir .cache/exercise-library
```

To reconcile two already reviewed libraries without calling a model, add `--merge-reviewed other.json`. The optional `--aliases-file names.json` accepts a one-to-one JSON object mapping a base name to a reviewed alternative, for example `{"L-Sit Hang":"Hanging L-Sit"}`. Only map labels you have checked. The comparison never substitutes a different primary implement. The base retains its movement assets. The other file contributes definitions only.

Compatible base definitions keep their IDs, muscle maps and bodyweight estimates. The report lists omitted equipment, proposed metadata differences, and conflicts in tracking or supports. A new label on another implement that would collide with an existing name is held for review. A change to a binding invalidates its planning profile. No history or workout references are migrated. Use separate input and output paths. The optional request and definition cap apply only to new discoveries.

The local cache contains inventory and exercise data. Keys include the model endpoint, prompts, visible equipment and request. Successful muscle reviews and confirmed feasibility passes are reusable per definition and linked equipment. A rejected setup does not become an acceptance on retry. Deterministic validation still runs. Omit the cache flag for a fresh run.

Planning reviews run up to `--max-workers` batches at a time. Completed batches are checkpointed serially. Pass `--resume-planning-from saved-checkpoint.json` to reuse completed profiles with identical IDs, bindings and derived facts. For a planning-only refresh see [planning profiles](exercise_library_planning_profiles.md). Use the same inventory cache for an interrupted generation to reuse previous work.
