# Full exercise generation and blind audit · 27 December 2026

**Keep the previous library as the starting point.** The new generation adds 58 unmatched entries rated OK but omits 73 previous OK entries. Among the 164 matched entries, 25 lost an OK rating and 12 gained one. That leaves 28 fewer OK entries overall. The confirmed issue rate fell 2.1 percentage points while uncertainty rose 3.5 points.

Open [the searchable audit](audit.html) for all 556 assessments, equipment, instructions, and reasons. Use Added or Absent with the OK filter for the two review lists. The [full generation](broader/library.json) contains every retained entry, including ones with problems. It has not replaced the active library.

|Measure|Previous|Fresh|
|---|---:|---:|
|Generated|296|260|
|OK|200 (67.6%)|172 (66.2%)|
|Issue|70 (23.6%)|56 (21.5%)|
|Uncertain|26 (8.8%)|32 (12.3%)|
|Duplicate links, including secondary findings|13|11|
|Equipment and movement pattern combinations among OK entries|67|55|
|Missing pattern labels across all entries|17|27|

## Coverage

|Primary equipment|Previous OK / total|Fresh OK / total|Change in OK|Fresh uncertain|
|---|---:|---:|---:|---:|
|Accessories only|25 / 46|19 / 29|−6|4|
|Barbell|39 / 52|34 / 45|−5|1|
|Cable|30 / 53|15 / 44|−15|20|
|One dumbbell|33 / 48|35 / 49|+2|4|
|Dumbbell pair|43 / 49|41 / 53|−2|1|
|Spin bike|6 / 6|5 / 6|−1|0|
|Weight vest|24 / 42|23 / 34|−1|2|

The new OK entries include the ring-assisted single-leg Romanian deadlift, single-arm cable chest press and dumbbell floor fly. Previous OK entries absent here include the ring plank, kneeling ab wheel hold and seated cable lat pulldown.

The generator's normalized name and equipment key matched 141 entries. Inspection of the instructions identified [23 more corresponding entries](overlap/links.json), including renamed movements and changes to equipment links. A match can have changed cues or quality. Of 96 fresh unmatched entries, 58 were OK, 23 had issues and 15 were uncertain. Of 132 absent entries, 73 had been OK, 46 had issues and 13 were uncertain. Of 164 matched entries, 102 were OK in both. Remaining aliases may inflate turnover. These are entry counts, not counts of unique physical movements. Pattern counts also depend on metadata completeness.

## Quality

|Primary issue|Previous|Fresh|
|---|---:|---:|
|Equipment|22|7|
|Muscle roles or other metadata|20|17|
|Duplicate|12|8|
|Mechanics|7|14|
|Identity|7|8|
|Tracking|2|2|

Three additional fresh entries with identity defects also repeat another movement. For example, the barbell clean ends at deadlift lockout without a catch, and the lateral step-up describes a forward step. The [row-level audit](audit.json) records the duplicate target. The separate duplicate review includes possible overlaps that were not automatically classified as errors.

The automated catalogue check passed 31 of 56 issue entries. It flagged 25 issues, 19 OK entries and 4 uncertain entries. Excluding uncertain entries, that gives 44.6% recall and 56.8% precision for review or rejection. These figures apply to the retained library only.

## Method and limits

Both full runs used the same six primary devices and six accessories. The fresh run started with empty local response caches, the standard built-in catalogue and unrestricted discovery using deepseek-v4.1-flash. It reused no previous exercise library or prior model replies. The structured pass retained 159 of 174 selections. Broader discovery added 101 of 129. The isolated runner retried malformed response keys using this run's cache. Validation remained in place. Offline replay reproduced both outputs and the recorded review and movement checks. The application loader read all 260 entries and their profiles validated.

Two independent AI reviewers assessed all 260 descriptions without automated results or previous labels. They agreed on 248 verdicts. A third reviewer checked overlaps across both batches. Disagreements and duplicate findings were adjudicated before automated scoring. The previous full run used its archived independent classifications from coverage_20261227_aeUkdU. No physical testing was performed.

The inventory confirms adjustable and high cable positions but does not specify the lowest reachable position. The new reviewers treated several low settings and two-hand grips as uncertain. The previous audit sometimes accepted them. For example, identical single-leg cable calf raise cues were rated OK previously and uncertain now. The comparison combines generation variability and reviewer differences. It cannot establish an engine regression from one run. Verify pulley range and grip options before discarding uncertain cable entries.

[Summary with strict matches](summary.json) · [Reconciled counts](change-counts.json) · [Entry mapping](reconciled-overlap.json)
