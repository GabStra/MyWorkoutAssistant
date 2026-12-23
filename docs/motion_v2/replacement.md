# Replacement and migration inventory

Updated 2026-12-22. **V2 is not a replacement. Legacy stays the default. No legacy code is removed and zero replaced lines are claimed.** "Code" means a v2 owner exists, not parity. Measured results are in [progress.md](progress.md).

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

## Opt-in adapter

`python -m exercise_motion_v2.orchestrate bake-and-rank [options] -- <legacy bake-and-rank arguments>`

| Behaviour | Rule |
|---|---|
| Default and rollback | Legacy. v2 needs `--engine v2` or `MWA_MOTION_ENGINE=v2`; unset to roll back. |
| Inputs | One exercise, approved `exerciseMotionContract` and `motionContext`, a prepared `v2Clip` per candidate. |
| Fallback | Unsupported flag, missing input, v2 error, rejection, failed review or low score runs legacy with the same arguments. Exit 75 and 130 pass through. |
| Output | `<workspace>/v2/output`, `selection_manifest.json`, one backup of the legacy manifest, receipt `v2_adapter.json`. |

`run_exercise_motion_bake_and_rank.ps1` calls the adapter when `MWA_MOTION_ENGINE=v2`; `run_exercise_motion_workout_plan.ps1` uses `generate-plan` instead (below); other launchers do not. The adapter builds `v2Clip` from legacy candidate files (one cached hammer curl run); real download, review, GVHMR and FECO through this route are unverified. Merge: `motion-v2-rewrite` is a fast-forward of `master`.

## Opt-in workout-plan launcher

`MWA_MOTION_ENGINE=v2` with `MWA_MOTION_CONTRACTS_DIR` (approved contracts) runs `generate-plan --discover` into `<WorkspaceRoot>/v2` and copies the package to `-MobilePackageOutputJson`. Optional maps: `MWA_MOTION_VIDEO_MAP`, `MWA_MOTION_ACCESSORY_MAP`, `MWA_MOTION_ACTING_SIDE_MAP`. Without the engine variable the launcher behaves as before. The adapter is not used here: the launcher's packaging requires legacy `artifactState` and review identity, which v2 does not produce.

Served parameters: `WorkoutPlanJson`, `WorkspaceRoot`, `MobilePackageOutputJson`, `OnlyExerciseName`, `PythonCommand`, `LlamaCppBaseUrl`, `SpeedProfile` (ignored).

Fallback is per exercise. Accepted v2 movements are kept; legacy runs once with `OnlyExerciseName` set to the rejected, blocked or failed ones, writing an incremental package so its successes survive another exercise's failure. `orchestrate/plan_merge.py` puts both in one package; legacy entries stay as legacy wrote them. If an exercise has no movement from either engine, the package is still written and the exit code is 1.

The whole request goes to legacy when any other parameter is given (equipment JSON, slug or id filters, exclusions, prepared candidates, definitions and source mappings, run identity, incremental package, model server, search and tuning settings), when contracts are not set, or when `generate-plan` produces no status file. Exit 75 and 130 pass through.

Not served by v2 on this path: waves and staged service, resume of legacy workspaces, progress and terminal summaries, per-exercise `selected` folders and preview pages, incremental mobile package. Checked with a stubbed v2 and legacy run (the merge is real and the app reader accepts its output); not with real legacy.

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

Except the two launchers above, all `scripts/run_exercise_motion_*.ps1`, `run_exercise_segment_detection.ps1`, `run_motion_wave_linux.py`, `workout_movement_jobs.py` and `build_workout_plan_movement_package.py` still use legacy only. `generate-plan` writes `movementRef` and backups the app reader accepts, but no multi-exercise run has been verified here.

## Capabilities not ported

Subject stitching and identity review, waves and source cursor, body-support hints, definition library cache, readiness reports, hung-stage termination, temperature and multi-GPU leases, kneeling contacts, single-dumbbell acting side (dead bug).

FECO is CC BY-NC. The user states the project is non-commercial.

## Cutover conditions

| # | Condition | State |
|---|---|---|
| 1 | App reader accepts every supported equipment family | Passes: dumbbell, barbell, rings, cable, plan. |
| 2 | Tests pass | 269 of 269. |
| 3 | No unexplained fidelity regression against legacy on equal exposures | Not met: hammer arms, RDL arms, incline legs, lateral feet. |
| 4 | New video to accepted package for the plan's exercises | Two exercises on cached video. |
| 5 | Visual review rejects deliberately wrong output | Not verified here. |
| 6 | Equal cold and warm runs against legacy | Not done; legacy not rerun. |
| 7 | Playback of v2 output on a device | Not done. |
| 8 | Launchers behind the engine switch, rollback rehearsed against real legacy | Not done. |
