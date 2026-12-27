# Plan-based cue replay

43 selections across 7 identical inventory scopes. Rows match on scope and full physical plan. Names and movement details can change. Each set of descriptions was assessed independently without validator outcomes. Model judgments can vary across batches.

| Stage | Previous | Compiled |
|---|---:|---:|
| Audit PASS | 6 | 12 |
| Audit REVIEW | 2 | 2 |
| Before emission | 1 | 4 |
| Filtered or discarded | 1 | 0 |
| Planning hold | 4 | 0 |
| Reconstruction REJECT | 9 | 5 |
| Reconstruction REVIEW | 8 | 13 |

Of 27 plans described in both runs, 1 passed both audits, 5 earlier passes were lost and 5 previously withheld plans passed. Another 6 passes came from newly described plans.

## Independent assessment of current audit passes

| Case | Name | Assessment | Reason |
|---|---|---|---|
| 12 | Dumbbell Seated Lateral Raise | valid | The seated lifter can abduct both arms against the dumbbells. |
| 16 | Weighted Vest Hanging Knee Flexion Hold | problem | The vest adds suspension load without increasing the knee-extension moment against the hamstrings. |
| 19 | Weighted Vest Back Squat | problem | The setup describes a vest squat without the back-rack placement implied by the name. |
| 20 | Weighted Vest Lunge | valid | The loaded torso resists the front leg during a stationary lunge. |
| 22 | Weighted Vest Standing Calf Raise | valid | The vest rises with the body during plantar flexion. |
| 25 | Weighted Vest Ring Hanging Hamstring Hold | problem | The vest increases load on the rings without adding knee-flexion resistance. |
| 29 | Cable Incline Scapular Retraction | valid | A front pulley resists straight-arm scapular retraction. |
| 32 | Single-Arm Dumbbell Romanian Deadlift | valid | A one-handed load is compatible with a two-legged hip hinge. |
| 33 | Two-Hand Dumbbell Reverse Wrist Curl | verify | A standard dumbbell handle may not fit two side-by-side pronated grips for wrist extension. Grip geometry needs checking. |
| 34 | Seated Two-Hand Dumbbell Shrug | valid | One dumbbell held between the thighs can rise with bilateral shoulder elevation. |
| 35 | Two-Hand Dumbbell Romanian Deadlift | valid | A centrally held dumbbell provides resistance to bilateral hip extension. |
| 36 | Standing Spin Bike Pedaling | valid | Standing alternating pedal strokes are a conventional spin-bike task. |

[All independent assessments](labels.json)

## Plan matches

