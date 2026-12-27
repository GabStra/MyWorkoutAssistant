# Definition and equipment audit

The original execution results stay fixed. New checks use the source cues, movement name, targets and linked inventory. Only the scorer reads the independent classifications. REVIEW and REJECT both count as flags. Questions about equipment do not establish a defect.

| Independent assessment | Total | Prior flags | Revised flags | Passed |
|---|---:|---:|---:|---:|
| problem | 44 | 36 | 44 | 0 |
| valid | 469 | 0 | 0 | 469 |
| verify | 56 | 14 | 43 | 13 |

This is a retrospective replay. The rules were developed with knowledge of the review findings. The live model (DeepSeek V4.1 Flash) classified 132 movement names with execution cues and 98 wearable-load records. The remaining inputs use frozen profiles. No independent holdout was tested.

The check runs in the optional mechanics audit. It leaves publication unchanged. Run `python benchmark_definitions.py` in the project environment to replay the [saved readings](definition-evidence.json) and regenerate [all decisions](execution-definitions.json).

## Newly identified problems

- #447 Dumbbell Bent Press — Check whether the body moves under the load before standing, rather than pressing it up while bending.
- #463 Dumbbell Push Jerk — Check the receiving phase between the leg drive and standing overhead lockout.
- #495 Single-Arm Dumbbell Push Jerk — Check the receiving phase between the leg drive and standing overhead lockout.
- #520 Weighted Vest Bird Dog — With the trunk stationary, the vest adds bracing demand without directly resisting hip extension.
- #531 Weighted Vest Floor L-Sit — The vest adds arm support demand without directly increasing the moment of the extended legs.
- #545 Weighted Vest Ring Back Lever — Lowering to horizontal requires an elevated starting position. Confirm the transition from hanging.
- #551 Weighted Vest Ring L-Sit — The vest adds arm support demand without directly increasing the moment of the extended legs.
- #560 Weighted Vest Shrimp Squat — Check the descending limb. The supporting knee bends while the trailing knee descends.

## Missed problems

None.

## False alarms

None.

## Additional verification requests

- #22 Barbell Deficit Deadlift — Verify a stable raised stance while the bar is loaded.
- #38 Barbell Inverted Row — Verify bar retention under an angled bodyweight pull at the chosen rack height.
- #50 Barbell Pin Press — Verify load-bearing rack stops at the required starting height.
- #51 Barbell Pin Squat — Verify load-bearing rack stops at the required starting height.
- #57 Barbell Rack Pull — Verify load-bearing rack stops at the required starting height.
- #84 Barbell Step-Up — Verify bench height, traction and suitability for standing loads on one foot.
- #172 Dumbbell Man Maker — Verify that handles bearing bodyweight resist rolling and tipping.
- #173 Dumbbell Mountain Climbers — Verify that handles bearing bodyweight resist rolling and tipping.
- #179 Dumbbell Push-Up — Verify that handles bearing bodyweight resist rolling and tipping.
- #181 Dumbbell Renegade Row — Verify that handles bearing bodyweight resist rolling and tipping.
- #200 Dumbbell Step-Up (Dumbbell Pair, Adjustable Bench) — Verify bench height, traction and suitability for standing loads on one foot.
- #201 Dumbbell Step-Up (Single Dumbbell, Adjustable Bench) — Verify bench height, traction and suitability for standing loads on one foot.
- #265 Spin Bike Single-Leg Drill — Verify pedal retention and clearance for the free leg during one-foot cycling.
- #275 Step-Up — Verify bench height, traction and suitability for standing loads on one foot.
- #283 Weighted Vest Glute Bridge — Confirm which part of the vest rises with the pelvis and which rests on the support.
- #286 Weighted Vest Hip Thrust — Confirm which part of the vest rises with the pelvis and which rests on the support.
- #304 Weighted Vest Step-Up — Verify bench height, traction and suitability for standing loads on one foot.
- #330 Cable Hip Thrust — Verify secure pelvic contact and a downward line of pull throughout hip extension.
- #344 Cable Step-Up — Verify bench height, traction and suitability for standing loads on one foot.
- #378 Single-Arm Ab Wheel Rollout — Verify that the roller can be controlled from a single grip without tipping.
- #414 Weighted Vest Single-Leg Hip Thrust — Confirm which part of the vest rises with the pelvis and which rests on the support.
- #418 Ab Wheel Stir the Pot — Confirm that the roller can steer through the specified path.
- #434 Bench Step-Down — Verify bench height, traction and suitability for standing loads on one foot.
- #437 Cable Glute Bridge — Verify secure pelvic contact and a downward line of pull throughout hip extension.
- #470 Dumbbell Tibialis Raise — Verify how the free weight is retained on the foot throughout the motion.
- #476 Feet-Elevated Ab Wheel Rollout — Clarify whether the knees bear weight or the elevated feet are the pivot.
- #501 Single-Leg Bench Calf Raise — Verify bench height, traction and suitability for standing loads on one foot.
- #533 Weighted Vest Handstand Push-Up — Verify that the garment and all removable loads stay secured during inversion.
- #554 Weighted Vest Ring Skin the Cat — Verify that the garment and all removable loads stay secured during inversion.

## Unresolved cases still passing

- #4 Barbell Anderson Squat — A dead start at squat depth requires adjustable load-bearing pins or arms. Generic racked bar support does not establish these.
- #65 Barbell Russian Twist — Confirm an unanchored seated rotation with a clear bar sweep or a secured pivot. No landmine fitting is listed.
- #141 Dumbbell Burpees — Confirm stable nonrolling handles for the floor phase and whether both weights are carried into standing.
- #146 Dumbbell Devil's Press — The paired floor-to-overhead sequence is feasible, but verify the handles resist rolling under the push-up phase.
- #234 Scapular Pull-Up — A straight-arm scapular pull is feasible. Reconcile the 25% bodyweight proxy with 80% for the vested version (#558) before comparing volume.
- #262 Single-Leg Nordic Curl — The single working ankle must stay anchored against an asymmetric pull. Verify the Nordic fixture can restrain one leg independently.
- #309 Back Lever — A prone straight-body lever is possible if inversion clearance permits it. Review the rear-deltoid emphasis because the hold also demands substantial anterior shoulder tension.
- #338 Cable Serratus Punch — A cable resists scapular protraction, but the only target is chest. Check whether that label intentionally includes serratus anterior.
- #381 Single-Arm Dumbbell Bottoms-Up Carry — A centered dumbbell lacks a kettlebell's offset handle. Specify the grip and verify an end-heavy upright balance challenge is achievable with this weight.
- #389 Single-Arm Dumbbell Internal Rotation — Gravity can oppose internal rotation in side-lying. Confirm orientation and whether anterior deltoid is an intended proxy for the internal rotators.
- #392 Single-Arm Dumbbell Seal Row — A dumbbell clears the bench side, but a horizontal seal row needs enough pad height for arm extension and floor clearance.
- #474 Dumbbell Y Raise — Standing scapular-plane elevation is feasible. Check the sole posterior-deltoid tag against the intended shoulder emphasis and muscle map.
- #475 Dumbbell Zercher Squat — One weight in each elbow bend may work, but handle length, head clearance and control in deep flexion are unspecified. Check fit before loading.
