# Replacement and migration inventory

Updated 2026-12-27. **V2 is the default movement generator; legacy is the per-exercise fallback and the switch-back. No legacy code is removed and zero replaced lines are claimed.** "Code" means a v2 owner exists, not parity. Measured results are in [progress.md](progress.md).

## Size

From `scripts/count_motion_v2.py`:

| | Lines |
|---|---|
| v2 production Python (non-blank, non-comment) | 11,407 |
| v2 JavaScript | 596 |
| Retained legacy package, charged once | 270,183 Python + 2,170 JS |
| Effective cost | 281,590 Python + 2,766 JS |
| Demonstrably replaced legacy lines | 0 |

No v2 function exceeds 300 lines. The legacy package is unchanged in the working tree. Checkout growth is separate: 31 tracked files changed since `1797b6e9c` (+984 −267) plus untracked files.

## Retained legacy dependencies

| Use | Where |
|---|---|
| CLI fallback `exercise_motion_pkg.cli` | `orchestrate/legacy.py` |
| Browser launch, baked frame capture, preview page | `render/legacy.py` |
| GVHMR container scripts `gvhmr_inference.py`, `gvhmr_pkl_export.py` | `generate --bridge-dir` |

## Default and switch-back

v2 is the default in `run_exercise_motion_workout_plan.ps1`, `run_exercise_motion_bake_and_rank.ps1` and the adapter. `MWA_MOTION_ENGINE=legacy` restores legacy behaviour with no file changes; the launchers refuse any other value than `v2` and `legacy`. The user judges quality by reviewing videos; the side-by-side and equal-timing cutover requirements were dropped (2026-12-27).

## Bake-and-rank adapter

`python -m exercise_motion_v2.orchestrate bake-and-rank [options] -- <legacy bake-and-rank arguments>`

| Behaviour | Rule |
|---|---|
| Engine | v2 unless `--engine legacy` or `MWA_MOTION_ENGINE=legacy`. |
| Inputs | One exercise, approved `exerciseMotionContract` and `motionContext`, candidates with a `v2Clip` or a video path or id. |
| Fallback | Unsupported flag, missing input, v2 error, rejection, failed review or low score runs legacy with the same arguments. Exit 75 and 130 pass through. |
| Output | `<workspace>/v2/output`, `selection_manifest.json`, one backup of the legacy manifest, receipt `v2_adapter.json`. |

The adapter builds `v2Clip` from legacy candidate files (one cached hammer curl run); real download, review, GVHMR and FECO through this route are unverified.

## Workout-plan launcher

Runs `generate-plan --discover` into `<WorkspaceRoot>/v2`. No input from the user is needed.

Definitions, per exercise: a contract from `MWA_MOTION_CONTRACTS_DIR` when given; else drafted and approved automatically into `<WorkspaceRoot>/v2/definitions` (`orchestrate/contracts_draft.py`). A plan's own `movementDefinition` (the `draft_schema` reply) replaces the model draft under the same validation and critic; an invalid one is reported and drafted. An approved `motionContext.exerciseDefinition` in the plan wins over either. Optional maps: `MWA_MOTION_VIDEO_MAP`, `MWA_MOTION_ACCESSORY_MAP`, `MWA_MOTION_ACTING_SIDE_MAP`.

Served parameters: `WorkoutPlanJson`, `WorkspaceRoot`, `MobilePackageOutputJson`, `IncrementalMobilePackageOutputJson`, `OnlyExerciseName`, `OnlyExerciseId`, `OnlyExerciseSlug` (v2 slug of the definition name), `InvocationRunId`, `ReuseExistingSelected` (v2 always resumes), `RetainedSelectionsOnly` (v2 generates nothing and packages what already passed; legacy handles the rest), `PythonCommand`, `LlamaCppBaseUrl`. Ignored by v2: `SpeedProfile`, `AllowDirtyWorktree`, `ProgressIntervalSeconds`, `DetailedProgressLogs`, `RequireReconstructionCache` with `RetainedSelectionsOnly`. These are the parameters of `workout_movement_jobs.py` (MCP).

