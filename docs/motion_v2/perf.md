# Lateral raise performance (Phase 8 vs current legacy) and v2 budget

Scope: read-only profiling. Legacy untouched. Scratch, raw logs and parser: `/tmp/claude-1000/s/642673288566/scratchpad/perf/` (`runs/r*_{p8,cur}/`, `parse.py`; may be cleared on reboot).

## Method
- Arms: `p8` = `git archive 96603f7ee exercise_motion_pkg`; `cur` = copy of the working-tree package (Phase 9 + continuation edits) taken 2026-12-21 ~18:28.
- Input: retained lateral c_54BtU2Cic window 2 full-input (71 f), Phase 9 harness (`/var/tmp/arch9.ISXA1n3x` run/pair/choose/recovery scripts, same env: 1 solver core, `EXERCISE_MOTION_CUDA=off`, `CUDA_VISIBLE_DEVICES=0`, 6 GB cgroup). Each run uses a fresh workspace, so cold = cache miss, warm = immediate replay hit.
- n = 6 per arm, alternating order (p8 first in odd runs, cur first in even). Per run: cold (generation+bake), warm, recovery, selection (choose).
- **Contention caveat (major).** Other agents ran heavy jobs at the same time. Max load average per run ranged 5.9 to 78.7 on 28 CPUs. This violates the "no concurrent heavy work" condition for most runs. Only r5_cur (9.0), r6_cur (7.2), r6_p8 (5.9) and partly r5_p8 (18.1), r3_cur (17.8) are reasonably quiet. Wall time is not trustworthy for the loaded runs. No new runs were started after the coordinator's no-timed-runs instruction. No cProfile was run (see "Unmeasured").

## Per-run results (seconds; peak = cgroup memory.peak MB; RSS ~1.87-1.94 GiB every run)
| run | max load | gen | bake | cold | warm | choose | cold CPU | all-step CPU | peak MB |
|---|---|---|---|---|---|---|---|---|---|
| r1 cur | 33.9 | 14.27 | 55.17 | 70.46 | 8.84 | 34.73 | 71.5 | 113.6 | 2580 |
| r1 p8 | 26.0 | 13.32 | 90.32 | 104.73 | 4.27 | 19.51 | 69.8 | 95.9 | 3677 |
| r2 cur | 78.7 | 31.68 | 141.45 | 174.80 | 10.70 | 35.87 | 118.6 | 162.4 | 3278 |
| r2 p8 | 71.9 | 30.87 | 132.48 | 165.06 | 9.28 | 35.70 | 115.9 | 158.1 | 2778 |
| r3 cur | 17.8 | 13.81 | 77.70 | 92.65 | 4.47 | 19.45 | 70.5 | 97.2 | 3380 |
| r3 p8 | 63.4 | 29.59 | 85.34 | 116.49 | 4.52 | 20.46 | 82.7 | 110.9 | 3468 |
| r4 cur | 31.1 | 13.60 | 111.23 | 126.14 | 10.18 | 34.23 | 98.8 | 140.3 | 3698 |
| r4 p8 | 33.2 | 28.60 | 90.11 | 120.25 | 4.59 | 20.52 | 89.5 | 117.9 | 3526 |
| r5 cur | 9.0 | 15.18 | 69.45 | 85.83 | 4.78 | 21.38 | 73.1 | 103.3 | 3162 |
| r5 p8 | 18.1 | 13.86 | 76.72 | 91.74 | 4.78 | 21.90 | 71.0 | 101.0 | 3516 |
| r6 cur | 7.2 | 13.88 | 58.24 | 73.28 | 4.45 | 19.87 | 70.3 | 97.9 | 2590 |
| r6 p8 | 5.9 | 13.00 | 73.47 | 87.50 | 4.32 | 19.30 | 68.6 | 95.7 | 2824 |

