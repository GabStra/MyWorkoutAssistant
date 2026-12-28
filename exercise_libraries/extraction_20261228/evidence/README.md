# Physical evidence and planning checks

The comparison uses DeepSeek V4.1 Flash through OpenCode Go. It leaves the installed library unchanged. [Recomputed scores](scores.json) and [full decision records](updated_report.json) are separate from app data.

## Same 204 candidates

| Measure | Previous replay | Updated replay |
|---|---:|---:|
| Passed | 149 | 144 |
| Blind review judged acceptable among passes | 143 | 137 |
| Uncertain among passes | 6 | 7 |
| Known cue issues among passes | 0 | 0 |
| Held for review | 54 | 59 |
| Rejected | 1 | 1 |
| Evidence requests | 90 | 150 |
| Evidence seconds | 29.67 | 54.54 |

The [previous replay](../plan_benchmark/revised_summary.json) and [updated run](updated_stats.json) started from copies of the same pre-benchmark cache with ten workers. Times cover evidence collection and publication. Ten descriptions changed after recompiling the plans. Their independent cue reviews used [ten additional requests](refresh.json) in 1.95 seconds before the evidence timer started. The previous benchmark reused the other 194 instructions. Neither timing is a full generation. Cache misses for changed text, targeted checks and model variability all affect the comparison.

The new replay held all five known cue issues, including the missing low-end load position and conflicting grip. The held exercise with a planned moving joint and a fixed joint in the instructions illustrates the difference between movement and maintaining a position. The reviewer now sees only the disputed movement and execution text. Earlier, an endorsement of isometric stabilization could clear a claim about active movement.

Five previous holds passed and ten previous passes were held. The latter concern two title properties, two fixed-joint disagreements, one identity, one load and support conflict, one laterality, two elbow transitions and one resistance check. A cue-quality label does not adjudicate every metadata, identity or equipment question. Five incomplete pairs were unscored and none passed. A [second replay](incremental/updated_report.json) using a warmer cache also passed 144, with six uncertain passes. Different candidates can move in either direction.

## Workout selector

The same 79 solved exercises were used for each comparison. The production selector received canonical training roles. Progression evidence increased from 0 to 79, demand or stabilizer signals from 0 to 78, and stabilizer hints from 0 to 63. Candidate substitution pairs increased from 21 to 39. The earlier, more expensive optional metadata approach had 19 progression hints, 36 signals and 24 pairs. Pair counts measure shortlist availability only. Dose, training role, history and equipment checks still apply.

## Stability and limitations

The [three independent title captures](transfer.json) held cue identities fixed. Re-scoring the stored alternatives with the final property comparator caught both known title issues on every capture. Additional flags among acceptable cues were 1, 4 and 0, compared with 0, 3 and 0 previously. Uncertain flags were 1, 2 and 1. Use [the scoring script](score.py) for the final results because the raw captures include preliminary decisions before fixing inconsistent alternative handling. The stricter model still overstates some conventional techniques. These are review requests, never automatic rejections. This diagnostic sample is too small to establish general accuracy.

[Controlled trace repair](trace_mutations.log) restored 490 out of 490 single defects across 164 complete archived readings. The test supplied only the correct missing data. It establishes that the repair preserves the rest of the trace. It does not measure live recovery accuracy.

## Fresh equipment sample

One cold discovery pass offered up to ten plans per scope over all seven equipment scopes without catalogue seeds. It yielded 34 candidates, 22 passes, 358 requests and 180 seconds. The blind review identified 31 acceptable, two ambiguous starts and one action reversal. The reversal was already held for other reasons. The new directional check now catches the actual contradiction. The ambiguous starts were made explicit and cable travel now identifies the moving attachment in the directional cue template.

The [final cached rerun](recheck/coverage.json) returned 33 candidates, 23 passes, 10 reviews and zero generation failures. All 23 passes had complete spatial readings and acceptable blind cue labels. All ten holds also had acceptable cue labels. The rerun used 67 requests in 78 seconds, with reuse of prior intermediate results. Names and membership changed during rediscovery. Every changed name or cue received a separate blind assessment before scoring. The accessory-only scope produced no candidates. This is a bounded sample, not a complete replacement library or a second independent cold benchmark. The sample informed subsequent fixes, so its final results should not be extrapolated.

Run `PYTHONPATH=. .venv-linux/bin/python exercise_libraries/extraction_20261228/evidence/score.py` from the checkout to verify the scores without remote calls. [Focused test log](tests.log) · [Blind sample](blind.json) · [Original labels](labels.json) · [Final isolated sample library](recheck/library.json)
