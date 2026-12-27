# Phase 1 mechanics benchmark

**22/26 (84.6%) prior holds flagged** across 569 exercises. The engine rejected 6, requested review for 16 and passed 4 of the holds.

Of the other 543 exercises, 34 were rejected and 51 were sent to review. Counting both gives a potential false-positive rate of **85/543 (15.7%)**. Counting only rejections gives **34/543 (6.3%)**.

## Rechecking initial flags

Requiring the same reason on a second pass flags **21/26 (80.8%) holds** and **37/543 (6.8%) other entries**. A dagger (†) marks a repeated concern below.

The first pass used DeepSeek V4.1 Flash with groups of up to 15. The second pass used the same model with a clarified prompt and groups of up to five shuffled by ID. It saw no previous answers. Only first-pass flags were rechecked. This was an exploratory change after inspecting initial errors. The model received labels, accessory names and available cues. The rules received structured profiles and equipment facts only. No prior verdicts were included. The benchmark is retrospective.

These are comparisons with the [prior audit](audit.html), not confirmed error rates. Some non-holds already had open questions. A flag counts as a detection even if the reason differs from the original concern. The tables below show both reasons for each hold. Review indicates uncertainty, not a finding of physical impossibility.

## Outcomes by original assessment

| Prior assessment | Total | Rejected | Review | Passed | Flagged |
|---|---:|---:|---:|---:|---:|
| Hold | 26 | 6 | 16 | 4 | 22/26 (84.6%) |
| Check | 119 | 6 | 27 | 86 | 33/119 (27.7%) |
| Specialist | 53 | 9 | 4 | 40 | 13/53 (24.5%) |
| Unflagged | 371 | 19 | 20 | 332 | 39/371 (10.5%) |
| All | 569 | 40 | 67 | 462 | 107/569 (18.8%) |

## Original holds, including misses

