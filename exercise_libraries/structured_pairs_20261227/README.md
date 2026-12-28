# Structured relationships in duplicate review

The advisory catalogue check now reads only proposed duplicate links with differing descriptions. Both exact signature and reviewed matches use the same check. Each distinct description is read separately, without the title or the other candidate. Each accepted fact requires a typed value, actor, side, phase, landmark where applicable and a literal source excerpt. The parser validates model output after generation. A missing or malformed fact supplies no veto. A deterministic comparison proposes differences. Only a difference confirmed with quotes from both descriptions can cancel a link. The audit records that proof in duplicateDifferences. Publication rules and library contents are unchanged.

## Comparison

Each triplet has an original, an equivalent paraphrase and a materially different variant. Each cell compares the existing signature veto with the signature plus the new check. This isolates the ability to distinguish candidates, separate from finding or linking them.

| Set | Different variant detected | Detected via paraphrase | Equivalent pair wrongly vetoed |
|---|---:|---:|---:|
| Historical 20 | 9 → 13 | 4 → 9 | 0 → 0 |
| Prior 12 | 2 → 6 | 1 → 6 | 0 → 0 |
| Fresh blind 20 | 1 → 3 | 1 → 2 | 0 → 0 |

An independent author supplied [20 new triplets](blind.json). The implementation and blind input hashes were frozen before scoring. See [blind decisions](blind-results.json), [stage counts](diagnosis.log) and [frozen hashes](frozen.sha256). The blind set includes different kinds of relationships from earlier tests. It is a small challenge set, not a population estimate.

All 60 blind descriptions returned at least one valid fact. Only three of the 20 direct contrasts produced comparable conflicting facts. The verifier confirmed all three and rejected one spurious conflict between equivalent descriptions. The same check rejected six spurious conflicts on the earlier sets. Examples of misses include B03, where step direction was attached to leg versus foot, B05, where simultaneous timing was omitted, and B08, where a pause was not bound to an endpoint. Normalizing the role within an action and representing ordered events are the next priorities. Globally treating foot and leg as interchangeable would erase genuine contact differences.

## Catalogue and wording replay

All four catalogue decision files and [scores](scores.json) matched the preceding ownership benchmark. Across 530 rows, 114 of 119 issues were flagged, 11 of 370 valid rows were flagged and 41 uncertain rows were excluded. Diagnosis matched in 101 of 114 detections. Duplicate recovery remained 12 of 19 with one extra link. The wording benchmark remained at 163 of 168 with one repeat flip. The live model supplied 26 independent catalogue readings and two verification responses on top of cached earlier requests. The blind test used fresh model responses. No full library was regenerated.

Run `bash exercise_libraries/structured_pairs_20261227/check.sh` from the repository root with the local virtual environment and caches. See [verification](checks.log) and [model request counts](prod.log). For stage counts run `PYTHONPATH=benchmarks/exercise_generalization:. .venv-linux/bin/python exercise_libraries/structured_pairs_20261227/diagnose.py`.
