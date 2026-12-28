# Source analysis and reconstruction (exercise_motion_v2/source)

Scope: retained reconstruction (`raw/motion.raw.json`, GVHMR gravity world) -> cleaned `PoseTrack` + ranked repetition cycles.
Layering: `load.py` is the only I/O (edge); `edge.py` maps path -> result; `clean.py`, `cycle.py`, `build.analyze` are pure numpy/scipy.
Imports: `contracts` only. No legacy import outside tests.

## Pipeline and one owner per calculation
| Step | Owner | Legacy owner (reference) |
|---|---|---|
| validate + load (world frame, uniform dt, finite, increasing time) | `load.load_raw_clip` | `reconstruction_results`, `source_motion_cleanup` input checks |
| isolated joint outlier repair | `clean.repair_isolated_outliers` | `cleanup.repair_isolated_joint_position_outliers` |
| root x/z one-euro smoothing | `clean.smooth_root_xz` | `cleanup.smooth_root_translation` + `one_euro_filter_point` |
| socket centring, limb symmetry, span rigidity, spine cone, rigid bones | `clean.enforce_anatomy` | `fitting/recovery/anatomical_repair`, `fitting/anatomy/repair_residuals.enforce_rigid_bone_lengths` |
| repetition cycle proposals | `cycle.propose_cycles` | `source_validation/loop_cycles.rank_loop_cycles` (+ `loop_seam`, `repetition_phase`) |

## Essential algorithms and invariants
- World frame is gravity-aligned +y up (`coordinateSpace == "world"`; identity canonicalization for GVHMR). Anything else is rejected, never silently converted.
- Time: strictly increasing, uniform within 2% of 1/fps; clip-local time starts at 0; source frame ordinals/times kept as provenance in `RawClip`.
- Outlier: a root-relative step >= 8x the joint's median step AND >= 8% body height, exactly two consecutive jump steps (leaves and returns) -> midpoint of neighbours, confidence 0.5. Longer runs are left for validation.
- One-euro (min cutoff 0.6, beta 0.05, d-cutoff 1.0) on root only, x/z; the delta moves all joints rigidly, y untouched.
- Anatomy (order matters): socket centring -> limb symmetry -> span rigidity (x2) -> spine cone (13.5% off-axis, 55 deg fold, bone length exact) -> every bone to its temporal median length, left/right shared. Post-condition: bone lengths constant to 1e-9.
- Cycle: stop exclusive; seam joins `points[stop-1]` to `points[start]`. Gates: endpoint gap <= 0.08 leg lengths, single-repetition phase topology on the PCA phase track, support-joint seam <= 8x limit, tangent jump <= 2x limit, >=90% of widest excursion, <90% overlap with a better candidate. Score = seam ratio + 0.2 gap + 0.05 velocity mismatch + 0.25 whole-body reversal + length bias.
- Failure cases: held pose (no excursion) -> no cycle; non-finite -> no cycle; non-world/non-uniform -> `SourceError`.

## Acceptance tests (tests/motion_v2/test_source_parity.py)
Same-input differentials against legacy (max |delta| < 1e-9 m on both retained clips): anatomy chain, root smoothing, outlier repair (injected spike). Cycle ranker on the legacy-cleaned points returns identical intervals ((16,120) incline, (22,55) lateral; scores within 0.1). Invariants: constant bones, +y up, increasing time. Loader rejection tests. End-to-end distance to legacy cleaned output is *bounded and reported*, not claimed equal.

## Source-2D-guided refinement (added)
Legacy final output = cleanup -> `structural_refinement` -> `chain_depth_correction` -> anatomy. On both fixed clips structural refinement ends in `structuralRollback` to its source-guided baseline, so the part that matters is one solve: `_align_body_to_source_pose` -> `fit_pose_and_temporal_trajectories`. v2 ports it as `articulation.py` (pure, 237 lines): per-frame bone rotations (lengths exact), pose residual toward inverse-projected 2D targets (camera x/y only, 5% depth prior), rotation prior, hinge limits on root-relative speed/acceleration/jerk, rigid core distances, image direction of angle-chain segments; sparse trf/lsmr, 80 evaluations, no wall-clock timeout (deterministic by budget; budget is not lowered).
Inputs are explicit: `Camera` (registered rotation, similarity transform, bilateral swap) and `Pose2D` (detector joints, x in image heights), loaded at the edge from the retained `sourcePoseRegistration` (`evidence.py`). `projection.recentered` re-fits only the constant image translation from proximal joints (legacy `_recenter_constant_image_offset`). Post-fit `head.keep_head_plausible` ports the head-pose step (30 deg cone around the upper spine, 180 deg/s). A head with a wrist held at it on every frame is instead bounded to 50 deg from its rest posture (SMPL neck->head leans 50 deg forward of spine3->neck), so the correction cannot carry it away from the hand. Chain-depth correction is not ported: it needs distal error > 0.15 body span and the fixed pair does not exercise it (legacy report absent; residual error sub-3 mm confirms).
Not ported (sub-mm on the pair): legacy core/limb temporal smoothing, final articulation envelope, distal foot heading.

