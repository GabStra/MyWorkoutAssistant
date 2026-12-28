# Aligned physical event comparison

The catalogue reviewer still reads each description separately. It requests alignment only when both sides supply distinct functional roles or the order of unique events changes. The model now returns an actor, phase, property, a concrete event, two source excerpts and an evidence label for each side. The code checks the schema and citations, then accepts only a required versus excluded event. A second structured check classifies the change as a substitution, reversal or change of order. Unchanged and unknown results do not veto a duplicate link.

Setup and execution own the comparison. A joint summary cannot supply a missing quote. Timing checks retain the event anchor. Other properties are checked without showing the proposed interpretation. Both checks use the same model. A literal excerpt can still be interpreted incorrectly.

## Paired benchmark

Each triplet contains an original prescription, a paraphrase and a materially different variant. The first two columns count detected differences. The last counts equivalent pairs incorrectly rejected. Each cell compares the preceding phase-aware validator with the final revision. Pairwise comparison is measured separately from catalogue retrieval.

| Set | Direct | Paraphrased | False vetoes |
|---|---:|---:|---:|
| Historical 20 | 16 → 16 | 14 → 13 | 0 → 0 |
| Prior 12 | 11 → 12 | 11 → 9 | 0 → 0 |
| Earlier blind 20 | 17 → 17 | 10 → 15 | 0 → 0 |
| Event 20 | 18 → 20 | 14 → 14 | 0 → 0 |
| Phase 20 | 17 → 19 | 11 → 14 | 0 → 0 |
| **Earlier 92** | **79 → 84** | **60 → 65** | **0 → 0** |
| First new 20, revisited | 19 → 19 | 15 → 14 | 0 → 1 |
| Independent confirmation 20 | 16 → 19 | 14 → 17 | 0 → 0 |
| **All 132** | **114 → 122** | **89 → 96** | **0 → 1** |

Only the confirmation set was unseen by the final revision. On the [first blind run](trial/first-run/summary.json), detection fell from 19 to 15 direct and 15 to 14 paraphrased, with one false veto. That exposed an asymmetry when the event was required by the second description and excluded by the first. The revised comparison makes ownership explicit and uses the event assertion as an anchor only for timing and order. The first set became development data. Its remaining false veto, A07, compares travel relative to a cable stack with travel in body coordinates.

The code was frozen before scoring the [independently authored confirmation set](inputs/confirmation.json). The two versions used the same inputs and independent readings. Changed model requests were run live and saved for offline verification. On confirmation, direct detection gained three with no losses. Paraphrase detection gained four and lost one. C02 missed the timing of a reach relative to a hinge in both descriptions. C01 and C03 missed the moving or supporting segment in the paraphrase. See [paired changes](summary.json), [confirmation evidence](confirmation-results.json) and [stage counts](stages.log).

## Historical catalogue

The four full replay files and the score file matched the previous version byte for byte. Of 119 known problems 114 were flagged. Eleven of 370 valid entries were flagged, giving 91.2% precision and 95.8% recall. The 41 uncertain cases remain outside both metrics. Diagnosis matched in 101 of 114 detections. Duplicate recovery stayed at 12 of 19 known pairs with one extra link. The wording benchmark stayed at 163 of 168 with one repeat flip. These comparisons do not change candidate retrieval or publication.

Run `bash exercise_libraries/aligned_20261227/check.sh` from the repository root with the local virtual environment and saved response caches. The [verification log](checks.log) covers 343 focused tests, the production caller fixture, hashes, version comparisons and score reproduction. No exercise library was regenerated or modified.
