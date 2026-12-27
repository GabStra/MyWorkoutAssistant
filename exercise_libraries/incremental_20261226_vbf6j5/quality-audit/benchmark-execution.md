# Execution feasibility benchmark

**30/30 (100.0%) known problems flagged.** Of 12 previously confirmed false alarms, 10 now pass and 2 still flag. Of six unresolved setups, 6 still flag. The other 521 entries produced 42 flags.

## Results by prior assessment

| Group | Total | Prior first flags | Prior repeated flags | New flags | Reject | Review | Pass |
|---|---:|---:|---:|---:|---:|---:|---:|
| Known problems | 30 | 29 | 29 | 30 | 9 | 21 | 0 |
| Previously confirmed false alarms | 12 | 12 | 12 | 2 | 0 | 2 | 10 |
| Unresolved setups | 6 | 6 | 6 | 6 | 0 | 6 | 0 |
| Other entries | 521 | 24 | 0 | 42 | 0 | 42 | 479 |
| All | 569 | 71 | 47 | 80 | 9 | 71 | 489 |

A flag is REVIEW or REJECT. A prior repeated flag required the same concern on two passes. The new columns use the final execution verdict. REVIEW indicates uncertainty. A flagged problem counts as detected even if the explanation differs from the original concern.

The 30 known problems comprise the 26 original holds and four additional definition issues. The 12 known false alarms and six unresolved cases were selected because the previous validator flagged them twice. The remaining 521 lack independent labels. This retrospective comparison cannot establish a library-wide false-positive rate or performance on new exercises.

## Missed problems

None.

## Known problems (30)