| # | Exercise | Original concern | Verdict | Engine reason |
|---:|---|---|---|---|
| 58 | Barbell Rear Delt Fly | A rigid bar locks the distance between hands. It cannot reproduce the bilateral spreading arc of a rear-delt fly. | PASS | — |
| 314 | Barbell Incline Curl | A bar spanning both hands can hit the bench or thighs in the standard reclined incline-curl start. The intended bar path is unclear. | PASS | — |
| 320 | Bench Box Jump | The target is a padded adjustable bench. Its declared settings say nothing about landing impacts, tipping or a non-slip jump surface. | REVIEW | † No linked impact-rated platform |
| 368 | Reverse Spin Bike Pedaling | The drill reverses pedal direction. The bike model and drivetrain are unknown, and Spinning guidance discourages backward pedaling. | REVIEW | † Machine operation unconfirmed for backward |
| 417 | Ab Wheel Knee Tuck | A rolling knee tuck normally places the feet on the wheel. The inventory confirms a roller but no foot pedals or straps. | PASS | — |
| 420 | Barbell Lateral Raise | The cue says to grip one bar with both hands in front of the thighs and raise it out to both sides. A rigid bar cannot spread with the arms. | PASS | — |
| 425 | Bench Depth Drop | The drop starts standing on an adjustable bench. Its height, locking mechanism and suitability as a jumping platform are unverified. | REVIEW | † No linked impact-rated platform |
| 448 | Dumbbell Bottom-Up Carry | The profile says unilateral and describes one balanced dumbbell, but load accounting is for two dumbbells. The grip is also unspecified. | REJECT | † Movement uses 1 implement(s), inventory tracks 2 |
| 452 | Dumbbell Devil Press | The linked implement is one dumbbell. The setup tells the user to grip multiple dumbbells beside the feet. | REJECT | † Movement uses 2 implement(s), inventory tracks 1 |
| 462 | Dumbbell Plank Pull-Through | The cue drags one dumbbell across the floor, but the inventory charges the pair total. The 50% bodyweight estimate also differs from the similar single-dumbbell drag. | REJECT | † Movement uses 1 implement(s), inventory tracks 2 |
| 466 | Dumbbell Seated Overhead Triceps Extension | The setup explicitly says one dumbbell in both hands. The equipment link charges a pair total. | REJECT | † Movement uses 1 implement(s), inventory tracks 2 |
| 468 | Dumbbell Sots Press | One dumbbell is linked but the cues specify dumbbells at both shoulders and a bilateral press. | REJECT | † Movement uses 2 implement(s), inventory tracks 1 |
| 469 | Dumbbell Split Jerk | One dumbbell is linked but the setup specifies dumbbells at both shoulders. | REJECT | † Movement uses 2 implement(s), inventory tracks 1 |
| 473 | Dumbbell Weighted Plank | The cue puts a loose dumbbell on the upper back with both forearms planted. No means of placement, retention or removal is described. | REVIEW | Number of independently loaded implements unresolved Verify external load retention without a secure grip or mounting |
| 504 | Spin Bike Hands-Free Seated Pedaling | The cue deliberately removes both hands from the bars during pedaling. This sacrifices support for a nonessential variation. | REVIEW | † Machine operation unconfirmed for hands_free |
| 505 | Spin Bike Hover Pedaling | The cue asks for a fixed hover with a still trunk. That matches the isolation pattern discouraged in Spinning guidance. | REVIEW | † Machine operation unconfirmed for fixed_hover |
| 506 | Spin Bike Seated Pedaling with Alternating Arm Reach | The cue deliberately removes both hands from the bars during pedaling. This sacrifices support for a nonessential variation. | REVIEW | † Machine operation unconfirmed for hands_free |
| 507 | Spin Bike Standing Reverse Pedaling | The drill reverses pedal direction. The bike model and drivetrain are unknown, and Spinning guidance discourages backward pedaling. | REVIEW | † Machine operation unconfirmed for backward |
| 516 | Weighted Vest Bench Box Jump | The target is a padded adjustable bench. Its declared settings say nothing about landing impacts, tipping or a non-slip jump surface. | REVIEW | † No linked impact-rated platform |
| 518 | Weighted Vest Bench Reverse Hyperextension | The torso rests on the bench while the legs swing. Most vest mass is supported by the bench and does not travel with the legs. | REVIEW | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 527 | Weighted Vest Dead Bug | The vest rests largely against the floor while the limbs or pelvis move. It may add stability or counterweight rather than resist the intended motion. | REVIEW | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 528 | Weighted Vest Donkey Kick | The torso carries the vest while the leg moves at the hip. The extra load mainly challenges support and trunk control, not the kicking leg. | REVIEW | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 540 | Weighted Vest Lying Leg Raise | The vest rests largely against the floor while the limbs or pelvis move. It may add stability or counterweight rather than resist the intended motion. | REVIEW | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 543 | Weighted Vest Reverse Crunch | The vest rests largely against the floor while the limbs or pelvis move. It may add stability or counterweight rather than resist the intended motion. | REVIEW | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 561 | Weighted Vest Side-Lying Hip Abduction | The side-lying torso and vest rest on the floor. The vest adds little direct resistance to the moving leg. | REVIEW | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 562 | Weighted Vest Side-Lying Hip Adduction | The side-lying torso and vest rest on the floor. The vest adds little direct resistance to the moving leg. | REVIEW | † Stationary torso load may add stabilization but little direct resistance to moving segments |

## Other exercises marked REJECT (34)

