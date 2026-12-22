# Phase 10 takeover prompt

Paste everything below the line into the next model. Run `bash scripts/handoff_motion_phase10.sh` first for live evidence.

---

You are taking over Phase 10 of the exercise motion generator in this checkout (`MyWorkoutAssistant`). Another model wrote most of it with parallel subagents. Verify everything against the working tree. Nothing below is proof until you have rerun it. The user writes in Italian and English. Answer in the language of their last message.

## Goal and constraints from the user
- `exercise_motion_v2/` is an opt-in rewrite of the legacy `exercise_motion_pkg/` pipeline (300k lines). Legacy stays the executable reference and fallback. Keep v2 opt-in until parity, performance and migration safety are proven.
- The aim is as few lines as possible, but the real goal is **maintainability, low complexity and clean architecture**. No golfing, cosmetic compression or thin wrappers. Targets of roughly 60,000-100,000 lines and functions under 300 lines are design goals, not claims.
- Count honestly. v2 lines plus any legacy code v2 depends on are charged to v2. Claim savings only for legacy code a differential test proves replaceable. Report total checkout growth separately. Today the claim is **0 replaced legacy lines**.
- Never weaken validation, lower solver budgets (fit evaluation budget stays 480 per stage, 360 s fit budget with a 180 s finalization reserve), hardcode exercises, relax a gate limit to pass, or hide known gaps.
- Authorizations: the user asked to commit all changes and prepare this handoff. That commit exists locally as `8196c5770` (Phase 10 start, includes the former uncommitted Phase 9 legacy edits and `AGENTS.md`). Later changes are uncommitted unless `git status` says otherwise; commit new work only when the user asks. **Do not push or publish.** No destructive changes or deletions of existing files. Ask before anything outward-facing.
- Follow `AGENTS.md` (read it). Use `.venv-linux/bin/python`. Serialize GPU work and all timed runs. Timed runs need a quiet machine (load average under 10, ideally under 5); background agents polluted earlier timings.

## Fixed pair
Incline press LUxWvGRpwrk source-1 (106 frames) and lateral raise c_54BtU2Cic window 2 full-input (71 frames). Fixtures: `tests/fixtures/motion_v2/pair/` (`clips.json`, raw, cleaned, wear payloads, about 38 MB) and `tests/fixtures/motion_v2/validate/`. Keep the incline support gap (pads lifted on 27/106 frames, max gaps 8.31/5.86 mm) and the lateral wrist seam (63.55 mm) visible. Never mask them.

## What exists (verify with `scripts/count_motion_v2.py`)
About 5,400-5,600 Python lines plus about 570 JS lines, 469+ functions, nothing over 300 lines. Read `docs/motion_v2/README.md` and the per-area specs `source.md fit.md physics.md render.md validate.md orchestrate.md discovery.md reconstruct.md publish.md perf.md`.

| Package | State |
|---|---|
| `contracts.py`, `stages.py` | Canonical data types (PoseTrack with `observed_contact`, FitResult, Contact, Check/Verdict, Candidate, Artifact, Measure, DenseSamples, Evidence, SourceTargets, SupportPlan) and the content-addressed stage cache. Parent-owned. |
| `source/` | Load, cleanup, 2D-guided refinement, cycle ranking, observed contact. Median 0.73 mm (lateral) and 0.52 mm (incline) from legacy cleaned output. Incline cycle start 16 vs legacy 14. Path costs 22-26 s per clip. |
| `fit/` | Analytic-Jacobian Levenberg-Marquardt, rig, structure terms (legacy hinge envelope and span tolerances), settling term, deadline, support input, four gates (all pass on both retained inputs vs source targets). CPU is load-sensitive: quiet best 10.0 s lateral / 11.9 s incline (221/178 evaluations), up to 15-20 s under load; legacy fit wall 20.0 / 9.65 s on a different workload (legacy skips trajectory solve). `projected_trajectory_fit.py` limits not read. |
| `physics/` | Pads, torso shell, ground contact with native foot geometry, support plan, eight gates, dense margins. Floor gates pass in a smoke run (0.47-1.61 mm vs 2 mm). Display shell, calibration producers and the heel-pitch solver are unported. |
| `validate/` | Native terminal decision, seam policy, six recomputed gates, selector exact (0.91001 / 0.97795), `sourceArticulation` equals legacy to 1e-9. Fourteen measured gates are only limit comparisons. Rules and seam policy are tuned to the two winners. |
| `render/` | Payload exporter matches legacy fields. Modular Three.js viewer (about 490 JS lines) was **never rendered**. The 1,695-image gate is neither run nor passed. The legacy renderer (about 9.2k lines) is not replaced. |
| `orchestrate/` | Stage factory wiring every stage, emitters for legacy files, resume, CLI `python -m exercise_motion_v2.orchestrate run`. **Never run end to end.** Fit target is the source-cleaned joints (a stand-in). |
| `discovery/`, `reconstruct/`, `publish/` | Written, edges (yt-dlp, ffmpeg, GVHMR, SpinePose) never run. About 90% of legacy discovery/review is unported. |