## Findings
1. **No reproducible generation regression.** Generation (cold, includes recon-cache replay and cleaning) in the quietest pairs: r6 cur 13.88 vs p8 13.00 (+0.88); r5 cur 15.18 vs p8 13.86 (+1.32); r1 cur 14.27 vs p8 13.32 (+0.95). Across all six: cur 13.60-15.18 except one loaded outlier (31.68); p8 13.00-13.86 in quiet runs but 28.6-29.6 in three loaded runs (r3, r4 p8 hit load 63 and 33). Medians (all runs, load-contaminated) cur 14.08 vs p8 21.23, which is contamination, not a speedup. Restricted to the three quietest pairs (r1, r5, r6), cur is consistently about +0.9 to +1.3 s (about 7-10%) slower than p8 in generation. Three of three same-sign, small, n=3. This is consistent with the Phase 9 note of +0.58 to +1.67 s, but it is not reproducible against the 3-run alternating +0.036 s in the roadmap. **Inconclusive, leaning to a small real generation cost of roughly 1 s, below what this load allows to claim.**
2. **Cold CPU seconds (less load sensitive) are equal.** Quiet runs: cur 71.5, 70.5, 73.1, 70.3 vs p8 69.8, 82.7(loaded), 71.0, 68.6. Quiet-pair differences: +1.7 (r1), +2.1 (r5), +1.7 (r6), about +2.5%. Same order as the generation gap, so total cold work is about 1.5-2 s CPU higher in cur, not 10+ s.
3. **Warm** is equal when quiet: 4.32-4.78 s both arms, warmgen 0.95-1.03 s both arms. Cur warm at load 31 to 34 reached 8.8 to 10.2 s because of contention, with warm gen 1.3 to 2.7 s. Cache hits behaved the same (no reuse loss observed in warm results).
4. **Selection (choose)** quiet: cur 19.45, 21.38, 19.87 vs p8 20.46, 21.90, 19.30. Equal within about 1 s, no consistent sign. Loaded runs reach 34-36 s on both arms.
5. **Bake** dominates cold time (55-90 s quiet) and varies by 30% under load for both arms. It shows no consistent direction between arms.
6. **Memory.** Process RSS maximum 1.87-1.94 GiB (cur +0.01 to +0.07 GiB over p8, within measurement noise). cgroup peak 2.58-3.70 GB for cur, 2.78-3.68 GB for p8, no consistent sign (it includes page cache and varies with load). Phase 9 harness peaks of 2.43 GB (lateral) and 2.5 GB (incline) are the lower bound seen.
7. The earlier "+1.67 s / +1.15 s" differences are within the load-induced spread observed here: single-arm cold wall ranged 70 to 175 s with identical code. They cannot be called a regression, nor cleared.

## Concrete budget v2 must meet (against Phase 9 quiet-system references)
Measured with the same harness conditions: fresh workspace, 1 solver core, same retained inputs and solver budgets (80 trajectory evaluations, no lower deadlines), load below about 10, alternating, n >= 5, median and range reported.

| Metric | Lateral (71 f) | Incline (106 f, Phase 9 reference) |
|---|---|---|
| Cold total (gen + bake) | <= 73 s (best-case quiet cur/p8 73.3/87.5; Phase 9 doc 51.96-55.5 for matched quiet runs; budget = the lower of Phase 9 cold on the same session) | <= 94 s (Phase 9 A10-era 87.6-94.4) |
| Cold generation only | <= 13.0 s (p8 quiet min), target <= 11.3 s (roadmap fresh generation median) | <= 17.5 s |
| Warm replay | <= 4.5 s (generation hit <= 1.0 s) | <= 6.8 s (gen hit <= 1.5 s) |
| Selection | <= 19.5 s | <= 25 s (Phase 9 25.1-30.1) |
| CPU seconds, all steps | <= 96 s | <= 139 s |
| Process RSS peak | <= 1.95 GiB | <= 2.07 GiB (2,073,880 KB) |
| cgroup peak | <= 2.44 GB | <= 2.53 GB |

Rule: v2 must be no slower than the faster of Phase 8 and current legacy for each movement on cold, warm and peak memory, and no solver, deadline or validation weakening. The quiet-system floor, not the loaded medians in this document, is the reference. Lateral budget cold numbers should be re-baselined in a quiet window before enforcement because the best quiet cold wall observed here (73.3 s, load 7) differs from the Phase 9 figures (about 52 s cold) measured in a different session; both figures are listed so the stricter applies after re-baseline.

## Unmeasured / open
- No function-level (cProfile or py-spy) comparison was done. A generation-only cProfile script is prepared at `perf/prof.sh` but was not run, because of the no-timed-runs instruction. The top differing functions are therefore unknown.
- Incline was not run at all in this session; the incline budget comes from Phase 9 logs (`/var/tmp/arch9.ISXA1n3x/perf*.log`, `/var/tmp/motion9.Bs89STlE/first-perf.log`).
- The `cur` arm is a snapshot of an in-flux working tree. It differs from the earlier Phase 9 baseline at `/var/tmp/p9work/baseline`.
- The Phase 8 vs current comparison under CPU-quiet conditions has n = 3 usable pairs. GPU kernel time was not captured; `gpu.log` samples exist per run.
- Decisive next step when timing is permitted again: a quiet window (load < 5), 5+ alternating pairs of generation-only runs plus cProfile on one pair per arm.