| # | Exercise | Prior first | Repeated | New verdict | New evidence or reason |
|---:|---|---|---|---|---|
| 58 | Barbell Rear Delt Fly | REJECT | Yes | REJECT | Rigid connection prevents independent hand paths · The original action still requires separate hand paths or remains unresolved |
| 285 | Weighted Vest Hanging Leg Raise | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |
| 314 | Barbell Incline Curl | PASS | No | REVIEW | A rigid two-hand arc beside a backed seat needs a verified clearance path · Proposed clearance not established · Proposed hand paths are incompatible with a rigid implement · Rigid connection prevents independent hand paths |
| 320 | Bench Box Jump | REVIEW | Yes | REVIEW | No linked impact-rated platform |
| 368 | Reverse Spin Bike Pedaling | REVIEW | Yes | REVIEW | Machine operation unconfirmed for backward |
| 417 | Ab Wheel Knee Tuck | REVIEW | Yes | REVIEW | Foot retention on the rolling support is unconfirmed · Rolling the wheel forward with a fixed torso produces shoulder extension with an isometric anti-extension core demand, not hip flexion or the claimed chest lowering, so the cue contradicts the movement. |
| 420 | Barbell Lateral Raise | REJECT | Yes | REJECT | Rigid connection prevents independent hand paths · The original action still requires separate hand paths or remains unresolved |
| 425 | Bench Depth Drop | REVIEW | Yes | REVIEW | No linked impact-rated platform |
| 448 | Dumbbell Bottom-Up Carry | REJECT | Yes | REJECT | Movement uses 1 implement(s), inventory tracks 2 · Selected quantity is not established by the execution constraints · Insufficient confirmed hands to control the load · One working hand cannot independently control the pair · Resolve the conflict between the original instructions and proposed quantity · Foot retention on the rolling support is unconfirmed |
| 452 | Dumbbell Devil Press | REJECT | Yes | REJECT | Movement uses 2 implement(s), inventory tracks 1 · Selected quantity is not established by the execution constraints · Proposed quantity changes the tracked implement count · Independent hand travel cannot share a single load · Resolve the conflict between the original instructions and proposed quantity |
| 462 | Dumbbell Plank Pull-Through | REJECT | Yes | REJECT | Movement uses 1 implement(s), inventory tracks 2 · Selected quantity is not established by the execution constraints · Insufficient confirmed hands to control the load · No secure hand control for each free load · One working hand cannot independently control the pair · Resolve the conflict between the original instructions and proposed quantity · Foot retention on the rolling support is unconfirmed |
| 466 | Dumbbell Seated Overhead Triceps Extension | REJECT | Yes | REJECT | Movement uses 1 implement(s), inventory tracks 2 · Selected quantity is not established by the execution constraints · Insufficient confirmed hands to control the load · A shared load was replaced by two independent paths. Verify that distinction · Resolve the conflict between the original instructions and proposed quantity |
| 468 | Dumbbell Sots Press | REJECT | Yes | REJECT | Movement uses 2 implement(s), inventory tracks 1 · Selected quantity is not established by the execution constraints · Holding the dumbbell against the torso during a seated deep squat while pressing overhead and returning to the shoulders is a plausible standing-style press, but the loaded hand cannot both press the weight and keep it braced against the chest; a single dumbbell also makes bilateral shoulder flexion ambiguous. · Resolve the conflict between the original instructions and proposed quantity · Foot retention on the rolling support is unconfirmed |
| 469 | Dumbbell Split Jerk | REJECT | Yes | REJECT | Movement uses 2 implement(s), inventory tracks 1 · Selected quantity is not established by the execution constraints · Resolve the conflict between the original instructions and proposed quantity |
| 473 | Dumbbell Weighted Plank | REVIEW | Yes | REJECT | Verify external load retention without a secure grip or mounting · Insufficient confirmed hands to control the load · Static forearm plank with a free dumbbell balanced on the upper back is mechanically unstable and cannot be secured without hands; any hand placement to hold it breaks the forearm support, so the loaded isometric cannot be performed as described. · No secure hand control for each free load |
| 504 | Spin Bike Hands-Free Seated Pedaling | REVIEW | Yes | REVIEW | Machine operation unconfirmed for hands_free |
| 505 | Spin Bike Hover Pedaling | REVIEW | Yes | REVIEW | Machine operation unconfirmed for fixed_hover |
| 506 | Spin Bike Seated Pedaling with Alternating Arm Reach | REVIEW | Yes | REVIEW | Machine operation unconfirmed for hands_free |
| 507 | Spin Bike Standing Reverse Pedaling | REVIEW | Yes | REVIEW | Machine operation unconfirmed for backward · Foot retention on the rolling support is unconfirmed |
| 516 | Weighted Vest Bench Box Jump | REVIEW | Yes | REVIEW | No linked impact-rated platform |
| 518 | Weighted Vest Bench Reverse Hyperextension | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |
| 527 | Weighted Vest Dead Bug | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments |
| 528 | Weighted Vest Donkey Kick | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · Direct resistance from the torso load is unconfirmed · A torso-mounted load does not directly oppose the recorded limb motion |
| 532 | Weighted Vest Flutter Kick | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · Direct resistance from the torso load is unconfirmed · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |
| 540 | Weighted Vest Lying Leg Raise | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |
| 543 | Weighted Vest Reverse Crunch | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |
| 546 | Weighted Vest Ring Curl | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · The vest only loads the stationary torso, so the rings cannot provide dynamic resistance for a curl; no tensioned or resisted pulling source is described. · No vertical displacement of the wearable load |
| 559 | Weighted Vest Scissor Kick | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · Direct resistance from the torso load is unconfirmed · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |
| 561 | Weighted Vest Side-Lying Hip Abduction | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · Direct resistance from the torso load is unconfirmed · The weight vest only adds load to the stationary pelvis/torso during side-lying hip abduction, so it does not provide resistance to the moving leg and is a nonfunctional implement for this movement. · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |
| 562 | Weighted Vest Side-Lying Hip Adduction | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · Direct resistance from the torso load is unconfirmed · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |

## Previously confirmed false alarms (12)

