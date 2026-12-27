# Physical relationship replay

The frozen validator compares start and movement separately. It checks anatomical landmarks by axis, limb states, support surfaces and arm travel. Ambiguous values are omitted. Additional corroborated evidence can retire a specific hand-count or impact objection. No exercise names or benchmark IDs enter these rules.

## Paired results

| Input | Prior | Candidate |
|---|---:|---:|
| Original and A/B correct | 71/72 | 71/72 |
| C correct | 23/24 | 23/24 |
| D correct | 21/24 | 23/24 |
| E correct | 21/24 | 24/24 |
| Fresh F correct | 22/24 | 22/24 |
| New scenarios with original vs foil veto | 6/20 | 8/20 |
| New scenarios with paraphrase vs foil veto | 5/20 | 6/20 |
| Incorrect veto of equivalent wording | 3/20 | 3/20 |

A through E were available during development. F is new wording for familiar movements. A second reviewer corrected seven rewrites before scoring. The prior version generated the cached reads. The candidate replayed those exact responses. Both missed the trunk resistance direction and the two coordinated joint actions stated in one clause. Neither raised a false alarm on F.

The separate 20 new scenarios isolate the production signature comparison without inventory, traces or model judgments. A missing veto is inconclusive. Only 3/20 candidate scenarios and 2/20 prior scenarios rejected both foil comparisons while allowing the equivalent pair. Support changes remain particularly weak. No post-test tuning.

All four historical score summaries match the preceding semantic run. Of 530 records, 41 have uncertain labels. Among the others there were 112/119 issues detected, 16 false alarms and 97/112 matching diagnoses. The separate 73-row catalogue replay produced identical review changes.

## Reproduction

Run at repository root using the existing local cache and virtual environment.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:.
n=exercise_libraries/relations_20261227
d=exercise_libraries/semantic_20261227
b=benchmarks/exercise_generalization
py=.venv-linux/bin/python
sha256sum -c "$n/frozen.sha256"
bash "$d/tests.sh"
"$py" "$n/replay.py" --verify
"$py" "$b/score_four.py" "$n" --judgments "$d/judgments.json" | cmp - "$n/scores.json"
"$py" "$b/consistency.py" "$n" final source a b repeat c d e f
"$py" "$b/score_consistency.py" "$n/final"
"$py" "$b/score_relations.py" "$n/blind_pairs.json" | cmp - "$n/final/pairs.json"
PYTHONPATH="$n/pre:$PYTHONPATH" "$py" "$b/score_relations.py" "$n/blind_pairs.json" | cmp - "$n/baseline/pairs.json"
```
