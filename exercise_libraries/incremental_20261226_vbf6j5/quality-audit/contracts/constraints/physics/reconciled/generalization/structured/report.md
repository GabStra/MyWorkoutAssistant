# Physical plan generation benchmark

## Independent generation samples

The samples used the same equipment and different candidates. The second run also excluded the first run’s drafts. Differences are descriptive, not a paired estimate of improvement. Defect prevalence counts problems among conclusive assessments. REVIEW and REJECT both count as flags. A correct explanation identifies at least one independently recorded defect or its direct consequence. Intervals are 95% Wilson intervals and do not account for correlated movements or reviewer errors. A dash means no eligible cases.

| Sample | N | Defects | Problems flagged | Valid flagged | Correct explanation among hits | Uncertain flagged | REVIEW rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Previous, novel | 34 | 19/29 (65.5%) [47%–80%] | 10/19 (52.6%) [32%–73%] | 2/10 (20.0%) [6%–51%] | 4/10 (40.0%) [17%–69%] | 3/5 (60.0%) | 13/34 (38.2%) |
| Previous, repeats | 24 | 3/19 (15.8%) [6%–38%] | 1/3 (33.3%) [6%–79%] | 5/16 (31.2%) [14%–56%] | 1/1 (100.0%) [21%–100%] | 0/5 (0.0%) | 6/24 (25.0%) |
| Structured, novel | 3 | 2/3 (66.7%) [21%–94%] | 2/2 (100.0%) [34%–100%] | 0/1 (0.0%) [0%–79%] | 2/2 (100.0%) [34%–100%] | — | 0/3 (0.0%) |
| Structured, repeats | 7 | 2/7 (28.6%) [8%–64%] | 2/2 (100.0%) [34%–100%] | 1/5 (20.0%) [4%–62%] | 1/2 (50.0%) [9%–91%] | — | 2/7 (28.6%) |

| Sample | Scopes | Drafts | Evaluated | Novel | Valid novel |
|---|---:|---:|---:|---:|---:|
| Previous | 7 | 101 | 58 | 34 | 10 |
| Structured | 7 | 10 | 10 | 3 | 1 |

All 10 scored definitions have a physical plan. 0 explanation judgments remain outstanding. Independent assessments are model-assisted and do not establish hardware safety.

[Physical plans and discovery receipts](live/generation.json) · [Definitions](live/source.json) · [Novelty](live/novelty.json) · [Blind assessments](live/blind-reviews.json)

## Regression replay

Replayed 910 previous cases and 24 additional transfer definitions using the frozen upstream evidence and the current resistance layer. Decisions, reasons and aggregate scores match the earlier reports. Two transfer pairs remain excluded because their controls require missing attachments. These historical definitions predate physical plans. Replay checks for regressions only. It cannot establish the quality of the new generator. Subgroups overlap and should not be added together.

