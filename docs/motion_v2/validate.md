# Validation and selection (exercise_motion_v2/validate)

Imports only `contracts` and numpy. No fit/solver code, no legacy code (legacy is imported by tests only). All I/O is in `loader.py`.
Evidence from another stage is trusted only if `bound_to == Artifact.digest` (digest of candidate joints, fps, loop flag, joint names). Missing evidence yields a failed `evidence_supplied` check, so it can never accept.

## Inputs (all in contracts.py)
`Artifact` (joints, reference, topology, floor; `.digest`), `Measure(name, value, limit, owner)`, `DenseSamples` (candidate sampled by the production sampler + producer margin families), `Evidence(bound_to, measures, dense, terminal_gate)`, `SourceTargets(target, hold_weights, settling_basis)`. Validation imports none of physics/fit/render.

## The 26 physical gates (+ renderPayload)
| Status | Gates |
|---|---|
| Computed from the Artifact and its reference (9) | anatomy, fixedRig, jerk, jointShake, rootContinuity, sourceArticulation, sourceKneeEnvelope, relativeJointShake, bodyRotation |
| Computed from `SourceTargets` (3) | jointRange, rootTravel, settling |
| Judged from producer `Measure` (value <= limit; absent = `missing:<gate>` failure) | contacts, heightOnlyContacts, trajectoryFit, sourceFootPatchClock, sourceFootContactArticulation, equipment, bodySupport, supportAlignment, sourceSupportAuthority, sourceSupportTrajectory, motionDiscontinuity, groundTrajectory, playback, loopSeam, plus render's `renderPayload` |

`loopSeam` is required only for cyclic candidates: absent on a non-cyclic clip is skipped, absent on a cyclic clip is `missing:loopSeam` (fails). Because the Catmull-Rom loopSeam row is C1 by construction, it cannot carry the seam alone: the terminal decision also requires the positional seam numbers (`seam` = render.sampler.seam_metrics) and fails a cyclic clip without them (`missing:seam`).
A producer may declare a measured gate inapplicable with owner `not_applicable:<reason>`; it passes and the reason stays in the verdict.
Not independent: the measured gates (measuring needs rig/contact/material geometry owned by physics/render; validation owns the limit comparison, and the limit travels with the measure). trajectoryFit needs a source-projection contract. The terminal kinematic combining rules (angle step, bone stretch, distal step) approximate legacy definitions; `sourceArticulation` matches legacy exactly.

## Terminal decision (native)
`decision.terminal_decision(art, measures, dense, gaps, targets_in, seam, bound_to) -> Verdict` = binding + 9 artifact gates + 3 target gates + measured gates + dense families (offsets 0 and 0.5) + terminal kinematics (well-formed, elbow/knee angle step <= 25 deg, bone stretch .18/.06, distal step 3.0/.03) + seam endpoint (<= .15 of body height, cyclic only). Missing inputs fail by name.
`evidence.terminal_gate_from_checks(art, checks, seam)` re-shapes a verdict into the legacy terminal sections (passed, rejectionReasons, artifactClassGate, kinematics, supportGeometry, sourceSupportStationarity, loopBridge.playbackSeam, knownGaps). `evidence.legacy_terminal_checks` replays a recorded legacy gate as optional `parity:*` checks.

Seam policy: endpoint distance / body height > .15 fails (legacy severe threshold). A seam step above 2.5x the median in-clip step and .03 of body height appears as `loop_bridge_step:<joint>:...` in known gaps: legacy tolerates it on the retained lateral winner (ratio 2.68, 4.5% of body), so it stays visible, neither failing nor hidden. `loop_seam_step:<joint>` (wrap larger than any in-cycle step) is the per-joint companion; lateral wrist 63.55 mm. Legacy seamStepExcess is not a gate because legacy passes the retained winners with it above its proxy limit.

## Other policy
| Policy | Rule | Owner |
|---|---|---|
| binding | evidence `bound_to` equals `Artifact.digest` | evidence |
| acceptance | `acceptance.decide()`: concrete failure -> invalid; evidence gaps -> manual review; advisory/unapproved review cannot approve (ported 1:1) | acceptance |
| selection | .35 identity + .20 phase + .20 fidelity + .15 readability + .10 kinematic - min(.20, .05 x warnings) | select |

Thresholds live in `policy.py` with legacy source lines. Known gaps are never masked (loop seam lines above). The incline support gap (27/106) belongs to physics and is not reproduced here.

## Legacy classification
Replaced by v2: the 12 computed gates, dense family math, terminal kinematics and seam policy, acceptance policy, selector. Still essential in legacy: native material/shoe sampling, support geometry, equipment grips and the contact/support measuring behind the measured gates. `candidate_validation.py` (4.5k lines) is mostly source/phase preflight owned by the source stage.

## Fixtures and tests
`tests/fixtures/motion_v2/validate/` (552 KB) holds per-winner `*.npz` arrays and `*.json` (recorded fit report, trimmed legacy terminal gate, legacy selector components), the raw and cleaned 120-frame incline inputs and the legacy raw gate decision; `tests/motion_v2/validate_fixtures.py::build()` regenerates them by hand. `test_validate_diff.py` (49 tests with the boundary tests) covers: recomputed gates vs legacy booleans, sourceArticulation vs legacy recorded change, full native decision on both winners, six breakage classes, seam policy (missing numbers, far endpoint, lateral bridge step visible), loopSeam required only when cyclic, terminal record shape, optional legacy parity, raw/cleaned negative controls, selector scores and 13 acceptance cases vs legacy.

## Last agreement run (49 passed)
- Recomputed gates vs legacy booleans: every legacy boolean that maps to a recomputed gate agrees on both winners (anatomy, fixedRig, jerk, jointShake, rootContinuity, sourceArticulation); the full native decision also passes relativeJointShake, bodyRotation, sourceKneeEnvelope and the three target gates.
- sourceArticulation now uses the legacy articulation set (hip vs neck, knee, ankle, shoulder, elbow): 2.6198996 deg incline and 13.1911095 deg lateral, equal to legacy `maximumArticulationChangeDegrees` to 1e-9.
- Both winners accepted by the native decision with passing measures; lateral shows `loop_seam_step:left_wrist ... 63.55mm` and `loop_bridge_step`.
- Raw 120-frame input rejected on 120 frames, cleaned accepted; selector 0.9100096710549567 / 0.9779494784661645 exact; acceptance 13/13.
- Test stand-ins: dense samples are the stored joints repeated 16x; the fit target is the reference limbs placed on the candidate root track. Neither exercises the real sampler or the real fit target.

## Technique and source evidence

The target stage runs before fitting. With an explicit execution contract, the stored poses must satisfy independent mirror, torso alignment and level checks for the declared chains. A separate loop motion check measures the final output after all seed corrections. The per-winner movement report compares the fitted trajectory, prescribed target and observed cleaned source. It lists failed checks from the separate uncorrected-reference replay under `observedReferenceFailures`. These differences preclude claiming source parity. Unknown or absent policy must never become an instruction to mirror both sides. Inspect three-view playback as well as numerical checks.
