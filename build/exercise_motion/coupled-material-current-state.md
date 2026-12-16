# Coupled material fit: generator integration (2026-12-16)

The integration preserves the generator runtime from `0ae756a87` and the app, workout planner, and additional regression coverage from `5b4eaa926`. Earlier experiments and the original source authority records are in [coupled-material-history.md](coupled-material-history.md). Paths under build and scratch refer to local evidence, not shipped fixtures.

- Keep the tested support-first row layout. The earlier two-sided ankle search wrapper appended rows and changed the family stride; the pooled probes, episode-height derivatives and LP groups now share one layout. Dense admission still checks the original constraints. Do not mix the former proposal weights or pin indexing back into the recovered ground and hip-thrust paths.
- Knee bends are compared in each pose's pelvis frame. Source support is refreshed from cached landmarks when a newly validated review supplies missing stance calibration, as well as for the original distal-ankle policy.
- Retained RDL: source HqGxjZg1t54, reviewed bilateral full-sole stance. Package SHA-256 `c8085d4238bbc79bbd1b329af815d8653bfc69b04c372dda4eccc4247ccdebae`, 181 frames. Integrated code rechecked selected/package identity, manifest audit and nominal/holdout playback (11,584 / 22,987 samples). The prior generation passed 25/25 and front/side/top phase and seam inspection. This merge did not regenerate the movement or repeat the five-exercise fits.
- Remaining solver issue: cold split-squat support initialization is sensitive to the coarse-lane deadline. Compare the retained passing and stalled dense-lane inputs before changing search behavior; keep the same physical and playback gates.

## Execution flow (exercise_motion_pkg)

1. Source evidence and canonical rig reconstruction (inference is the normal method for geometry a single camera cannot determine; observed vs inferred provenance is preserved).
2. Support: body-support/foot-contact observation, per-side heading observability, source-grounded support.
3. Coupled trajectory initialization (`coupled_trajectory_initialization.py`): temporal chart stage (coarse then exact chart, exact attempt always reserved), then support-first restoration in two lanes (lane 1 coarse, wall-clock capped about 165 s; lane 2 dense 64x), driven by `restore_feasibility` / `_constrained_restoration` (`coupled_solver_execution.py`: HiGHS elastic LP, local-direction LP, interior target with cold fallback, trust radius, witness extension, Jacobian reuse).
4. Main solve (`controlled_motion.py`, `coupled_symmetric_basis.py`): coupled smooth/ground proposals, hybrid Jacobian, tail overlap.
5. Validation: nominal and holdout playback, trusted immutable replay (re-derives inferred support from authenticated source evidence and the candidate-bound support hypothesis; sealed proof recomputed by its producer, never serialized), `validated_controlled_motion` only with zero failed checks.

All post-processing checks are coupled. Fixes must be generic; no per-exercise branches or relaxed thresholds.

## Defaults and optional switches

Defaults are the CPU, cold-reference paths. Every experimental switch below is OFF by default; the single-clip results below are not broad performance guarantees.

| Switch | Default | Effect | Status |
|---|---|---|---|
| `EXERCISE_MOTION_SOLVER_CACHE` | on (`off` disables) | scoped solver result cache, keyed on loaded module hashes | production |
| `EXERCISE_MOTION_TAIL_OVERLAP` | on (`0` disables) | overlap tail Jacobian with the main solve | production |
| `COUPLED_SOLVER_WORKERS`, `EXERCISE_MOTION_PROBE_WORKERS`, `EXERCISE_MOTION_SOLVER_POOL_CORES` | policy | pool sizing; explicit value always wins | production |
| `EXERCISE_MOTION_PROBE_BACKEND` | `cpu` | `cuda_shadow`, `cuda`, `cuda_sampler_shadow`, `cuda_sampler` (GPU contact-aware sampler, float64, parity about 1e-15, CPU fallback) | opt-in; sampler workers up to 16 only when isolated |
| `EXERCISE_MOTION_RESTORATION_DIRECTION` | unset | `local`: LP first frees only coordinates touching violated rows, unrestricted LP as fallback inside the same LP deadline | opt-in |
| `EXERCISE_MOTION_LP_LIFT` | unset | `shared_height`: factor the shared episode-height derivative out of the LP; step rebuilt and checked on the original matrix, fallback to original LP | opt-in |
| `EXERCISE_MOTION_MAIN_JACOBIAN_FAST` | `0` | skip overwritten height/floor probes and pool the physical foot Jacobian; bit-exact | opt-in |
| `EXERCISE_MOTION_CYCLE_FIRST` | unset | Try the sole detected cycle first when 3D selection owns the boundaries; retain full-interval fallback under the same deadline | opt-in |
| `EXERCISE_MOTION_SOURCE_NGRAM`, `EXERCISE_MOTION_GVHMR_PREPARE` | unset | Source review speculation and CPU preparation before reconstruction | opt-in |
| `EXERCISE_MOTION_GROUND_POOL` | unset | pooled finite differences for the ground-contact smooth proposal (`batched_least_squares.py`) | opt-in |

