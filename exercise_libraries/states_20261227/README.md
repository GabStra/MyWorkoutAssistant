# Initial state, working transition and endpoint

**The production bottleneck is earlier in duplicate detection.** All seven missed catalogue links stopped before the state comparator. No change at this stage alone could have recovered them on the frozen replay.

## Catalogue trace

The [production trace](funnel.json) follows all 19 independently labeled duplicate pairs through the real review functions. Twelve reached the final relationship check and were retained. Of the seven misses, three stopped at the first confirmation (two ring row pairs and a cycling pair), one at reverse confirmation (weighted ring holds), and three after both confirmations. Two had different load bindings (dumbbell rows and wheel variations). One had conflicting alternating and bilateral signatures (cycling). These are reasons for review, not evidence that the guards should be removed. Recheck the underlying labels and equipment bindings before changing linkage.

All four replay outputs and the score file matched the preceding version byte for byte. Of 530 entries, 114 of 119 issues were flagged and 11 of 370 valid entries flagged. The 41 uncertain cases remain excluded. Diagnosis matched 101 of 114 detections. Duplicate recovery stayed at 12/19 with one extra link. Wording consistency stayed at 163/168 with one repeat flip. No published library changed.

## Controlled comparison

| Version | Direct | After paraphrase | Equivalent pairs incorrectly split |
|---|---:|---:|---:|
| Previous, 232 | 218 | 177 | 2 |
| New reader everywhere with old comparator, 232 | 219 | 173 | 2 |
| Selective state comparison, 232 | 218 | 179 | 2 |
| Previous, blind 20 | 18 | 14 | 2 |
| Selective state comparison, blind 20 | 18 | 14 | 2 |

The [paired changes](summary.json) were A17 and Y06, both opposing travel during effort. No new detection depended on an endpoint. There were no lost detections. The independent [blind set](inputs/blind.json) and candidate were [hashed](frozen.sha256) before candidate scoring. Identical prompts reused cached responses. New prompts ran live. The [previous](previous-coverage.log) and [current](coverage.log) counts include cached logical requests. The candidate added 66 state reads and avoided 15 pair reviews, increasing requests from 2,679 to 2,730 on the 252 triplets. This does not demonstrate a meaningful gain on unseen cases.

## Evidence and limits

The reviewer indexes cited facts by stage, actor, side, property and landmark. Maintained conditions apply across the stroke. Return motion cannot supply the endpoint. Missing and ambiguous values do not prove contradictions. The comparator evaluates all shared properties in the aligned excerpts and retains the differences. The existing alignment and event checks still decide which pairs qualify. Only unresolved comparisons request an explicit second reading of the start, effort and turnaround.

A [diagnostic replay](diagnose.log) treating any raw state disagreement as decisive incorrectly separated 37 of 232 equivalent pairs. Literal quotes can still carry incorrect model labels. The final version requires alignment with the event. The previous and reader-only implementations are pinned under before/ and reader/ for controlled replay.

Run `bash exercise_libraries/states_20261227/check.sh` from the repository root with the local environment and saved response caches. The [checks](checks.log) cover 373 tests, the caller fixture, frozen comparisons, catalogue outputs and scores.
