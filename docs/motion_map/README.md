# Exercise motion architecture map

Phase 3 mapped `2aafd78db`. Phase 4 preserved the import graph. Phase 5 moved the implementations under the installed `exercise_motion_pkg` root. The [module map](modules.md) includes historical adapters, package initializers and standalone scripts.

- [Every module, intended owner, split point, direct callers and forbidden imports](modules.md)
- [Phase 4 decisions, exceptions and evidence for all 51 definitions](splits.md)
- [CLI, package, callbacks, workers, files and browser interfaces](interfaces.md)
- [Cache inputs, serialization, invalidation and proof obligations](identity.md)
- [Phase 8 production changes, measurements and retention decisions](phase8.md)

## Reading a move

Join the module row to its destination below. The risk and required proof apply to every row in that domain. **Raise any row with outside-policy imports, a serialized name, worker launch, cache membership or a large function to high risk.** Before moving it, resolve each listed edge, check each caller and complete the applicable interface and identity checks above. “Keep together” means no internal split proposed. “Isolate” names the first imported dependency to separate. Move pure shared calculations down to the lowest common owner or pass the producer's result in. Never copy a predicate or defer the import to hide it. Split queue entries supplement the row.

The table defines **direct** Python imports. Same-domain edges still require an acyclic graph. Each letter includes the preceding set. B means contracts, infrastructure and caching. A adds fitting.anatomy, C adds fitting.contacts, O adds fitting.optimization. The [executable policy](../../scripts/architecture/check_motion_boundaries.py) is authoritative. Only composition code wires higher layers to lower ones. Public interfaces below specify the proposed handoff, even where current functions combine both sides.

| Destination | May also import | Owner, risk and prerequisite |
|---|---|---|
| root | contracts | High. Re-export the same model objects. Check installed and source imports and old pickles. |
| contracts | none | High. Own motion types, immutable field authority, rig names and policy values. Check JSON shape, defaults and object identity with both readers. |
| infrastructure | contracts | Medium. Supply leases, process control, atomic writes and transport. Prove cancellation, timeout, resource bounds and cleanup without deciding retries. |
| caching | contracts, infrastructure | High. Accept explicit inputs and verified outputs. Return payload or miss reason. Exercise mutations, locking and repeat hits before delegation. |
| fitting.anatomy | B | Medium. Supply deterministic coordinates, meshes, sampling and limits. Compare axes, units, handedness and interpolation on identical inputs. |
| fitting.contacts | A | High. Consume observations with provenance and return support tracks, grip constraints and margins. Compare binding, masks, timing and missing evidence separately from inference. |
| fitting.optimization | C | High. Consume fixed rig, constraints and budget. Return solution, residuals, derivatives and failure evidence. Check row order, seed and same-iterate parity. |
| fitting.recovery | O | High. Consume an incumbent and bounded retry grant. Return restored candidate or explicit failure. Preserve clocks, rejected bytes and best feasible state. |
| reconstruction | C | High. Convert verified input into tracks and motion with camera and time transforms. Verify backend, subject identity, units and reuse. |
| source_validation | C, reconstruction | High. Return exact interval, phase, visibility and support evidence. Reject mismatched clocks and distinguish unresolved observations from invalid sources. |
| discovery | B, source_validation | Medium. Return ordered candidates, materialized media and cursor. Replay deduplication, source budgets and failure resumption. |
| rendering | C, reconstruction | High. Produce preview, frame exports and contact sheets. Verify HTML, JS, cursor mapping, seam and three views on identical bytes. |
| review | B, rendering, source_validation | High. Turn bound evidence and model responses into findings with model identity. Replay malformed, missing and contradictory replies. |
| validation | C, source_validation, review, reconstruction | High. Independently evaluate serialized motion, physical margins, lineage and acceptance. Verify positive and tampered readbacks with the same policy. |
| publication | B, validation, rendering | High. Package only reviewed, selected bytes. Check bundle lineage, manifest and device decoding on private fixtures. |
| orchestration | all except root | High. Own scheduling, budgets, transitions, selection and checkpoint commits. Compare direct and staged paths, cancellation and exactly-once completion. |

A consumer accepts evidence only for the same run, wave, request, exercise, candidate, interval, contract, policy and skeleton digest where applicable. A cache hit, successful worker, source-only reconstruction clearance or completed wave cannot authorize export. See [flow](../exercise_motion_flow.md) for the receipt sequence. Older guide examples of cycles predate this snapshot.

## Phase 6 result

The recursive scan at Phase 6 close found 632 modules, 2,052 imports, zero cycles and zero forbidden imports. Discovery and source pose metrics now import the shared file stamp from contracts. Both CodeGraph databases matched all 632 package files. The scoped index verified 669 files, 17 PowerShell files and five caller edges. The navigation measurement fell from 309,146 to 308,864 lines and from 7,249 to 7,234 functions. The 43 large definitions retain their review constraints.

