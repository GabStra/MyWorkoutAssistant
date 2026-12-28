# Motion v2 replacement plan

Updated 2026-12-28 · **V2 is the default generator; `MWA_MOTION_ENGINE=legacy` switches back.** The dated sections below keep their original wording.

Current status for every session. Details, what stays on legacy and what is open are in [replacement.md](replacement.md). History is in the [roadmap](../exercise_motion_roadmap.md) and [pair receipt](technique_evidence.json).

## 12-exercise plan run (2026-12-28, afternoon)

- Master `4786e37a2` (local): one run of the 12-exercise plan, cached work reused, published 12 of 12 (607 s). Output copied to `build/exercise_motion/full-run-20261228`. Lunge source is `-ggTGE8A-6w.mp4` 0.0-3.2 (`build/exercise_motion/lunge-sources`).
- `tests/motion_v2`: 609 passed; the `test_boundaries` failure above remains. `:mobile` and `:wearos` `compileDebugKotlin` succeed. No device playback.
- Still frames show defects the checks and video review let through, being worked on: lunge skewed start stance (mainly `dynamics/smooth.py`) and chest twist on the return (balance retry in the reference); Nordic curl hip bend; cable crunch hands leaving the head; spin bike feet off the pedals.
- Later the same day, master `f6c12acc9`: the fixes below are merged and the plan published 12 of 12 again (588 s); output in `build/exercise_motion/full-run-20261228-final`; `tests/motion_v2` 626 passed plus the `test_boundaries` failure.
  - Fixed or improved: lunge start stance and return twist; spin bike feet on platform pedals (new check); cable crunch head tuck (fists still slightly below the face).
  - Open: Nordic curl hip bend needs `bodyLine` in an approved definition and a corrected `definingAction` (waiting for the user); lunge stance still wider than the video; an older 101-frame lunge input now falls.

## Default switch (2026-12-28)

- Both launchers and the adapter use v2 by default. generate-plan drafts and approves missing definitions, or takes a plan's `movementDefinition`, and writes the progress files and incremental package.
- Fixed on the way: the legacy workout-plan launcher could not start since the 2026-12-21 refactor (policy constants read from the wrong file); the bake launcher's default arguments sent every adapter request to legacy.
- Drafting: state sentences that were position names are now rejected, a barbell is held by the hands and carried in them when lying, self-contacts are dropped, and the prompt limits seated positions to a seat. Redrafted with the model: squat, pull-up, row, bench and good morning had sentences and plausible positions; bench still lacks feet on the floor. Drafting inside generate-plan ran on lateral raise only.
- Real legacy, one retained incline press job (copy): switch-back (`legacy`) and the per-exercise fallback (`--retained-only` path) both ran legacy to its own revalidation gate, which refused the copied selection (`retained_selection_artifacts_missing`). No discovery, reconstruction or new movement was run.
- Not run: a whole plan through the new launcher; a plan with both v2 and legacy movements from real runs; the adapter by default on real inputs; MCP worker with v2; device playback.
- Checks: `tests/motion_v2` 1 failure that predates this change (`render/equipment.py` imports physics). The launcher test files fail the same tests before and after; `test_shared_llama_server.py` hangs both ways and `test_warm_worker_retention.py` cannot import; `test_exercise_motion_pkg.py` was not run.

## Standing rules

- Goal: a demonstrably safe replacement. V2 is the default; keep legacy executable as fallback and switch-back.
- No commit, deletion, push or publish without authorization.
- Fix root causes, backed by a measurement or controlled replay. Never hardcode exercises or relax gates silently.
- Movements are best attempts at the core of the exercise, with deliberate polishing, not exact copies of the video.
- Claim zero replaced legacy lines until differential evidence proves otherwise.
- CPU replays: `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=''`. Serialize timed and GPU runs.

## Physics motion generator (2026-12-25)

- `exercise_motion_v2/dynamics/` is the generator of the live path: `orchestrate generate/run` uses it by default
  (`--motion kinematic` restores the previous path). A failed physics check leaves no winner.
