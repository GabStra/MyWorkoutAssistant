# Reference frames and moving supports

The catalogue reviewer checks an aligned event against independently extracted first-stroke evidence. It compares moving and fixed segments, projects explicit approach or retreat relative to a stationary anchor, and reconciles vertical travel with a shared prone or supine body orientation. Missing or ambiguous frames leave the existing comparison in charge. The final schema retry accepts “direction” because accepting it immediately displaced a more precise order judgment on P08. No exercise names or IDs drive the decisions.

## Paired results

Each triplet has an original, an equivalent instruction and a different variant. The first two metrics measure detection of the variant. The last counts equivalent descriptions incorrectly separated. Arrows compare the preceding aligned reviewer with this revision on the same inputs.

| Set | Original | Paraphrase | False separations |
|---|---:|---:|---:|
| Seven earlier sets, 132 | 122 → 123 | 96 → 100 | 1 → 0 |
| First 20, revisited | 18 → 19 | 8 → 11 | 1 → 0 |
| Independent final 20 | 16 → 18 | 8 → 8 | 1 → 1 |
| All 172 | 156 → 160 | 112 → 119 | 3 → 1 |

The [first blind run](first-run/summary.json) scored 18 direct, 11 paraphrased and one false separation. It became development data for checking body orientation and schema handling. Only the [final set](inputs/validation.json) was unseen by the final revision. Code and inputs were hashed before candidate scoring. Both versions reused identical model responses for identical prompts. New requests ran live. See [paired changes](summary.json) and [final evidence](validation-results.json).

The two direct gains were reversed trunk rotation (V19) and sliding versus planted hands (V20). V12 still misreads “back to a wall” and “face away from a wall” as conflicting. The [stage replay](stages.log) shows all 20 paraphrases produced valid alignments. Seven selected an event marked required on both sides, sometimes a shared setup detail. Five more failed to establish a change after the cited conflict. For example, V19 identified the attachment side and missed the turn. Next test whether independently extracting the working stroke before choosing a comparison event improves paraphrase transfer. Keep the equivalent-pair check.

## Verification

The four catalogue outputs and scores matched the previous run byte for byte. Of 530 entries, 114 of 119 problems and 11 of 370 valid entries were flagged. The other 41 were uncertain. Diagnosis matched 101 of 114 detections. Duplicate recovery stayed at 12 of 19 known pairs with one extra link. Wording consistency stayed at 163 of 168 with one repeat flip.

From the repository root run `bash exercise_libraries/frames_20261227/check.sh` with the local environment and saved response caches. The [log](checks.log) covers 354 tests, the caller fixture, hashes and offline replays. For stage counts run `PYTHONPATH=benchmarks/exercise_generalization:. .venv-linux/bin/python exercise_libraries/frames_20261227/stages.py`. No published library was changed.
