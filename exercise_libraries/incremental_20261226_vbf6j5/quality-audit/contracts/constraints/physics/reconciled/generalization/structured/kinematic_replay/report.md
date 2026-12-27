# Kinematic checks on frozen descriptions

Both versions use the same setup, execution, gear, physical plan and blind observations. The revised checks also see the rendered joint action. REVIEW and REJECT both withhold a description. A pass still requires downstream review. These are development samples.

| Sample | Independent label | Cases | Previous passes | Revised passes | Review | Reject |
|---|---|---:|---:|---:|---:|---:|
| constraints | valid | 22 | 12 | 16 | 2 | 4 |
| constraints | problem | 11 | 3 | 0 | 6 | 5 |
| constraints | verify | 2 | 1 | 1 | 0 | 1 |
| fresh | valid | 3 | 3 | 3 | 0 | 0 |
| fresh | problem | 10 | 1 | 0 | 6 | 4 |
| fresh | verify | 4 | 3 | 3 | 0 | 1 |
| Combined | valid | 25 | 15 | 19 | 2 | 4 |
| Combined | problem | 21 | 4 | 0 | 12 | 9 |
| Combined | verify | 6 | 4 | 4 | 0 | 2 |

## Changed decisions

| Case | Description | Independent label | Previous | Revised |
|---|---|---|---|---|
| constraints/18 | Cable Single-Arm Shoulder Abduction | valid | REVIEW | PASS |
| constraints/22 | Cable Unilateral Rope Hinge Hip Extension | valid | REJECT | PASS |
| constraints/23 | Cable Rope Hinge Hip Extension | valid | REJECT | PASS |
| constraints/24 | Cable Single-Leg Standing Calf Raise | valid | REJECT | PASS |
| constraints/30 | Single-Arm Dumbbell Wrist Curl | problem | PASS | REVIEW |
| constraints/34 | Single-Arm Dumbbell Front Squat | problem | PASS | REVIEW |
| constraints/35 | Single-Arm Dumbbell Reverse Lunge | problem | PASS | REVIEW |
| fresh/3 | Barbell Lateral Raise | problem | PASS | REVIEW |

[All decisions and evidence](results.json) · [Baseline](../shared/report.md)
