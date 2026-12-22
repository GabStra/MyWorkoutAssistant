# Motion v2 replacement plan

Updated 2026-12-22 · Baseline `1797b6e9c`, work uncommitted · **V2 is opt-in and is not a replacement. Legacy stays the default.**

Current status for every session. Details and cutover conditions are in [replacement.md](replacement.md). History is in the [roadmap](../exercise_motion_roadmap.md) and [pair receipt](technique_evidence.json).

## Next actions

1. Fix the barbell plate profile. The app rejects every v2 barbell movement, and any plan holding one.
2. Fix the failing test `test_cycle_ranking_matches_legacy_ranker_on_legacy_cleaned_input[lateral]` (v2 finds no cycle, legacy ranker finds frames 22–55). 267 pass.
3. Make the adapter usable: repetition windows (`--cycles`), accessory kinds, and a producer of `v2Clip`.
4. Close the fidelity regressions below, then rerun the differential.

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

The user approved letting the incline press legs follow the video: `legs` is `unconstrained`, not `mirrored`, for that exercise. Changed only in the v2 copy `/var/tmp/v2-new/incline-dumbbell-bench-press.contract.json` (original kept beside it) and replay clips. `tests/fixtures/motion_v2/pair` stays mirrored: it is the legacy parity input.

- With unmirrored legs on a bench, a touching foot whose source ankle moves under 5 cm is now held planted through the bench shifts; knees follow the source.
- Incline replay passes (`/var/tmp/v2-legs.kLFO9h`). Leg bend error against the video, median: 21° (mirrored v2 37°, legacy 31°). Pad lift unchanged at 43/106 frames.
- Lateral, hammer curl, deadlift and pushdown keep accepted candidates; 269 v2 tests pass.

## Written, not verified here

GVHMR static joints and FECO contacts, the warm worker, GPU placement and llama-server start-up, plan generation in parallel, visual review negative controls (assigned GPU work; check its report). Alternating limbs, kneeling and support tilt, spine-fold and mirrored-foot repairs (synthetic only). SpinePose fusion exists but no caller supplies a model. Cable tethers, rings and rack on real footage. Back squat, pushdown and most Jennifer exercises.

## Working constraints

Use `.venv-linux/bin/python`. Keep 480 evaluations per stage, a 360 s fit budget and a 180 s finalization reserve. Serialize GPU and timed runs, time only below load 10. Never weaken validation, hardcode exercises or freeze legitimate motion. Match the source video as closely as possible and guess reasonably what it cannot show. No legacy lines are claimed replaced.
