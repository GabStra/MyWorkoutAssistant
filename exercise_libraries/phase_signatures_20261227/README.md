# Phase-aware duplicate comparison

Signature cues and reviewed events now share the same physical fact representation, role normalization and comparison of incompatible values. Explicit properties such as grip, contact, limb participation and load position are scoped to the phase in which they occur. The exact-match path still requires positive evidence. In particular a vertical pull needs a shared grip in a matching phase. No exercise names or IDs are used in these rules.

## Paired replay

Each triplet contains an original description, a paraphrase and a materially different variant. The first two columns count detected differences. The last counts equivalent pairs incorrectly rejected. Each cell compares the immediately preceding event validator with this version.

| Set | Direct | Paraphrased | False vetoes |
|---|---:|---:|---:|
| Historical 20 | 16 → 16 | 14 → 14 | 0 → 0 |
| Prior 12 | 11 → 11 | 11 → 11 | 0 → 0 |
| Previous blind 20 | 17 → 17 | 10 → 10 | 0 → 0 |
| Event blind 20 | 18 → 18 | 14 → 14 | 1 → 0 |
| Fresh blind 20 | 17 → 17 | 11 → 11 | 0 → 0 |
| All 92 | 79 → 79 | 60 → 60 | 1 → 0 |

The only changed verdict was E15. A neutral grip at setup is compatible with supination later in the lift. The independent [new set](inputs/blind.json) was hashed before scoring. The previous version collected the new model responses and the frozen candidate reused them to isolate the code change. See [paired counts](summary.json) and [input hashes](frozen.sha256).

Every new contrast reached initial review. Of the nine missed paraphrased contrasts, four were called equivalent initially, one lacked a usable verdict and four were called equivalent on reverse review. The three direct misses involved a change of supporting hand, timing of a press relative to a step, and the initial wrist movement. See [stage counts](review-stages.log). These pairwise tests do not measure catalogue retrieval.

## Historical library

All 530 statuses and duplicate peers were unchanged. The review flagged 114 of 119 known issues and 11 of 370 valid entries. The 41 uncertain cases remain outside precision and recall. Diagnosis matched in 101 of 114 detections. One duplicate explanation changed and [independent review](assessed.json) confirmed it still identified the correct peer and mechanism. Duplicate recovery stayed at 12 of 19 with one extra link. The wording check remained at 163 of 168 with one repeat flip. No library entries changed.

Run `bash exercise_libraries/phase_signatures_20261227/check.sh` from the repository root with the local environment and caches. The [verification log](checks.log) covers 336 tests, the caller fixture, old and new results, scores and input hashes. To inspect the two verifier stages run `PYTHONPATH=benchmarks/exercise_generalization:. .venv-linux/bin/python exercise_libraries/phase_signatures_20261227/review_stages.py`.
