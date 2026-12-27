# Constraint-driven generation

Seven scopes, 1038 distinct excluded names. 757 enumerated options, 356 offered, 55 model selections, 55 validated plans, 35 reconstructed descriptions, 5 inventory drafts and 5 downstream audits.

Both REVIEW and REJECT withhold a description. PASS still requires fidelity, equipment, duplicate and planning checks. The two columns use identical first readings. Quality and novelty were assessed separately by model reviewers blinded to outcomes.

| Description | Novel | Blind assessment | First reading | With recheck | Independent reason |
|---|---|---|---|---|---|
| Ring Straight-Arm Press | False | valid | Withheld | REJECT | Straight-arm shoulder extension against both rings can raise the hanging torso as the hands approach the hips. |
| Ring Hanging Knee Hold | True | valid | Withheld | REJECT | The raised-knee hold braces the trunk against swing while both hands support the hang. |
| Ring Hanging Hamstring Hold | True | valid | Withheld | REJECT | Holding the heels up against gravity loads the knee flexors during the hang. |
| Rack-Supported Bodyweight Split Squat | False | problem | Withheld | REJECT | Driving up through the front foot against the rack contradicts the balance-only rack setup. |
| Standing Ab Wheel Plank Hold | False | problem | Withheld | REJECT | The held phase is a toes-and-wheel plank, not upright standing. The abs resist trunk extension rather than producing it. |
| Incline Bench Barbell Front Raise | True | problem | Withheld | REJECT | The cue places the lifter prone with chest supported while the plan specifies seated. |
| Squat Rack Barbell Pause Squat | False | valid | Withheld | REJECT | The rack serves the unrack and the paused squat returns upward by bilateral leg extension. |
| Squat Rack Barbell Rear Lunge | False | valid | Withheld | REJECT | After unracking, each reverse lunge uses the front leg to drive back to standing. |
| Dumbbell Scaption Raise | True | problem | PASS | PASS | The cues explicitly prescribe scaption, angled forward of the planned frontal plane. |
| Dumbbell Standing Overhead Triceps Extension | False | valid | Withheld | REVIEW | Both elbows extend to raise the two dumbbells from a flexed overhead position. |
| Dumbbell Standing Reverse Wrist Curl | False | verify | PASS | PASS | Forearm support near the thighs is unclear in standing. Check the forearm angle and clearance for loaded wrist extension. |
| Dumbbell Prone Incline Reverse Fly | False | valid | Withheld | REJECT | Chest-supported outward raises with two dumbbells match the planned horizontal abduction. |
| Dumbbell Incline Seated Triceps Extension | False | valid | Withheld | REVIEW | The seated incline setup and bilateral overhead elbow extension match the triceps plan. |
| Prone Dumbbell Bench Reverse Fly | False | valid | Withheld | REJECT | From a prone hang, moving both dumbbells outward to the sides describes horizontal abduction. |
| Weighted Vest Hanging Straight-Arm Raise | False | problem | Withheld | REJECT | The hands already grip the fixed bar. Raising straight arms toward it fails to describe the planned torso lift by shoulder extension. |
| Weighted Vest Nordic Curl | False | valid | Withheld | REVIEW | With ankles restrained, controlled knee extension lowers the aligned body and hamstring-driven flexion lifts it back. |
| Cable Single-Arm Shoulder Flexion | False | valid | Withheld | REJECT | Low pulley behind the body resists forward shoulder flexion. |
| Cable Single-Arm Shoulder Abduction | False | valid | Withheld | REVIEW | Far hand lifts laterally against the low cable. |
| Cable Single-Arm Wrist Flexion | False | valid | Withheld | REVIEW | A bent standing stance permits palm-up thigh support and resisted wrist flexion. |
| Cable Wrist Extension | False | problem | Withheld | REJECT | The setup specifies a rope while the plan selects the single handle. |
| Incline Bench Prone Shoulder Abduction | True | verify | Withheld | REVIEW | Prone lateral raising can be horizontal abduction, but the starting arm angle and transverse path are unclear. |
| Cable Unilateral Rope Hinge Hip Extension | False | valid | Withheld | REJECT | The low cable resists hip extension on the loaded leg with light toe support. |
| Cable Rope Hinge Hip Extension | False | valid | Withheld | REJECT | A staggered hinge loads the working hamstrings during hip extension. |
| Cable Single-Leg Standing Calf Raise | True | valid | Withheld | REVIEW | The low rope adds downward resistance as the standing heel rises. |
| Single-Arm Dumbbell Front Raise | False | valid | PASS | PASS | One dumbbell rises forward through shoulder flexion. |
| Single-Arm Dumbbell Lateral Raise | False | valid | PASS | PASS | The lateral raise matches frontal shoulder abduction. |
| Single-Arm Dumbbell Shrug | False | valid | PASS | PASS | Straight-arm shoulder elevation loads the upper traps. |
| Single-Arm Dumbbell Curl | False | valid | PASS | PASS | A palm-forward curl loads the biceps through elbow flexion. |
| Single-Arm Dumbbell Triceps Kickback | False | problem | Withheld | REJECT | The setup requires a forward hinge while the plan specifies standing and distinguishes hinged posture. |
| Single-Arm Dumbbell Wrist Curl | False | problem | PASS | PASS | Standing tall leaves no thigh shelf for the palm-up forearm without raising the knee or changing stance. |
| Single-Arm Dumbbell Standing Overhead Press | False | valid | Withheld | REVIEW | The one-arm overhead press combines shoulder flexion and elbow extension. |
| Single-Arm Dumbbell Hinged Row | False | valid | Withheld | REVIEW | A braced hinge and pull toward the hip match the unilateral row. |
| Single-Arm Dumbbell Floor Fly | False | problem | Withheld | REJECT | The outward and return arcs describe a fly, missing the planned compound press and active elbow extension. |
| Single-Arm Dumbbell Front Squat | False | problem | Withheld | PASS | The joint cue pairs rising hip and knee extension with dorsiflexion, which occurs on descent. |
| Single-Arm Dumbbell Reverse Lunge | False | problem | PASS | PASS | The rear hip flexes as the back foot returns forward, opposite the extension paired with front-leg drive. |

