# Fresh library coverage and quality investigation

The two cached production runs reproduced the 155 and 296 exercise libraries and their mechanics and execution decisions exactly. The second pass added 141 exercises to the first. Neither used the active library as a seed. All findings below refer to this run. The 540 active entries remain unchanged.

## Where the gap opens

| Active cohort by historical ID | Active | Matched | Absent |
|---|---:|---:|---:|
| Original retained IDs | 304 | 145 | 159 |
| Later IDs | 236 | 19 | 217 |
| Total | 540 | 164 | 376 |

Cohorts come from the retained IDs in [the earlier merge](../incremental_20261226_vbf6j5/merged.coverage.json). Matching uses the production selection key, which combines a normalized label with primary and accessory IDs. It does not establish semantic identity or compare all tracking fields. [Eleven likely aliases](alias-evidence.json) would raise overlap to 175 if accepted. Only 82 of 376 missing rows have both cues, limiting reliable comparison. Four missing labels occur on the same primary with different supports.

[Candidate replay](missing-trace.json) found 375 absent keys before the combined candidate list reached normalization in either pass. This includes any earlier parsing, repair, alias and plan losses. The evidence cannot distinguish all of these from tasks never proposed. One matching setup reached review twice. Dumbbell Hip Thrust specified one dumbbell but tracked a pair. None of the 376 original rows triggered the current static equipment check. That check does not establish physical feasibility.

## Structured discovery

[Counts by equipment](discovery-counts.json) use distinct physical signatures within each primary. Of 850 plans, 12 had transfer concerns and 368 were grouped as equivalent variants. The remaining 470 included 43 initially considered covered. Across both rounds 340 distinct plans were offered, 129 selected and 52 rendered. Of those, 49 survived publication alongside 106 catalogue definitions. The broader pass used open inventory generation instead of physical plans.

The 80-option limit in mechanical_novelty.prioritize applies on each call. The second round reconsiders earlier options. Of the signatures available in both rounds, 76 cable and 15 single-dumbbell tasks never reached selection. In a fixed-budget counterfactual, prioritizing eligible unseen options in round two could expose 51 more cable and 15 more single-dumbbell tasks. This holds round-one outcomes fixed. It does not predict selection or acceptance. The other five scopes had no such headroom.

The spin bike had two plans. Both rounds picked seated pedaling. Both reconstructions reported a moving knee pivot during a cycle, which phase_kinematics rejects outside its hinge schema. Removing only that observation in a diagnostic copy cleared the reconstruction error. The broader pass supplied six bike definitions. For the vest, changing only the observed contact from body to torso cleared seven first-reading errors across 14 review attempts, including repeats. These checks isolate representation issues without proving downstream acceptance.

## Quality losses

The 71 execution reviews include 62 that cleared initial mechanics. They represent unresolved evidence, not 71 confirmed defects. The broader run flagged 52 of 141 versus 19 of 155 in structured discovery. Candidate mix, plan coverage and batch sizes differ, so this is not a controlled comparison of model accuracy.

- Five barbell lifts received a pull-up-bar warning because the support vocabulary conflates a loaded bar with a fixed bar. In movement_contract._equipment_checks inferred rack preparation also imposes a hardware requirement. Removing only that inference in a diagnostic copy eliminated eight rack flags while retaining three ankle-strap warnings. Two vest inversion warnings depend on the word inverted in row labels.
- Genuine conflicts include instructions requiring ankle straps, a straight cable bar or two independent cable handles. The cable supplies a rope and a single handle. A review reason can be incorrect even when another defect is present.
- Of 225 execution passes, 61 lacked complete setup or execution cues. In 56 cases proposed cues lacked full endorsement and in five the proposal was incomplete. For unlinked rows planning_profiles._classify records endorsed fields without a reason for omissions. A profile can receive independent_pass with incomplete cues. All 49 published plan-linked rows had both cues, compared with 180 of 247 unlinked rows.
- [Manual screening](manual-review.json) held 20 additional candidates within the 225 passes, eight already missing instructions. The union is 73, leaving 152 shortlisted. This is a conservative screening result, not a complete safety or duplicate audit.

## Recommended sequence

1. Preserve the active catalogue. Benchmark recall by historical cohort and physical task alongside the current setup key. Prioritize unseen plans on the second round and record an outcome for each offered signature. Compare equal budgets against the saved first round.
2. Require explicit cue verdicts and reasons. Retry only missing or disputed fields independently. Keep unresolved instructions out of the ready set.
3. Separate implement, fixed support, wearable contact and joint motion in the evidence model. Test ambiguous bar, rack, vest and cyclic readings against genuine missing hardware controls before changing acceptance.

Reproduce the candidate trace from the repository root with PYTHONPATH=benchmarks/exercise_generalization:. and the project Python running coverage_trace.py in this directory. The script uses the configured model identifier for cache keys and makes no live requests. It rewrites only the two trace outputs. The cue, warning and alias assessments are separate investigations.
