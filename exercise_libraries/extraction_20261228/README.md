# Extraction reliability · 28 December 2026

All live calls used DeepSeek V4.1 Flash through OpenCode Go. The 400-row replay holds plans, equipment, identity readings, duplicate comparisons, metadata proofs and audit labels fixed. The previous and revised readers received only setup and execution. Fresh phase traces were valid for 386/400 rows, compared with 387/400 previously. Each comparison uses the same phase readings on both sides.

| Gate and phase source | Issues passed | Issues reviewed | Issues rejected | Good reviewed | Good rejected |
|---|---:|---:|---:|---:|---:|
| [Previous, original phases](../spatial_replay_20261228/fresh_summary.json) | 33 | 95 | 8 | 74 | 0 |
| [Revised, original phases](fixed_summary.json) | 31 | 97 | 8 | 75 | 0 |
| [Previous, fresh phases](control_summary.json) | 30 | 97 | 9 | 69 | 0 |
| [Revised, fresh phases](fresh_summary.json) | 28 | 99 | 9 | 71 | 0 |

[Row changes](changes.json) show three additional issues held and one previously held issue released on fresh phases. The two additional good reviews involved the loading of a lateral bend and suspended feet in a hold. The remaining 28 issues included 14 mechanics, five metadata, four identity, four duplicate and one equipment problem. There were 15 uncertain passes and 17 uncertain reviews in both fresh comparisons. No new hard rejection came from spatial validation.

## Direct extraction checks

On every fifth row of the frozen inventory, a separate reviewer annotated seven contact types using only cue text. [Contact results](contact_accuracy.json) compare predicted presence anywhere in the movement, before verification. Full agreement rose from 15/80 to 48/80. Across 560 binary decisions, false positives fell from 107 to 37 and misses from eight to three. Precision rose from 39.9% to 67.3% and recall from 89.9% to 96.2%. External hand brace false alarms increased from two to ten. No sampled row required suspension of the feet, so its recall cannot be measured here. This sample has a single independent reviewer and does not measure event timing.

The first prototype asked for a copied phrase and frequently got paraphrases. The final schema limits stroke selection to clauses of the supplied execution cue. All 400 selections were present in source. That guarantees provenance only. An intermediate version made grip and support mutually exclusive, losing simultaneous contacts. Separate roles let each hand bear weight or brace while another grips. Corroboration discounts incompatible geometry. On fresh phases this last step reduced good reviews from [78](unresolved/fresh_summary.json) to 71 at the cost of one more missed issue.

## Transfer and controls

- The [20 new cases](roles/extraction_transfer.results.json) were independently authored and frozen before scoring. The previous reader scored [15/20](baseline/extraction_transfer.results.json). The revised reader scored 18/20, with eight of ten problems caught and no false alarms. The [older 16 cases](roles/spatial_holdout.results.json) improved from 12 to 13 correct. These sets were used in development and are regression evidence.
- [Phase transfer](transfer_final.json) scored 22/24 with ten of 12 consistent pairs. [Identity transfer](roles/blind.json) scored 12/16. Neither reader changed.
- Of 1,831 physical mutation pairs, 181 had a pre-existing control failure. The gate newly flagged 1,624 of the remaining 1,650. All 248 initially clear spatial controls produced an alert after mutation, out of 301 pairs. These synthetic checks test deterministic detection before corroboration. They do not measure text extraction accuracy.

## Reproduction

Run benchmarks/exercise_generalization/physical_publication.py with --extraction fixed, --extraction control and --extraction fresh, then compare.py and score_contacts.py here. Use the project virtual environment with the repository and benchmarks/exercise_generalization on PYTHONPATH. The roles folder contains the retained geometry and verification receipts. The top-level geometry capture was an incomplete free-text prototype, excluded from scores. The anchored directory contains the intermediate coupled hand model.

## Why problems still pass

The [physical diagnoses](physical_misses.json), [metadata and identity diagnoses](semantic_misses.json) and [duplicate diagnoses](duplicate_misses.json) cover every one of the 28 fresh-phase misses. The original audit is untouched. Some entries depend on interpretation, including whether a particular grip path follows from the name alone and whether placing a bar across the back implies a loaded unracking step.

