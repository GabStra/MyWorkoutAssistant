# Runtime interfaces and compatibility

## Public root and launchers

Keep **`exercise_motion_pkg`** as the installed and source import root throughout migration. Treat `exercise_motion/` in the roadmap as a logical tree. A second root would risk duplicate module state, types and registries. Keep root `MotionClip` and `MotionFrame` exports identical to `models` objects. [pyproject.toml](../../pyproject.toml) lists setuptools packages explicitly. Before the first nested move, include the new package and its data without dropping sibling packages. Verify wheel contents and smoke-test imports from outside the checkout in a clean environment.

- Keep `exercise-motion` → `exercise_motion_pkg.cli:main` and `python -m exercise_motion_pkg.cli`. Preserve `build_parser`, command names, defaults, exit codes, stdout JSON, workspace resolution and error behavior. Compare help and parsed namespaces for every subcommand and fixture argv from `scripts/run_exercise_motion_*.ps1`, `run_exercise_segment_detection.ps1`, `run_motion_wave_linux.py` and queued requests. The package has no root `__main__.py`.
- The [workout supervisor](../../scripts/run_exercise_motion_workout_plan.ps1) also executes `runtime_preflight`, `source_turn_cursor_cli`, `failure_summary --decision` (workspace argument required) and `staged_wave_service` including `--recover-only`. Inline Python calls `artifact_state`, `acceptance` (including private helpers), `pose_prefilter` and `docker_nvidia_passthrough`. The generation wrapper imports `youtube.download_youtube`. [Policy lookup](../../scripts/motion_validation_policy.ps1) reads exactly one literal integer definition each of `SELECTION_VALIDATION_POLICY_VERSION` and `RETAINED_SELECTED_REVALIDATION_VERSION` in flat `bake_and_rank.py`. A re-export alone breaks this. Move the reader with the single authoritative definitions and test both lookups.
- [Package builder](../../scripts/build_workout_plan_movement_package.py) reads artifact, window, acceptance, contract and producer evidence, including `bake_and_rank._selected_section_bake_code_digest`. Verify selected bytes, validation versions and terminal lineage before embedding. Mobile and Wear consume the resulting schema via the shared Kotlin renderer. Moving Python must leave device payloads unchanged. See [flow](../exercise_motion_flow.md) for consumers and timing.

## Runtime edges outside the import graph

| Producer → consumer | Contract to preserve or extract |
|---|---|
| PowerShell → `staged_wave_service._execute_wave_request` → `cli.run_staged_bake_wave_manifest` | Atomic queue claim, run/request/wave identity and runtime fingerprints. Parse string `arguments` as `bake-and-rank --staged-wave-manifest`. Forward progress, render executor and `accelerator_phase` context manager with deadlines, cancellation and permits. Return `reportPath` and `report`. The supervisor can consume `staged_wave_checkpoint.json` before the report. Deduplicate completions and validate selection separately. Keep the local CLI import in a composition adapter when extracting generic queue code. |
| Wave → source observers and review → bake | `_source_caption_images` binds session settings via `__self__` for cache identity and applies timeouts, admission, progress and CPU release during waits. Replace introspection with explicit identity plus a callable together. Keep `PreviewBaker`, `LoopRanker`, `ExerciseMotionContractResolver` and `ReconstructionExclusiveRunner` injectable. Return artifacts, rankings, contract or generation result to the coordinator. Only it spends retry budgets. |
| `gvhmr_runner` → Docker `gvhmr_warm_worker.process_job` | Preserve PowerShell script mount, adjacent `gvhmr_inference.py` and runner export bridge. Job JSON carries video, output root, camera options and stage identity. Match jobId, stageIdentity, status, heartbeat and logs, verify split preprocess manifest before prediction and bind `reconstruction_output.pkl` to that input. |
| `feco_review.RUNNER` → isolated `feco_inference.py` | Keep sibling script execution without package imports, request/result JSON files or Unix socket with little-endian 8-byte length and UTF-8 JSON. Preserve checkpoint verification, readiness, error reporting and worker ownership. |
| `fit_runtime.fit_browser_payload` → `_isolated_articulation` | Guarded overlap uses spawn with session, callable, payload and options. Return result and session, merge into the parent's existing result map and preserve delegated CPU accounting. Exercise both direct and spawned paths. |
| `coupled_solver_execution` → `-m exercise_motion_pkg.coupled_solver_worker` | Require stdin ownership release, matching absolute deadline and trusted `request.pkl` tuple including optional coarse seed. Preserve evidence, stack log and atomic `result.pkl` with loaded module hashes. `parallel_tail_jacobian` and `parallel_probe_pool` also launch by qualified name with framed pickles and cloudpickled closures. Verify error fallback and probe parity. |
| `preview._build_html` → Chromium → `bake_and_rank` Playwright | Python emits JavaScript defining `window.exerciseMotionAutomation`. Preserve readiness, `getPayloadSummary`, `getAvailableBakeOptions`, `getRenderedSupportSurfaces`, `bakeFrameRange`, `bakeTimeRange`, `bakeLoop`, `renderBakedWearFrame(s)`, option keys and batch fallback. Check source frame/time mapping, axes, support, exported payload, per-view order and seam on the same candidate. Python owns fitting and validation. Browser success supplies evidence only. |

