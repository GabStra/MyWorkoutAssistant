# Downstream review replay

All 31 descriptions, plans, blind readings and reconstruction decisions match the original run. Only the review pipeline and its downstream outputs were regenerated. A pass here is an audit result, not approval for publication. Independent labels are model-assisted.

## Previously withheld valid novel cases

- 17. Weight Vest Hanging Knee Hold — Planning hold → Audit PASS
- 18. Weight Vest Hanging Heel Hold — Planning hold → Audit PASS
- 20. Weight Vest Kneeling Ab Wheel Hold — Planning hold → Audit PASS
- 24. Weight Vest Hanging Knee Hold — Planning hold → Audit REVIEW
- 25. Weight Vest Hanging Hamstring Hold — Planning hold → Audit REVIEW
- 27. Cable Single-Arm Split Squat — Before emission → Planning hold

## All candidates

| Case | Description | Blind label | Novel | Before | After | New reasons |
|---|---|---|---|---|---|---|
| 1 | Hanging Straight-Arm Pulldown | problem | False | Reconstruction REJECT | Reconstruction REJECT | — |
| 2 | Kneeling Nordic Hamstring Curl | problem | False | Reconstruction REVIEW | Reconstruction REVIEW | — |
| 3 | Kneeling Ab Wheel Hold | valid | False | Reconstruction REJECT | Reconstruction REJECT | — |
| 4 | Ring-Suspended Plank | valid | False | Audit PASS | Audit PASS | — |
| 5 | Standing Ab Wheel Hold | problem | True | Reconstruction REJECT | Reconstruction REJECT | — |
| 6 | Barbell Back Squat | valid | False | Reconstruction REJECT | Reconstruction REJECT | — |
| 7 | Barbell Back Lunge | verify | False | Reconstruction REJECT | Reconstruction REJECT | — |
| 8 | Barbell Standing Calf Raise | valid | False | Reconstruction REJECT | Reconstruction REJECT | — |
| 9 | Barbell Kneeling Shoulder Press | valid | False | Filtered or discarded | Filtered or discarded | — |
| 10 | Dumbbell Supine Scapular Protraction | verify | True | Reconstruction REVIEW | Reconstruction REVIEW | — |
| 11 | Dumbbell Incline Supine Scapular Protraction | verify | True | Reconstruction REVIEW | Reconstruction REVIEW | — |
| 12 | Dumbbell Flat Supine Scapular Protraction | verify | False | Reconstruction REVIEW | Reconstruction REVIEW | — |
| 13 | Dumbbell Prone Incline Shoulder Abduction | valid | False | Audit REVIEW | Planning hold | unsupported: dumbbell shoulder abduction is frontal-plane, not transverse-plane as stated · unsupported: labels shoulder abduction as transverse-plane, conflicting with frontal abduction |
| 14 | Dumbbell Seated Shoulder Abduction | valid | False | Audit PASS | Audit PASS | — |
| 15 | Dumbbell Prone Flat Shoulder Abduction | valid | False | Before emission | Before emission | Reject: prone on a flat bench with the arms hanging down requires the chest and shoulders to rest on the bench edge and the arms to hang below it, which is not a conventional stable flat-bench setup; the cue does not specify this edge setup. |
| 16 | Weight Vest Hanging Straight-Arm Raise | problem | False | Reconstruction REJECT | Reconstruction REJECT | — |
| 17 | Weight Vest Hanging Knee Hold | valid | True | Planning hold | Audit PASS | — |
| 18 | Weight Vest Hanging Heel Hold | valid | True | Planning hold | Audit PASS | — |
| 19 | Weight Vest Nordic Hamstring Curl | valid | False | Reconstruction REVIEW | Reconstruction REVIEW | — |
| 20 | Weight Vest Kneeling Ab Wheel Hold | valid | True | Planning hold | Audit PASS | — |
| 21 | Weight Vest Squat | valid | False | Planning hold | Planning hold | conflicts with the intended mechanics: 'full squat' imposes a fixed range requirement, while the plan specifies only a general squat and no fixed range. |
| 22 | Weight Vest Romanian Deadlift | valid | False | Planning hold | Audit PASS | — |
| 23 | Weight Vest Standing Calf Raise | valid | False | Reconstruction REVIEW | Reconstruction REVIEW | — |
| 24 | Weight Vest Hanging Knee Hold | valid | True | Planning hold | Audit REVIEW | Confirm resistance from the wearable through torso motion or bracing |
| 25 | Weight Vest Hanging Hamstring Hold | valid | True | Planning hold | Audit REVIEW | Confirm resistance from the wearable through torso motion or bracing |
| 26 | Weighted Vest Ring Plank | valid | False | Filtered or discarded | Filtered or discarded | — |
| 27 | Cable Single-Arm Split Squat | valid | True | Before emission | Planning hold | The cue prescribes a fixed endpoint instead of a self-selected range. · Joint names alone do not describe an action or hold. |
| 28 | Cable Single-Leg Romanian Deadlift | valid | False | Reconstruction REVIEW | Reconstruction REVIEW | — |
| 29 | Cable Seated Overhead Rope Triceps Extension | valid | True | Reconstruction REJECT | Reconstruction REJECT | — |
| 30 | Cable Incline Rope Chest Press | verify | False | Reconstruction REVIEW | Reconstruction REVIEW | — |
| 31 | Spin Bike Standing Pedaling | valid | False | Reconstruction REJECT | Reconstruction REJECT | — |

## Regression checks

- Previously passing cases now withheld — none
- Passing cases with problem or uncertain labels — none

[Cue verdicts](live/cue-reviews.json) · [Scope receipts](live/generation.json) · [Paired results](results.json) · [Execution audit](live/execution.json)
