# Live comparison with identical plan selections

The same 43 selections were evaluated across seven scopes. The naming model can omit a plan. Reconstruction and downstream judgments can change with the descriptions and batch composition.

| Sample | Descriptions | Audit passes | Valid passes | Problem passes | Uncertain passes |
|---|---:|---:|---:|---:|---:|
| Previous | 36 | 12 | 8 | 3 | 1 |
| Current | 20 | 6 | 6 | 0 | 0 |

## Current descriptions

| Name | Independent assessment | Stage | Reason |
|---|---|---|---|
| Barbell Front Squat | problem | Reconstruction REVIEW | Support roles: expected ['rack_start'], observed [] · Incomplete endpoint geometry · Anterior loading conflicts with the posterior load position |
| Seated Dumbbell Lateral Raise | valid | Audit PASS | — |
| Weighted Vest Split-Stance Lunge | valid | Reconstruction REVIEW | Straight segments cannot put the distal end near the proximal joint at start · Cannot verify straight-limb load direction without proximal height at a fixed pivot · Straight segments cannot put the distal end near the proximal joint at end |
| Weighted Vest Hip Hinge | valid | Audit REVIEW | Incomplete source profile |
| Weighted Vest Standing Calf Raise | valid | Reconstruction REVIEW | No matching ankle extend in sagittal plane |
| Weighted Vest Ring Pull-Up | valid | Filtered or discarded | — |
| Weighted Vest Ring Plank | valid | Reconstruction REJECT | supportHands: expected 0, observed 2 · Unresolved joint action |
| Weighted Vest Rack-Supported Split Squat | valid | Reconstruction REVIEW | Straight segments cannot put the distal end near the proximal joint at start · supportHands: expected 1, observed 0 |
| Weighted Vest Rack-Supported Reverse Lunge | problem | Reconstruction REJECT | Straight segments cannot put the distal end near the proximal joint at start · No matching multiple compound in sagittal plane · supportHands: expected 1, observed 0 · Name implies a step absent from the movement |
| Weighted Vest Ring-Assisted Split Squat | valid | Reconstruction REJECT | Straight segments cannot put the distal end near the proximal joint at start · No matching multiple compound in sagittal plane · supportHands: expected 1, observed 0 |
| Cable Split Squat | valid | Filtered or discarded | — |
| Cable Single-Leg Romanian Deadlift | valid | Filtered or discarded | — |
| Cable Single-Arm Incline Bench Fly | valid | Audit PASS | — |
| Cable Incline Bench Scapular Retraction | valid | Audit PASS | — |
| Cable Seated Overhead Triceps Extension | valid | Reconstruction REVIEW | Endpoint heights imply down travel, contrary to the described displacement · Straight segments must lie on opposite sides of the pivot at end |
| Cable Incline Bench Press | verify | Reconstruction REVIEW | Cannot verify straight-limb load direction without proximal height at a fixed pivot · No matching multiple compound in transverse plane · Incomplete endpoint geometry |
| Two-Hand Dumbbell Romanian Deadlift | problem | Reconstruction REVIEW | Named limb count conflicts with the load grips |
| Two-Hand Dumbbell Seated Shrug | valid | Audit PASS | — |
| Two-Hand Dumbbell Romanian Deadlift | valid | Audit PASS | — |
| Spin Bike Standing Pedaling | valid | Audit PASS | — |

[All plan matches](results.json) · [Independent reviews](labels.json) · [Generation evidence](live/generation.json)