## Known problems and risks
1. The chain has never run. Expect integration failures. Acceptance requires all required gates. Possible failures: `sourceFootPatchClock`, `equipment`, and fit gates judged on the stand-in target.
2. Lateral raise slowdown vs Phase 8 (`96603f7ee`) is unresolved. Three quiet generation pairs showed +0.9 to +1.3 s (7-10%), but load contaminated most runs. Budgets for v2 are in `docs/motion_v2/perf.md`.
3. Fit speed vs legacy is not like for like: legacy fit time on this pair is mostly support initialization (5.56/11.41 s), not trajectory solving.
4. Legacy retained evidence (`/var/tmp/motion7.ozIDzT6p`, `motion8.ASqgRcSq`, `motion9.Bs89STlE`, `arch9.ISXA1n3x`) can disappear on reboot. Several tests still read `/var/tmp` and skip if absent. The Phase 9 snapshot no longer matches the tree.
5. `tests/test_exercise_motion_pkg.py` and the legacy suite have baseline failures. Phase 9 reproduced 48 on the untouched baseline. Keep legacy failures separate from v2 failures.

## Do next, in order
1. `git status`, read the handoff script output, and finish or check any unfinished fit work. Run `pytest tests/motion_v2 -q`. Fix stale tests honestly.
2. Phase 10 start is committed locally (`8196c5770`, not pushed). Check `git status` for anything newer. Do not push.
3. Run the chain once per clip, CPU only, sequentially: `python -m exercise_motion_v2.orchestrate run --clips-json tests/fixtures/motion_v2/pair/clips.json --cache-dir <dir> --out-dir <dir>`. Record every failure verbatim. Compare winners, scores, frames, gates and emitted files with legacy.
4. Fix owners' root causes, not gates. Use parallel subagents with exclusive directories, serialize shared writes (`contracts.py`) and timed or GPU runs.
5. Matched cold and warm timing against Phase 8 and current legacy, n of at least 5 alternating, one cProfile pair per arm, in a quiet window. Peak RSS and cgroup memory included.
6. Render the v2 viewer, then compare front, side and top playback through all phases and wrap against the 1,695 Phase 9 images (legacy `images.json`). If v2 will not match the shaded legacy look, ask the user whether to reuse the legacy Three.js scene or redefine the gate. Do not redefine it silently.
7. Update `docs/exercise_motion_roadmap.md` (add a Phase 10 section with measured results only), regenerate `scripts/handoff_motion_phase10.sh` evidence, and report remaining legacy dependencies, unported behavior and risks honestly.

## Latest checkpoint, 2026-12-22

Local commit `3e37b163c` is the baseline. The next integrated batch is in the working tree. Read the last Phase 10 roadmap entry and the direct inputs section of orchestrate.md before the historical instructions above. Batch implementation first and reuse geometry and matching captures. Do not repeatedly run slow suites or fits.

Receipts are in `/var/tmp/v2-batch.ZgjZgRW7`. The two original observation manifests are direct.json and approved.json. Pair results are cold.json and warm.json. Contract-bound packages are in bound-incline and bound-dumbbell. Review pages are under review/incline and review/lateral. The portable exposure fixture uses the same masks. Both techniques passed 65 checks and the observed comparisons now fail five incline checks and zero lateral. Never hide the remaining pad lift, wrist steps or unmeasured ranking components.

Next address coupled pad placement and general support policy without increasing compression or freezing valid motion. More vertical drop alone failed that tradeoff. Camera and raw SMPL reconstruction are verified on retained outputs. Live model inference and broader migration remain open. Keep v2 opt-in and legacy available.