| # | Exercise | Prior assessment | Engine reason |
|---:|---|---|---|
| 31 | Barbell Hang Clean | Specialist | Rigid connection prevents independent hand paths |
| 32 | Barbell Hang Power Clean | Specialist | Rigid connection prevents independent hand paths |
| 33 | Barbell Hang Power Snatch | Specialist | Rigid connection prevents independent hand paths |
| 34 | Barbell Hang Snatch | Specialist | Rigid connection prevents independent hand paths |
| 35 | Barbell High Pull | Check | Rigid connection prevents independent hand paths |
| 36 | Barbell Hip Thrust | Unflagged | Rigid connection prevents independent hand paths |
| 37 | Barbell Incline Bench Press | Unflagged | Rigid connection prevents independent hand paths |
| 38 | Barbell Inverted Row | Check | Rigid connection prevents independent hand paths |
| 39 | Barbell Jefferson Squat | Unflagged | Rigid connection prevents independent hand paths |
| 40 | Barbell Klokov Press | Specialist | Rigid connection prevents independent hand paths |
| 41 | Barbell Lateral Lunge | Unflagged | Rigid connection prevents independent hand paths |
| 42 | Barbell Lunge | Unflagged | Rigid connection prevents independent hand paths |
| 43 | Barbell Muscle Snatch | Unflagged | † Rigid connection prevents independent hand paths |
| 44 | Barbell Overhead Carry | Check | Rigid connection prevents independent hand paths |
| 45 | Barbell Overhead Lunge | Unflagged | Rigid connection prevents independent hand paths |
| 76 | Barbell Snatch Grip High Pull | Check | Rigid connection prevents independent hand paths |
| 77 | Barbell Snatch Pull | Unflagged | Rigid connection prevents independent hand paths |
| 78 | Barbell Snatch-Grip Deadlift | Unflagged | † Rigid connection prevents independent hand paths |
| 79 | Barbell Sots Press | Specialist | Rigid connection prevents independent hand paths |
| 81 | Barbell Split Jerk | Specialist | Rigid connection prevents independent hand paths |
| 88 | Barbell Upright Row | Unflagged | Rigid connection prevents independent hand paths |
| 154 | Dumbbell Glute Bridge | Check | † Movement uses 1 implement(s), inventory tracks 2 |
| 159 | Dumbbell High Pull | Unflagged | Movement uses 1 implement(s), inventory tracks 2 |
| 171 | Dumbbell Lying Triceps Extension | Unflagged | † Movement uses 2 implement(s), inventory tracks 1 |
| 177 | Dumbbell Pullover | Unflagged | Movement uses 2 implement(s), inventory tracks 1 |
| 196 | Dumbbell Snatch | Specialist | † Movement uses 1 implement(s), inventory tracks 2 |
| 202 | Dumbbell Sumo Squat | Unflagged | Movement uses 1 implement(s), inventory tracks 2 |
| 316 | Barbell Jump Squat | Specialist | † Rigid connection prevents independent hand paths No linked impact-rated platform |
| 349 | Dumbbell Cossack Squat | Unflagged | † Movement uses 2 implement(s), inventory tracks 1 |
| 350 | Dumbbell Curtsy Lunge | Unflagged | † Movement uses 2 implement(s), inventory tracks 1 |
| 352 | Dumbbell Lying Leg Raise | Check | † Movement uses 2 implement(s), inventory tracks 1 |
| 354 | Dumbbell Pistol Squat | Unflagged | Movement uses 2 implement(s), inventory tracks 1 |
| 357 | Dumbbell Sit-Up | Unflagged | Movement uses 2 implement(s), inventory tracks 1 |
| 360 | Dumbbell Standing Calf Raise | Unflagged | † Movement uses 2 implement(s), inventory tracks 1 |

## Other exercises marked REVIEW (51)

