# Independent working movements

The catalogue reviewer now selects effort and hold events from each description's existing independent reading before pair comparison. Only literal excerpts from the execution cue qualify. It keeps phase, actor, side and source order. When the initial event is shared and the two working sequences differ, the reviewer compares those sequences with both instructions in view. New conflicts still need citations and a separate change check. A timing reversal on reconsideration requires an order or timing assertion.

| Triplets | Direct detection | Detection after paraphrase | Equivalent pairs incorrectly split |
|---|---:|---:|---:|
| Previous 172 | 160 → 161 | 119 → 122 | 1 → 1 |
| Fresh blind 20 | 19 → 19 | 16 → 16 | 0 → 0 |
| Combined 192 | 179 → 180 | 135 → 138 | 1 → 1 |

The earlier reviewer and current code used the same saved responses for identical prompts. New prompts ran live. The [fresh set](inputs/blind.json) was independently authored and [hashed with the code](frozen.sha256) before scoring the revision. No fresh cases were used to change the code. See [paired changes](summary.json) and [blind results](working-results.json).

The direct gain was P07. Paraphrase gains were P18, C02 and F20. No detections were lost. An early version incorrectly separated P14 because a joint assertion was followed by a timing verdict. Giving both reviewers the stroke lists introduced a second false split on P13. The final version keeps the second check independent and requires agreement on timing when revisiting a shared event.

The [stage replay](stages.log) shows why the blind paraphrase score did not improve. On W09 the focused comparison recovered an opposing turn, but verification labeled it unchanged. It also labeled the elbow angle in W13 and posture in W18 unchanged. W17 never established an exclusion. The one direct miss was W05, simultaneous versus alternating action. The prior 20-case validation set also remained at 8/20 paraphrased. These results do not establish better generalization.

The four catalogue replays (530 exercises) and scores matched the previous version byte for byte. They used seven additional model responses. There were 114/119 known problems flagged, 11/370 valid entries flagged, 41 uncertain cases excluded, 101/114 matching diagnoses and 12/19 duplicates detected with one extra link. Wording consistency stayed at 163/168 with one repeat flip. No published library changed.

Run `bash exercise_libraries/working_20261227/check.sh` from the repository root using the local environment and saved caches. The [verification log](checks.log) covers 359 focused tests, caller verification, paired replays, hashes and catalogue comparisons. To reproduce the stage trace run `PYTHONPATH=benchmarks/exercise_generalization:. .venv-linux/bin/python exercise_libraries/working_20261227/stages.py validation working`.
