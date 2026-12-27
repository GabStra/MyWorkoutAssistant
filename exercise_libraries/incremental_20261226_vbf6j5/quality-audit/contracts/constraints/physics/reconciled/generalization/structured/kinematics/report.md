# Kinematic constraints

Seven scopes, 1064 distinct excluded names. 757 enumerated options, 356 offered, 43 model selections, 43 validated plans, 31 reconstructed descriptions, 11 inventory drafts and 3 downstream audits.

Both REVIEW and REJECT withhold a description. PASS still requires fidelity, equipment, duplicate and planning checks. The two columns use identical first readings. Quality and novelty were assessed separately by model reviewers blinded to outcomes.

| Description | Novel | Blind assessment | Shared frame | With kinematic checks | Independent reason |
|---|---|---|---|---|---|
| Hanging Straight-Arm Pulldown | False | problem | REJECT | REJECT | Pulling the shoulders down in a straight hang cues scapular depression. The planned sagittal shoulder extension lacks an arm-to-torso sweep. |
| Kneeling Nordic Hamstring Curl | False | problem | REVIEW | REVIEW | The knees extend during the Nordic descent. Flexion raises the torso on return. |
| Kneeling Ab Wheel Hold | False | valid | REJECT | REJECT | The forward wheel supports both hands during a stationary kneeling anti-extension hold. |
| Ring-Suspended Plank | False | valid | PASS | PASS | Linked rings suspend the feet while the hands stay on the floor for a static plank. |
| Standing Ab Wheel Hold | True | problem | REJECT | REJECT | Standing upright with the wheel held in front leaves it unsupported in the air. It cannot provide the planned rolling hand support. |
| Barbell Back Squat | False | valid | REJECT | REJECT | The shoulders carry the bar as the hips and knees extend to raise it clear of the rack. |
| Barbell Back Lunge | False | verify | REJECT | REJECT | Back lunge usually means a backward step. The cue steps forward and finishes staggered, possibly intending a back-loaded split squat. |
| Barbell Standing Calf Raise | False | valid | REJECT | REJECT | Bilateral plantarflexion lifts the shoulder-supported bar while the hands steady it. |
| Barbell Kneeling Shoulder Press | False | valid | PASS | PASS | Both hands press one bar overhead with forward elbows and a braced kneeling torso. |
| Dumbbell Supine Scapular Protraction | True | verify | REVIEW | REVIEW | The floor reach primarily trains serratus anterior. Confirm whether chest includes serratus in this target scheme. |
| Dumbbell Incline Supine Scapular Protraction | True | verify | REVIEW | REVIEW | The incline reach primarily trains serratus anterior. Confirm chest grouping and whether horizontal axis allows the inclined trunk axis. |
| Dumbbell Flat Supine Scapular Protraction | False | verify | REVIEW | REVIEW | The flat bench reach primarily trains serratus anterior. Confirm whether chest includes serratus in this target scheme. |
| Dumbbell Prone Incline Shoulder Abduction | False | valid | PASS | PASS | The incline bench supports a conventional prone reverse fly with one dumbbell per hand and horizontal shoulder abduction. |
| Dumbbell Seated Shoulder Abduction | False | valid | PASS | PASS | Seated lateral raises with two dumbbells match frontal shoulder abduction and a braced torso. |
| Dumbbell Prone Flat Shoulder Abduction | False | valid | PASS | PASS | Prone reverse fly raises both dumbbells through horizontal shoulder abduction on the flat bench. |
| Weight Vest Hanging Straight-Arm Raise | False | problem | REJECT | REJECT | Both hands are fixed overhead. Shoulder extension must lift the torso toward the bar, but the cue moves the hands forward to shoulder height. |
| Weight Vest Hanging Knee Hold | True | valid | PASS | PASS | Holding the knees high during a two-hand hang requires abdominal bracing. |
| Weight Vest Hanging Heel Hold | True | valid | PASS | PASS | The hamstrings can hold the bent knees against lower-leg weight. The vest loads the hang. |
| Weight Vest Nordic Hamstring Curl | False | valid | REVIEW | REVIEW | Restrained ankles allow eccentric knee extension and an upward knee-flexion return. |
| Weight Vest Kneeling Ab Wheel Hold | True | valid | PASS | PASS | The rollout establishes the extended position for the braced trunk hold. |
| Weight Vest Squat | False | valid | PASS | PASS | Bilateral hip and knee extension raise the vested torso from a squat. |
| Weight Vest Romanian Deadlift | False | valid | PASS | PASS | The torso-mounted load resists hip extension out of the hinge. |
| Weight Vest Standing Calf Raise | False | valid | REVIEW | REVIEW | Bilateral plantarflexion lifts the body and vest onto the forefeet. |
| Weight Vest Hanging Knee Hold | True | valid | PASS | PASS | Raising and lowering the knees frame the braced hip-flexion hold on rings. |
| Weight Vest Hanging Hamstring Hold | True | valid | PASS | PASS | The hamstrings hold the heels up against gravity while the rings support the hang. |
| Weighted Vest Ring Plank | False | valid | PASS | PASS | The rings support the feet while the floor supports the upper body in a braced plank. |
| Cable Single-Arm Split Squat | True | valid | REJECT | PASS | A single low cable behind the split stance resists the front-leg drive upward. |
| Cable Single-Leg Romanian Deadlift | False | valid | REJECT | REVIEW | The contralateral low cable pulls forward and down, resisting single-leg hip extension. |
| Cable Seated Overhead Rope Triceps Extension | True | valid | REJECT | REJECT | A low pulley behind the seated lifter resists overhead elbow extension with both rope ends. |
| Cable Incline Rope Chest Press | False | verify | REVIEW | REVIEW | Check whether one rope can clear the incline backrest and torso and still reach both hands through the full forward press. |
| Spin Bike Standing Pedaling | False | valid | REJECT | REJECT | Alternating pedal strokes match the standing cycle with the hands used only for balance. |

