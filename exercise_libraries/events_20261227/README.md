# Event comparison in duplicate review

The previous comparison used only opposed values for the same actor, side, phase and property. This version also keeps the exact source excerpts attached to each fact and orders them by mention. It groups distal and whole-limb descriptions for travel, timing and participation while preserving the original contact sites. Repeated excerpts are ambiguous. A difference in mention order is a question for the verifier, never proof of a different movement.

New event questions require evidence on both sides. A veto requires a cited difference in setup or execution and a second check in reversed order without the proposed interpretation. Both checks use the same model. Agreement reduces errors but cannot guarantee correctness. Existing direct contradictions retain the previous review path. The catalogue review remains advisory.

## Controlled comparison

The previous implementation is in [before](before). Both versions used the same descriptions, same extraction responses and same signature checks. A triplet contains an original prescription, a paraphrase and a materially different variant. Higher detection is better. A false veto means rejecting the equivalent paraphrase. These are pairwise tests after retrieval, so they cannot measure the ability to find missing candidates.

| Triplets | Direct before → after | Paraphrased before → after | False vetoes before → after |
|---|---:|---:|---:|
| Historical 20 | 13 → 16 | 9 → 14 | 0 → 0 |
| Prior 12 | 6 → 11 | 6 → 11 | 0 → 0 |
| Previous blind 20 | 3 → 17 | 2 → 10 | 0 → 0 |
| Fresh blind 20 | 5 → 18 | 4 → 14 | 1 → 1 |

No earlier hit was lost. See the [paired changes](summary.json) and [fresh decisions](unseen-results.json). The independent author restored the blind file after a filename collision with the 85-row replay. The SHA-256 matched the original before either version scored it. The generator and comparisons were frozen before the blind run.

Of the 13 fresh direct gains, 10 came through comparing changed excerpts and three through order questions. Of the 10 paraphrased gains, nine came through changed excerpts and one through order. Normalizing the actor alone produced no additional confirmed blind hits. These are counts by the first question asked, not independent causal estimates. See [stage counts](stages.log).

Two direct misses concern the timing of ankle motion and the starting direction of a trunk turn. Six paraphrased differences were missed. E15 remains a false veto in the earlier signature check. It compares supination during the lift with a neutral starting grip. Both descriptions prescribe the same change. The new stage raises no veto on this pair. No rules were added for the blind cases.

## Catalogue and wording

All 530 catalogue outputs matched the previous run byte for byte. Of 119 known problems 114 were flagged. Eleven of 370 valid entries raised alarms. The 41 uncertain cases remain outside the precision and recall calculations. Duplicate retrieval remained at 12 of 19 known pairs with one extra link. The wording score remained 163 of 168. Eleven additional model requests were used for the four catalogue cohorts. No library was regenerated or modified.

The initial ordered extraction trial required another model call for every description and gained only one paraphrased hit across the earlier sets. Reusing the existing citations gave better coverage. A trial using joint summaries for event verification incorrectly split a known duplicate. Restricting new verdicts to setup and execution restored it. Checking in both directions removed two false vetoes at the cost of some sensitivity.

Run `bash exercise_libraries/events_20261227/check.sh` from the repository root with the local virtual environment and saved caches. The [checks](checks.log) include 328 focused tests, the production caller fixture, frozen hashes, paired scores and the four cohort comparisons.