| Original case | Original label | Prior name | Current name | Change | Previous | Current |
|---|---|---|---|---|---|---|
| 1 | problem | Hanging Straight-Arm Pulldown | Pull-Up Station Straight-Arm Body Pull | renamed | Reconstruction REJECT | Before emission |
| 2 | problem | Kneeling Nordic Hamstring Curl | Nordic Curl | renamed | Reconstruction REVIEW | Reconstruction REVIEW |
| 3 | valid | Kneeling Ab Wheel Hold | Kneeling Ab Wheel Plank | renamed | Reconstruction REJECT | Reconstruction REJECT |
| 4 | valid | Ring-Suspended Plank | Feet-Suspended Ring Plank | renamed | Audit PASS | Before emission |
| 5 | problem · novel | Standing Ab Wheel Hold | Standing Ab Wheel Plank | renamed | Reconstruction REJECT | Reconstruction REJECT |
| 6 | valid | Barbell Back Squat | Barbell Front Rack Pause Squat | renamed | Reconstruction REJECT | Reconstruction REJECT |
| 7 | verify | Barbell Back Lunge | Barbell Zercher Split Squat | renamed | Reconstruction REJECT | Reconstruction REJECT |
| 8 | valid | Barbell Standing Calf Raise | Barbell Front Rack Standing Calf Raise | renamed | Reconstruction REJECT | Reconstruction REJECT |
| 9 | valid | Barbell Kneeling Shoulder Press | Barbell Kneeling Press | renamed | Audit PASS | Reconstruction REVIEW |
| 10 | verify · novel | Dumbbell Supine Scapular Protraction | — | missing rendering | Reconstruction REVIEW | — |
| 11 | verify · novel | Dumbbell Incline Supine Scapular Protraction | — | missing rendering | Reconstruction REVIEW | — |
| 12 | verify | Dumbbell Flat Supine Scapular Protraction | — | missing rendering | Reconstruction REVIEW | — |
| 13 | valid | Dumbbell Prone Incline Shoulder Abduction | Dumbbell Prone Incline Rear Delt Fly | renamed | Audit PASS | Reconstruction REVIEW |
| 14 | valid | Dumbbell Seated Shoulder Abduction | Dumbbell Seated Lateral Raise | renamed | Audit PASS | Audit PASS |
| 15 | valid | Dumbbell Prone Flat Shoulder Abduction | Dumbbell Prone Bench Rear Delt Fly | renamed | Before emission | Reconstruction REVIEW |
| 16 | problem | Weight Vest Hanging Straight-Arm Raise | Weighted Vest Straight-Arm Pull-Up | renamed | Reconstruction REJECT | Reconstruction REVIEW |
| 17 | valid · novel | Weight Vest Hanging Knee Hold | Weighted Vest Hanging Hip Flexion Hold | renamed | Planning hold | Audit REVIEW |
| 18 | valid · novel | Weight Vest Hanging Heel Hold | Weighted Vest Hanging Knee Flexion Hold | renamed | Planning hold | Audit PASS |
| 19 | valid | Weight Vest Nordic Hamstring Curl | Weighted Vest Nordic Hamstring Curl | renamed | Reconstruction REVIEW | Reconstruction REVIEW |
| 20 | valid · novel | Weight Vest Kneeling Ab Wheel Hold | Weighted Vest Kneeling Ab Wheel Hold | renamed | Audit PASS | Reconstruction REVIEW |
| 21 | valid | Weight Vest Squat | Weighted Vest Back Squat | renamed | Planning hold | Audit PASS |
| 22 | valid | Weight Vest Romanian Deadlift | Weighted Vest Romanian Deadlift | renamed | Audit PASS | Reconstruction REVIEW |
| 23 | valid | Weight Vest Standing Calf Raise | Weighted Vest Standing Calf Raise | renamed | Reconstruction REVIEW | Audit PASS |
| 24 | valid · novel | Weight Vest Hanging Knee Hold | Weighted Vest Ring Hanging Leg Raise Hold | renamed | Audit REVIEW | Audit REVIEW |
| 25 | valid · novel | Weight Vest Hanging Hamstring Hold | Weighted Vest Ring Hanging Hamstring Hold | renamed | Audit REVIEW | Audit PASS |
| 26 | valid | Weighted Vest Ring Plank | — | missing rendering | Filtered or discarded | — |
| 27 | valid · novel | Cable Single-Arm Split Squat | Cable Split Squat | renamed | Planning hold | Reconstruction REVIEW |
| 28 | valid | Cable Single-Leg Romanian Deadlift | Cable Single-Leg Romanian Deadlift | changed cues | Reconstruction REVIEW | Reconstruction REVIEW |
| 29 | valid · novel | Cable Seated Overhead Rope Triceps Extension | Cable Seated Overhead Rope Triceps Extension | changed cues | Reconstruction REJECT | Before emission |
| 30 | verify | Cable Incline Rope Chest Press | Cable Incline Rope Bench Press | renamed | Reconstruction REVIEW | Reconstruction REVIEW |
| 31 | valid | Spin Bike Standing Pedaling | Standing Spin Bike Pedaling | renamed | Reconstruction REJECT | Audit PASS |
| — | — | — | Nordic Hip Extension | new rendering | — | Before emission |
| — | — | — | Weighted Vest Lunge | new rendering | — | Audit PASS |
| — | — | — | Weighted Vest Ring Pull-Up | new rendering | — | Reconstruction REVIEW |
| — | — | — | Cable Single-Arm Incline Fly | new rendering | — | Reconstruction REVIEW |
| — | — | — | Cable Incline Scapular Retraction | new rendering | — | Audit PASS |
| — | — | — | Single-Arm Dumbbell Romanian Deadlift | new rendering | — | Audit PASS |
| — | — | — | Two-Hand Dumbbell Reverse Wrist Curl | new rendering | — | Audit PASS |
| — | — | — | Seated Two-Hand Dumbbell Shrug | new rendering | — | Audit PASS |
| — | — | — | Two-Hand Dumbbell Romanian Deadlift | new rendering | — | Audit PASS |

[Full cues and decisions](results.json) · [Cue reviews](live/cue-reviews.json) · [Generation evidence](live/generation.json)