- Smooth fit: the jerk penalty widens stepwise (x2, 4, 10) only while a moving elbow or knee loses observed bend
  that a wider penalty gives back (the project's 85 % rule).
- Strap anchors are solved from the movement and drawn where simulated. Fixed bar, sled and restraint are supported
  by the generator, but the pipeline does not emit those equipment kinds yet.
- Verified: 16/16 cached movements stay up (replay through the generator); `tests/motion_v2` 408 passed, 1 known
  incline source-parity failure.
- Single-arm row: the two trunk segments are judged as one motion and the jerk ladder recovers what it can, so
  wrist travel is 0.53 m (source 0.52; was 0.43). The elbow still only reaches 92 deg at the top (source 84): the
  balance step's inverse kinematics trades elbow bend for the planted hand and the centre of mass.
- Tried and rejected from the second tool's edits: its depth rule (split squat error 0.9 -> 8.7 cm) and its global
  path-filter constants (skull crusher or split squat regressed, depending on the combination).
- Live `orchestrate run` on the 16 cached movements (2026-12-25; image evidence and loads added to the old
  registrations): 14 delivered. Skull crusher: physics falls, correctly refused (its live candidate differs from the
  replayed one; same before the row change). Dead bug: no candidate passes the kinematic gates, also with
  `--motion kinematic`. Split squat delivers but is poor live (ankle gap 12 cm, shin lean, 1.7x strength).
  Videos: `build/exercise_motion/integrated/`.
- Judging the physics motion (user-approved): it is accepted or rejected on the simulation's checks and on the
  output itself (drawn floor and pads, limb/support penetration, support drift, limb stalls, alternation, loop
  seam). Gates that compare with the kinematic reference are reported only. When the kinematic gates reject every
  candidate, the best one still seeds the generator; a generated motion that fails leaves the next candidate to
  try. No threshold changed; `--motion kinematic` is unchanged.
- Fixed with it: the limb-penetration check of physics motion used the inferred bench, not the one the body was
  simulated on and that is drawn (refused the single-arm row).
- Live `orchestrate run`, 16 cached movements: 15 delivered, dead bug included
  (`build/exercise_motion/integrated/single-dumbbell-dead-bug.mp4`). Side plank is refused:
  `drawn_floor_penetration_m` 0.034, the supporting forearm and hand under the floor. The simulator's hand and
  forearm contact points (`dynamics/humanoid.py` `contact_points`) are thinner than the drawn mesh; thicker ones in
  a scratch copy (radius 6 cm, plus a mid-forearm point) passed. Needs radii measured from the drawn body.
- Moving regions are measured from the selected cut's 2D track (`discovery/movement.py`) and replace the
  definition's at generation (`contract.measured.json`); no definition step needs approval. Dead bug now measures
  the arms moving. Its definition sentence still says the dumbbell stays above the chest: completion mode, left/right
  coordination and the sentence are not measured. Torso rotation under 35 degrees (ring row) is not seen.
- Open: incline hips gap, skull-crusher
  head gap and shin lean; fast movements (momentum work not applied; flight unsupported).

## Current state

- Last full run (16 exercises, 818 s, fresh output folder): 9 passed. Failing then: skull crusher, dead bug, side plank, split squat, floor press, ring row, Pallof press.
- Merged since, verified by replay or tests only: SpinePose for lying people, side plank hip line, Pallof leg mirroring, declared planted feet (ring row definition approved). Not yet run end to end.
- Open: window selection (spike removal, fit rejection to next window), per-frame SpinePose turn, remaining [contact model](contact_model.md) steps, hand-picked limits (`SAME_HEIGHT` 0.3, hip tilt 20°), launcher run with real legacy, device playback.

## Earlier next actions (not re-verified)

1. Make the adapter usable: repetition windows (`--cycles`), accessory kinds, and a producer of `v2Clip`.
2. Close the fidelity regressions below, then rerun the differential.

## Verified on 2026-12-22

CPU replays of retained reconstructions, 6 cores. Other work was editing v2 at the time, so these hold for the tree around 10:23–10:30.

| Exercise | v2 result | Cold / warm |
|---|---|---|
| Incline press + lateral raise (one run) | both accepted | 19.8 s / 2.3 s |
| Hammer curl (3 candidates) | 2 accepted, 1 rejected on the loop seam | 35.5 s / 0.8 s |
| Barbell Romanian deadlift (3 candidates) | 2 accepted, whole clip rejected on the loop seam | 24.7 s / 0.8 s |

Cold excludes reconstruction. Legacy timings come from a different day and stage set, so no speed ratio is claimed.

**Differential** — `scripts/motion_v2_differential.py`, same source exposures, one fitted camera per skeleton against detector joints. It cannot see depth. Legacy files are its browser-baked output where it exists (hammer: pre-bake preview). Legacy had accepted none of these, so it is a comparison, not ground truth. Windows differ slightly.

| Metric (legacy → v2) | Incline | Lateral | Hammer | RDL |
|---|---|---|---|---|
| Reprojection error / torso length | 0.26 → 0.29 | 0.061 → 0.056 | 0.185 → 0.179 | 0.165 → 0.126 |
| Arm bend error, median° | 17.2 → 13.4 | 4.1 → 4.4 | **23.1 → 27.6** | **2.2 → 4.0** |
| Leg bend error, median° | **30.5 → 36.7** | 7.6 → 4.8 | 7.0 → 4.6 | 7.0 → 6.1 |
| Wrist seam, worst mm | 59.6 → 14.6 | 63.6 → 41.0 | 16.1 → 16.8 | 116.4 → 4.8 |
| Jitter, RMS second difference mm | **0.66 → 1.06** | 2.44 → 2.25 | 2.06 → 1.42 | 4.47 → 1.86 |
| Ankle horizontal range mm | 17 → 14 | **3 → 10** | 55 → 10 | 80 → 19 |

Bold marks where v2 is worse. Both keep bone lengths constant. Incline pads lift on 43/106 frames by under 1 mm (earlier legacy figure 27/106). Legacy exports carry no scene, so equipment clearance could not be compared; v2 clearance is covered only by its own gates.

**Consumer** — the app's compiled Kotlin reader (`scripts/motion_v2_consumer_check.py`) accepts v2 dumbbell and bench skeletons, the hammer library bundle, a plan written by `attach_movements`, and synthetic dumbbell, ring and cable scenes. It **rejects barbell scenes**: `render/equipment.py` `_disc` emits station 0.5 twice when the bevel equals half the width, and `SharedObjectPlayback.kt:208` requires increasing stations. No device playback has been run.

**Adapter** — `scripts/motion_v2_adapter_check.py` with legacy stubbed:

- Default engine, `--resume`, a missing manifest, a rejected clip and a score below the minimum all reach legacy, leaving the earlier selection untouched.
- A lateral raise and an incline press published a v2 selection and kept the legacy backup. Visual review was skipped.
- The adapter runs without `--cycles`, so the hammer and RDL whole clips were rejected and fell back.
- The approved incline definition needs `accessory_kinds` in `v2Clip`; without it the run exits 2 and falls back.
- The real legacy CLI was not invoked.

## Approved requirement change (2026-12-22)

The user approved letting the incline press legs follow the video: `legs` is `unconstrained`, not `mirrored`, for that exercise. Saved in [the incline contract](contracts/incline-dumbbell-bench-press.contract.json). `tests/fixtures/motion_v2/pair` stays mirrored: it is the legacy parity input.

- With unmirrored legs on a bench, a touching foot whose source ankle moves under 5 cm is now held planted through the bench shifts; knees follow the source.
- Incline replay passes. Leg bend error against the video, median: 21° (mirrored v2 37°, legacy 31°). Pad lift unchanged at 43/106 frames.
- Lateral, hammer curl, deadlift and pushdown keep accepted candidates; 269 v2 tests pass.

## Written, not verified here

GVHMR static joints and FECO contacts, the warm worker, GPU placement and llama-server start-up, plan generation in parallel, visual review negative controls (assigned GPU work; check its report). Alternating limbs, kneeling and support tilt, spine-fold and mirrored-foot repairs (synthetic only). SpinePose fusion exists but no caller supplies a model. Cable tethers, rings and rack on real footage. Back squat, pushdown and most Jennifer exercises.

## Working constraints

Use `.venv-linux/bin/python`. Keep 480 evaluations per stage, a 360 s fit budget and a 180 s finalization reserve. Serialize GPU and timed runs, time only below load 10. Never weaken validation, hardcode exercises or freeze legitimate motion. Match the source video as closely as possible and guess reasonably what it cannot show. No legacy lines are claimed replaced.
