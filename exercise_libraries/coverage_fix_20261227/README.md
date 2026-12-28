# Coverage and physical consistency • 27 December 2026

The fresh structured sample covered 35 primary equipment and pattern combinations, up from 25. The broader generator kept 51 independently accepted entries, up from 38, while covering four fewer combinations. Both paths remain available. No active library changed.

| Sample | Entries | Plan combinations | Combinations with approved pattern metadata | OK | Uncertain | Issue | False alarms | Generation + review requests |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [Structured control](../unified_20261227/solver/audit.md) | 48 | 25 | 21 | 40 | 7 | 1 | 0 | 450 + 683 |
| [Fresh structured](fresh/audit.md) | 45 | 35 | 30 | 41 | 4 | 0 | 4 | 478 + 635 |
| [Broad control](../unified_20261227/result/audit.md) | 66 | 45 | 42 | 38 | 15 | 13 | 5 | 155 + 357 |
| [Broad replay](verified/audit.md) | 59 | 41 | 39 | 51 | 8 | 0 | 7 | 219 + 285 |

The broad comparison used identical 74 selected names. The structured run used fresh model responses with the same model, equipment and seven-scope request. Its candidates differ from the control. Counts include cache hits and exclude experimental runs. A false alarm is a non-PASS among independently accepted entries. Recall is undefined on samples with zero confirmed issues.

## What changed

- Within the fresh selection, ranking the same approved options raised initial equipment-pattern coverage from 45 to 52 combinations at the same 71 slots. One refill attempted 18 additional options and returned three more candidates before later checks. The 51 emitted candidates lost two in feasibility review and four in planning review. The 45 retained entries gained 17 combinations and lost seven versus the previous structured sample. Examples include paired-load rows and squats, wearable walking and ring pulling. Accessory vertical pulls and cable isolation were among the losses.
- Of the independent physical readings, 33 matched all required compact claims and passed to the support and fidelity checks. One explicit objection went to review. Other cases retained the detailed assessment. Bodyweight percentages for new bases are estimates, not measured forces.
- The broad run added Cable Pulldown to Isometric Hold and Weight Vest Bear Crawl. Nine old names were absent. Eight were withheld and one equivalent cycling prescription retained its other timer in the [coverage report](verified/report.json). See [full name differences](results.json). Names alone can change between runs.
- The [prior 61-entry review](release/blind.json) exposed two remaining issues. The final gate withheld a forward press against a supported torso's own weight and an unlinked pad. All 59 survivors were checked for exact blind projection equality before transferring the independent labels. This broad sample informed development. It is not a new holdout.
- Of 727 frozen decisions, 726 stayed identical. Blind row 24 changed from PASS to REVIEW because a bar pad was specified but only a bench was linked. Its existing OK label is preserved, adding one false alarm. The four-cohort score file was unchanged.

## Evidence and limits

Two independent model reviewers saw equipment and anonymized row numbers with names, cues and training metadata, without automatic verdicts. The more cautious verdict was retained on two disagreements. No exercise was physically tested. Uncertain entries still need review, and rejection can remove viable movements. This sample measures neither exhaustive coverage nor clinical safety.

From the checkout use the saved caches and the benchmark model setting with the project Python environment.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:.
q=exercise_libraries/coverage_fix_20261227
python "$q/fresh/run.py" --offline
python "$q/verified/run.py" --offline
python "$q/replay.py" --verify
python "$q/results.py"
```

The scorer checks frozen decision inputs, the exact library projection, raw and consumer-loaded profiles and the matched broad candidate list. Intermediate broad, final, checked and release folders preserve trial responses used for replay.
