# Fresh load transfer and naming check

Seven equipment scopes, 1147 prior names excluded, 20 reconstructed descriptions and 6 planning reviews. All descriptions were classified before revealing validator outcomes. Novelty judgments use the available historical names. This sample uses a new selection and cannot establish a paired improvement over earlier generations.

| Blind assessment | Total | Passed reconstruction | Passed final audit | Novel audit passes |
|---|---:|---:|---:|---:|
| valid | 17 | 10 | 6 | 0 |
| problem | 0 | 0 | 0 | 0 |
| verify | 3 | 0 | 0 | 0 |

| Case | Name | Blind assessment | Novel | Outcome | Reason |
|---|---|---|---|---|---|
| 1 | Dumbbell Floor Fly | valid | False | Reconstruction REVIEW | Conflicting instructions: Cue says the load moves up, but bringing the arms together over the chest moves the dumbbells level relative to the floor. · Incomplete phase |
| 2 | Dumbbell Prone Incline Rear Delt Fly | valid | False | Reconstruction REVIEW | Conflicting instructions: Cue says the load moves up, but sweeping the arms outward and back across the chest from a prone setup produces a level, not upward, displacement. · Support roles: expected ['bench_incline'], observed [] · Incomplete phase · No matching shoulder abduct in transverse plane |
| 3 | Dumbbell Incline Seated Shoulder Press | valid | False | Audit PASS | — |
| 4 | Dumbbell Prone Incline Row | valid | False | Before emission | Lie face down on an inclined bench holding two dumbbells with both hands with arms reaching forward. |
| 5 | Dumbbell Incline Bench Press | valid | False | Reconstruction REJECT | No matching multiple compound in transverse plane · Straight segments must lie on opposite sides of the pivot at end · Endpoint heights imply down travel, contrary to the described displacement |
| 6 | Dumbbell Split Squat | valid | False | Filtered or discarded | — |
| 7 | Dumbbell Prone Bench Row | verify | False | Reconstruction REJECT | Conflicting instructions: Instructions say moving the load up while prescribing elbow draw-back; from arms reaching forward to elbows at the ribs, the hands travel down toward the floor on a flat bench. · Support roles: expected ['bench_flat'], observed [] · No effort phase with up travel · Conflicting instructions: The execution says drawing the elbows back moves the load up, but the dumbbells start with arms reaching forward and the elbows finish at the ribs, so the loaded hands move down toward the bench; the return moves them back up. |
| 8 | Seated Incline Dumbbell Lateral Raise | valid | False | Audit PASS | — |
| 9 | Dumbbell Seated Shoulder Press | valid | False | Excluded | — |
| 10 | Prone Dumbbell Rear Delt Fly | valid | False | Audit PASS | — |
| 11 | Weighted Vest Straight-Arm Pull-Up | verify | False | Reconstruction REVIEW | contact: expected torso, observed body · No matching shoulder extend in sagittal plane |
| 12 | Weighted Vest Chin-Up | verify | False | Reconstruction REVIEW | contact: expected torso, observed body · No matching multiple compound in sagittal plane · Straight segments must lie on opposite sides of the pivot at start |
| 13 | Weighted Vest Nordic Hamstring Curl | valid | False | Filtered or discarded | — |
| 14 | Weighted Vest Nordic Hip Extension | valid | False | Reconstruction REVIEW | No effort phase with up travel |
| 15 | Cable Single-Arm Front Raise | valid | False | Audit PASS | — |
| 16 | Cable Single-Arm Fly | valid | True | Reconstruction REVIEW | Incomplete endpoint geometry · No matching shoulder adduct in transverse plane |
| 17 | Cable Single-Arm Shrug | valid | False | Audit PASS | — |
| 18 | Cable Single-Arm Scapular Retraction | valid | False | Reconstruction REJECT | No matching scapula retract in transverse plane |
| 19 | Cable Prone Incline Single-Arm Rear Delt Fly | valid | True | Reconstruction REVIEW | No matching shoulder abduct in transverse plane · Conflicting instructions: The cue sweeps the arm back (shoulder extension) while saying the load moves up; with the pulley low and the cable pulling down, shoulder extension moves the load farther down, so gravity assists rather than resists that sweep. · Unresolved joint action |
| 20 | Cable Kneeling Rope Straight-Arm Pulldown | valid | False | Audit PASS | — |

The independent assessments are model-assisted. An audit pass does not establish safety. The active library was unchanged.

[Reviews](labels.json) · [Cue decisions](live/cue-reviews.json) · [Stages](live/stages.json) · [Generation evidence](live/generation.json) · [Full results](results.json)
