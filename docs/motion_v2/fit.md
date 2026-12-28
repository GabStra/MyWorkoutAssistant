# Fit stage (exercise_motion_v2/fit)

Input `PoseTrack` (+ optional `Contact`s, default from `PoseTrack.observed_contact`); output `FitResult`.
Imports: `contracts`, numpy, scipy only.

## Evidence: where legacy fit time goes (retained Phase 9 winners, `/var/tmp/arch9.ISXA1n3x/A6/{incline,lateral}.winner.json`)
| | incline (106 f) | lateral (71 f) |
|---|---|---|
| `controlledMotionFit.elapsedSeconds` (wall) | 9.65 s | 20.02 s |
| support initialization (closed-chain legs, foot geometry) | 5.56 s | 11.41 s |
| initial validation | 3.08 s | 2.23 s |
| remainder (anatomical init, bookkeeping) | ~1.0 s | ~6.4 s |
| trajectory solver evaluations reported | **0** (`skippedSoftSolve: dense_ground_trajectory`) | **0** (same) |
| reach-conditioning evaluations inside support init | 1 | 50 |

For the fixed pair legacy's soft trajectory solve never runs: the admitted dense ground trajectory is kept. So legacy "fit"
time is mostly support initialization (physics-owned: foot geometry/closed-chain legs) plus validation, NOT a trajectory
optimization. v2 `fit` therefore does strictly more optimization than legacy does for this pair, and the two times are not
like for like. Caveat: derived from retained reports, not a line-coverage run.

## Essential (kept in v2)
- Rigid bone lengths (median per bone, left/right averaged): `rig.py`. Fixed-rig invariant.
- Observation term (confidence weighted), temporal smoothness (second difference), contact hinges + in-span hold.
- Low-dimensional cosine temporal basis per parameter column, coarse->fine stages with warm start.
- Analytic Jacobian (`rig.joint_jacobian` chain rule through normalised offsets, then the basis) feeding a
  Levenberg-Marquardt on the normal equations (`lm.py`). Verified against central differences (max abs error 1.4e-7).
- Budget semantics unchanged: `budget` caps residual evaluations per stage (initial evaluation and rejected trial steps
  count, as scipy `max_nfev`), default 480 = legacy `evaluationBudget`, never divided; `FitResult.evaluations` = sum.
  Tolerances ftol 1e-4 / xtol 1e-6 as in legacy `coupled_symmetric_basis`.
- Canonical mirroring: `canonical.mirror_blend`, a separate optional post step (`mirror_strength`, default 0 keeps
  asymmetry). Floor clearance: pass `surfaces={"floor": clearance_m}`; the contact hinge then holds contact joints at or
  above that height (legacy foot offsets +10 mm incline / +4.5 mm lateral come from physics foot geometry and must be
  supplied by physics as the surface height or `Contact` list, not hardcoded here).

## Structure terms, deadline, support input, gates (added)
- `objective.py`: bend (anatomical flexion limit on knee/elbow hinges, 150 deg, hyperextension unconstrained),
  span stability (hips/shoulders may drift to 0.8 x 12% of the source median before a hinge acts; legacy tolerances
  0.03/0.04 m), sagittal torso (off by default; source hip-axis normal). All analytic Jacobians, verified against
  central differences (max abs error 7e-7 with every term active). Trial steps evaluate residual only; the Jacobian is built on
  accepted steps (lazy `Kinematics.jac`).
- `deadline.py`: `Deadline.start(seconds, reserve_s=180)`; the fit may use `seconds - reserve_s` wall clock, checked before
  every trial and every stage; the budget is never lowered, an expired deadline returns the best finite stage (at worst
  the projected observation). Clock injected.
- `support.py`: `Support(contacts, surfaces, clearance)` plain input from physics; clearance is per contact joint.
- `gates.py`: `fit_gate_measures(pose, fit, target) -> Measure(owner='fit')` for trajectoryFit (limit 2.5% body scale; anchored =
  worst of root-displacement and free-joint relative RMS, else absolute RMS), rootTravel (shortfall below 90% of
  target travel, tol 1 mm, waived under 5% body scale), settling (weighted settling speed <= max(1.1 x source, 3e-3), hold
  weights ported from `controlled_target`), motionDiscontinuity (count of velocity discontinuities, absolute and
  introduced-vs-source, limit 0). Checked on the retained pair with legacy joints: trajectoryFit limit equals legacy
  (0.01953), settling limit within ~25% of legacy (legacy uses its internal temporal reference, not the source),
  discontinuity 0 as in legacy; trajectoryFit/rootTravel values do not reproduce legacy's recorded RMS because legacy's
  pinned mask and placement-gauge target are not available in the contracts.

## Legacy values now used (sources)
- Hinge envelope: bend angle within [source min - tol, source max + tol], tol knee 10 deg / elbow 15 deg
  (`fitting/anatomy/anatomy_constraints.py` `ARTICULATIONS`; `articulation_bounds.source_hinge_angle_bounds`). Replaces the generic 150 deg cap.
- Span: tolerance `max(0.03 m, 0.12 x source median)`, activation 0.8 (`SPAN_TOLERANCE_METERS/RATIO`, `SPAN_FIT_ACTIVATION_FRACTION`).
- Settling rows: weight 50 x diff(body-relative) x hold x fps / (limit x sqrt(3 sum hold)), limit `max(1.1 x source, 0.003)`
  (`controlled_motion.settling_rows`, `settling_limit`). Body-frame/holds/speed math lives once in `fit/body.py`.

