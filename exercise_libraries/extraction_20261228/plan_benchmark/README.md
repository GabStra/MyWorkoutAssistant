# Physical plan benchmark · 28 December 2026

DeepSeek V4.1 Flash through OpenCode Go, ten workers. The saved generation and both replays share the same 204 post-feasibility candidates. The original feasibility exclusion remains outside this comparison. The app library was unchanged.

| Publication outcome | Saved generation | Previous code replay | Revised replay |
|---|---:|---:|---:|
| Passed | 131 | 149 | 149 |
| Accepted by blind cue reviewer | 124 | 142 | 143 |
| Uncertain among passes | 5 | 5 | 6 |
| Known issues among passes | 2 | 2 | 0 |
| Held for review | 73 | 54 | 54 |
| Rejected | 0 | 1 | 1 |
| Passed without spatial reading | 4 | 0 | 0 |

All 149 revised passes matched the original gear, name and literal cues at the point of replay. Original blind assessment covered 197 complete pairs. Two additional previously withheld pairs could be scored from the earlier blinded physical plan set. Five incomplete cases remained unscored and held. Each reviewed pair had one blind assessor. These labels address cue and equipment quality. They cannot establish that the other metadata, feasibility or duplicate decisions are correct.

The revised replay released 19 of the original 57 acceptable-cue holds. It also withheld two previously accepted good-cue rows, restored two previously incomplete rows, released one uncertain row and held the two known misses. The fresh control also recovered substantial missing evidence. The 18 net passes over the saved output are not a demonstrated coverage gain over the previous code.

The barbell hack squat lacked its defining load placement. The ring chin-up specified the opposite working grip. Both were routed to review in [all three title readings](stability.json). Extra flags on acceptable cues numbered 0, 3 and 0, with 0, 2 and 1 uncertain flags. These repeats used the same identities. An initial broader approach treated common preferences as requirements and missed a grip distinction when equipment modified the name. The final version scopes placement to rigid hand loads and strips linked support prefixes from hanging task names. This benchmark informed the implementation and is not a new holdout.

## Measured work

| Stage | Previous requests | Revised requests | Previous seconds | Revised seconds |
|---|---:|---:|---:|---:|
| 102 isolated drafts, cold | 107 | 42 | 19.44 | 5.85 |
| 102 plan profiles, cold | 308 | 106 | 130.99 | 23.46 |
| Evidence and publication, saved cache | 51 | 90 | 59.54 | 29.67 |
| Sum | 466 | 238 | 209.97 | 58.98 |

HTTP request hooks counted attempts, including retries. The two cold stages saved 267 requests. Additional independent evidence cost 39 net requests. Equal starting cache copies were used for evidence. Network latency, provider load and local model warm-up vary. One timed observation per stage cannot establish a full-generation speedup. Additional exploratory runs and two title stability checks are outside the totals.

Drafts were measured separately with no failed rows. The comparison fixes post-review muscle assignments to keep the planning inputs identical. Draft changes were not fed back into a new feasibility or muscle review. The previous and revised planners independently audited the 102 solved plans. The 102 other proposals and their cue reviews were held fixed. No discovery, full cold rebuild or installation was performed. Unverified optional metadata is left unresolved on new solved profiles. The previous run supplied family on 94 and common mistake on 79 of those profiles, the revised run supplied neither. The independent physical audit remains required.

[Previous replay](control_summary.json) · [Revised replay](revised_summary.json) · [Row changes from saved generation](revised_changes.json) · [Full revised decisions](revised_decisions.json) · [Test log](tests.log)

Run `python3 exercise_libraries/extraction_20261228/plan_benchmark/compare.py` from the repository root to verify the saved results offline.