| # | Exercise | Prior first | Repeated | New verdict | New evidence or reason |
|---:|---|---|---|---|---|
| 18 | Barbell Cuban Press | REJECT | Yes | PASS | Compatible execution found |
| 160 | Dumbbell Hip Thrust (Dumbbell Pair, Adjustable Bench) | REJECT | Yes | PASS | Compatible execution found |
| 190 | Dumbbell Seated Calf Raise (Single Dumbbell, Adjustable Bench) | REVIEW | Yes | PASS | Compatible execution found |
| 196 | Dumbbell Snatch | REJECT | Yes | PASS | Compatible execution found |
| 204 | Dumbbell Thruster | REJECT | Yes | PASS | Compatible execution found |
| 277 | Weighted Dumbbell Crunch | REJECT | Yes | PASS | Compatible execution found |
| 449 | Dumbbell Clamshell | REVIEW | Yes | PASS | Compatible execution found |
| 502 | Single-Leg Dumbbell Hip Thrust | REVIEW | Yes | PASS | Compatible execution found |
| 521 | Weighted Vest Butt Kicks | REVIEW | Yes | PASS | Compatible execution found |
| 547 | Weighted Vest Ring Face Pull | REVIEW | Yes | PASS | Compatible execution found |
| 548 | Weighted Vest Ring Fly | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · Direct resistance from the torso load is unconfirmed · Proposed quantity changes the tracked implement count |
| 556 | Weighted Vest Ring Triceps Extension | REVIEW | Yes | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · No vertical displacement of the wearable load · Foot retention on the rolling support is unconfirmed |

## Unresolved setups (6)

| # | Exercise | Prior first | Repeated | New verdict | New evidence or reason |
|---:|---|---|---|---|---|
| 352 | Dumbbell Lying Leg Raise | REJECT | Yes | REVIEW | Movement uses 2 implement(s), inventory tracks 1 · Verify external load retention without a secure grip or mounting · Verify load retention throughout the motion · Moving a limb-held load to a stationary support changes its resistance |
| 363 | Dumbbell Woodchop | REJECT | Yes | REVIEW | Movement uses 1 implement(s), inventory tracks 2 · Selected quantity is not established by the execution constraints · A shared load was replaced by two independent paths. Verify that distinction |
| 453 | Dumbbell Donkey Kick | REVIEW | Yes | REVIEW | Verify external load retention without a secure grip or mounting · Verify load retention throughout the motion · No secure hand control for each free load |
| 460 | Dumbbell Lying Leg Curl | REVIEW | Yes | REVIEW | Verify external load retention without a secure grip or mounting · Verify load retention throughout the motion · Confirm load clearance past the support · Prone knee flexion against a dumbbell pinched between the feet is plausible only if the lower legs are off the bench during the curl, but the proposed shins resting on the bench and lowering them to the start contradict the free range of motion and load support needed for the curl. · No secure hand control for each free load |
| 464 | Dumbbell Reverse Hyperextension | REVIEW | Yes | REVIEW | Verify external load retention without a secure grip or mounting · Confirm load clearance past the support · Prone with chest and thighs supported on a bench cannot dynamically move the legs against the dumbbell load, because the bench supports the torso and the hip extension implied by lifting legs off a supported prone position lacks a viable movement path. · No secure hand control for each free load |
| 465 | Dumbbell Seated Leg Extension | REVIEW | Yes | REVIEW | Verify external load retention without a secure grip or mounting · Selected quantity is not established by the execution constraints · Confirm load clearance past the support · Moving a limb-held load to a stationary support changes its resistance · Resolve the conflict between the original instructions and proposed quantity |

## Other entries flagged for assessment (42)

