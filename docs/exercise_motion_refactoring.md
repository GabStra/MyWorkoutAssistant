# Exercise motion change risks and refactoring order

Review of `594d395aa2a6` on 2026-12-21. These are proposed changes. The counts measure static dependencies. They do not establish an import failure or a runtime bottleneck.

## Structural baseline

Across `exercise_motion_pkg/*.py`, 212 files contain 303,987 physical lines and 7,184 function definitions including nested and async functions. 51 span more than 500 lines. Counting distinct module-to-module imports, including function-local imports and excluding self edges, gives 1,023 directed edges, 100 reciprocal pairs and three nontrivial strongly connected components of 118, 2 and 2 modules. Imports can be conditional or refer to re-exported names. Dynamic dispatch, file protocols, embedded browser code and child processes require manual tracing.

| Owner | Lines | Out / in | Where a small edit can cross responsibilities |
|---|---:|---:|---|
| [bake_and_rank](../exercise_motion_pkg/bake_and_rank.py) | 67,223 | 91 / 29 | 19 reciprocal neighbors. Source clearance, reconstruction, fit invocation, browser work, review and terminal decisions have different invalidation rules. |
| [controlled_motion](../exercise_motion_pkg/controlled_motion.py) | 43,327 | 73 / 37 | 29 reciprocal neighbors. The 14,652-line `_fit_controlled_motion_impl` encloses `hybrid_jacobian`, restoration, playback sampling and `_validate_solution_impl`. A moved closure can silently change which state is validated. |
| [wave_pipeline](../exercise_motion_pkg/wave_pipeline.py) | 4,510 | 30 / 3 | The 2,501-line `_run_staged_bake_wave` includes the 1,270-line `run_source_phase`. Admission, resumable work and finalization share mutable state. |
| [preview](../exercise_motion_pkg/preview.py) | 13,494 | 5 / 6 | `_build_html` spans 9,346 lines including embedded browser source. Python function length overstates Python complexity and misses JavaScript consumers. |

Review new reciprocal edges, new imports into orchestration from low-level modules and expanding cycle membership. Inspect the specific changed edges even if totals fall. Avoid a line-count gate. Nested spans overlap.

## Proposed sequence

Start with step 0. Steps 1, 2 and 5 can then proceed independently with separate writers. Serialize edits to the same module. Each step should leave callers working and be independently reversible. Stop on a changed acceptance, retry, identity or resource decision until its owner explains the difference.

**0 · Protect identity first.** The cache owner should inventory each moved symbol against `_TERMINAL_DECISION_CODE_INPUTS`, `_bake_path_code_digest_source`, `_selected_section_bake_code_digest` and [fit_runtime](../exercise_motion_pkg/fit_runtime.py) `FIT_CACHE_SOURCE_MODULES`. The local bake digest follows named calls inside one file. A newly external helper can disappear from that closure. Fit identity hashes named files, while terminal decisions have their own input list. Keep the scopes distinct. For each extraction, change the new dependency in a private fixture and require the affected cache to miss, an unrelated orchestration edit to preserve the bake hit, and an unchanged second request to reuse outputs. Record any intentional first miss. Start with [stage checkpoint tests](../tests/test_motion_stage_checkpoints.py) filtered by `bake_path_code_digest or selected_section_code_digest or selected_section_cache_digest` and [fit dependency tests](../tests/test_controlled_motion_pipeline.py) filtered by `fit_cache_identity`.

**1 · Remove one incidental dependency.** The source support owner can make `generate_candidate_motion` import `_reconstruction_only_pending_support_is_valid` directly from [source_support_stage](../exercise_motion_pkg/source_support_stage.py). Today it obtains that predicate through the wave module, which imports it unchanged. Keep existing wave callers working. This removes the direct bake → wave import, while bake and support still call one another. Check [connected exact-cut entry](../tests/test_connected_pending_foot_entry.py) and [pending support](../tests/test_wave_pending_support_inference.py) for valid, tampered and inferred-only cases. Reconstruction permission must never imply export permission.

