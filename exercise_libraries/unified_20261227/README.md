# Physical plan comparison, 27 December 2026

Both generation paths now project planning fields from physical choices and store movement, equipment and prescription separately in the coverage report. The broad path proposes a plan and cues together. The solver constructs the plan before rendering cues. Independent review can withhold unsupported fields. Catalogue review is advisory. No active catalogue was replaced.

## Matched samples

Each pair used identical selected names, equipment, request and model (DeepSeek V4.1 Flash). The broader comparison reuses the previous inventory. The structured comparison starts with a new live inventory. These samples cover seven equipment scopes and are not exhaustive. Different candidate pools prevent direct comparisons between paths.

| Run | Candidates | Output | OK | Issue | Uncertain | Caught | Missed | False alarms | Generation + review calls |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| [Broad control](../canonical_movement_20261227/revised/audit.md) | 74 | 70 | 42 | 17 | 11 | 6 | 11 | 9 | 144 + 331 |
| [Broad updated](result/audit.md) | 74 | 66 | 38 | 13 | 15 | 3 | 10 | 5 | 155 + 357 |
| [Structured control](structured/library.json) | 49 | 49 | — | — | — | — | — | — | 446 + 752 |
| [Structured updated](solver/audit.md) | 49 | 48 | 40 | 1 | 7 | 0 | 1 | 0 | 450 + 683 |

The broad run gained Cable Bulgarian Split Squat and Cable Triceps Pushdown. It lost Back Squat From Rack (unlinked bar), Cable Lat Pulldown (unconfirmed attachment), Cable Pulldown to Isometric Hold (inconsistent elbow action), Cable Standing Chest Press (missing station and handles), Dumbbell Renegade Row (load count) and Weight Vest Bear Crawl (target outside primary choices). The structured run withheld One-Arm Dumbbell Suitcase Carry because its primary target was unconfirmed.

The broad run has four fewer OK results and four more uncertain results. Its issue recall fell from 6/17 to 3/13. The structured run missed the primary muscle assignment on Barbell Bent-Over Row. No independent control labels were collected for the structured sample. Retain the current discovery default. A future comparison should require preserved coverage and test whether the same movement, support and joint actions are actually expressed by the cues. A valid plan can still describe the wrong movement.

## Evidence and limits

Two independent model reviewers saw equipment and exercise projections without automated verdicts. Unchanged projections from the immediately preceding broad trial reused independent assessments. Seven changed entries were reassessed. The final adjudication was frozen before automated scoring. Optional missing planes and durations alone do not establish contradictions. Review disagreements and uncertain cases remain in each run's a.json, b.json and final.json. These judgments are subjective. Each non-PASS is an alert and uncertain labels are excluded from error counts.

Calls are logical requests including exact cache hits. Counts do not measure billed cost or cold latency. Identical prompts may return different answers across live runs. The solver replay uses its own saved response first. Its current-report.json records the final prescription intent from the existing solver mode. All library content and mechanical, execution and catalogue decisions reproduce offline.

[Results](results.json) include six historical cohorts with 727 unchanged status and duplicate-link decisions. This checks review regressions on existing rows, not regeneration. [Detailed scoring](scores.json) uses the historical benchmark's reference judgments.

## Verification

Run from the checkout with the local Python environment and saved response caches. The scripts use the model setting captured in settings.json.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:.
z=exercise_libraries/unified_20261227
python "$z/result/run.py" --offline
python "$z/solver/run.py" --offline
python "$z/structured/run.py" --baseline --offline
python "$z/replay.py" --verify
python "$z/results.py"
```

The scorer checks frozen inputs, both raw and consumer-loaded planning profiles, retained IDs, muscle sets and blind projections. The local benchmark folders also contain experimental cache dependencies.