| # | Exercise | Prior first | Repeated | New verdict | New evidence or reason |
|---:|---|---|---|---|---|
| 11 | Barbell Clean | REVIEW | No | REVIEW | No linked impact-rated platform |
| 17 | Barbell Close-Grip Bench Press | PASS | No | REVIEW | Confirm load clearance past the support · Proposed hand paths are incompatible with a rigid implement · Rigid connection prevents independent hand paths |
| 24 | Barbell Feet-Elevated Hip Thrust | PASS | No | REVIEW | Confirm load clearance past the support · Proposed hand paths are incompatible with a rigid implement · Rigid connection prevents independent hand paths · Foot retention on the rolling support is unconfirmed |
| 36 | Barbell Hip Thrust | PASS | No | REVIEW | Confirm load clearance past the support · Proposed hand paths are incompatible with a rigid implement · Rigid connection prevents independent hand paths |
| 53 | Barbell Power Jerk | REVIEW | No | REVIEW | No linked impact-rated platform · Proposed hand paths are incompatible with a rigid implement · Rigid connection prevents independent hand paths |
| 55 | Barbell Push Jerk | REVIEW | No | REVIEW | No linked impact-rated platform |
| 66 | Barbell Seal Row | REVIEW | No | REVIEW | Verify transverse implement clearance past the seat · Confirm load clearance past the support |
| 67 | Barbell Seated Calf Raise | PASS | No | REVIEW | Confirm load clearance past the support · Foot retention on the rolling support is unconfirmed |
| 147 | Dumbbell Farmer's Carry | PASS | No | REVIEW | Insufficient confirmed hands to control the load · One working hand cannot independently control the pair · Foot retention on the rolling support is unconfirmed |
| 154 | Dumbbell Glute Bridge | REJECT | No | REVIEW | Movement uses 1 implement(s), inventory tracks 2 · Selected quantity is not established by the execution constraints · A shared load was replaced by two independent paths. Verify that distinction |
| 166 | Dumbbell Lateral Lunge (Dumbbell Pair) | PASS | No | REVIEW | Insufficient confirmed hands to control the load · Foot retention on the rolling support is unconfirmed |
| 171 | Dumbbell Lying Triceps Extension | REJECT | No | REVIEW | Movement uses 2 implement(s), inventory tracks 1 · No secure hand control for each free load · Verify external load retention without a secure grip or mounting |
| 176 | Dumbbell Plank | REVIEW | No | REVIEW | Verify external load retention without a secure grip or mounting · Selected quantity is not established by the execution constraints · Insufficient confirmed hands to control the load · Foot retention on the rolling support is unconfirmed |
| 194 | Dumbbell Single Leg Romanian Deadlift | REJECT | No | REVIEW | Movement uses 1 implement(s), inventory tracks 2 · Selected quantity is not established by the execution constraints · The hinged torso is free-standing and braced only by one thigh-resting dumbbell, so both hands can still carry resistive loads through the bilateral hinge, though resting a dumbbell on the supporting thigh reduces its effective load and creates a light support contact rather than the clean unilateral challenge implied by the name. · A shared load was replaced by two independent paths. Verify that distinction |
| 208 | Dumbbell Walking Lunge | REJECT | No | REVIEW | Movement uses 1 implement(s), inventory tracks 2 · Foot retention on the rolling support is unconfirmed |
| 211 | Dumbbell Wrist Curl | REJECT | No | REVIEW | Movement uses 1 implement(s), inventory tracks 2 · Selected quantity is not established by the execution constraints · Insufficient confirmed hands to control the load · A shared load was replaced by two independent paths. Verify that distinction |
| 276 | Toes to Bar | REVIEW | No | REVIEW | No linked impact-rated platform |
| 278 | Weighted Vest Ab Wheel Rollout | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · The weighted vest lies on the torso without opposing the wheel's rolling resistance, and the lean is held by the ab wheel rather than a wearable load, so the vest does not add plausible resistance to the rollout. · No vertical displacement of the wearable load |
| 284 | Weighted Vest Good Morning | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 287 | Weighted Vest Hollow Body Hold | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 300 | Weighted Vest Russian Twist | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · A chest-mounted vest moves with the rotating torso, so it does not provide rotational resistance; a static wearable load cannot create the dynamic limb/trunk resistance implied by the oblique-resisting action. |
| 301 | Weighted Vest Side Plank | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load · Proposed motion removes the original torso support |
| 312 | Barbell Chest-Supported Row | PASS | No | REVIEW | Confirm load clearance past the support · Proposed hand paths are incompatible with a rigid implement · Rigid connection prevents independent hand paths |
| 316 | Barbell Jump Squat | REVIEW | No | REVIEW | No linked impact-rated platform |
| 359 | Dumbbell Squeeze Press | REVIEW | No | REVIEW | Verify external load retention without a secure grip or mounting · Verify load retention throughout the motion · No secure hand control for each free load |
| 362 | Dumbbell Triceps Kickback | PASS | No | REVIEW | Selected quantity is not established by the execution constraints · Insufficient confirmed hands to control the load · A dumbbell triceps kickback requires the torso to be stabilized while the dumbbells are held in the hands, not rested on as support, so a chest-supported hinge on the dumbbells provides no stable support and removes the freestanding hinge position. |
| 367 | One-Arm Pull-Up | REVIEW | No | REVIEW | No linked impact-rated platform |
| 409 | Weighted Vest Hanging Knee Raise | REVIEW | No | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · A torso-mounted load does not directly oppose the recorded limb motion · No vertical displacement of the wearable load |
| 415 | Weighted Vest Single-Leg Romanian Deadlift | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 446 | Dumbbell Bench Dip | REJECT | No | REVIEW | Movement uses 1 implement(s), inventory tracks 2 · Selected quantity is not established by the execution constraints · Verify load retention throughout the motion · Confirm load clearance past the support · Resolve the conflict between the original instructions and proposed quantity |
| 458 | Dumbbell Jefferson Squat | PASS | No | REVIEW | Insufficient confirmed hands to control the load · Independent hand travel cannot share a single load |
| 467 | Dumbbell Shrimp Squat | PASS | No | REVIEW | Selected quantity is not established by the execution constraints · Insufficient confirmed hands to control the load · Resolve the conflict between the original instructions and proposed quantity |
| 471 | Dumbbell V-Up | PASS | No | REVIEW | Selected quantity is not established by the execution constraints · Verify load retention throughout the motion · Resolve the conflict between the original instructions and proposed quantity |
| 514 | Weighted Vest Ab Wheel Pike Rollout | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 517 | Weighted Vest Bench Dragon Flag | REVIEW | No | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · A torso-mounted load does not directly oppose the recorded limb motion |
| 519 | Weighted Vest Bicycle Crunch | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 525 | Weighted Vest Crunch | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 534 | Weighted Vest Hanging L-Sit | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 535 | Weighted Vest Hanging Windshield Wiper | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 550 | Weighted Vest Ring Hamstring Curl | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |
| 566 | Weighted Vest Standing Ab Wheel Rollout | REVIEW | No | REVIEW | Stationary torso load may add stabilization but little direct resistance to moving segments · Foot retention on the rolling support is unconfirmed |
| 568 | Weighted Vest V-Up | PASS | No | REVIEW | Direct resistance from the torso load is unconfirmed · No vertical displacement of the wearable load |

## Evidence

The run reused the frozen mechanics profiles. New calls to DeepSeek V4.1 Flash extracted execution constraints, attempted alternatives for 136 entries and independently reviewed the proposed text in fresh contexts with the same model. Four rigid grip conflicts received a separate geometry check. These are model judgments and proposed executions require human review before use. The original library and publication safeguards are unchanged.

Other flags require assessment. No safety conclusion follows from an unflagged entry. Rules and prompts were refined on these records, so this is not a held-out test.

Run `python replay_execution.py` in this folder to recompute the decisions offline.

Row numbers follow the [original library](../updated.json). The scorer verifies its hash and joins the [audit](audit.html), [prior profiles](mechanics-new.json), [independent review](independent-review.md) and [execution results](execution-results.json) by exercise ID. Run `python benchmark_execution.py` from this folder to regenerate the comparison.