## Phase 10 replay, 2026-12-21

This run supersedes the earlier contention-limited comparison for this pair only. The measurements (removed receipt file, git history `adb2b9236`) include wall and CPU seconds, peak process RSS in KiB, cgroup memory.peak in bytes and maximum sampled one-minute load. Five fresh workspaces per movement and arm, odd rounds current → Phase 8 → v2, even rounds reversed. Each cold run was immediately replayed warm. One solver core, BLAS and OpenMP threads set to one, 6 GiB scope, no swap, CUDA solver off. Load sampled every two seconds, maximum 5.18. Six additional cProfile runs are excluded from the table. The timing snapshot predates the review adapter and candidate-list score fix. Neither review-image capture nor a video reconstruction backend was run inside the v2 CLI.

Wall seconds are medians [range]. Selection is a separate legacy invocation including a generation hit. CPU is the median sum for cold, warm and, in legacy, recovery and selection. Peaks are maxima across those invocations.

| Movement | Arm | Cold | Warm | Selection | CPU | Peak RSS KiB | Peak cgroup bytes |
|---|---|---|---|---|---:|---:|---:|
| Incline | 96603f7ee | 93.65 [91.51–94.33] | 5.81 [5.80–5.88] | 26.27 [25.45–26.38] | 126.70 | 2115916 | 2649141248 |
| Incline | Current | 94.00 [91.51–96.73] | 5.98 [5.74–6.06] | 26.05 [25.58–27.92] | 127.41 | 2120292 | 2697183232 |
| Incline | v2 rejected | 67.66 [65.35–74.22] | 0.35 [0.34–0.35] | No winner | 67.98 | 959044 | 943140864 |
| Lateral | 96603f7ee | 56.48 [54.54–59.90] | 3.92 [3.75–4.24] | 17.29 [16.68–19.30] | 78.82 | 2020152 | 2429460480 |
| Lateral | Current | 55.99 [54.92–56.98] | 3.75 [3.72–3.81] | 17.15 [16.73–17.50] | 77.63 | 1964728 | 2422521856 |
| Lateral | v2 selected | 46.45 [44.45–48.78] | 0.41 [0.39–0.43] | Included | 46.86 | 657216 | 633237504 |

Lateral generation medians were 13.28 s for Phase 8 and 12.81 s for current. Within-round current minus Phase 8 differences were +0.091, −0.527, −0.121, +0.390 and +0.130 s. Median paired difference +0.091 s, cold total −0.08 s. The previous 0.9–1.3 s slowdown did not recur. Incline generation medians were 20.38 and 20.35 s, paired median +0.058 s.

Profiles measured legacy generation only. Phase 8/current cumulative seconds were 24.20/24.14 incline and 16.17/16.13 lateral. The trajectory routine took 11.62/11.59 and 7.61/7.59 s. Full v2 profiles spent 17.45/12.04 s in source and 49.83/34.32 s in Levenberg–Marquardt (incline/lateral), including 23.80/14.74 s constructing Jacobians. Both attempts repeat the initial basis stages. No solver budget was reduced.

**No performance parity claim.** Legacy starts from a reconstruction PKL and video evidence, then generates and bakes. V2 starts from raw joints plus retained camera and contact evidence. It skips legacy baking and lacks equivalent visual and physical output. Warm hits include a cached rejection. The performance rule above remains open.

An excluded pilot rewrote the selected-cut clock on warm replay. The current incline bake logged `[bake] checkpoint lookup key_changed; changed: settings:sourceFitInputIdentity`. Its source-1 preflight reported `selected_interval_source_phase_rejected` / `insufficient_source_pose_samples` (0 frames), full-input reported `source_foot_patch_clock_unmapped`, and selection stopped at `assert items`. In the measured series the harness bound the verified copy once on creation and retained its clock through warm replay and selection. Both legacy arms selected both winners in all five rounds.

The five-round table above predates the new technique and grounding seed. It describes the earlier solver path. Both current pair seeds skip LM after full validation. No matched speedup or performance parity has been established for the updated chain.
