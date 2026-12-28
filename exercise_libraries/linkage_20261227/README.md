# Exercise library review and duplicate linkage

**The revision surfaced four more historically labeled pairs.** Two received advisory duplicate links, and two received requests for human review. It added no new unmatched link. No definitions were merged or republished.

## End-to-end results

The [pipeline benchmark](pipeline.json) replays the original equipment and generation requests for three cohorts. It checks every generated definition against the saved library, then runs the review stages on those same definitions. All 234 definitions were identical. The older 296-entry cohort is a review-only replay and is excluded from end-to-end generation cost.

| Measure | Previous | Revised |
|---|---:|---:|
| Selected / generated after discards | 245 / 234 | 245 / 234 |
| Primary equipment scopes including no primary | 7 | 7 |
| Distinct reported family labels | 90 | 90 |
| Known issues detected in 234 | 47/49 | 48/49 |
| Valid entries flagged in 234 | 9/170 | 9/170 |
| Known pairs linked / review only in 234 | 2 / 2 | 3 / 3 |
| Generation plus review requests | 1,576 | 1,584 |
| All four cohorts, known issues detected | 114/119 | 116/119 |
| All four cohorts, valid entries flagged | 11/370 | 11/370 |
| Correct diagnoses among detections | 101/114 | 104/116 |
| Known pairs linked / review only in 530 | 12 / 2 | 14 / 4 |
| Known pairs missed entirely | 5 | 1 |
| Unmatched links / extra review pairs | 1 / 0 | 1 / 0 |

The 41 uncertain entries remain outside issue and false-alarm metrics. Family labels are a diversity measure, not a count of all feasible movements. The pre-review generator used 308 logical requests, with 11 semantic discards and no generation failures. Request counts and UTF-8 payload sizes represent logical traffic, not billed tokens or dollars. Including the review-only cohort, requests rose from 4,364 to 4,381. The previous unmatched link between Barbell Clean and Barbell Power Clean remains.

## Seven missed links

The [independent assessment](independent.json) found six equivalent movements and one unresolved hold. The original historical labels were preserved in scoring.

| Earlier miss | Revised decision | Evidence or caution |
|---|---|---|
| Ring Inverted Row / Ring Row | Review | Both pull toward rings with feet supported. Anchor requirements and 55% versus 60% body-weight accounting differ. |
| Weighted Vest Ring Inverted Row / Weighted Vest Ring Row | Duplicate candidate | Same weighted pull. Tracking types and body-weight accounting differ. |
| Spin Bike Tempo Interval / Steady-State Spin Cycling | Duplicate candidate | Both describe steady pedaling. The interval title has no corresponding change of effort. |
| Spin Bike Alternate-Leg Drive / Steady-State Spin Bike Ride | Review | The alternating stroke is compatible with ordinary pedaling. The reverse review remained uncertain. |
| Dumbbell Row / Single Dumbbell Bench-Supported Row | Existing review | Paired and single load bindings differ. |
| Ab Wheel Plank / Ab Wheel Kneeling Rollout | Existing review | The cues describe a rollout. Countdown and body-weight tracking differ. |
| Weighted Vest Ring Dip Hold / Weighted Vest Ring Support Hold | Unlinked | The first cue says hang. It does not establish support above the rings. |

## Design and verification

The initial broad retry created two additional false matches involving recovery and sprint prescriptions. The retained version checks only compatible traces sharing a known position, contact set, action sequence and path value. An explicit rejection needs identifiable signatures for a second opinion. A sparse alternating-versus-bilateral mismatch needs a shared specific family and independent agreement. Existing grip, load and physical contradiction checks remain. A separate name comparison breaks ties among disputed peers. It cannot create a link. Advisory results now identify conflicting equipment, accessories, tracking type and body-weight values.

See the [decision trace](funnel.json), [quality scores](scores.json), [generation receipt](generation.json) and [verification log](checks.log). The revised diagnoses for three changed issues use the independent comparison evidence. The 530 entries informed development, so these results do not establish generalization to an unseen library.

Run `bash exercise_libraries/linkage_20261227/check.sh` from the repository root with the local virtual environment and saved response caches. The reusable scorer lives in `benchmarks/exercise_generalization/score_pipeline.py`.
