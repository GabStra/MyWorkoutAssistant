# Physical property comparison

The reviewer compares independently cited properties before requesting a pair judgment. A decision needs matching actor, phase, side, property and reference landmark, with one value per side in the aligned excerpts. Opposites use the existing physical vocabulary. A maintained joint angle can coexist with motion elsewhere. When the readings suggest a maintained bend versus flexion or extension, each execution cue is checked separately for fixed versus changing angle. Both readings must agree with the original phase, side and source evidence. Ambiguous cases retain the existing reviewer.

| Triplets | Direct detections | Paraphrased detections | False separations |
|---|---:|---:|---:|
| Historical 192 | 180 → 180 | 138 → 140 | 1 → 1 |
| Fresh blind 20 | 20 → 20 | 16 → 16 | 1 → 1 |
| All 212 | 200 → 200 | 154 → 156 | 2 → 2 |

The [paired changes](summary.json) show two recovered distinctions, opposing trunk rotation (W09) and a maintained elbow bend versus active flexion (W13). There were no lost detections. The independent [blind set](inputs/blind.json) and candidate code were hashed before candidate scoring. Identical requests reused saved responses. New requests ran live.

The [coverage replay](coverage.log) found 13 historical decisions made by the new comparator, six individual angle reads and 343 remaining pair judgments. All 40 final judgments on the fresh set went to the fallback. There is no demonstrated gain on unseen cases. The [blind results](properties-results.json) still miss planted-leg identity (X01), movement relative to an anchor (X02), which segment moves (X07), and forearm rotation (X17) after paraphrasing. X04 incorrectly separates palm up from back of hand facing down. See the [stage trace](stages.log).

An earlier variant inferred axial rotation from general trunk posture. It incorrectly separated two equivalent kneeling rollout instructions. The final version requires evidence of the property in the original readings before requesting more detail. All four catalogue outputs and scores match the previous version byte for byte. Of 530 exercises, 114/119 known problems were flagged, 11/370 valid entries flagged and 41 uncertain cases excluded. Diagnoses matched 101/114 detections. Duplicate recovery stayed at 12/19 with one extra link. Wording consistency stayed at 163/168 with one repeat flip. The published library was unchanged.

Run `bash exercise_libraries/properties_20261227/check.sh` from the repository root with the local environment and saved caches. The [verification log](checks.log) covers 365 tests, the production caller, both comparison versions, catalogue replay and hashes. For coverage run `PYTHONPATH=benchmarks/exercise_generalization:. .venv-linux/bin/python exercise_libraries/properties_20261227/coverage.py`.
