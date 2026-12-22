# v2 orchestration, caching, scheduling, CLI compatibility

Code: `exercise_motion_v2/orchestrate/` (policy, resources, pipeline, legacy, `__main__`). Tests: `tests/motion_v2/test_orchestrate_pipeline.py`.
Entry: `python -m exercise_motion_v2.orchestrate run|review|legacy` (opt-in; no launcher, default or legacy module is touched).

## Stage graph (per candidate clip; sequential candidates, GPU serialized)
`source` → `target` → `support` → `initialize` or `fit` → `physics` (PhysicsReport) -> `validate(pose, fit)->Verdict`
-> (accepted only) `render(candidate)->dict` -> `select(accepted candidates)->Candidate`.
Stages are injected as `StageSet` callables (resource class: source/fit/render GPU, others CPU; overridable). Every call goes through
`StageRunner` (content-addressed: key = code id + input digest + settings). A rejected candidate is kept in the manifest (verdict, known gaps)
but is neither rendered nor selected. `Verdict.known_gaps` flow unchanged into the manifest (incline support gap, lateral wrist seam stay visible).

## Budgets and bounded retries (all in `Policy`; never lowered for speed)
| Bound | Value | Legacy source |
|---|---|---|
| candidate fit budget | 360 s | `contracts/fit_budget.py` DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS |
| finalization reserve kept after a fit | 180 s | task requirement (legacy retained-interval reserve is 90 s + 30 s min fit) |
| minimum useful fit | 30 s: a fit that cannot get it is not started | MIN_USEFUL_FIT_SECONDS |
| candidate wall clock | 900 s across attempts; fit budget = min(360, remaining-180) | new, explicit |
| fit attempts | 2 (attempt index reseeds solver, same budget) | bounded retries |
| transient retries | 2 per stage call, `RetryableError` only | new |
| overrun | fit finishing > budget+30 s => no retry, note recorded | new |
Source-review turn limits (legacy `source_turn_budget.py`: <=2 recoverable VLM failures per turn, wait/deadline/attempt budgets, resume identity
`sourceTurnBudgetPolicyVersion`) belong to the *source* owner; the driver only provides the per-call retry bound and admission timeout.
Fit budget enters the cache key (settings), so a shrunk budget never aliases a full-budget result.

