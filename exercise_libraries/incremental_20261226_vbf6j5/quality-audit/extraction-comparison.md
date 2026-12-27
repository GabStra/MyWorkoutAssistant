# Movement profile extraction comparison

**Repeated concerns on prior holds changed from 21/26 (80.8%) to 25/26 (96.2%).** For all other exercises the rate changed from 37/543 (6.8%) to 22/543 (4.1%).

## What changed

The revised extractor mixed exercise families in batches of seven. A separate set of questions covered hand spacing, torso travel, load retention, quantity and equipment contacts. The classifier received no audit verdicts. The same physical rules scored both runs.

Smaller batches and prompt changes alone [caught 19 holds](mechanics-mixed.json) and flagged 52 others on the first pass. Using [all follow-up answers](mechanics-focused.json) without checking them against the movement profile caught 24 and flagged 99 others. The final version checks compatibility with the reported trajectory and support before applying those answers. These choices were developed on this benchmark.

The revised run reused valid live profiles from these trials and retried missing responses. The same model extracted the rechecks with a different prompt and grouping. They are consistency checks, not independent human assessments. The API may produce different profiles on another run. Frozen evidence can be replayed offline.

A first flag means REVIEW or REJECT. A dagger (†) means the second extraction raised the same reason. Only first flags receive a second pass. A hold counts as detected even if the concern differs from the original audit. Other flags are potential false positives, since the original audit left some questions open.

| Prior audit | Original first | Revised first | Original repeated | Revised repeated |
|---|---:|---:|---:|---:|
| Hold | 22/26 (84.6%) | 25/26 (96.2%) | 21/26 (80.8%) | 25/26 (96.2%) |
| Check | 33/119 (27.7%) | 21/119 (17.6%) | 20/119 (16.8%) | 14/119 (11.8%) |
| Specialist | 13/53 (24.5%) | 6/53 (11.3%) | 4/53 (7.5%) | 1/53 (1.9%) |
| Unflagged | 39/371 (10.5%) | 19/371 (5.1%) | 13/371 (3.5%) | 7/371 (1.9%) |
| All except holds | 85/543 (15.7%) | 46/543 (8.5%) | 37/543 (6.8%) | 22/543 (4.1%) |
| All | 107/569 (18.8%) | 71/569 (12.5%) | 58/569 (10.2%) | 47/569 (8.3%) |

## Profile coverage

| Run | Invalid first profiles | Invalid rechecks | First REJECT outside holds |
|---|---:|---:|---:|
| Original | 0/569 (0.0%) | 0/107 (0.0%) | 34/543 (6.3%) |
| Revised | 0/569 (0.0%) | 0/71 (0.0%) | 17/543 (3.1%) |

## Changes among prior holds

- First pass · gained (3) · #58 Barbell Rear Delt Fly, #417 Ab Wheel Knee Tuck, #420 Barbell Lateral Raise
- First pass · lost (0) · None
- First pass · still missed (1) · #314 Barbell Incline Curl
- Repeated concern · gained (4) · #58 Barbell Rear Delt Fly, #417 Ab Wheel Knee Tuck, #420 Barbell Lateral Raise, #473 Dumbbell Weighted Plank
- Repeated concern · lost (0) · None
- Repeated concern · still missed (1) · #314 Barbell Incline Curl

## All prior holds