## Selection

- problem — 11 descriptions, 2 novel. 3 passed initially and 4 passed with rechecking.
- valid — 22 descriptions, 3 novel. 4 passed initially and 4 passed with rechecking.
- verify — 2 descriptions, 1 novel. 1 passed initially and 1 passed with rechecking.

## Generation stages

| Scope | Options | Selections | Validated | Reconstructed | Passed reconstruction | Rendered |
|---|---:|---:|---:|---:|---:|---:|
| exercises that require at least one listed accessory and use no primary weight-loaded equipment; equipmentId must be null and requiredAccessoryEquipmentIds must be non-empty. Do not include exercises that can be performed without any supplied equipment or accessory | 40 | 9 | 9 | 5 | 0 | 0 |
| exercises whose primary equipment is Barbell | 46 | 3 | 3 | 3 | 0 | 0 |
| exercises whose primary equipment is Dumbbell Pair | 59 | 9 | 9 | 6 | 2 | 2 |
| exercises whose primary equipment is Weight Vest | 49 | 6 | 6 | 2 | 0 | 0 |
| exercises whose primary equipment is Cable | 393 | 13 | 13 | 8 | 0 | 0 |
| exercises whose primary equipment is Dumbbell | 168 | 15 | 15 | 11 | 7 | 6 |
| exercises whose primary equipment is Spin Bike | 2 | 0 | 0 | 0 | 0 | 0 |

5 inventory drafts, 5 emitted, 0 excluded by the novelty filter, 5 eligible, 5 planned, 5 screened, 5 audited.

## After reconstruction

- Withheld after reconstruction — Single-Arm Dumbbell Wrist Curl
  - Fidelity check: setup says forearm supported by the thigh while plan lists no support/contact there; either drop the forearm-shelf claim or declare the contact support.
- Already present — Single-Arm Dumbbell Curl
- Already present — Single-Arm Dumbbell Front Squat
- Already present — Single-Arm Dumbbell Shrug

Scopes with no reconstructed descriptions provide no evidence about recheck accuracy. No changes were made to the library.

## Downstream audit

- Dumbbell Scaption Raise — PASS Blind review — problem · Novel · Scaption deliberately raises to shoulder height in the scapular plane, distinct from front, lateral and overhead Y raises.
- Dumbbell Standing Reverse Wrist Curl — PASS Blind review — verify · Repeat · Dumbbell Reverse Wrist Curl already uses a pair.
- Single-Arm Dumbbell Front Raise — PASS Blind review — valid · Repeat · Dumbbell Front Raise (Single Dumbbell) already covers the one-weight lift.
- Single-Arm Dumbbell Lateral Raise — PASS Blind review — valid · Repeat · Dumbbell Lateral Raise (Single Dumbbell) already covers this lift.
- Single-Arm Dumbbell Reverse Lunge — PASS Blind review — problem · Repeat · Dumbbell Reverse Lunge (Single Dumbbell) already covers this side-held load.

## Scope of the test

This run tests generalization on a new sample. The equipment is unchanged. The earlier run supplied its own plans, so the two samples are not paired. The blind labels are model-assisted assessments. A mechanical contract check cannot establish that a movement is safe or its cues accurate.

[Option checks](space-checks.json) · [Final plan checks](plan-mutations.md)

[Independent reviews](labels.json) · [Generation receipts](live/generation.json) · [Stages](live/stages.json)