1. **Measure actual duplication.** Of 22 independently identified pairs, 14 retained one member, seven retained neither and one retained both. Three apparent duplicate misses reflect a different surviving representative. The one co-published pair, 354 and 133, was filtered out by action compatibility. Use equipment and posture to permit retrieval when the action reading is uncertain. Keep bilateral proof before merging. Track representative quality separately.
2. **Preserve what plans require.** The current target table assigns a broad chest label to isolated scapular protraction. Keep the actual driver even if the display taxonomy cannot express it. Separately, a required support needs a traceable role in the plan or observed contacts. A missing optional profile field currently bypasses this check. [Offline probes](diagnosis_controls.json) isolated three target cases and two floor-only plans linked to a bench among fresh passes, with no good rows affected. The probes were chosen after diagnosis, so new evidence is required before automatic enforcement.
3. **Track resets per body part.** A step, jump or cycle currently exempts the entire repetition from closure checks. Disabling the exception globally flagged two issues and four good rows among fresh passes. Track the loaded segment and its return independently of gait. A stance change may be valid while the upper body still owes a reset. Missing returns can also be invented by the reader. Require source evidence for each claimed transition.
4. **Separate title intent, setup and world geometry.** Compare title requirements with cue-derived action, contact and endpoints. Resolve joint orientation in world space before testing resistance. Distinguish hand travel from segment rotation, distinguish support above a pivot from hanging below it, and track relative positions at both endpoints. Unknowns require review when they affect a decisive requirement. Do not equate every absent cue with a contradiction.
5. **Reconcile the disputed property only.** A general compatibility judgment can override a specific muscle-role conflict. An inconsistent direction can erase a separately corroborated axis. Keep the evidence for each disputed property and ask for the smallest missing observation.

[Phase stability](stability.json) shows 39 changed decisions across 400 rows between two captures, including 24 good exercises. The two runs shared 24 missed issues and 61 good reviews. Requiring both captures to pass would have withheld another 14 good exercises to catch four more issues. Replaying a second available reading only for missing traces recovered eight traces but released three good and three problematic rows. Repetition alone did not resolve these errors. The fresh-generation results are separate from these same-library experiments.

## Runtime and recovery

The original full generation completed seven equipment scopes and saved 205 source definitions. It exited on a planning response whose keys failed validation. Its [log](generation.log) did not record the wrong keys. Planning assigns temporary M0, M1 and similar labels locally. The error does not establish that the model copied a UUID incorrectly. [Recovery](resume.py) reused the archived inventories and asserted equality of the original 205 definitions at every saved checkpoint. Feasibility kept 204 on replay, up from 203 after a split vote. The new library is isolated from the installed library.

Subsequent runs can overlap independent naming and early drafts under the worker limit, reuse validated inventory responses and use fast first reviews with deeper retries and dispute checks. A one-exercise spin bike smoke run took 28.18 seconds cold and 2.59 seconds warm with byte-identical [cold](fast/cold.json) and [warm](fast/warm.json) outputs. This measures cache reuse on one small inventory. The full recovery reused prior work and cannot establish a cold full-run speedup.

The recovery parser accepts a single unwrapped cue verdict only with exactly the requested fields. Wrong slots, missing fields, duplicate keys and ambiguous batch results remain invalid. A subsequent prompt change requests those direct fields for singleton cue reviews, including retries. The live process retained its previously loaded prompt. [Focused checks](combined.log) cover both forms.

## Fresh equipment run

[Recovery](resume/replay.log) finished in approximately five minutes after the original process exited. The [isolated library](resume/library.json) contains 131 exercises. [Publication decisions](resume/library.coverage.json) held 73 for review. The live library was left unchanged.

Two blind reviewers independently covered separate groups of 103 plan-derived and 97 other cue pairs. Of these, 197 matched the recovery inputs by gear and exact setup and execution. Three original plan names differed from the final display names in the single-dumbbell qualifier. Seven further candidates had incomplete cues and all seven were held. [Blind audit by exercise](blind_audit.json) covers all 131 published cue pairs. Each pair had one reviewer. The assessment covers equipment and instructions, with no independent validation of other metadata.

| Decision | OK | Uncertain | Issue | Incomplete |
|---|---:|---:|---:|---:|
| Published | 124 | 5 | 2 | 0 |
| Held | 57 | 6 | 3 | 7 |

The barbell hack squat omitted the behind-the-legs position. The ring chin-up specified an overhand grip without rotation. The three held issues concerned load count, starting range and a missing vest instruction. Hold reasons did not always match the blind diagnosis. A held exercise with acceptable cues could still have a metadata or duplicate problem.

[Paired extraction](generation_summary.json) on the 89 plan-derived cases with both readings improved exact agreement on all seven contacts from 13 to 76. Extra contacts fell from 122 to eight and missing contacts from eight to seven. This is a matched subset. The revised reader returned 177 spatial readings in total. Four published exercises lacked one — Ab Wheel Plank, Barbell Skull Crusher, Ring Push-Up and Seated Incline Bench Single-Arm Cable Fly. A publication pass does not guarantee every optional check ran.