**2 · Separate resource ownership from persistence.** The runtime owner should keep `CandidateFitSession.save` using [stage_cache](../exercise_motion_pkg/stage_cache.py) `stage_lock`. The reverse edge exists because `render_with_cpu_slot` releases the final validation lane before calling `run_browser_work`. Give the runtime boundary that transition, migrate both Playwright baking and review contact sheets, and update the [browser wait test](../tests/test_fit_runtime_machinewide_slots.py) to exercise the new owner. Confirm the lane is available during a blocked browser wait, expiry cancels only the queued task, and concurrent fit saves still produce one intact record. A forwarding import left in the cache would retain the cycle.

**3 · Isolate service admission after 2.** The scheduler owner should separate the standalone `WaveGpuGate` default from [staged_wave_service](../exercise_motion_pkg/staged_wave_service.py) queue management. The service supplies its own accelerator callback and sets the wave's `continuous_stage_pools` context. Only the missing-callback path constructs the default gate. Preserve one shared gate per service, request-local cancellation, handoff after reconstruction and backpressure. Compare standalone and service callers using [gate and downstream tests](../tests/test_staged_wave_service.py) filtered by `gpu_gate or continuous_downstream or spare_shared_capacity`. Check the PowerShell supervisor's `Test-StagedWaveOverlapAdmission` and `Receive-StagedWaveReadyItems` against the same staged report, including expiry and restart. Keep queue ownership with the service.

**4 · Separate candidate evidence from orchestration after 1 and 2.** The validation owner should first give the serialized episode readback a single explicit input and result boundary. Bake calls `fit_controlled_motion`. In return, `_fit_controlled_motion` calls bake's `pre_render_deterministic_gate` when independent readback is required. Preserve the serialized round trip, source reference, contract, rejection reasons and retained rejected candidate identity. Keep both consumers on one gate. Compare accepted and deliberately altered readbacks, then the [retained pair](exercise_motion_baselines.md) including dense playback, wrap and all views. Only then consider separating solver state from validation, one closure at a time. Do not combine numerical changes with extraction.

**5 · Consolidate duplicates only when touching their callers.** These are lower priority than identity and admission. Keep each change separate.

- The [PowerShell supervisor](../scripts/run_exercise_motion_workout_plan.ps1) implements the same replace-all-or-append flag operation in `Set-DiscoveryArgumentValue` and `Set-CommandArgumentValue`. Use one owner for recovery, slot adjustment and prefetch. Compare exact ordered argv for missing, repeated and present flags and paths containing spaces. Update the function list in the [discovery fixture](../tests/test_motion_discovery_scheduling.ps1). Exact and semantic argument hashes intentionally have different inputs.
- [Conversion](../exercise_motion_pkg/reconstruction_convert.py) and [SMPL preview](../exercise_motion_pkg/reconstruction_smpl_preview.py) both call identical `_prepare_betas` implementations. Share the tensor-shape rule without importing a renderer into conversion. Check vector, one-row, per-frame and mismatched shapes, including rejection.
- [Cleanup](../exercise_motion_pkg/cleanup.py) and [temporal contact](../exercise_motion_pkg/temporal_contact_solver.py) duplicate `_rotate_point_rodigues` and `_video_floor_distances`. Compare pivot rotation and finite-distance filtering, then same-candidate contacts and wrap before sharing geometry. Identical syntax alone cannot guarantee identical module globals.
- [Chunking](../exercise_motion_pkg/chunking.py) and [contract critique](../exercise_motion_pkg/contract_critic.py) share an object parser. [Segment detection](../exercise_motion_pkg/segment_detection.py) additionally normalizes model output. Preserve that distinction with bare, wrapped, malformed and non-object fixtures.

## Repeat the duplicate scan

From the repository root, this read-only scan found eight cross-file groups. It ignores function names and formatting, retains arguments and literal values, and excludes short or nested definitions. It misses near-duplicates and PowerShell. Use matches for review only.

```bash
.venv-linux/bin/python - <<'PY'
import ast, collections, hashlib, pathlib
groups = collections.defaultdict(list)
for path in sorted(pathlib.Path("exercise_motion_pkg").glob("*.py")):
    for node in ast.parse(path.read_bytes()).body:
        if isinstance(node, ast.FunctionDef) and node.end_lineno - node.lineno >= 8:
            name, node.name = node.name, "_"
            key = hashlib.sha256(ast.dump(node).encode()).digest()
            groups[key].append((path.name, name))
for group in groups.values():
    if len({file for file, _ in group}) > 1:
        print(group)
PY
```
