# Physical evidence review, 27 December 2026

Compared with the immediately preceding validator in `../relations_20261227`, using identical definitions and labels. See [comparison.json](comparison.json) for the direct comparison. The standard [scores.json](scores.json) also includes the older benchmark reference. A detection includes both REVIEW and REJECT. No library entries changed.

| Cohort | Problems detected before → after | False alarms before → after | Correct diagnoses before → after |
|---|---:|---:|---:|
| Previous, 296 | 67 → 67 of 70 | 2 → 2 | 59 → 61 |
| Fresh, 85 | 17 → 18 of 19 | 4 → 4 | 15 → 16 |
| Holdout, 85 | 18 → 19 of 19 | 9 → 5 | 14 → 15 |
| Live, 64 | 10 → 10 of 11 | 1 → 0 | 9 → 9 |
| Total, 530 | 112 → 114 of 119 | 16 → 11 of 370 | 97 → 101 |

41 uncertain labels were excluded from precision and recall. Both versions flagged 14. Precision improved from 87.5% to 91.2%, recall from 94.1% to 95.8%, and diagnosis accuracy among detected problems from 86.6% to 88.6%. Five diagnoses were partial and eight unrelated. Changed explanations were independently reviewed. See [judgments.json](judgments.json).

## What changed

Field challenges now require evidence from the disputed field. Uncertain reviews retain a specific explanation as an evidence gap. A misleading combined title now gets a review, and a reversed movement phase is caught. The validator separates a proposed execution from source instructions, a bracing foot from a platform load, optional furniture from required equipment, and a hand-controlled accessory from a separately loaded implement. Those distinctions cleared five false alarms.

Five misses remain across the four cohorts. They are Barbell Atlas Stone Lift, Ring Inverted Row, Weighted Vest Ring Dip Hold, Weight Vest Burpee and Spin Bike Alternate-Leg Drive.

## Generalization

- On the final independently written [16 support cases](final-blind-results.json), the validator requested a rating for 7 of 8 standing loads, up from 4. Neither version asked on the other 8. Exact role identification improved from 5 to 8 of 16. P10 still missed a standing load. Earlier blind, unseen and safety sets were development checks.
- Missing details no longer imply contradictory movements. Duplicate links stayed unchanged with 12 of 19 reference pairs recovered and one extra link. On 20 comparison triplets, false vetoes of equivalent descriptions fell from 3 to 0. Direct differences detected rose from 8 to 9, but differences detected through paraphrases fell from 6 to 4. On 12 additional triplets both versions caught only 2 differences directly and 1 through paraphrases.
- Across seven wordings of 24 movements, 163 of 168 decisions were correct. Repeating the original wording flipped one decision.

## Reproduce

From the repository root run `bash exercise_libraries/ownership_20261227/check.sh` with the local virtual environment and saved response caches. The four cohorts were replayed with cached model responses, including newly collected responses for changed requests. This measures the same candidates, without regenerating the library. See [checks.log](checks.log) for the focused suites, replay, wording checks and production caller fixture.
