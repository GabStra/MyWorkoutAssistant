# Fresh exercise generation · 27 December 2026

**14 more usable entries, with a lower usable share.** The previous sample had 47/64 usable entries (73.4%). The fresh sample had 61/85 (71.8%). This run expanded coverage without demonstrating a quality improvement.

[Search all 85 audit decisions](audit.html) · [Raw library](library.json) · [Review evidence](audit.json) · [Summary](summary.json) · [Generation and rejection log](report.json)

| Measure | Previous | Fresh |
|---|---:|---:|
| Candidates selected | 69 | 92 |
| Discarded before final output | 5 | 7 |
| Generated | 64 | 85 |
| Usable / problematic / unclear | 47 / 11 / 6 | 61 / 18 / 6 |
| Problematic entries flagged | 11/11 | 11/18 |
| Alerts on usable entries | 0/47 | 10/61 |
| Unclear entries flagged | 2/6 | 2/6 |
| Precision / recall on settled labels | 100% / 100% | 52.4% / 61.1% |
| Generation + advisory requests | 83 + 262 | 129 + 428 |
| Logical requests per usable entry | 7.3 | 9.1 |

The previous column uses the [64 independent labels](../adjudication_20261227_WmkuFM/live/audit.json) and [current validator replay](../linkage_20261227/live.json). That set was known during development. The fresh sample was unseen. One run cannot isolate changes in code from sampling variation. Requests count logical calls, including reuse within a run. The fresh run took 237.3 seconds and used 550 distinct request keys. No previous responses or catalogue seeds were used.

## Coverage

The independent [crosswalk](overlap.json) compares equipment, cues and working movement, including renamed exercises. The 42 confirmed repeats cover 42 previous entries. Two matches are uncertain. The cable row may correspond to the old seated row. Bike HIIT may correspond to the sprint already matched by another entry. That leaves 21 previous entries absent, including 16 usable ones. New refers only to the previous 64. A changed load binding can create a new record for an existing movement, so only usable additions count toward the following list.

**28 usable additions** out of 41 new records. The other 13 comprise ten problems and three unclear entries. Of the 42 repeats, 33 are usable, six problematic and three unclear. Both uncertain matches have quality problems. Of the prior 47 usable entries, 25 remained usable, three became problematic, three became unclear and 16 were absent. Five prior problems and three unclear entries now have usable equivalents. Some improvements reflect omission of previously contradictory metadata.

### Usable additions

- Hanging Knee Raise
- Incline Push-Up (Bench)
- Ring Row
- Step-Up (Bench)
- Barbell Good Morning
- Barbell Reverse Lunge
- Barbell Zercher Squat
- Cable Pallof Press
- Single-Arm Cable Row
- Dumbbell Overhead Triceps Extension
- Dumbbell Rear-Foot-Elevated Split Squat
- Single-Arm Dumbbell Overhead Press
- Dumbbell Floor Press
- Seated Spin Bike Low-Cadence Strength Intervals
- Spin Bike Pyramid Intervals
- Standing Spin Bike Climb
- Weighted-Vest Spin Bike Ride
- Weighted-Vest Spin Bike Sprint Intervals
- Weight Vest Burpee
- Weight Vest Decline Push-Up
- Weight Vest Glute Bridge
- Weight Vest Incline Push-Up
- Weight Vest Mountain Climber
- Weight Vest Plank
- Weight Vest Push-Up
- Weight Vest Reverse Lunge
- Weight Vest Standing Calf Raise
- Weight Vest Step-Up

### Absent from the new sample

- Chin-Up (ok)
- Ring Pull-Up (ok)
- Barbell Conventional Deadlift (ok)
- Barbell Overhead Carry (ok)
- Cable Kneeling Crunch (ok)
- Cable Lat Pulldown (issue)
- Cable Lateral Raise (ok)
- Cable Pull-Through (ok)
- Cable Woodchop (uncertain)
- Dumbbell Reverse Lunge (uncertain)
- Single-Dumbbell Lateral Raise (ok)
- Single-Dumbbell Overhead Press (ok)
- Dumbbell Bench-Supported Chest-Supported Row (issue)
- Dumbbell Bent-Over Row (ok)
- Dumbbell Lunge (ok)
- Spin Bike Alternate-Leg Drive (issue)
- Spin Bike High-Cadence Tempo Ride (ok)
- Spin Bike Recovery Spin (ok)
- Weighted Bench Dip (ok)
- Weighted Bulgarian Split Squat (ok)
- Weighted Ring Row (ok)

## All confirmed issues and uncertainties