## Settling root cause
v2 had no settling objective, so the fit smoothed quiet source holds into slow drift: gate 0.0221 vs 0.0137 (lateral) and
0.0098 vs 0.0091 (incline). Adding the legacy settling rows (source body frame, active rows only) gives 0.0112 / 0.0047
with the fit still 1.3-1.5 mm RMS from source and every other gate unchanged.

## CPU regression diagnosis
The 10.3 -> 22.0 s (lateral) and 13.3 -> 15.4 s (incline) rises were machine load (CPU time varies 2x under contention
on this host); the same code measured 8.8 s / 7.5 s unloaded before the settling term. Residual-only trials + lazy
Jacobian are in place. Remaining cost is JtJ + Jacobian assembly per accepted step.

## Not yet ported (honest gaps; legacy remains the reference)
Support initialization (closed-chain legs, foot geometry: belongs to physics), hyperextension and twist limits, GPU probes, progressive repair
passes, checkpoint/resume. Legacy modules in `fitting/optimization` (36k lines) and `recovery` are NOT yet shown
replaceable: only the generic solve above has a v2 equivalent.

## Symmetry and recovery
`Weights.sigma_mirror` (default 0 = off) adds a soft left/right bone-elevation tie for mirrored canonical rigs;
off by default so real asymmetry is preserved. Recovery: stages never worsen the objective (a worse or non-finite
stage keeps the last good params); if no stage is finite the fit raises instead of returning unverified joints.
Inputs: `PoseTrack.observed_contact` (default contacts via `contacts_from_observed`) or explicit `Contact`s from physics.

## Failure cases
Fewer than 3 frames (smoothness skipped, basis capped by frame count); unknown joint names (`ValueError` in
`parents_for`); contact surface not in `surfaces` (KeyError, explicit); a joint at zero offset (norm floored at 1e-9).

## Acceptance tests (`tests/motion_v2/test_fit_*.py`)
rigid bones preserved; denoising vs ground truth; budget cap/reporting; contact hinge; observed-contact runs;
retained pair differential (v2-to-source distance within 2x legacy + 5 mm).

## Solver finding
Sparse Jacobian (`jac_sparsity`, lsmr) on the cosine basis stalled (cost unchanged after 111 evaluations, 60 ms per
evaluation): each coefficient touches every frame, so there is no useful sparsity. Finite-difference dense exact trust
region worked but cost ~3k residual evaluations per step (70.7 s incline / 58.0 s lateral CPU). Analytic Jacobian + LM:
19.5 / 20.5 s, then 13.3 / 10.3 s after computing the normal equations only on accepted steps (single-thread CPU,
same objective 43.6 / 26.3 and same joints). Remaining cost: dense Jacobian assembly per trial step (rejected steps
also build it); next lever is residual-only trial evaluation.

## Phase 10 integrated replay

The previous source-frame linearization understated lateral settling. On the second evidence-wired attempt the fixed reference basis gave 0.002211 m/s while the fitted basis gave 0.011523 m/s against 0.007662 m/s. The objective now differentiates the fitted torso basis, with a rotation-invariance regression and numerical Jacobian check. Observed floor contacts target zero gap, preserving per-frame source ankle and foot offsets above the sole. The ankle is constrained vertically only. A 29.08 mm reconstruction error had previously become the allowed gap. The source remains a stand-in for a placement-corrected target. Floor, support alignment and discontinuity failures on incline remain open.

## Technique initialization update

The default path now forms a pre-fit target using the declared execution policy. The independent source track remains in the cleaned export. Source and target have separate measurements in each winner's movement record. The original source-relative failures remain listed even when a prescribed correction passes against the technique target. Unconstrained arms, legs and torso receive no mirror instruction.

The bilateral projection averages corresponding reflected bone directions and preserves lengths. A sagittal trunk levels the bilateral axis and centers the spine. A stationary bilateral stance corrects common horizontal drift only with continuous contact evidence. The seed then uses fixed pad placement, shoe pitch and leg closure. Only isolated endpoint arm failures trigger a tapered rotational correction. Source-defined holds are settled before final projection and grounding. Every seed goes through all gates. A rejected seed leaves the 480-evaluation stages and the 360 s budget with 180 s reserve intact.

Differential tests cover the legacy bilateral reference on the retained skeleton and loop motion rows at three rates. Independent negative controls exercise unilateral and alternating arms, a moving root and missing foot observations. These tests do not establish end-to-end coverage of other exercises. The basis solver still lacks the complete constrained legacy fallback for a rejected technique seed.

## Imposed rules that rewrite the movement
Mirrored limbs, a sagittal trunk and a planted stance (`canonical.technique_target`), and the simulation's mirrored arm plane and level bar (`simulate.retargeted`), are measured against what they were applied to (`motion_change`): elbow and knee range ends, wrist and ankle travel, trunk direction. Past its limits a rule is dropped and recorded (`sourceRepairs` kind `constraint_dropped`, later checks follow the reduced policy; physics metrics `constraints`). A bar constraint is dropped only when that brings the arms back within the limits.