Start with [ownership decisions](splits.md#phase-6-ownership), [adapter lifetime](interfaces.md#phase-6-compatibility) and [invalidation and rollback](identity.md#phase-6-verification). The sections below record earlier checkpoints.

## Phase 5 result

The recursive scan covers 632 files and 2,050 distinct imports. There are no cycles or imports outside the allowed domains. The domain rules are unchanged. The live test also requires an empty exception register.

- Session leases, claim ownership, transport and verified clocks now live below their consumers. The claim lock covers metadata transitions only. A unique owner token prevents a previous holder from releasing a successor's claim.
- Fitting shares anatomical calculations, contact evidence, material tracks and playback measurements. The independent validator supplies production sampling and physical checks. Sequence stabilization admits the projected candidate only after checking for new severe classes.
- The controlled fit coordinates solving, recovery, gates and previews. Its sparse probe assembly belongs to optimization. The support repair path belongs to recovery. YouTube query construction belongs to discovery, while the entry point coordinating downloads, sessions and bake gates belongs to orchestration.
- See [deployment constraints](interfaces.md#phase-5-adapters) and [identity and rollback](identity.md#completed-migration). The original split column records migration context. Follow the current callers and source definitions for live ownership.

## Move sequence and rollback

The first four steps below describe the completed pilot and its rollback procedure. The first caching leaf followed separately. See [measurements](identity.md#phase-5-comparison) and [adapter contracts](interfaces.md#phase-5-adapters).

1. **Prepare the guards in a separate review.** Make the existing flat import guard, navigation measurement, fit coverage test and four source scans in the [identity register](identity.md) recursive. Preserve old behavior on the flat tree. Resolve package paths independently of the caller directory. Check duplicate basenames, shim coverage, installed package data and nested source fingerprints in private fixtures. Keep initializer code inert. Do not start a package move until these pass.
2. **Pilot one infrastructure leaf.** Move only `exercise_motion_pkg/docker_nvidia_passthrough.py` to `exercise_motion_pkg/infrastructure/docker_nvidia_passthrough.py`, add an empty `infrastructure/__init__.py` and register the package in `pyproject.toml`. Leave an explicit flat adapter for `docker_gpu_args` and `direct_device_args`. Keep `gvhmr_runner.py`, `scripts/run_motion_wave_linux.py` and the PowerShell inline import on the adapter for this batch. Editing the runner changes the global GVHMR key even when device arguments match. Update `tests/test_docker_nvidia_passthrough.py` to patch the defining module and assert old/new callable identity. This leaf has zero internal dependencies, one package importer and device-free selector tests. A retention helper would also require coordinated Docker mounts.
3. **Include identity changes in that pilot.** In `fit_cache.py` resolve the real nested file and track any behavior-bearing adapter under a distinct logical ID. Never collapse matching basenames. The list includes the resolver itself. Its edit also affects the explicit bake and terminal lists. Expect first fit namespace, bake, terminal, selected-section and full-source witness changes. Keep the GVHMR key stable for identical runtime inputs and device behavior. Recompute affected stage keys and loaded solver hashes. Require unchanged media and unrelated evidence to remain reusable. Compare before/after keys, explain every miss and require the second request to hit. Update the inventory for both files and initializer.
4. **Prove the batch before expanding.** Use the checks below plus `tests/test_docker_nvidia_passthrough.py`, `tests/test_controlled_motion_pipeline.py -k fit_cache_identity` and the scoped bake tests in the register. Compare exact argv, GPU UUID and read-only mounts, duplicate or unknown device rejection and default toolkit behavior with fake devices. Smoke-test both imports from the built wheel outside the checkout. Compare the [retained pair](../exercise_motion_baselines.md) under the same policy where affected. Stop on any unknown consumer, digest gap, stale hit, unexplained invalidation, new forbidden edge, cycle or changed output, budget or admission. Roll back the isolated batch as a unit, including package metadata, adapters, keys and callers. Restore the previous reader and namespace, quarantine incompatible new records and rerun the previous checks. Never purge shared caches.
5. **Continue in dependency order.** After infrastructure and caching, extract shared contracts and anatomy, then contacts. Separate reconstruction primitives before source validation and discovery because validated clocks and tracking need those primitives. Rendering can follow reconstruction. Review follows source validation and rendering. Extract pure validation metrics before optimization and recovery consume them as explicit inputs. Finish publication and orchestration last. Use the [reviewed exceptions](splits.md) to keep further splits independent of file moves. Move one verified responsibility per batch.

Open decisions for migration review are the lifetime of private adapters and trusted pickle fixtures, and whether to narrow the broad fit dependency list after mutation tests. Until then retain supported paths and conservative invalidation. Fresh playback, the incline side gap and unavailable original woodchopper fit remain outside Phase 3.

## Reproduce the checks

From the checkout root, with private scratch for pytest and bytecode, run

```bash
export TMPDIR="$(mktemp -d)"
export PYTHONPYCACHEPREFIX="$TMPDIR/pycache"
.venv-linux/bin/python -B scripts/architecture/check_motion_boundaries.py
.venv-linux/bin/python -B -m pytest -q -p no:cacheprovider tests/test_motion_boundaries.py tests/test_motion_import_graph.py
.venv-linux/bin/python -B scripts/motion_navigation/measure.py | head -2
.venv-linux/bin/python -B scripts/motion_navigation/index.py --check
```

The original recursive scan matched 257 files and 1,474 imports. At Phase 5 close both CodeGraph databases matched all 632 package hashes. The scoped check verified 669 indexed files, 17 PowerShell files and five required caller edges. Use the AST scan for import completeness.

The [tests](../../tests/test_motion_boundaries.py) build temporary source trees without importing them. They require a conditional function-local relative import from contracts into orchestration to fail, resolve a nested initializer re-export and an absolute alias, and reject a three-module cycle within one allowed domain. Duplicate and missing rows fail. The checker compares exact callers and boundary violations. All 307 original exceptions from 103 modules have been retired. Review changed callers and keep the exception set empty. Never add an exception to make a move pass. Check map changes against the prior revision in review.

The graph models explicit imports, including conditional and local statements. Initializers have their own rows. Importing a symbol through a package points to its initializer unless the name resolves to a child module. The scan omits implicit parent execution, string-based dispatch, bare imports in mounted scripts and runtime attribute resolution. Keep new initializers empty, check re-exports and shadowed names manually, and inspect [runtime interfaces](interfaces.md) for non-import consumers. The cycle guard, fit coverage test and navigation measurement now share this scanner.
