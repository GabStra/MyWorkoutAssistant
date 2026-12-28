# Live additive discovery

The [reviewed library](reviewed.json) contains the unchanged 145 reference definitions and 25 additions, a 17.2% increase. The [unfiltered generator output](library.json) contains 186. Neither file was installed.

## What changed

| Stage | Count |
|---|---:|
| Original definitions retained exactly | 145 |
| Proposals selected for definition generation | 70 |
| Published by the generator | 41 |
| Held for review or rejected by the generator | 28 or 1 respectively |
| Published additions passing all independent checks | 25 |
| Published additions excluded after review | 16 |
| Published additions with an acceptable description, distinct movement and no primary-muscle concern | 61.0% |

The additions comprise eight cable, five single-dumbbell, four paired-dumbbell, four weight-vest, two barbell, one rings and one ab-wheel exercise. Seventeen have a normalized name, tracking mode and linked equipment combination absent from both earlier proposal pools. Eight are new to the 145 but revisit earlier setups, including the barbell bench press, overhead press and ab wheel rollout. A previously unseen label does not prove a new movement family.

[All findings by exercise](findings.md) · [Full review votes and duplicate matches](audited.json) · [Counts](summary.json)

## Blind review

Two independent AI reviewers assessed all 70 shuffled proposals using the actual supplied cues, linked equipment and primary muscles, without access to publication decisions, earlier labels or the reference. A third reviewer resolved six disagreements by majority. Two further independent reviewers compared the new proposals to one another and to the reference, with identical duplicate decisions. The reference was used only for matching. All review payloads matched the final generation records. This was a text review, without physical trials.

Of 41 published additions, 29 had acceptable descriptions, 10 were ambiguous and two had clear issues. The Dumbbell Deadlift describes a Romanian deadlift. Ring Chin-Up omits the grip that distinguishes it from the ring pull-up. Four duplicate descriptions, one uncertain match and one primary-muscle concern overlap those categories. The reviewed output requires publication, acceptable cues, distinctness and no primary-muscle concern.

The generator withheld 29 proposals. Eleven passed the independent checks below, but the review did not establish every programming, tracking or equipment constraint, so they remain excluded. See the [generator evidence](library.coverage.json) for the holds.

- Barbell Hip Thrust
- Barbell Reverse Lunge
- Cable Pallof Press
- Dumbbell Bulgarian Split Squat
- Dumbbell Romanian Deadlift
- Dumbbell Split Squat
- Kneeling Single-Arm High-to-Low Cable Chest Press
- Kneeling Single-Arm High-to-Low Cable Row
- Seated Single-Arm Cable Row
- Single-Arm Dumbbell Suitcase Carry
- Single-Dumbbell Bulgarian Split Squat

## Cost and recovery

DeepSeek V4.1 Flash through OpenCode Go used the six original implements, six accessories, seven scopes, structured discovery, one omission pass and no cap. The run started with an empty model-response cache. Generation took 11m49s including recovery, with 1,082 HTTP requests, including three connection probes. The separate blind review is excluded. The earlier full generation took 23m55s and 2,587 requests under different conditions, including its own recovery. These totals describe different workloads.

The first run stopped on malformed planning output. The first restart exposed a bug that discarded five disambiguated catalogue labels when their original seeds were absent. The generator now suppresses an alias only when its preferred seed is present. The retry restored identical source definitions, physical plans and selected inputs, reused all 70 drafts and repeated no discovery calls. A run-local retry wrapper permitted up to two extra attempts for malformed slot replies without changing the validator. All 135 focused tests passed. The malformed response risk remains in the normal CLI.

[Request log](requests.jsonl) · [Timing and prompt counts](stats.json) · [Original discovery evidence](attempt1/checkpoint.coverage.json) · [Reviewed plan evidence](reviewed.coverage.json)

