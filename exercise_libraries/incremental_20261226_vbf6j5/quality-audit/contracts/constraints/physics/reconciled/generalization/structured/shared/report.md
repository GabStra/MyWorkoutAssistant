# Shared mechanics replay

Each description and plan was matched to its original independent assessment. Only setup and execution cues were re-extracted. Both REVIEW and REJECT withhold a case. A pass here still requires downstream checks. These are development samples. Model variation and batch composition can affect this comparison. After the first replay, additional consistency checks were developed using the same cases. The [initial readings](results.json) are preserved for comparison.

| Sample | Blind label | Cases | Old passes | New passes | New reviews | New rejections |
|---|---|---:|---:|---:|---:|---:|
| constraints | valid | 22 | 4 | 12 | 3 | 7 |
| constraints | problem | 11 | 4 | 3 | 3 | 5 |
| constraints | verify | 2 | 1 | 1 | 0 | 1 |
| fresh | valid | 3 | 2 | 3 | 0 | 0 |
| fresh | problem | 10 | 1 | 1 | 5 | 4 |
| fresh | verify | 4 | 2 | 3 | 0 | 1 |
| Combined | valid | 25 | 6 | 15 | 3 | 7 |
| Combined | problem | 21 | 5 | 4 | 8 | 9 |
| Combined | verify | 6 | 3 | 4 | 0 | 2 |

## Changed decisions

| Sample | Description | Blind label | Old | New |
|---|---|---|---|---|
| constraints/2 | Ring Hanging Knee Hold | valid | REJECT | PASS |
| constraints/3 | Ring Hanging Hamstring Hold | valid | REJECT | PASS |
| constraints/4 | Rack-Supported Bodyweight Split Squat | problem | REJECT | REVIEW |
| constraints/9 | Dumbbell Scaption Raise | problem | PASS | REVIEW |
| constraints/10 | Dumbbell Standing Overhead Triceps Extension | valid | REVIEW | PASS |
| constraints/12 | Dumbbell Prone Incline Reverse Fly | valid | REJECT | REVIEW |
| constraints/13 | Dumbbell Incline Seated Triceps Extension | valid | REVIEW | PASS |
| constraints/15 | Weighted Vest Hanging Straight-Arm Raise | problem | REJECT | REVIEW |
| constraints/17 | Cable Single-Arm Shoulder Flexion | valid | REJECT | PASS |
| constraints/19 | Cable Single-Arm Wrist Flexion | valid | REVIEW | PASS |
| constraints/21 | Incline Bench Prone Shoulder Abduction | verify | REVIEW | REJECT |
| constraints/24 | Cable Single-Leg Standing Calf Raise | valid | REVIEW | REJECT |
| constraints/31 | Single-Arm Dumbbell Standing Overhead Press | valid | REVIEW | PASS |
| constraints/32 | Single-Arm Dumbbell Hinged Row | valid | REVIEW | PASS |
| fresh/6 | Barbell Single-Arm Floor Press | problem | REVIEW | REJECT |
| fresh/8 | Barbell Prone Back Extension | problem | REJECT | REVIEW |
| fresh/11 | Dumbbell Bicep Curl | verify | REVIEW | PASS |
| fresh/12 | Dumbbell Calf Raise | valid | REVIEW | PASS |

[All observations and decisions](checked.json) · [Frozen request and response hashes](calls.json)