Progress: `workout_motion_generation_checkpoint.json` and `_summary.json` in `WorkspaceRoot` with the run id, counts and one row per finished exercise; the incremental package is rewritten after each one. During the legacy fallback those two files hold legacy's rows only; they are combined when it ends.

Fallback is per exercise. Accepted v2 movements are kept; legacy runs once, in the same workspace, with `OnlyExerciseName` set to the rejected, blocked or failed ones. `orchestrate/plan_merge.py` puts both in one package; legacy entries stay as legacy wrote them. If an exercise has no movement from either engine, the package is still written and the exit code is 1. Legacy only generates for definitions approved in the plan, so for a plan without them the fallback reports them as needing definition review.

### Still on legacy

The whole request goes to legacy when any other parameter is given: `EquipmentJson`, `ApprovedExerciseDefinitionsJson`, `SourceReferenceMappingJson`, exclusions, prepared candidates, `LibraryRunId`, `InputIdentitySha256`, shared or tuned model server, waves and staged service, search, tuning and worker settings. So the library launcher, retry with exclusions, the retained-replay and speed harnesses stay on legacy. Also legacy: a plan without top-level `exerciseDefinitions`, or with two definitions of the same name slug. Per exercise: unsupported completion mode or equipment, unknown accessory geometry, a single dumbbell with no acting side. Exit 75 and 130 pass through.

Not served by v2: per-exercise `selected` folders and preview pages, waves, resume of legacy discovery state for exercises v2 delivers.

`physics-bundle` and `physics-sim`: no script or app calls them (only the legacy CLI and its README), so v2 needs no equivalent.

## Legacy CLI commands

| Legacy command | v2 | Gap |
|---|---|---|
| `bake-and-rank` | adapter | Prepared inputs only; no repetition windows. |
| `generate`, `gvhmr-run` | `generate` | Run on cached videos only (hammer curl, RDL). |
| `find-youtube-videos`, `detect-segment`, `prefetch-youtube-sources` | inside `generate` / `discovery` | No standalone commands; segmentation simpler; cache, cookies and manifest partial. |
| `review-motion-definition` | `definition` | New approvals unproven across exercises. |
| `reselect-baked`, `audit-selected`, `revalidate-library*`, `convert-video-webm`, `trim-video`, `select-trim`, `ground-metadata` | same names | Code; not compared with legacy output. |
| `list-workout-plan-exercises` | `generate-plan` | Exercises defined only under workouts unsupported. |
| `preview`, `raw-preview`, `wear-skeleton` | `review`, `render`, `emit` | Omitted payload fields listed in [orchestrate.md](orchestrate.md). |
| `apply-spinepose-reconstruction` | `reconstruct/spine.py` | No caller supplies a model. |
| `physics-bundle`, `physics-sim` | none | No caller; not needed. |

## Production entry points

Except the two launchers above (and `run_workout_plan_motion_bake_and_rank.ps1`, which forwards to the first), all `scripts/run_exercise_motion_*.ps1`, `run_exercise_segment_detection.ps1`, `run_motion_wave_linux.py` and `build_workout_plan_movement_package.py` use legacy only. `movementId` is `exercise-motion:<definition id>`, as the legacy packager writes it.

## Capabilities not ported

Subject stitching and identity review, waves and source cursor, body-support hints, definition library cache, readiness reports, hung-stage termination, temperature and multi-GPU leases, kneeling contacts, single-dumbbell acting side (dead bug).

FECO is CC BY-NC. The user states the project is non-commercial.

## Open before legacy can be removed

| Condition | State |
|---|---|
| App reader accepts every supported equipment family | Passes: dumbbell, barbell, rings, cable, plan. |
| New video to accepted package for the plan's exercises | Not shown for a whole plan. |
| Visual review rejects deliberately wrong output | Not verified here. |
| Playback of v2 output on a device | Not done. |
| Legacy switch-back and fallback rehearsed against real legacy | Partly: see [progress.md](progress.md). No movement was generated by legacy. |
