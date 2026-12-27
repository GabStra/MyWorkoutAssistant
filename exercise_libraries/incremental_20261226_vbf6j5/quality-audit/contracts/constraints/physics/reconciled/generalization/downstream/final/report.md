# Downstream review replay

All 31 descriptions, plans, blind readings and reconstruction decisions match the original run. Only the review pipeline and its downstream outputs were regenerated. A pass here is an audit result, not approval for publication. Independent labels are model-assisted.

Downstream model responses can vary with batch composition. The separate [frozen execution replay](../checked/execution-gate.json) isolates the stationary hold correction using [unchanged model evidence](../checked/live/execution.json).

## Previously withheld valid novel cases

- 17. Weight Vest Hanging Knee Hold — Planning hold → Planning hold
- 18. Weight Vest Hanging Heel Hold — Planning hold → Planning hold
- 20. Weight Vest Kneeling Ab Wheel Hold — Planning hold → Audit PASS
- 24. Weight Vest Hanging Knee Hold — Planning hold → Audit REVIEW
- 25. Weight Vest Hanging Hamstring Hold — Planning hold → Audit REVIEW
- 27. Cable Single-Arm Split Squat — Before emission → Planning hold

## All candidates

| Case | Description | Blind label | Novel | Before | After | New reasons |
|---|---|---|---|---|---|---|
| 1 | Hanging Straight-Arm Pulldown | problem | False | Reconstruction REJECT | Reconstruction REJECT | Conflicting instructions: Torso displacement is down during the shoulder-depression phase and up during the return, but the distal hand endpoints remain above the shoulder pivots and displacement of the shoulders is not specified. · No matching shoulder extend in sagittal plane · gripHands: expected 0, observed 2 · supportHands: expected 2, observed 0 |
| 2 | Kneeling Nordic Hamstring Curl | problem | False | Reconstruction REVIEW | Reconstruction REVIEW | Conflicting instructions: The knees are stated to flex as the torso lowers toward the floor, but with the knees planted, knee flexion raises the torso toward the knees rather than lowering it toward the floor; the restrained ankles also prevent the feet from rotating with the shins. · No matching knee flex in sagittal plane |
| 3 | Kneeling Ab Wheel Hold | valid | False | Reconstruction REJECT | Reconstruction REJECT | contact: expected body, observed handle · gripHands: expected 0, observed 2 · contact: expected body, observed grip · supportHands: expected 2, observed 0 |
| 4 | Ring-Suspended Plank | valid | False | Audit PASS | Audit PASS | — |
| 5 | Standing Ab Wheel Hold | problem | True | Reconstruction REJECT | Reconstruction REJECT | Conflicting instructions: A standing brace with the extended wheel stationary in front places the body mass ahead of the feet, but no support opposing that forward loading is specified. · contact: expected body, observed handle · gripHands: expected 0, observed 2 · contact: expected body, observed grip · supportHands: expected 2, observed 0 |
| 6 | Barbell Back Squat | valid | False | Reconstruction REJECT | Reconstruction REJECT | Support roles: expected ['rack_start'], observed [] |
| 7 | Barbell Back Lunge | verify | False | Reconstruction REJECT | Reconstruction REJECT | Support roles: expected ['rack_start'], observed [] |
| 8 | Barbell Standing Calf Raise | valid | False | Reconstruction REJECT | Reconstruction REJECT | Support roles: expected ['rack_start'], observed [] |
| 9 | Barbell Kneeling Shoulder Press | valid | False | Filtered or discarded | Audit PASS | — |
| 10 | Dumbbell Supine Scapular Protraction | verify | True | Reconstruction REVIEW | Reconstruction REVIEW | Conflicting instructions: Supine lying makes an upward reach by moving the shoulder blades apart inconsistent with the dumbbells' over-chest position; the scapula has no ordinary protraction axis yielding upward travel. · Incomplete phase · No matching scapula protract in transverse plane |
| 11 | Dumbbell Incline Supine Scapular Protraction | verify | True | Reconstruction REVIEW | Reconstruction REVIEW | Conflicting instructions: The setup places the dumbbells over the chest with elbows straight on an incline bench; an upward reach by moving the shoulder blades apart does not follow from that position and leaves the loaded endpoint's height change unresolved. · Incomplete phase · No matching scapula protract in transverse plane |
| 12 | Dumbbell Flat Supine Scapular Protraction | verify | False | Reconstruction REVIEW | Reconstruction REVIEW | Conflicting instructions: The setup places the dumbbells over the chest with elbows straight; moving the shoulder blades apart does not produce a defined upward displacement of the load, so the claimed upward reach is not supported. · Incomplete phase · No matching scapula protract in transverse plane |
| 13 | Dumbbell Prone Incline Shoulder Abduction | valid | False | Audit REVIEW | Audit PASS | — |
| 14 | Dumbbell Seated Shoulder Abduction | valid | False | Audit PASS | Audit PASS | — |
| 15 | Dumbbell Prone Flat Shoulder Abduction | valid | False | Before emission | Before emission | Reject: prone on a flat bench with the arms hanging down requires the chest and shoulders to rest on the bench edge and the arms to hang below it, which is not a conventional stable flat-bench setup; the cue does not specify this edge setup. |
| 16 | Weight Vest Hanging Straight-Arm Raise | problem | False | Reconstruction REJECT | Reconstruction REJECT | Conflicting instructions: Hanging from fixed overhead hands while keeping arms straight prevents raising the hands to shoulder height; overhead support and straight arms are retained, so the instructed forward arm raise is impossible. · No matching shoulder extend in sagittal plane · contact: expected torso, observed body |
| 17 | Weight Vest Hanging Knee Hold | valid | True | Planning hold | Planning hold | short label 'hip hold' does not specify joint position or action |
| 18 | Weight Vest Hanging Heel Hold | valid | True | Planning hold | Planning hold | short label 'knee hold' does not specify joint position or action |
| 19 | Weight Vest Nordic Hamstring Curl | valid | False | Reconstruction REVIEW | Reconstruction REVIEW | Straight segments cannot put the distal end near the proximal joint at start · Straight segments must lie on opposite sides of the pivot at start · Straight segments cannot put the distal end near the proximal joint at end · Straight segments must lie on opposite sides of the pivot at end · Conflicting instructions: With the ankles restrained and knees extending, lowering the torso forward requires hip flexion; a straight kneeling body cannot pivot forward as a rigid unit. |
| 20 | Weight Vest Kneeling Ab Wheel Hold | valid | True | Planning hold | Audit PASS | — |
| 21 | Weight Vest Squat | valid | False | Planning hold | Planning hold | full squat is a prescriptive fixed-range cue not supported by the plan |
| 22 | Weight Vest Romanian Deadlift | valid | False | Planning hold | Audit PASS | — |
| 23 | Weight Vest Standing Calf Raise | valid | False | Reconstruction REVIEW | Reconstruction REVIEW | No matching ankle extend in sagittal plane |
| 24 | Weight Vest Hanging Knee Hold | valid | True | Planning hold | Audit REVIEW | Confirm resistance from the wearable through torso motion or bracing |
| 25 | Weight Vest Hanging Hamstring Hold | valid | True | Planning hold | Audit REVIEW | Confirm resistance from the wearable through torso motion or bracing |
| 26 | Weighted Vest Ring Plank | valid | False | Filtered or discarded | Filtered or discarded | — |
| 27 | Cable Single-Arm Split Squat | valid | True | Before emission | Planning hold | Setup requires facing away from a low pulley while holding the handle at shoulder height, but the cable anchor is down and the handle travel is described as up; this does not establish the stated downward resistance opposing the squat, and no pulley height or line of pull is specified to support holding at shoulder height. · Squat depth to about parallel is prescriptive rather than required by the plan, and the cue does not establish the cable resistance path for the single-arm split squat. · Joint names alone do not describe an action or hold. |
| 28 | Cable Single-Leg Romanian Deadlift | valid | False | Reconstruction REVIEW | Reconstruction REVIEW | Conflicting instructions: The body position is not free to move: the standing leg is fixed as the support, so the hip hinge must occur as trunk flexion and extension, not hip extension causing upward body travel. · No effort phase with up travel · Incomplete phase |
| 29 | Cable Seated Overhead Rope Triceps Extension | valid | True | Reconstruction REJECT | Reconstruction REJECT | anchor: expected down, observed back · Straight segments must lie on opposite sides of the pivot at end · Endpoint heights imply down travel, contrary to the described displacement · Conflicting instructions: The setup says one rope held overhead, but both hands are holding that same rope; the cue does not specify a one-arm grip, and a one-hand rope grip differs from the stated one-rope, two-hand interface. · gripHands: expected 2, observed 1 |
| 30 | Cable Incline Rope Chest Press | verify | False | Reconstruction REVIEW | Reconstruction REVIEW | Incomplete endpoint geometry · No matching multiple compound in transverse plane |
| 31 | Spin Bike Standing Pedaling | valid | False | Reconstruction REJECT | Reconstruction REJECT | Conflicting instructions: The cue says to stand over the pedals with hips above the saddle, but the selected position is seated. The geometry cannot represent continuous alternating pedaling as a single instructed displacement. · position: expected standing, observed seated · supportHands: expected 0, observed 1 · Support roles: expected [], observed ['balance'] · supportHands: expected 0, observed 2 |

## Regression checks

- Previously passing cases now withheld — none
- Passing cases with problem or uncertain labels — none

[Cue verdicts](live/cue-reviews.json) · [Scope receipts](live/generation.json) · [Paired results](results.json) · [Execution audit](live/execution.json)
