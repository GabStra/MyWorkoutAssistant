# Exercise generation and blind comparison · 27–28 December 2026

**232 entries passed independent review.** This is 32 more than the earlier full run and 60 more than the most recent one. The OK rate fell to 58%. Use [the reviewed subset](reviewed.json) for inspection. The [complete benchmark output](broader/library.json) contains all 400 entries, including the failures. The active library was unchanged.

Browse the [296-entry comparison](audit-296.html) or the [260-entry comparison](audit-260.html). Each includes all descriptions from both runs, filters for added and absent setups, and individual reasons. [Machine-readable comparison](comparison.json) and [all 400 decisions](audit.json) are included.

| Measure | Earlier | Previous | Fresh |
|---|---:|---:|---:|
| Total |296|260|400|
| OK |200 (67.6%)|172 (66.2%)|232 (58.0%)|
| Confirmed issue |70 (23.6%)|56 (21.5%)|136 (34.0%)|
| Uncertain |26 (8.8%)|32 (12.3%)|32 (8.0%)|
| Duplicate links |13|11|22|
| Equipment × pattern combinations among OK entries |67|55|61|
| Missing pattern tags across all entries |17|27|27|

## What changed

| OK by primary equipment | Earlier | Previous | Fresh |
|---|---:|---:|---:|
| Accessories only |25|19|32|
| Barbell |39|34|37|
| Cable |30|15|29|
| Single dumbbell |33|35|42|
| Dumbbell pair |43|41|48|
| Spin bike |6|5|7|
| Weight vest |24|23|37|

| Comparison | Matched setups | OK both times | Added OK | Absent prior OK | Prior OK now issue / uncertain |
|---|---:|---:|---:|---:|---:|
| Against 296 |206|120|97|22|49 / 9|
| Against 260 |195|125|95|13|31 / 3|

The larger count partly reflects variants. Usable pattern coverage recovered six combinations versus the 260-entry run but remains six below the 296-entry run. Matches use the normalized setup key and the prior reviewed one-to-one name crosswalk where both endpoints were free. Additional aliases may inflate turnover. Names are not proof that the cues stayed the same.

## Where quality fell

| Primary issue | Earlier | Previous | Fresh |
|---|---:|---:|---:|
| Mechanics |7|14|59|
| Metadata |20|17|26|
| Duplicate |12|8|22|
| Equipment |22|7|16|
| Identity |7|8|12|
| Tracking |2|2|1|

The structured pass retained 255 of 297 selections. Of those, 181 were OK, 58 had issues and 16 were uncertain. The broader pass retained 145 of 204 selections. Of those, only 51 were OK, 78 had issues and 16 were uncertain. It accounted for 19 of the 22 duplicate findings and 34 of the 59 mechanics issues. Examples include missing return phases, inconsistent contact instructions and a leg raise that stops with the knees raised. Use the same physical planning requirements in broader discovery before accepting it as a source of library entries.

The automated shadow reviewer flagged 46 of 136 issues and 31 OK entries. It passed 90 issues. Excluding uncertain entries, recall was 33.8% and precision was 59.7%. Results apply to retained candidates. Shadow review does not itself block publication.

## How to interpret the experiment

- Both baseline libraries used the same six devices and six accessories. The new run used deepseek-v4.1-flash, full discovery, the standard catalogue, one audit pass and empty initial response caches. Prior approvals seeded targets. Definitions, muscle assignments and cue proposals were regenerated. This tests retention and expansion with known targets. It is not a blind test of discovering all movements without references.
- The [reviewed inventory](inventory.json) combined 270 previously OK entries after matching. The ordinary catalogue alone matched 96 of those. 253 were eligible under current evidence. Of those, 237 names appeared in the output, including 170 OK, 58 issues and nine uncertain. Other entries contributed 62 OK. Sixteen eligible names were missing. Approval is never inherited.
- Seventeen cable targets lacked required evidence. Changing only the low-pulley flag in an offline preview made 14 eligible. No equipment facts were changed for generation. Four held names were independently rediscovered with revised descriptions. Only one of those four passed the blind audit. See [the control](controls.json) and [the preview](preview.json).
- Two independent AI reviewers assessed all 400 descriptions without automated verdicts or old scores. They agreed on 368 of 400 verdicts. A third reviewer checked duplicates, including across passes. Differences were adjudicated before comparison. Prior classifications are archived judgments, so reviewer differences and model variability can affect deltas. There was no physical testing.
- The first process started during a prompt edit. The affected pass was regenerated from same-run responses with the final prompt, and the complete revised output received a new blind audit. The broader pass required a larger response budget and corrected output requests after truncation and uniformly estimated bodyweight values. Both final passes reproduced offline and the app loader accepted the 400-entry library and 232-entry subset.
- After freezing the benchmark, a follow-up check for separated grip wording held one additional uncertain entry, Cable Romanian Deadlift. [Same-candidate replay](grip-replay.json) left all OK entries unaffected. The historical benchmark counts above remain frozen.