## Gates for later moves

Keep explicit thin imports and executable forwarding at supported old paths. Preserve object identity, pickle resolution and test patch targets. Migrate patch sites when a forwarded function still looks up globals in its defining module. Never let a shim conceal implementation changes from source digests. Retire a private shim only after scanning tracked and local scripts, tests, entry points, Docker paths, embedded strings and replay tools, migrating consumers, draining old workers and requests under separate authorization, and proving supported serialized fixtures still resolve or expire explicitly. Public root and CLI removal require a separate compatibility decision.

Choose focused cases under `tests/` from `test_motion_cli_gvhmr.py`, `test_staged_wave_service.py`, `test_source_turn_deadline_request_gate.py`, `test_gvhmr_stage_split.py`, `test_gvhmr_warm_worker_recovery.py`, `test_feco_review.py`, `test_fit_runtime_machinewide_slots.py`, `test_coupled_solver_execution.py`, `test_parallel_tail_jacobian.py`, `test_preview_automation_anchor_state.py`, `test_preview_placement_handoff.py` and `test_selected_preview_manifest_packaging.py`. Add isolated contract fixtures where coverage is missing. These are future checks. Phase 3 did not start workers or exercise playback.

## Phase 5 adapters

- `docker_nvidia_passthrough` forwards `docker_gpu_args` and `direct_device_args` from `infrastructure.docker_nvidia_passthrough`. Patch device discovery and paths on the defining module. The GVHMR runner, Linux launcher and PowerShell snippet retain their flat imports. Fake devices covered exact arguments, read-only library mounts, UUIDs, default toolkit behavior and invalid or duplicate selectors. The former command test assumed CUDA was first among Linux environment options. It failed on the prior snapshot too. It now checks exactly one CUDA mask.
- `observation_cache` forwards the same `caching.observation_cache.ObservationCache` class used by the bake session. The implementation is unchanged. Check concurrent requests, failure eviction, admission deadlines and hits after a GPU swap with `tests/test_motion_observation_cache.py`.
- The pilot package initializers are empty. The wheel includes the mesh JavaScript and mannequin GLB. A private installation outside the checkout resolved old selector and class pickles and round-tripped new references. No persisted production consumer of these references was found. New pickles name nested modules. Keep them isolated from older readers on rollback. Session objects contain locks and are not portable records.

### Deployment and import compatibility

The package retains all 257 original top-level files. Of the 251 names mapped to implementations, 243 share the implementation module object through a static import and a module alias. The others retain explicit exports or a direct script entry point. The root still exports the original motion types. The installed wheel resolved 5,640 historical function and class lookups. Old model references round-trip. New internal pickles may require the migrated reader.

