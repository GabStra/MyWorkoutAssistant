# Support ownership, relative travel and rotation

The reviewer distinguishes the limb bearing weight from the segment moving during the working stroke. It compares approach and retreat against a common anchor, including when both descriptions express relative distance. A separate, cited reading records the side and joint turning, its angular direction and the named hand surface. Code converts the back of the hand and the palm to a common orientation. A missing reading cannot establish a conflict.

The initial combined prompt changed previously correct mover assignments. The revision preserves the existing movement reader and requests independent orientation evidence for unresolved spatial comparisons and hand side or grip claims. The [coverage replay](coverage.log) counted 61 additional orientation calls on the earlier sets and 10 on the blind set. Existing model checks remain in use.

| Triplets | Direct detections | Detections after paraphrasing | Equivalent pairs incorrectly split |
|---|---:|---:|---:|
| Previous 212 | 200 → 200 | 156 → 161 | 2 → 1 |
| Fresh blind 20 | 18 → 18 | 15 → 16 | 1 → 1 |
| All 232 | 218 → 218 | 171 → 177 | 3 → 2 |

[Paired changes](summary.json) show no lost detections. Earlier gains were relative travel (A07, X02), support ownership (V07, X01) and forearm rotation (X17). The hand surface comparison corrected X04. The [independent set](inputs/blind.json) and candidate were [hashed](frozen.sha256) before candidate scoring. Identical prompts reused saved responses. New prompts ran live.

The [blind results](spatial-results.json) recovered Y03 by distinguishing a supporting foot from fingers touching a chair for balance. The remaining false separation, Y11, compared two descriptions of the same palm-up finish. Alignment classified it as an angle difference, bypassing the hand surface check. The current surface representation describes the initial orientation. Direct misses were Y01 and Y07. Paraphrase misses were Y02, Y06, Y08 and Y15. See the [stage trace](stages.log). One additional blind detection is too little to establish a reliable generalization gain.

All four catalogue outputs and scores matched the previous run byte for byte. Of 530 exercises, 114/119 known problems were flagged, 11/370 valid entries flagged and 41 uncertain cases excluded. Diagnoses matched 101/114 detections. Duplicate recovery stayed at 12/19 with one extra link. Wording consistency stayed at 163/168 with one repeat flip. The published library was unchanged.

Run `bash exercise_libraries/spatial_20261227/check.sh` from the repository root with the local environment and saved caches. The [verification log](checks.log) covers 371 tests, caller verification, hashes and both versions of the benchmarks. For coverage use `PYTHONPATH=benchmarks/exercise_generalization:. .venv-linux/bin/python exercise_libraries/spatial_20261227/coverage.py`.