## Cache identity and invalidation
Key = sha256(stage name, version, **source of the stage's module**, inputs digest, settings). Invalidates on: code edit of the stage module, `versions[stage]`
bump, any input byte (clip hash/window, upstream outputs), any setting (budget, attempt). Downstream stages invalidate through their inputs; upstream stay
warm (tested). Failures are never cached (StageRunner writes only on success, atomic rename). Cross-process: an identical stage call is claimed with an
flock; the second process waits, then hits the cache. flock dies with the process => no stale-lock recovery code. GPU: one `gpu.lock` flock plus an in-process
mutex, so GPU stages never overlap. Receipts per call: candidate, stage, attempt, hit, key, seconds, admission wait, peak RSS (process high-water, KiB), status/error.
Known limit: `code_id` hashes the whole module source, not transitive imports; a stage that depends on shared helpers must bump `version` (or the owner of
`stages.py` should extend `code_id` with imported v2 modules; proposal below).

## External contracts v2 must keep (from legacy; verified in source)
- Launchers `scripts/run_exercise_motion_*.ps1` call `python -m exercise_motion_pkg.cli bake-and-rank ...` (plus `-m exercise_motion_pkg.runtime_preflight --skip-pose`).
  Subcommands in `cli.py`: generate, preview, raw-preview, wear-skeleton, detect-segment, youtube-search, list-plan-exercises, definition-review, source-prefetch,
  bake-and-rank (`--candidates-json` required; `--exercise-plan-json`, `--exercise-motion-contract-cache-dir`, `--staged-wave-manifest`, `--fallback-candidates`,
  `--max-source-window-attempts`, `--workspace`), reselect-baked, revalidate-library, audit-selected, convert-video-webm, trim-video, select-trim, spinepose/gvhmr, ground-metadata, physics*.
- Exit codes: 0 ok, 1 failure/no accepted candidate, 75 insufficient storage, 130 interrupt (kept in `policy.py`; 2 = usage).
- Files: `generation_checkpoint.json` (per exercise workspace), `cache_manifest.json` (reconstruction cache validity), `segment_selection.json`, `motion.raw.json`,
  `motion.cleaned.json`, `ground.metadata.json`, `skeleton.preview.json` (Wear skeleton). v2 does not emit these yet; compatibility is **not** achieved until a
  v2 `bake-and-rank` adapter maps winner -> `skeleton.preview.json` + checkpoint. Today v2 writes only `v2_manifest.json` (schema 1).
- Rollback/fallback: `python -m exercise_motion_v2.orchestrate legacy -- <args>` and `run --legacy-fallback -- <args>` forward verbatim to the legacy CLI by subprocess
  (legacy exit code returned; manifest records `fallback`). No legacy module is imported into a v2 run.

## Legacy classification (lines from the checkout; evidence = source read/grep, not a differential proof)
| Legacy | Lines | Class | Evidence / v2 owner |
|---|---|---|---|
| orchestration/bake_and_rank.py | 52,243 | mostly replaceable | one driver composing stages; essential residue: candidate/window ranking, source-turn resume, checkpoint/receipt file writing |
| orchestration/controlled_motion.py | 35,666 | replaceable outer layers | fit retry/escalation lives in fit owner; driver keeps only bounded attempts |
| orchestration/wave_pipeline.py, staged_wave_service.py, wave_admission.py | 4,183 + n/a + 145 | replaceable | admission = `ResourceGate`; wave manifest not yet ported |
| orchestration/cli.py | 2,231 | essential surface, replaceable body | 25+ subcommands; v2 ports only run/legacy |
| infrastructure/gpu_lock.py (774), process_lock.py (470), stage_claim.py (71), motion_scheduler.py (438) | 1,753 | replaceable for v2 | flock gate (~60 lines) covers serialization/claims; NOT covered: GPU temperature cooling, multi-GPU selection, Windows handles, llama server leases |
| caching/* | ~1,970 | replaceable for stage results | content-addressed runner; observation/source-frame/video caches belong to source owner |
| infrastructure/storage.py etc. | 63 | essential | exit 75 contract reproduced |
Savings must not be claimed from this table until differential tests prove parity; nothing in v2 has been shown equivalent to bake_and_rank yet.

## Gaps and proposals for the parent (contracts.py / stages.py)
1. `Stage.code_id` should hash the transitive v2 modules a stage imports, otherwise helper edits don't invalidate.
2. `StageRunner.receipts` is shared mutable state; driver reads `receipts[-1]`, fine only for sequential candidates. A `run()` returning its Receipt would remove that.
3. `Candidate.score` is required at construction; driver passes 0.0 and leaves ranking to `select`. Consider default.
4. Peak RSS is process high-water (`ru_maxrss`), not per-stage; per-stage peak needs subprocess isolation or sampling.
5. Not done: timeouts cannot kill a running in-process stage (fit must honour `budget_s`); wave/multi-exercise scheduling; checkpoint/resume files; workspace layout adapter.

## Real-stage wiring and legacy-compatible emission (follow-up; written, NOT yet executed end to end)
Per the "no full chain/tests/timing until stages are final" rule only `py_compile` and the boundaries tests were run on this layer.
- `stagefactory.build_stages(inputs, fit=None, evidence=None, cyclic=True)` is the default `--stages`. Adapters: source = `source.build_source` + frame-window slice;
  fit = `fit.fit_pose_track` (retry adds a finer basis stage, evaluation budget never lowered; `budget_s` is advisory because the solver bounds nfev, not wall clock);
  physics = `physics.evaluate(infer_pads=True)`; validate = `validate_artifact` + physics checks/known gaps; render = `render.build_payload` + `validate_payload`;
  select = legacy weighted `selection_score` then `validate.select`. Stage cache versions = hash of the owner package sources, so editing a stage package invalidates it.
- Pluggable fit: pass `fit=`; `legacy.retained_fit(skeleton.preview.json)` (legacy, data only) replays a retained legacy winner for parity.
- Contract change: `physics` returns an opaque report (stored in `Candidate.meta["physics"]`); `validate(pose, fit, report)`.
- Clips: `clips.load_clips` (`raw_motion_path` per entry; `video_sha` becomes the raw file's sha256; `--cycles K` adds the top-K repetition windows as extra candidates).
- `emit.py` writes per exercise dir `manifest.json, generation_checkpoint.json (last, = completion marker), cleaned/motion.cleaned.json, cleaned/ground.metadata.json,
  wear/skeleton.preview.json, raw/cache_manifest.json`; run level `selection_manifest.json`. Winner at `<out>/<exercise-slug>/`, every rendered candidate at `<out>/candidates/<label>/`.
  Key names were taken from retained legacy examples (motion7 incline: checkpoint {key, outputs[{path,sha256}], payload}, ground.metadata {motionGroundPlane, motionGroundOrigin,
  renderSource, unidepth, notes}, cleaned {schemaVersion, fps, jointNames, frames, source, metadata}, cache_manifest {schemaVersion, cacheKey, sourceInputVideo, resultsPkl}).
  Field-by-field diff against the retained files has NOT been run yet.
- Resume: stage cache gives stage-level resume after a kill; `emit.is_complete` skips re-emission when checkpoint key and output sha256 still match.
- Known gaps (honest): (1) validate evidence gates need recorded/dense/terminal evidence; v2 produces none natively, so without an `evidence=` callable every candidate fails
  `evidence_supplied` and is rejected (rejections are listed in the selection manifest, no wear skeleton emitted). This will block acceptance until validate/render supply native evidence.
  (2) Omitted legacy fields: boneSides, boneSideProvenance, nativeFootGeometry, rootTranslationApplied/sourceJoints, previews, retarget/target-rig files, raw/motion.raw.json copy.
  (3) The legacy `segment_selection.json` (source cut) is not produced; `selection_manifest.json` is v2's own. (4) Validation topology is SMPL-24 only.
  (5) physics export extras (support surfaces) are not attached to the payload. (6) cyclic is a factory flag, not detected.

## Native evidence and producer wiring (stagefactory; code only, not executed)
Chain: source -> **support** (physics.evaluate on the source pose, `.plan`) -> fit(pose, plan) -> physics (on fit joints, reference = source pose) -> validate -> render -> select.
- Fit gets `fit.Support` from the SupportPlan: floor contacts only (pad contacts have no scalar height, they stay physics-measured), surface `floor` = plan.floor_y,
  clearance = median joint height over its sole. Wall clock: `Deadline.start(budget_s, 0.0)`; the driver already granted `min(360, remaining-180)`, so the reserve is kept by the driver. Evaluation budget never lowered.
- Evidence: measures = physics native gates (8) + contacts/bodySupport/jointRange from physics checks + `fit_gate_measures` (trajectoryFit, rootTravel, settling, motionDiscontinuity)
  + `render.gates.measure_playback(payload, "catmull")` (renderPayload, playback, loopSeam); dense = joints from `render.sampler.sample_many(method="catmull")` at offsets 0/0.5, 16 subdivisions, margins from `PhysicsReport.margins`;
  all bound to `Artifact.digest`. `validate_artifact(art, ev, targets=SourceTargets, seam=endpoint metrics)` makes the terminal decision natively; the interim terminal_input was removed.
  `evidence=` remains an optional parity override.
- **Stand-in:** the fit target is the source-cleaned joints (`SourceTargets.target`, hold weights from `fit.gates.hold_weights`), so trajectoryFit/rootTravel/settling measure fidelity to the cleaned source, not to a separate fit target.
- Source clock: `Candidate.meta["sourceTimesSec"]`/`sourceStartFrame` from the raw clip window; payload gets `render.rig_extras.frame_extras` (boneSides, shoeOrientation). One payload builder serves validate and render.
- Optional entries: `--backend module:factory` + `video_path` clip entries call `reconstruct.reconstruct`; `--package contract.json --role R` packages the winner via `publish.library/store`. Neither runs by default.
- Driver contract: `StageSet.support` (optional) and `StageSet.meta`; fit signature `fit(pose, plan, attempt=, budget_s=)`; `validate(pose, fit, report, clip=, meta=)`.

Gates expected to fail by design (limits not loosened; they stay visible in the selection manifest): heightOnlyContacts and groundTrajectory on the generic shoe model (4-9 mm vs 2 mm);
the lateral loop seam (`loop_seam_step` / `loop_bridge_step` known gaps; pass/fail per seam policy); the incline pad-lift known gap (27/106 frames) as a known gap, not a pass.
Plausible further failures until measured: sourceFootPatchClock when the source has no observed contact; equipment when no RigidPair is declared (factory passes none);
trajectoryFit/rootTravel are judged against a stand-in target. Nothing here was executed, so which gates actually fail is unmeasured.
Cannot emit yet: legacy nativeFootGeometry, rootTranslationApplied/sourceJoints, previews, retarget files, segment_selection.json; LegChain constraints are not passed to fit (fit.Support has no chain field).
Other caveats: pad contacts are not constrained in the fit; SMPL-24 only; non-cyclic offset-0.5 dense grid appends the last key; `cyclic` is a flag, not detected; `meta` re-reads the raw clip (cheap) so warm runs still skip source cleaning.

## Running the default chain on the retained pair (command; not launched by the orchestrate owner)
`tests/fixtures/motion_v2/pair/clips.json` lists incline (window frames 14..119 = the retained 106-frame source-1, source frames 1562..1667) and lateral (full input, 71 frames), `video_sha` is
replaced by the raw file hash. From the repo root:

    .venv-linux/bin/python -m exercise_motion_v2.orchestrate run \
      --clips-json tests/fixtures/motion_v2/pair/clips.json --cache-dir <cache> --out-dir <out>

Outputs: `<out>/v2_manifest.json` (exit code, receipts with time and peak RSS, failures, notes), `<out>/selection_manifest.json`, `<out>/<exercise-slug>/...` per winner,
`<out>/candidates/<label>/...` per rendered candidate. Both fixtures are CPU-only. A clip that is not on a bench has no pads (`stagefactory.bench_pads` accepts only physics' explicit
"posterior bench orientation not supported by pose"; any other inference error fails loudly).

## emit.py vs retained legacy files (synthetic Candidate on the fixtures, `retained_fit`, motion7 trees)
Matched: ground.metadata.json (all keys), manifest.json core keys incl. camelCase `cleanupStats`, `nextStage.{cleanedMotionJsonPath,wearSkeletonJsonPath}`, `reconstructionResultsPkl/CacheStatus`;
generation_checkpoint.json `{key, outputs[{path,sha256}], payload{...paths, cleanup_stats (snake_case), reconstruction_*}}`; cleaned motion top level, frame keys and `source`.
Omitted on purpose (not produced by v2): manifest `inputVideoPath, motionTuningEnabled, postProcessing, spineposeSource, timings, preview/retarget/target-rig paths, nextStage.retarget*/targetRig*`;
checkpoint payload `copied_input_video_path, motion_tuning_enabled, preview*, retarget_source_path, smpl_preview_json_path, target_rig_contract_path, timings`;
cleaned `frames[].boneSides/boneSideProvenance, metadata.bilateralSpanRigidity*`; wear `bakedPreviewConfiguration.{autoWorldAlignment,lockGlobalRootDrift,lockYDrift,preserveAuthoritativeHorizontalTravel,rawReconstructionPassthrough,wearCoordinateNormalization}`,
`frames[].{boneSideProvenance,cameraPlacementReferenceJoints,inferenceFrameIndex,rootTranslationApplied,sourceJoints}`.
v2 extras: manifest `knownGaps`, cleaned `metadata.{exerciseKey,candidateLabel}`, wear `frameCount, frames[].shoeOrientation, loop.{periodSec,transition,restartFadeMillis}`.

## Integrated replay, 2026-12-21

The fixed manifest now supplies `registration_path` and `contact_path`. The loader hashes both independently of raw identity and the source stage reads only registration and contact evidence from those files. The initial raw-only path skipped 2D refinement entirely. Both window selection and the default pipeline now receive the same inputs. Score is calculated before selection so the candidate list and winner agree. Validation receipts retain the failed checks for every attempt, including unsuccessful attempts preceding a winner.

Selection is independent per exercise. Multi-exercise manifests use `winners` keyed by exercise and a null `winner`. A group without a winner causes exit 1 unless explicit fallback succeeds. The CLI rejects output slug collisions and packaging a mixed batch against one contract. The first accepted support seed has attempt −1 and zero LM evaluations. Rejection retains both full LM attempts.

`execution` accepts explicit arms and legs policies (mirrored or unconstrained), a sagittal or unconstrained torso and stationary bilateral or unconstrained stance. Stationary stance requires continuous bilateral observations. Missing instructions preserve natural asymmetry and travel. `equipment` is a list of declared kinds. A single DUMBBELL requires `acting_side` left or right. DUMBBELLS use both hands. BENCH requests a stationary posterior bench. Unsupported equipment fails closed.

Both cleaned and wear output use the actual parent-video ordinals and timestamps. Cleaned output retains inference ordinals and the observed aligned pose. A raw motion JSON is never represented as a reconstruction PKL. Checkpoints require every expected output path and hash. Winner manifests include compact fit and movement evidence in place of serialized Python object representations. See [production review](render.md).

## Direct inputs and reuse

The existing `clips.json` is the retained comparator. Use `tests/fixtures/motion_v2/pair/exposures.json` for the portable detector and foot observation path. The current measured batch instead reads original upstream files for both movements.

- Set `registration_path` to the exact source pose reference and `selected_clock_path` to the selected segment clock. Set `contact_path` to the exact source phase validation receipt or a verified visual support observation. Compact detector fixtures already contain their clock.
- Supply exactly one of `raw_motion_path` and `video_path`. For video with extra context, provide `inference_clock_path` as well as the selected clock. The backend checks the input video digest, derives camera orientation before cropping and preserves repeated parent exposures and model frame indices. The selected clock alone describes a video that has already been cut.
- Optional `contract_path` loads a reviewed return-to-start definition. Generic accessory IDs need a declared geometry in `accessory_kinds`, for example the required bench ID mapped to `BENCH`. Conflicting execution, equipment, mixed contracts within one exercise or a different packaging contract fail closed. Explicit manifest declarations remain available for comparator runs.
- Refinement receipts appear under `analysisReceipts`. Refinement is keyed by the raw clip, detector, camera and source implementation. Windows, contact revisions and technique instructions reuse that geometry. Each invocation binds the actual foot masks after refinement. A covered foot with no stationary anchor gets an empty observed mask, so inferred quiet frames cannot become observations.
- Winner diagnostics include observed and geometric foot runs in zero-based inclusive window coordinates. Ranking measures how much of each side’s dominant observed shoulder, elbow or knee excursion is retained at that same joint. This differs from legacy's phase signal. Identity and readability still use defaults. An unavailable excursion remains null in diagnostics.

The library reader checks skeleton timestamps, source intervals, member and role coverage, receipts, hashes and attachment paths. Supply `trusted_evidence` keyed by member ID for independent evidence pins. Internal receipt hashes alone do not authenticate a replacement bundle.