| # | Exercise | Original | Revised | Revised first-pass concerns |
|---:|---|---|---|---|
| 58 | Barbell Rear Delt Fly | PASS | REJECT † | † Rigid connection prevents independent hand paths |
| 314 | Barbell Incline Curl | PASS | PASS | — |
| 320 | Bench Box Jump | REVIEW † | REVIEW † | † No linked impact-rated platform |
| 368 | Reverse Spin Bike Pedaling | REVIEW † | REVIEW † | † Machine operation unconfirmed for backward |
| 417 | Ab Wheel Knee Tuck | PASS | REVIEW † | † Foot retention on the rolling support is unconfirmed |
| 420 | Barbell Lateral Raise | PASS | REJECT † | † Rigid connection prevents independent hand paths |
| 425 | Bench Depth Drop | REVIEW † | REVIEW † | † No linked impact-rated platform |
| 448 | Dumbbell Bottom-Up Carry | REJECT † | REJECT † | † Movement uses 1 implement(s), inventory tracks 2 |
| 452 | Dumbbell Devil Press | REJECT † | REJECT † | † Movement uses 2 implement(s), inventory tracks 1 |
| 462 | Dumbbell Plank Pull-Through | REJECT † | REJECT † | † Movement uses 1 implement(s), inventory tracks 2 |
| 466 | Dumbbell Seated Overhead Triceps Extension | REJECT † | REJECT † | † Movement uses 1 implement(s), inventory tracks 2 |
| 468 | Dumbbell Sots Press | REJECT † | REJECT † | † Movement uses 2 implement(s), inventory tracks 1 |
| 469 | Dumbbell Split Jerk | REJECT † | REJECT † | † Movement uses 2 implement(s), inventory tracks 1 |
| 473 | Dumbbell Weighted Plank | REVIEW | REVIEW † | † Verify external load retention without a secure grip or mounting |
| 504 | Spin Bike Hands-Free Seated Pedaling | REVIEW † | REVIEW † | † Machine operation unconfirmed for hands_free |
| 505 | Spin Bike Hover Pedaling | REVIEW † | REVIEW † | † Machine operation unconfirmed for fixed_hover |
| 506 | Spin Bike Seated Pedaling with Alternating Arm Reach | REVIEW † | REVIEW † | † Machine operation unconfirmed for hands_free |
| 507 | Spin Bike Standing Reverse Pedaling | REVIEW † | REVIEW † | † Machine operation unconfirmed for backward |
| 516 | Weighted Vest Bench Box Jump | REVIEW † | REVIEW † | † No linked impact-rated platform |
| 518 | Weighted Vest Bench Reverse Hyperextension | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 527 | Weighted Vest Dead Bug | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 528 | Weighted Vest Donkey Kick | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 540 | Weighted Vest Lying Leg Raise | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 543 | Weighted Vest Reverse Crunch | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 561 | Weighted Vest Side-Lying Hip Abduction | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 562 | Weighted Vest Side-Lying Hip Adduction | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |

## Other exercises flagged in the revised run (46)