| # | Exercise | Audit | Advisory status | Evidence |
|---:|---|---|---|---|
| 2 | Air Squat (Weight Vest) | issue | PASS | Same vested bilateral squat as 83, with the vest relegated to an accessory and a different bodyweight fraction. |
| 4 | Calf Raise (Weight Vest) | issue | PASS | Same standing bilateral vested heel raise as 84, with the vest as accessory and a conflicting bodyweight fraction. |
| 6 | Forward Lunge (Weight Vest) | issue | PASS | The vest is an accessory with no selectable load. The reverse lunge with a primary vest offers 21 loads. |
| 10 | Inverted Row (Rack Bar) | issue | REVIEW | Only the rack is linked. Its bar support requires a separate barbell for the prescribed suspended row. |
| 13 | Ring Dip | issue | REVIEW | The shoulders extend on descent and return toward flexion as the elbows extend. The dip is also labeled a horizontal press. |
| 16 | Single-Leg Squat to Bench | issue | REVIEW | Rear foot on the bench describes a split squat. A squat to bench lowers the hips to the bench, not the rear knee. |
| 26 | Barbell Pendlay Row | issue | PASS | The bar is pulled from the floor to the chest. The horizontal press tag contradicts the row. |
| 33 | Cable Chest Press | issue | REVIEW | The setup requires two cable stacks and handles. The inventory supplies one plate-loaded cable with a single handle and rope. |
| 34 | Cable Face Pull | uncertain | PASS | The rear deltoid and upper back fit. Triceps as the sole secondary is questionable during elbow flexion, though the long head can assist shoulder extension. |
| 36 | Cable Seated Row | issue | PASS | The lower back stabilizes the upright seated torso. The prescribed shoulder and elbow pull lists it as a primary mover. |
| 41 | Dumbbell Plank Renegade Row | issue | REJECT | Both hands start on dumbbell handles and alternate rows, requiring the pair. The entry selects a single dumbbell and tracks bodyweight for the loaded row. |
| 44 | Single-Arm Dumbbell Bench Press | issue | REVIEW | The back rests on the bench despite an unsupported trunk demand. Rack preparation also has no linked rack. |
| 45 | Single-Arm Dumbbell Floor Press | issue | PASS | The floor supports the supine back throughout the press despite the unsupported trunk demand. |
| 47 | Single-Arm Dumbbell Row | issue | REVIEW | Preparation specifies a rack while the hand and knee are supported by the bench and only a dumbbell and bench are selected. |
| 51 | Dumbbell Lateral Raise | uncertain | PASS | The movement targets the lateral deltoid. The inventory does not establish whether the back deltoid region includes its lateral fibers. |
| 53 | Dumbbell Reverse Lunge | uncertain | PASS | Lowering the front knee could mean ordinary front knee flexion. It is the rear knee that approaches the floor. |
| 56 | Heavy-Resistance Spin Bike Climb | uncertain | PASS | Heavy seated riding overlaps #58, but only #58 specifies slow cadence. The distinction needs clarification. |
| 59 | Single-Leg Spin Bike Pedal Intervals | uncertain | REVIEW | The setup mentions one secured foot, but the execution never clarifies whether the other leg remains inactive. |
| 60 | Spin Bike HIIT Intervals | issue | REVIEW | The HIIT instruction describes only smooth seated pedaling with no hard effort or recovery phase. |
| 68 | Weight Vest Chin-Up | issue | REVIEW | Lower back is listed as a primary chin-up mover despite the described shoulder and elbow pull. The grip cue also omits the underhand distinction. |
| 70 | Weight Vest Dip | issue | REVIEW | The upward phase returns the shoulder from extension toward flexion while the elbow extends. The entry says both extend upward. |
| 72 | Weight Vest High Knees | issue | PASS | The knee bends as the thigh rises in high knees. Knee extension does not drive the knee upward. |
| 73 | Weight Vest Hollow Hold | uncertain | REVIEW | The summary combines trunk flexion with a neutral spine. It may refer to different regions, which are unspecified. |
| 82 | Weight Vest Ring Support Hold | issue | REVIEW | Hanging preparation and overhead stability conflict with support above the rings with shoulders stacked over the hands. |

## Where the system failed

- **Duplicate and load handling** missed all three vest-as-accessory records. The squat and calf raise reproduce #83 and #84 with different bodyweight fractions. The forward lunge loses vest load selection. Compare the physical load independently of its database slot, then check whether the load is selectable.
- **Other misses** were a pull tagged as a press (#26), a stabilizer listed as a primary mover (#36), a floor-supported press tagged unsupported (#45), and knee extension credited with lifting the thigh (#72).
- **Advisory detection overstates diagnostic success.** Six flags directly identified the audited conflict (#33, #41, #44, #47, #68, #82). Three captured part of it or related evidence (#10 requested a pull-up bar, #13 identified the press pattern, #60 noticed indistinct interval cues). Two flagged different concerns (#16 bench suitability and #70 overhead stability). Only four of ten problems in new records drew any flag, with eight alerts on the 28 usable additions.
- **Some alerts are worthwhile checks.** Bench step ratings, rack stop heights and pedal retention require real hardware verification. They count as alerts on plausible movements under the audit rubric. Other alerts misread contacts, such as assigning a supporting hand to a split squat with the rear foot on the bench.
- **Seven exclusions** comprised two missing landmine attachments, a missing pulldown bar, three dumbbell count conflicts and a cable lateral raise rejected despite a rationale affirming the setup. The latter is a clear candidate for recovery. Other missing movements may simply have gone unsampled.

## Protocol and checks

Same equipment, model and [sample request](settings.json) across seven scopes. The final catalogue review was advisory. The two blind reviews agreed on 74/85 verdicts. The [first](a.json) and [second](b.json) reviews saw projected descriptions and inventory without validator output. Adjudication checked disputed cases and binding details before scoring. The loading check allows additional derived fields but verifies every original value and all 85 planning profiles. No active library was replaced.

From the repository root, set PYTHONPATH to benchmarks/exercise_generalization:. and run this folder's run.py --offline, score.py and view.py with the project's Python environment. The offline check compares the entire library, mechanics, execution and catalogue review against the saved live run. Keep the local response cache for replay. Classification hashes are in freeze.json.