## Observed contact and phase
- `contact.contact_masks(spans, names, T)` turns source-evidence spans (ratio of clip extent, frame = round(ratio*(T-1)), inclusive) into `PoseTrack.observed_contact` (joint -> (T,) bool). Spans come from the retained `sourceFootSupportEvidence.contacts` (the pixel-level foot-patch detection in `foot_contact_observation.py` is NOT re-implemented; it needs the source video). Incline: left_foot 120/120, right_foot 60/120 (legacy intervals 26-30 and 34-88). `slice_track` cuts masks with the cycle.
- `phase.source_phase_signal`: vertical excursion (metres) of the data-driven dominant 2D joints (>=80% of the largest range relative to the hips); optional input of `propose_cycles(phase=...)`, used as the only excursion feature and phase track, as in legacy.
- `analyze(..., input_is_one_repetition=True)` is an explicit upstream-authority flag (verified source cut); the whole clip becomes cycle 0 with its measured seam score and no gap gate. The ranker never infers it.

## Measured parity (retained incline LUxWvGRpwrk 120-frame raw, lateral c_54BtU2Cic 71 frames)
| Comparison | median | max |
|---|---|---|
| v2 final vs legacy final cleaned, lateral (24 x 71) | 0.73 mm | 12.5 mm |
| v2 final vs legacy final cleaned, incline (24 x 120) | 0.52 mm | 3.4 mm |
| before refinement (cleanup + anatomy only), lateral / incline | 11.1 / 32.3 mm | 82.6 / 103.1 mm |
| each ported cleanup stage vs legacy stage, identical input | <1e-9 | <1e-9 |
| guided fit initial objective vs legacy report, lateral / incline | 3017.06 vs 3017.06 | 8912.7 vs 8911.0 |
| guided fit final objective (80 evals), lateral / incline | 1045.5 vs 1052.6 | 2074.1 vs 2115.8 |
Remaining lateral max (12.5 mm) is the head (legacy temporal polish / rate-limit path) and distal smoothing not ported.
Cycles: lateral whole-clip authority -> (0,71) = legacy. Incline ranker -> (16,120) first; (14,120) (legacy) is a valid candidate with score 9.76 vs 7.0 and is removed as a near-duplicate (>=90% overlap). Same stop, start differs by 2 frames; legacy ranked on its post-fit baked trajectory. On legacy-cleaned input the ranker returns the legacy intervals exactly.
Runtime (CPU, 80-evaluation fit dominates): ~22-26 s per clip for the full path; legacy reported 6.1 s fit for lateral. Performance work (jacobian grouping, warm start) is open and belongs to the perf owner; cleanup-only path remains 0.13-0.18 s.

