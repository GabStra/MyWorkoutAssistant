# Fresh exercise generation and blind audit

**Keep the previous library for now.** The new run was about 67% faster end to end. It published 37 fewer exercises and produced 31 fewer descriptions that blind reviewers accepted. The increase in the observed issue rate is based on five cases versus four. One run cannot establish a lasting change in model quality.

| Measure | Previous full generation | Fresh full generation | Previous candidates screened again |
|---|---:|---:|---:|
| Candidates | 205 | 157 | 205 |
| Published | 131 | 94 | 144 |
| Blindly accepted among published | 108 (82.4%) | 77 (81.9%) | 120 (83.3%) |
| Uncertain among published | 19 (14.5%) | 12 (12.8%) | 21 (14.6%) |
| Clear issues among published | 4 (3.1%) | 5 (5.3%) | 3 (2.1%) |
| Held for review | 73 | 61 | 59 |
| Rejected or excluded earlier | 1 | 2 | 2 |
| Elapsed including recovery | ~73m12s | 23m55s | Separate replay |
| Model calls | ≥1,283 inferred | 2,587 HTTP attempts | Separate replay |

Both full runs used DeepSeek V4.1 Flash through OpenCode Go with the same six primary equipment entries and six accessories. The fresh run started with an empty response cache, no base library, no cap, seven scopes, structured discovery and one omission pass. The previous run used more reasoning in discovery. Execution modes, generation variability and recovery all affect this comparison.

## Where coverage changed

| Published by primary equipment | Previous | Fresh | Change |
|---|---:|---:|---:|
| Single dumbbell | 37 | 21 | −16 |
| Dumbbell pair | 31 | 24 | −7 |
| Cable | 17 | 11 | −6 |
| Weight vest | 11 | 5 | −6 |
| Barbell | 21 | 19 | −2 |
| No primary implement | 13 | 13 | 0 |
| Spin bike | 1 | 1 | 0 |

Both selected 102 catalogue entries, with one title change. Catalogue publications rose from 55 to 57. Discovery beyond the catalogue fell from 103 candidates to 55 and from 76 published entries to 37. The net loss came from that portion of the library.

[Strict comparison](coverage.md) found 43 retained, 51 added and 88 lost by normalized name, tracking type and linked gear. Of the 88 absent setups, 69 were not drafted under the same identity and 19 went to review. [Checking plausible aliases](movement_coverage.md) brought the estimate to 50 retained, 44 gained and 81 lost. An independent reviewer examined 67 pairs across the mixed inventories. No within-library duplicate was confirmed. This estimate can miss synonyms or changes in how a familiar name is performed.

## Blind quality review

[All audit rows](audit.json) · [Issues and uncertainties](findings.md) · [Counts and equipment](comparison.json)

Independent AI reviewers saw shuffled descriptions, tracking type, equipment and primary muscles without source, publication outcome, validation evidence or prior scores. Identical descriptions shared a score. Each complete description received at least two readings. Disagreements, flagged entries and a control sample received a third reading. A majority determined the verdict, with unresolved splits marked uncertain. Missing fields were classified separately. Primary-muscle concerns were scored independently. These are text judgments, not in-person testing. Earlier published audit numbers used a different review and are superseded here only for this comparison.

Across all fresh candidates, 123 descriptions passed, 18 had issues and 16 were uncertain including a rejected Cable Wood Chop proposal with no final cues. Reviewers identified three primary-muscle concerns, all withheld. Of the 18 instruction issues, 13 were withheld and five published. Of 63 withheld rows, 44 had no instruction or primary-region concern in this audit. Other checks such as redundancy and tracking can still justify a hold. The previous pool had 162 acceptable, 13 problematic, 24 uncertain and six incomplete descriptions. The previous replay used the same inventory with updated checks. Neither its runtime nor its calls represent a new generation.

## Receipts and recovery

[Generated library](final/library.json) · [Final decisions](final/library.coverage.json) · [Previous library](../extraction_20261228/resume/library.json) · [Previous replay](../extraction_20261228/evidence/updated_report.json)

[Initial and ordinary resume requests](requests.jsonl) cover 1,288 calls before a malformed planning response stopped generation and 434 during an unsuccessful resume that changed the inventory to 154. [Fixed inventory requests](final/requests.jsonl) cover 865 further attempts including recovery from rate limiting. The latter run restored the original discovery records, reused only same-run work and finished with four workers. The original 157 source definitions, 55 physical plans and selected titles matched the final run. All published cues and primary groups matched the blind audit. The final library is separate from the installed library.

The total includes four connection probes, 2,558 HTTP 200 responses and 29 HTTP 429 responses. HTTP success can include malformed model replies. The recovery paths briefly overlapped. Wall time runs from initial start to successful completion, including pauses. Blind audit work is excluded from generation costs. HTTP logs count calls to the selected model, not local embeddings.

The previous [generation log](../extraction_20261228/generation.log) and [successful recovery](../extraction_20261228/resume/replay.log) span approximately 09:12:07–10:25:19 local time, including a failed restart. The conservative minimum from logs and cache evidence comprises eight discovery responses, 208 emission calls including fallbacks, 205 muscle reviews, 410 feasibility votes, 176 action readings, 164 spatial readings and 112 grounded comparisons. The archive lacks a complete HTTP log. A percentage change in model calls cannot be established.