| # | Exercise | Prior audit | Original | Revised | Revised first-pass concerns |
|---:|---|---|---|---|---|
| 18 | Barbell Cuban Press | Unflagged | PASS | REJECT † | † Rigid connection prevents independent hand paths |
| 160 | Dumbbell Hip Thrust (Dumbbell Pair, Adjustable Bench) | Check | PASS | REJECT † | Movement uses 1 implement(s), inventory tracks 2 † Verify external load retention without a secure grip or mounting |
| 190 | Dumbbell Seated Calf Raise (Single Dumbbell, Adjustable Bench) | Unflagged | PASS | REVIEW † | † Verify external load retention without a secure grip or mounting |
| 196 | Dumbbell Snatch | Specialist | REJECT † | REJECT † | † Movement uses 1 implement(s), inventory tracks 2 |
| 204 | Dumbbell Thruster | Unflagged | REVIEW | REJECT † | † Movement uses 2 implement(s), inventory tracks 1 |
| 277 | Weighted Dumbbell Crunch | Unflagged | PASS | REJECT † | † Movement uses 2 implement(s), inventory tracks 1 |
| 285 | Weighted Vest Hanging Leg Raise | Check | PASS | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 352 | Dumbbell Lying Leg Raise | Check | REJECT † | REJECT † | Movement uses 2 implement(s), inventory tracks 1 † Verify external load retention without a secure grip or mounting |
| 363 | Dumbbell Woodchop | Check | PASS | REJECT † | † Movement uses 1 implement(s), inventory tracks 2 |
| 449 | Dumbbell Clamshell | Unflagged | REVIEW | REVIEW † | † Number of independently loaded implements unresolved † Verify external load retention without a secure grip or mounting |
| 453 | Dumbbell Donkey Kick | Check | REVIEW † | REVIEW † | † Verify external load retention without a secure grip or mounting |
| 460 | Dumbbell Lying Leg Curl | Check | REVIEW † | REVIEW † | † Verify external load retention without a secure grip or mounting |
| 464 | Dumbbell Reverse Hyperextension | Check | REVIEW | REVIEW † | † Verify external load retention without a secure grip or mounting |
| 465 | Dumbbell Seated Leg Extension | Check | PASS | REVIEW † | † Verify external load retention without a secure grip or mounting |
| 502 | Single-Leg Dumbbell Hip Thrust | Unflagged | PASS | REVIEW † | † Verify external load retention without a secure grip or mounting |
| 521 | Weighted Vest Butt Kicks | Unflagged | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 532 | Weighted Vest Flutter Kick | Check | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 546 | Weighted Vest Ring Curl | Check | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 547 | Weighted Vest Ring Face Pull | Check | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 548 | Weighted Vest Ring Fly | Check | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 556 | Weighted Vest Ring Triceps Extension | Check | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 559 | Weighted Vest Scissor Kick | Check | REVIEW † | REVIEW † | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 11 | Barbell Clean | Specialist | PASS | REVIEW | No linked impact-rated platform |
| 23 | Barbell Drag Curl | Unflagged | PASS | REJECT | Rigid connection prevents independent hand paths |
| 53 | Barbell Power Jerk | Specialist | PASS | REVIEW | No linked impact-rated platform |
| 55 | Barbell Push Jerk | Specialist | PASS | REVIEW | No linked impact-rated platform |
| 66 | Barbell Seal Row | Check | PASS | REVIEW | Verify transverse implement clearance past the seat |
| 138 | Dumbbell Bicep Curl | Unflagged | PASS | REJECT | Movement uses 1 implement(s), inventory tracks 2 |
| 154 | Dumbbell Glute Bridge | Check | REJECT † | REJECT | Movement uses 1 implement(s), inventory tracks 2 |
| 171 | Dumbbell Lying Triceps Extension | Unflagged | REJECT † | REJECT | Movement uses 2 implement(s), inventory tracks 1 |
| 176 | Dumbbell Plank | Check | PASS | REVIEW | Verify external load retention without a secure grip or mounting |
| 177 | Dumbbell Pullover | Unflagged | REJECT | REVIEW | Verify external load retention without a secure grip or mounting |
| 194 | Dumbbell Single Leg Romanian Deadlift | Unflagged | PASS | REJECT | Movement uses 1 implement(s), inventory tracks 2 |
| 208 | Dumbbell Walking Lunge | Unflagged | REVIEW | REJECT | Movement uses 1 implement(s), inventory tracks 2 |
| 211 | Dumbbell Wrist Curl | Unflagged | PASS | REJECT | Movement uses 1 implement(s), inventory tracks 2 |
| 261 | Single-Leg Dumbbell Romanian Deadlift | Unflagged | PASS | REJECT | Movement uses 2 implement(s), inventory tracks 1 |
| 276 | Toes to Bar | Unflagged | PASS | REVIEW | No linked impact-rated platform |
| 299 | Weighted Vest Ring Row | Unflagged | REVIEW † | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 316 | Barbell Jump Squat | Specialist | REJECT † | REVIEW | No linked impact-rated platform |
| 359 | Dumbbell Squeeze Press | Unflagged | PASS | REVIEW | Verify external load retention without a secure grip or mounting |
| 360 | Dumbbell Standing Calf Raise | Unflagged | REJECT † | REJECT | Movement uses 2 implement(s), inventory tracks 1 |
| 367 | One-Arm Pull-Up | Specialist | PASS | REVIEW | No linked impact-rated platform |
| 409 | Weighted Vest Hanging Knee Raise | Check | PASS | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 446 | Dumbbell Bench Dip | Check | PASS | REJECT | Movement uses 1 implement(s), inventory tracks 2 |
| 517 | Weighted Vest Bench Dragon Flag | Check | PASS | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 566 | Weighted Vest Standing Ab Wheel Rollout | Check | REVIEW † | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments Foot retention on the rolling support is unconfirmed |

The comparison uses the [original audit](audit.html), [original profiles](mechanics-results.json) and [revised profiles](mechanics-new.json). All 569 IDs and the audited source hash are checked before scoring. This is a retrospective benchmark on the same exercises used to develop the changes.