## Legacy line classification (lines in the studied owner files)
| Legacy file(s) | Lines | Class | Evidence |
|---|---|---|---|
| cleanup.py outlier/one-euro/anatomy-adjacent helpers (~110 + ~95) | ~205 | replaceable | same-input diff < 1e-9 |
| fitting/recovery/anatomical_repair: enforce_* (~290) + repair_residuals.enforce_rigid_bone_lengths (~47) | ~337 | replaceable (the five enforce_* only; `repair_rig_anatomy` 354 lines is fit-owned, not covered) | same-input diff < 1e-9 |
| loop_cycles.rank_loop_cycles core | ~250 | replaceable on cleaned input, intervals identical | test_cycle_ranking |
| cleanup.py rest (kneeling, quadruped, support locks, contact states, ground) | ~1900 | not exercised by the fixed pair (supportMode upright/horizontal, `applied:false`); belongs to physics owner | cleaned metadata |
| structural_refinement, chain_depth_correction (360), source_motion_cleanup (1853), spinepose correction (1056), video_world_alignment (1433) | ~4700 | essential but unported (source-2D-guided; videoWorldAlignment `applied:false` for GVHMR) | head/arm deltas above |
| gvhmr_runner, reconstruction_runner, convert, unidepth, yolo stabilize, prepare | ~3000 | essential, GPU/model I/O; out of scope for retained-input path | |
| source_validation/* (segment_detection 4557, source_metrics 4173, body_support_observation 3647, foot_contact 2411, kinematic_cut 2100, ...) | ~35,000 | mixed: video/VLM source evidence and validation owned by `validate`/discovery; kinematic_cut/segment_detection selection not yet studied for replacement | |
| discovery/* (vision, prefilter, queries) | ~9,500 | out of scope (discovery excluded by Phase 10 brief) | |
No savings are claimed beyond the first three rows, and only after the parent counts imports; nothing legacy is deleted.

## Size and complexity (v2 source, non-test)
1,153 lines in 14 files; 178 branch points total; longest function 28 lines; highest cyclomatic 19 (`load_raw_clip`, flat validation), next 10. Functions are pure except the edge modules (`load.py`, `evidence.py`, `edge.py`). Imports: contracts, numpy, scipy only; `tests/motion_v2/test_boundaries.py` passes.

## Remaining legacy dependence / risks
- Pixel-level foot-contact detection and the 2D pose/camera registration themselves come from retained legacy evidence (`sourcePoseRegistration`, baked `sourceFootSupportEvidence`); v2 consumes them, it does not produce them from video.
- Guided fit costs ~20 s per clip in v2 (80 evaluations, finite-difference Jacobian). Needs a performance pass (analytic/structured Jacobian) without lowering the budget.
- Incline cycle start (16 vs 14) differs from legacy; a post-fit re-ranking would be needed to match exactly.
- Chain-depth correction, temporal smoothing and distal foot heading are unported; not exercised or sub-mm on the fixed pair, unverified elsewhere.
- Support/ground/contact cleanup (kneeling, quadruped, native foot plane) is intentionally absent (physics owner).

## Detector registration and foot evidence, 2026-12-22

Three opt-in manifests in `tests/fixtures/motion_v2/pair` separate the input changes. `clips.json` retains the comparator. `native.json` uses each selected segment’s `exact_source_pose_reference.json` detector records and `selected_segment.source_frame_clock.json` parent mapping, reduced to the fields in `raw/observations.json`. Rotation comes from raw GVHMR. Fit one fixed scale and framing on proximal observations before cleanup. Check parent identity, selected video identity, exposure coverage, times and ordinal correspondence. The detector clock digest binds the detector records to one another. It is not the file hash of the parent mapping.

The lateral support input comes from the labeled visual body-support observation. Require stationary, continuous ground contact and corroborating ankle motion. This establishes contact presence only. It cannot determine heel pitch. Incline keeps baked spans in this comparison. Both outputs matched the retained run byte for byte. A vectorized alternate reduction perturbed camera parameters by at most 4.45e-16, produced 38 lifted incline frames and removed the lateral source failure. Reject that apparent improvement. The reference reduction order restored the original outputs. Refinement sensitivity remains open.

`exposures.json` additionally replaces the baked incline input with sparse stationary anchor observations from `exact_source_phase_validation.json` under `metrics.sourceFootSupportEvidence.footPatchEvidence.feet.*.rayObservations`. These are still upstream classifications. V2 maps them to parent ordinals, preserving unknown samples. The repeated incline exposure makes the original ratios unsuitable. Right foot contact now covers raw indices 41–45 and 49–102 inclusive versus retained 40–44 and 48–102. This is 59 versus 60 samples. Never transfer the earlier fit receipt to this variant without checking support and playback.

The later integrated replay verified downstream behavior with the original upstream records. Incline right-foot observations map to window keys 27–31 and 35–88. Both fitted shoes are geometrically planted throughout the mirrored projection. The fit did not change. Lateral upstream anchors covered both feet through all 71 frames. See the latest roadmap entry for separate observed-source and technique comparisons.