## Selection

- problem — 4 descriptions, 1 novel. 0 passed initially and 0 passed with rechecking.
- valid — 22 descriptions, 7 novel. 13 passed initially and 14 passed with rechecking.
- verify — 5 descriptions, 2 novel. 0 passed initially and 0 passed with rechecking.

## Generation stages

| Scope | Options | Selections | Validated | Reconstructed | Passed reconstruction | Rendered |
|---|---:|---:|---:|---:|---:|---:|
| exercises that require at least one listed accessory and use no primary weight-loaded equipment; equipmentId must be null and requiredAccessoryEquipmentIds must be non-empty. Do not include exercises that can be performed without any supplied equipment or accessory | 40 | 6 | 6 | 5 | 1 | 1 |
| exercises whose primary equipment is Barbell | 46 | 4 | 4 | 4 | 1 | 1 |
| exercises whose primary equipment is Dumbbell Pair | 59 | 6 | 6 | 6 | 3 | 2 |
| exercises whose primary equipment is Weight Vest | 49 | 16 | 16 | 11 | 8 | 8 |
| exercises whose primary equipment is Cable | 393 | 6 | 6 | 4 | 1 | 0 |
| exercises whose primary equipment is Dumbbell | 168 | 4 | 4 | 0 | 0 | 0 |
| exercises whose primary equipment is Spin Bike | 2 | 1 | 1 | 1 | 0 | 0 |

11 inventory drafts, 10 emitted, 0 excluded by the novelty filter, 10 eligible, 3 planned, 3 screened, 3 audited.
- Withheld during planning — Weight Vest Hanging Hamstring Hold setupCue · executionCue · jointAction
- Withheld during planning — Weight Vest Hanging Heel Hold setupCue · executionCue · jointAction
- Withheld during planning — Weight Vest Hanging Knee Hold (Pull-Up Station) setupCue · executionCue · jointAction
- Withheld during planning — Weight Vest Hanging Knee Hold (Rings) setupCue · executionCue · jointAction
- Withheld during planning — Weight Vest Kneeling Ab Wheel Hold setupCue · executionCue · jointAction
- Withheld during planning — Weight Vest Romanian Deadlift executionCue
- Withheld during planning — Weight Vest Squat setupCue · executionCue · jointAction

## After reconstruction

- Withheld after reconstruction — Dumbbell Prone Flat Shoulder Abduction
  - Fidelity check: Lie prone on a flat bench forces the fixed dumbbells and arms into the bench, preventing transverse-plane shoulder abduction and travel.
- Withheld after reconstruction — Cable Single-Arm Split Squat
  - Fidelity check: Reject: single-arm cable split squat is a standalone bodyweight/support-stance squat; one hand on a shoulder-height handle cannot provide the upward load for a high-demand unilateral squat, and no rear-foot support or counterbalance is supplied.
- Already present — Weighted Vest Ring Plank

Scopes with no reconstructed descriptions provide no evidence about recheck accuracy. No changes were made to the library.

## Downstream audit

- Dumbbell Prone Incline Shoulder Abduction — REVIEW Verify that handles bearing bodyweight resist rolling and tipping. · Blind review — valid · Repeat · Dumbbell Prone Incline T Raise already covers this transverse raise.
- Dumbbell Seated Shoulder Abduction — PASS Blind review — valid · Repeat · Seated Dumbbell Lateral Raise already covers seated frontal abduction.
- Ring-Suspended Plank — PASS Blind review — valid · Repeat · Ring Plank Hold already covers a suspended plank.

## Scope of the test

This run tests generalization on a new sample. The equipment is unchanged. The earlier run supplied its own plans, so the two samples are not paired. The blind labels are model-assisted assessments. A mechanical contract check cannot establish that a movement is safe or its cues accurate.

[Option checks](space-checks.json) · [Final plan checks](plan-mutations.md)

[Independent reviews](labels.json) · [Generation receipts](live/generation.json) · [Stages](live/stages.json)