| # | Exercise | Prior assessment | Engine reason |
|---:|---|---|---|
| 63 | Barbell Rollout | Check | Movement or support requirements unresolved |
| 67 | Barbell Seated Calf Raise | Unflagged | Verify external load retention without a secure grip or mounting |
| 102 | Cable Chest Press | Check | † Independent paths require a second cable and separate handles |
| 141 | Dumbbell Burpees | Check | Movement or support requirements unresolved |
| 199 | Dumbbell Squat | Unflagged | † Number of independently loaded implements unresolved |
| 200 | Dumbbell Step-Up (Dumbbell Pair, Adjustable Bench) | Check | † No linked impact-rated platform |
| 201 | Dumbbell Step-Up (Single Dumbbell, Adjustable Bench) | Check | No linked impact-rated platform |
| 204 | Dumbbell Thruster | Unflagged | Number of independently loaded implements unresolved |
| 205 | Dumbbell Thrusters | Unflagged | Number of independently loaded implements unresolved |
| 207 | Dumbbell Upright Row | Unflagged | Number of independently loaded implements unresolved |
| 208 | Dumbbell Walking Lunge | Unflagged | Number of independently loaded implements unresolved |
| 271 | Spin Bike Timed Endurance Ride | Unflagged | Machine operation unconfirmed for fixed_hover |
| 275 | Step-Up | Check | † No linked impact-rated platform |
| 279 | Weighted Vest Bulgarian Split Squat | Check | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 281 | Weighted Vest Calf Raise | Unflagged | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 283 | Weighted Vest Glute Bridge | Check | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 286 | Weighted Vest Hip Thrust | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 289 | Weighted Vest Mountain Climber | Unflagged | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 299 | Weighted Vest Ring Row | Unflagged | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 304 | Weighted Vest Step-Up | Check | † No linked impact-rated platform |
| 324 | Bench Squat | Unflagged | No linked impact-rated platform |
| 325 | Cable Arnold Press | Check | † Independent paths require a second cable and separate handles |
| 400 | Spin Bike Seated-to-Standing Jumps | Check | † No linked impact-rated platform |
| 405 | Weighted Vest Bench Dip | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments No linked impact-rated platform |
| 408 | Weighted Vest Decline Push-Up | Unflagged | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 410 | Weighted Vest Incline Push-Up | Unflagged | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 449 | Dumbbell Clamshell | Unflagged | Verify external load retention without a secure grip or mounting |
| 453 | Dumbbell Donkey Kick | Check | † Verify external load retention without a secure grip or mounting |
| 460 | Dumbbell Lying Leg Curl | Check | † Verify external load retention without a secure grip or mounting |
| 461 | Dumbbell Nordic Hamstring Curl | Check | Number of independently loaded implements unresolved |
| 464 | Dumbbell Reverse Hyperextension | Check | Number of independently loaded implements unresolved |
| 470 | Dumbbell Tibialis Raise | Check | Verify external load retention without a secure grip or mounting |
| 472 | Dumbbell Wall Sit | Unflagged | Number of independently loaded implements unresolved |
| 475 | Dumbbell Zercher Squat | Unflagged | Verify external load retention without a secure grip or mounting |
| 500 | Single-Dumbbell Jump Lunge | Specialist | No linked impact-rated platform |
| 520 | Weighted Vest Bird Dog | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 521 | Weighted Vest Butt Kicks | Unflagged | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 532 | Weighted Vest Flutter Kick | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 533 | Weighted Vest Handstand Push-Up | Specialist | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 539 | Weighted Vest Jumping Lunge | Unflagged | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 542 | Weighted Vest Plyometric Push-Up | Specialist | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 546 | Weighted Vest Ring Curl | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 547 | Weighted Vest Ring Face Pull | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 548 | Weighted Vest Ring Fly | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 556 | Weighted Vest Ring Triceps Extension | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 559 | Weighted Vest Scissor Kick | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 563 | Weighted Vest Single-Leg Calf Raise | Check | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 564 | Weighted Vest Sissy Squat | Unflagged | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 565 | Weighted Vest Skater Jump | Unflagged | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 566 | Weighted Vest Standing Ab Wheel Rollout | Check | † Stationary torso load may add stabilization but little direct resistance to moving segments |
| 567 | Weighted Vest Tuck Jump | Specialist | No linked impact-rated platform |

The [machine-readable results](mechanics-results.json) contain the profiles and verdicts. Row numbers follow the [original library](../updated.json). The scorer verifies the source hash and matches every ID exactly once before scoring.