Always on and verified: memory-bounded derivative batching and compact CSR indexing, vectorized ankle-height derivative assembly (exact), correct Jacobian cache ownership/witness extension/invalidation, interior LP target with original fallback, gate-aware restoration ordering and `sourceKneeEnvelope` progress, chart-stage state consistency and exact-chart reserve, per-ray heading observability exclusion, trusted-replay support reconstruction (hip thrust) and floor-independent endpoint authority (Nordic).

Removed in the 2026-12-14 cleanup (no remaining switch, import or caller): mapped-basis LP backend (`EXERCISE_MOTION_LP_BACKEND`), predicted-column restoration models (`local_predicted`, partial-model reuse), GPU ankle `sampled_y` evaluator (`EXERCISE_MOTION_ANKLE_SAMPLED_Y`), the plan-only worker-plan path and the duplicated ankle-height reference implementation.

## Accepted baseline (last full five-exercise verification, 2026-12-13, plus later targeted reruns)

Every row: `validated_controlled_motion`, zero failed checks, trusted immutable replay applied with same-trajectory readback, serialized nominal and holdout playback passed, front/side/top phase and loop-seam sheets inspected (`.scratch/shared-motion-blockers/render-<name>-final/`). Candidate sha256 prefix from the 12-13 chain; run dirs under `.scratch/shared-motion-blockers/`.

| Exercise | Fit s | Candidate | Run dir | Later evidence |
|---|---|---|---|---|
| Barbell hip thrust | 199 | 33798efc747c | `hip-trusted-final` | passed again after chart change (12-14) and trusted replay reconstruction |
| Dumbbell lateral lunge | 190 | 3c6a4873ec17 | `lunge-trusted-a` | idle rerun passed 12-14; pooled ground differentiation lunge passed in 142.7 s (candidate matches the inspected experimental one; receipt shows trusted validation and both playbacks; not re-rendered) |
| Weighted-vest Nordic curl | 146 | 0cff3d76bc7f | `nordic-trusted-v1` | idle rerun passed 12-14, `sameReadback` true |
| Barbell standing calf raise (450) | 292 | f0bb0eefb629 | `calf-trusted-on-450` | three cold runs with chart change, all passed, 296/319/406 s (slowest under external CPU load) |
| Dumbbell Bulgarian split squat (600) | 487 | edcaefb08909 | `split-trusted-on-600` | 456.6 s pass (12-13); cuda_sampler pass 525 s; **two later cold runs and the lift run timed out in support initialization** (see limitations) |

Resource use on these runs: CPU mean 20-31 %, Python RSS 1.6-5.3 GiB, GPU about 0 % (hip thrust 2-7 %), VRAM 0.4 GiB (hip thrust 7 GiB). The sampler does not record system RAM.

## Known limitations

- Split squat is not reliably accepted on a cold fit. Lane 1 is wall-clock capped, so the state handed to the dense lane depends on machine load (14 vs 28 elastic rows left). The dense lane can stall on a plateau of about 258 violated rows involving families 97 (`ankle_height:0`), 6 (`right_native_floor`) and 8 (`right_material_contact`). Stale reused derivatives contribute (demonstrated for `ankle_height:0`) but are not the whole cause: a refresh cleared only the first plateau. Nonlinear rejection and trust-region behavior are unresolved; the LP is not the cause.
- Split squat pelvis sits about 11 degrees off the shoulder line (inferred depth, kept as source-supported; two rigid-correction approaches were rejected because they made the legs unreachable).
- Heading observability rule (per-ray exclusion for unreliable-contact rays on a side whose source dispersion exceeds tolerance) rests on three exercises only.
- Lunge result is sensitive to tiny input differences in the ground pre-solve; the original accepted code state was recovered in `.claude/worktrees/lunge-recovery` and integrated.
- Frozen support-stage experiments are not complete fits; no experiment-only result is a production validation claim.

## Evidence locations

- Frozen solver inputs: `%TEMP%/coupled-solve-mjkrf2pz` (good dense-lane state), `coupled-solve-vcdc_55z` (bad/plateau state), `coupled-solve-_unqjdc3`, `coupled-solve-qe0azgxw` / `wab1y2qq` (calf chart cases).
- Plateau experiments (read-only, do not modify): `C:/Users/gabri/.codex/worktrees/plateau-test/MyWorkoutAssistant` (`decision.md`, `radius_compare.py`, `radius-*`).
- Lunge recovery: `.claude/worktrees/lunge-recovery` (`build/exercise_motion/lunge-recovery/`, `recovery.patch`).
- Scratch worktrees: `head-tree` (session scratchpad), `lunge-recovery`, `plateau-test` are retained; ownership and unique work not established for removal.