The five self-contained files `gvhmr_inference.py`, `gvhmr_pkl_export.py`, `gvhmr_warm_worker.py`, `warm_worker_retention.py` and `feco_inference.py` remain byte-identical. They are mounted individually or launched outside the package. The flat `gvhmr_prepare.py` retains its container routine and imports the host API only in package mode. Keep the worker paths, socket identity and command-line dispatch stable.

The PowerShell policy reader reads the two literal versions from `orchestration/bake_and_rank.py`. The CLI, runtime preflight and source cursor help matched the earlier snapshot. The solver snapshots the entire package, checks its nested origin and inventories sibling sources. Worker launch checks were mocked. No worker, GPU or model run was used.

## Phase 6 compatibility

Keep all 251 historical module paths. Package imports reach 226, test imports account for another 23, and production launches the other two by module name. The coupled solver starts `coupled_solver_worker` and the workout supervisor runs `source_turn_cursor_cli`. There are 243 module aliases and 12 entry guards, with overlap. Five standalone deployment files remain byte-identical. The replay source expansion, loaded solver dependencies, checkpoint readers and installed package paths remain in force.

Of 5,640 earlier top-level class and function lookups, 5,629 still resolve. These 11 private definitions have no remaining package, script, test, patch, launcher or known serialized consumer.

| Historical module | Retired private names |
|---|---|
| controlled_motion | `_source_foot_direction_gate_applicable` |
| structural_refinement | `_apply_soft_same_phase_leg_symmetry` |
| preview | `_median_motion_body_span`, `_frame_bilateral_symmetry_plane`, `_mirror_point_across_plane`, `_project_point_onto_plane` |
| video_world_alignment | `_nearest_depth_sample`, `_rms_error` |
| youtube | `_copy_contract_generation_metadata` |
| source_frame_clock | `_finite_seconds` |
| source_pose_metrics | `_file_identity_metadata` |

The per-side direction gate, tested arm correction and symmetry refusal remain live. Preview tests patch the decoder in `discovery_vision` and alignment tests patch the verified clock in `infrastructure.verified_frame_clock`. The unused YouTube decoder re-export and bake imports of model cache internals were removed. The installed console entry and three module help outputs matched prior text. Model pickle bytes round-tripped across both readers. Unknown external imports of private helpers cannot be ruled out.

## Phase 8 compatibility

All 251 historical module paths remain. Wave support observability imports the defining module directly because a cold concurrent import could expose a partially initialized adapter. The installed wheels preserve both import orders, old serialized references, parser defaults, error exits and packaged assets. The stop marker for the old service run is cleared before a recovered result can trigger a new stop request. Six cursor writes share per-exercise state. There is no process-wide cursor or new serialization format.

The prior 11 private retirements remain. The 15 additional private names below have no remaining tracked caller. Two test patches now target the shared depth reader. Unknown external imports remain possible. Restore the corresponding caller, producer and tests together.

| Owner | Private names retired |
|---|---|
| cleanup | `_generic_contact_candidates`, `_level_frame_contacts`, `_video_alignment_pitch_degrees` |
| source_motion_cleanup | `_rebuild_with_bone_lengths` |
| video_world_alignment | `_closest_plane_point_in_neighborhood`, `_collect_video_floor_distance_observations`, `_collect_video_floor_distance_samples`, `_motion_reference_points`, `_support_axis`, `_video_reference_points` |
| preview | `_add_points`, `_build_full_normal_alignment_payload`, `_midpoint`, `_rendered_torso_plane_normal_and_pivot` |
| reconstruction_smpl_preview | `_is_point_list` |

See [rollback evidence](identity.md#phase-8-combined-rollback) and [retention criteria](phase8.md). Keep the mounted worker, public support-mode hint, callback signature checks and browser lifecycle until their separate consumers can be exercised.