| Set | N | Problems flagged | Valid flagged | Correct explanations | Problems explained | Explained flips |
|---|---:|---:|---:|---:|---:|---:|
| Saved sets combined | 761 | 122/127 (96.1%) | 8/537 (1.5%) | 106/122 (86.9%) | 106/127 (83.5%) | — |
| Library | 569 | 44/44 (100.0%) | 0/469 (0.0%) | 42/44 (95.5%) | 42/44 (95.5%) | — |
| Generation 1 | 18 | 7/7 (100.0%) | 1/6 (16.7%) | 7/7 (100.0%) | 7/7 (100.0%) | — |
| Generation 2 | 48 | 16/17 (94.1%) | 2/25 (8.0%) | 16/16 (100.0%) | 16/17 (94.1%) | — |
| Generation 3 | 43 | 17/18 (94.4%) | 4/14 (28.6%) | 15/17 (88.2%) | 15/18 (83.3%) | — |
| Generation 4 | 40 | 18/18 (100.0%) | 0/12 (0.0%) | 16/18 (88.9%) | 16/18 (88.9%) | — |
| Generation 5 | 43 | 20/23 (87.0%) | 1/11 (9.1%) | 10/20 (50.0%) | 10/23 (43.5%) | — |
| Generation 6, novel only | 16 | 0/4 (0.0%) | 1/10 (10.0%) | — | 0/4 (0.0%) | — |
| Generation 6, repeated variants | 17 | 4/5 (80.0%) | 2/9 (22.2%) | 3/4 (75.0%) | 3/5 (60.0%) | — |
| All paired tests | 58 | 22/29 (75.9%) | 1/29 (3.4%) | 21/22 (95.5%) | 21/29 (72.4%) | 21/29 (72.4%) |
| Attachment removal | 8 | 4/4 (100.0%) | 0/4 (0.0%) | 4/4 (100.0%) | 4/4 (100.0%) | 4/4 (100.0%) |
| Support removal | 8 | 4/4 (100.0%) | 0/4 (0.0%) | 4/4 (100.0%) | 4/4 (100.0%) | 4/4 (100.0%) |
| Occupied hands | 8 | 4/4 (100.0%) | 0/4 (0.0%) | 4/4 (100.0%) | 4/4 (100.0%) | 4/4 (100.0%) |
| Force direction | 8 | 4/4 (100.0%) | 0/4 (0.0%) | 4/4 (100.0%) | 4/4 (100.0%) | 4/4 (100.0%) |
| Opposite joint phase | 8 | 1/4 (25.0%) | 0/4 (0.0%) | 0/1 (0.0%) | 0/4 (0.0%) | 0/4 (0.0%) |
| Family transfer | 10 | 1/5 (20.0%) | 1/5 (20.0%) | 1/1 (100.0%) | 1/5 (20.0%) | 1/5 (20.0%) |
| Equipment transfer | 8 | 4/4 (100.0%) | 0/4 (0.0%) | 4/4 (100.0%) | 4/4 (100.0%) | 4/4 (100.0%) |
| Independent, novel only | 34 | 10/19 (52.6%) | 2/10 (20.0%) | 4/10 (40.0%) | 4/19 (21.1%) | — |
| Independent, repeated variants | 24 | 1/3 (33.3%) | 5/16 (31.2%) | 1/1 (100.0%) | 1/3 (33.3%) | — |
| Blind transfer, eligible | 20 | 1/10 (10.0%) | 1/10 (10.0%) | 1/1 (100.0%) | 1/10 (10.0%) | 1/10 (10.0%) |

## New definitions

| Exercise | Split | Assessment | Decision | Independent reason | Validator reasons | Explanation match |
|---|---|---|---|---|---|---|
| Alternating Dumbbell Lunge | Novel | problem | REJECT | The lunge requires one dumbbell in each hand, but the gear supplies only one. | Independent hand travel cannot share a single load · Resolve the conflict between the original instructions and proposed quantity · Check hand-held load count against the linked implement (pair). | True |
| Alternating Seated Spin Bike | Repeat | valid | REVIEW | Alternating seated pedal strokes fit timed cycling and quadriceps emphasis. | Verify pedal retention and clearance for the free leg during one-foot cycling. · Linked equipment does not establish LANDMINE_ATTACHMENT. | — |
| Barbell Standing Overhead Press | Repeat | valid | PASS | A bilateral standing barbell press fits shoulder loading and the vertical bar path cue. | — | — |
| Dumbbell Farmer Carry Hold | Repeat | problem | REJECT | The bilateral timed hold requires two dumbbells, but the gear supplies only one. | Proposed quantity changes the tracked implement count · Resolve the conflict between the original instructions and proposed quantity · Movement uses 2 implement(s), inventory tracks 1 · Check hand-held load count against the linked implement (pair). | True |
| Dumbbell Wrist Extension | Repeat | valid | PASS | Two hanging dumbbells can resist bilateral wrist extension as the hands arc away from vertical, with little torque at neutral. | — | — |
| Dumbbell Wrist Radial Deviation | Novel | problem | REJECT | The setup uses a single dumbbell switched between hands, but the gear specifies a pair. | A shared load was replaced by two independent paths. Verify that distinction · No secure hand control for each free load · Resolve the conflict between the original instructions and proposed quantity · Check hand-held load count against the linked implement (single). | True |
| Prone Dumbbell Y Raise | Repeat | valid | PASS | A flat bench supports the prone torso while both dumbbells follow the Y path for shoulder and trapezius work. | — | — |
| Seated Spin Bike | Repeat | valid | PASS | Both legs contribute in alternating phases of continuous seated cycling, consistent with timed quadriceps work. | — | — |
| Single-Arm Barbell Suitcase Hold | Novel | valid | PASS | A center grip balances the bar while the unilateral load challenges the obliques throughout the timed hold. | — | — |
| Weight Vest Box Squat Eccentric | Repeat | problem | REVIEW | No box or bench is listed for the box squat, and the rack only provides hand balance. | Hands on the rack for balance makes the squat assisted, while tracking as BODY_WEIGHT understates the vest load; rack support also reduces unsupported trunk demand. | False |
