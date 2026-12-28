# Exercise generator architecture review

**Keep the existing incremental merge. Fix what it trusts before using it as the default.** The current generator already has persistence, deterministic equipment checks, an alias mechanism and a way to merge without model calls. Another catalogue or a new validator would duplicate work. The missing guarantee is that a reused exercise still has the reviewed instructions and the resources those instructions require.

## Offline baseline

The [replay](benchmark.py) uses [nine frozen inputs](frozen.json) covering the 131 previous and 94 fresh publications, both generations’ archived decisions and independent reviews. It matches labels to exact ID, title, cues and primary groups. It uses no external models.

| Strategy | Rows | Acceptable | Uncertain | Issues | Known duplicate pairs |
|---|---:|---:|---:|---:|---:|
| Previous saved output | 131 | 108 | 19 | 4 | 0 |
| Fresh saved output | 94 | 77 | 12 | 5 | 0 |
| Existing offline merge | 181 | 147 | 28 | 6 | 7 |
| Merge with reviewed aliases | 174 | 141 | 27 | 6 | 0 |
| Start with 108 acceptable previous entries, add fresh publications using aliases | 159 | 145 | 10 | 4 | 0 |
| Apply independent quality labels to both inputs before merging | 145 | 145 | 0 | 0 | 0 |

The final row is a retrospective reference set, selected using the answers. It shows 108 retained and 37 additions, not predictive accuracy. Two proposals were held. All 145 loaded through the workout library loader and a repeated merge preserved every row. The [ID list](candidate_ids.json) is a benchmark, not an installed library. Aliases were drawn from previously inspected pairs and do not establish exhaustive equivalence. The 159-row test uses no fresh quality labels for selection, but does use reviewed aliases. Its 51 additions contain 37 acceptable, 10 uncertain and four problematic descriptions. Persistence alone cannot establish quality.

The unfiltered production CLI merge ran three times in 0.663–0.726 seconds with a median of 0.714 seconds including startup. All three returned the exact Python API output. Reusing an existing record needs zero model requests. The [fresh run](../README.md) took 23m55s and 2,587 requests including recovery. These measure different jobs. The cost of discovering, checking and approving new movements remains unmeasured for an incremental live run. [Full merge results](reuse.json)

## Where trust breaks

1. **Discovery and recovery.** The production entry point delegates to generator.generate_exercise_library. Catalogue seeds and structured discovery are combined before candidate selection. Both generations started with 102 catalogue entries. New inventory beyond those seeds fell from 103 to 55. The ordinary resume also changed 157 candidates to 154. Freeze the selected input and physical plans at the first successful discovery boundary. Retry only failed work against that snapshot.
2. **Identity and review.** incremental.Update matches normalized labels and setups and preserves historical IDs. Offline merge dropped seven duplicate pairs only after supplying reviewed aliases. The prior base also wins when the new instructions differ. Keep stable IDs, store reviewed aliases, compare exact content revisions separately and queue unresolved matches. Preserve the source and decision evidence when exporting. The current CLI writes the update summary without the full source review reports.
3. **Content integrity.** workout_generator_pkg.library_profiles.binding includes whole equipment records and omits instructions. Changing every setup to the same unrelated sentence left 94 approvals usable, no warnings and 94 rows accepted by the workout loader. Renaming just the cable stripped 11 profiles. An exercise revision should include exact cues, tracking, muscle metadata, required resources, provenance and the relevant review policy version. A gear display rename alone should preserve the decision.
4. **Equipment authority.** Removing each of 12 items independently excluded exactly its linked rows from Update. The interactive import helper merged the missing item back in all 12 tests. Removing each of 17 individual capabilities kept all 94 rows in every test. In 14 tests a warning appeared. Removing the rope attachment left three explicitly rope-based entries published. Current inventory must constrain imported resources when supplied. If a necessary capability is missing, exclude the setup. If dependencies are unknown, recheck only affected records.
5. **Downstream consumption.** Update.publish removes stale profiles but keeps the definitions. The workout annotation layer validates profiles only when present. Separate historical storage from current eligibility and enforce the latter at import as well as export. Keep the existing legacy import path explicit.

The [change tests](changes.json) include a conservative comparison that checks exact saved rows and linked gear except display names. It retains all 94 for a rename and none after all setup cues change. Losing the rope sends all 11 cable rows to recheck. This over-holds unrelated movements. Persist only the capabilities each movement actually needs before narrowing that rule. The tests simulate changes to known gear. They do not prove generalization to new hardware.

## Which checks earn their place

The full publication replay reproduced every archived decision on 152 fresh and 182 previous re-screened rows with movement plans. Earlier exclusions stay fixed. Each experiment changes one decision input, holding other archived observations fixed. Disabling cycle decisions reuses neutral outcomes. Removing metadata adjudication still runs the underlying discrepancy checks. [All counts](gates.json)

| Check withheld | Fresh newly admitted | Previous replay newly admitted | Decision |
|---|---|---|---|
| Cycle evidence | 18 acceptable, 2 uncertain, 7 issues | 10 acceptable, 1 uncertain, 2 issues | Keep. Fix false initial-state assumptions. One previous acceptable row also lost eligibility. |
| Title requirements | 1 acceptable | 1 acceptable, 1 uncertain, 2 issues | Keep |
| Identity links | 2 acceptable | 4 acceptable, 2 issues | Keep. Cue review alone cannot certify uniqueness. |
| Spatial review | None | 3 acceptable | First candidate for a targeted comparison on unseen contact and direction errors |
| Metadata adjudication | 1 acceptable | 2 acceptable | Also loses 3 fresh and 5 previous passes. Keep until a replacement is measured. |

The blind review found 44 withheld fresh rows with acceptable instructions and no clear primary mismatch. It did not grade every tracking, secondary-muscle or duplication decision. Avoid releasing them as a batch. For example, the bench press cue describes a reset at the top, while the lowering trace starts with bent elbows and ends bent. Reconcile the start evidence before judging closure.

## Smallest next change

1. Implement a shared eligibility check at incremental publication and workout import. Bind reviewed content to a revision, keep user inventory authoritative and return a reason when review is needed. Require unchanged rows to preserve IDs and cues, display-only edits to retain approval, and changed cues and missing attachments to fail closed. Verify with the frozen changes above.
2. Make discovery additive against the eligible base. Snapshot inventory, preserve decisions and route only novel, materially changed or disputed rows to models. Measure actual end-to-end calls by stage, distinguishing attempted calls, retries, successful responses and approved additions.
3. Keep the current checks until a held-out test supports removal. Compare targeted spatial checks with the full path on unseen gear combinations, paraphrases and controlled mutations. Require no lost known-compatible IDs, no new confirmed misses and fewer calls before switching. The two archived samples are now development evidence.

Run from repository root with PYTHONPATH=. .venv-linux/bin/python exercise_libraries/full_cold_20261228/architecture/benchmark.py. The replay verifies the frozen input hashes. No production code, installed library or workout history was changed.
