# Physical constraint benchmark

Each cell compares flags **before → after** the new checks on the same definitions. Both REVIEW and REJECT count as flags. A correct flag may cite the wrong reason. Cases awaiting evidence are excluded from both detection and false-alarm rates.

| Sample | Scored | Problems detected | False alarms | Uncertain cases flagged |
|---|---:|---:|---:|---:|
| [Original library](library.json) | 569 | 44/44 (100.0%) → 44/44 (100.0%) | 0/469 (0.0%) → 0/469 (0.0%) | 44/56 (78.6%) → 44/56 (78.6%) |
| [First generation](holdout.json) | 18 | 7/7 (100.0%) → 7/7 (100.0%) | 0/6 (0.0%) → 1/6 (16.7%) | 2/5 (40.0%) → 2/5 (40.0%) |
| [Second generation](fresh.json) | 48 | 10/17 (58.8%) → 16/17 (94.1%) | 2/25 (8.0%) → 2/25 (8.0%) | 3/6 (50.0%) → 3/6 (50.0%) |
| [Unseen generation](unseen/execution.json) | 43 | 9/18 (50.0%) → 9/18 (50.0%) | 3/14 (21.4%) → 4/14 (28.6%) | 3/11 (27.3%) → 3/11 (27.3%) |

The first three samples were available during development. Only a separately reviewed unseen generation measures performance on new candidates.

## Unseen results

The extra checks added no true positives on these 43 movements. One valid entry, Ring Walking Plank, went to review because the contact extraction was incomplete. All other new-sample decisions were unchanged. The other false alarms were the vested bench hamstring bridge, ring archer row and ring inverted row hold.

Nine problems passed. The incline rollout lacked linked incline support, the free bar press lacked lateral resistance, and the renegade row required a rigid bar to support one hand while moving with the other. The standing rollout permitted a kneeling start. The cable wrist roller lacked a spindle. The rear-lever row and seated Arnold press had inconsistent support or movement fields. The vested row omitted the dumbbell. The assisted sissy squat directed the knees backward.

Two of the nine flags addressed a different issue. The rack toe raise received a rack-stop warning instead of a forefoot anchoring check. The kneeling shoulder extension received a dual-cable warning instead of a primary target check. Other matches can be partial. For example, the seated external rotation flag identified the count mismatch but missed the direction of gravity.

The hand-count check cannot tell whether one rigid object must both move and remain fixed. The observations for the missed row incorrectly described sequential contacts. The seated press was correctly classified as supported, but the wording check missed explicit back support. These results do not justify automatic rejection.

## Method

The report-only checks use the original cues to reconstruct concurrent hand contacts, trunk support, active limbs and the main moving joint. The three historical runs reused the preceding audit decisions and obtained new contact readings for each description with a setup, execution or joint-action cue. Earlier labels were kept fixed, including the accepted overhead leg raise whose floor support conflicts with its unsupported-trunk tag.

A separate generation used the same six implements and six accessories, requesting new movements outside the original library and both previous batches. After the generator rejected uniform bodyweight estimates, only the vest inventory request was clarified. No validator or classification changes followed the freeze. Of 96 drafts, 15 were removed by the initial overlap check and another 38 by the independent novelty review. The 43 retained definitions were assessed without validator results and cross-checked before scoring. The before column reuses the same cached model responses with the new checks disabled.

[Source](unseen/source.json) · [Novelty](unseen/novelty.json) · [Assessments](unseen/assessments.json) · [Prior decisions](unseen/before.json) · [New decisions](unseen/execution.json). No hardware trials were performed.

## Original library

Status changes, remaining misses and false alarms. Numbers refer to this sample.

None.

## First generation

Status changes, remaining misses and false alarms. Numbers refer to this sample.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 5 | Barbell Overhead Leg Raise | Valid | PASS | REVIEW | The arms stabilize the bar while the legs move. No cue claims bar mass directly loads the legs. | External support under the torso conflicts with the unsupported-trunk demand. |

## Second generation

Status changes, remaining misses and false alarms. Numbers refer to this sample.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 12 | Barbell Single-Arm Floor Press | Needs correction | PASS | REVIEW | The floor supports the supine trunk. The unsupported-trunk demand conflicts with the setup, even though resisting rotation is legitimate. | External support under the torso conflicts with the unsupported-trunk demand. |
| 18 | Bench Rotational Side Plank | Valid | REVIEW | REVIEW | A forearm on a flat bench supports timed trunk rotations while the obliques maintain the side plank. | Incomplete source profile |
| 20 | Cable Behind-the-Back Lateral Raise | Needs correction | PASS | REVIEW | The instruction to raise a single handle with the far hand conflicts with the bilateral classification. | One working arm is described but laterality is bilateral. |
| 21 | Cable Dead Bug | Needs correction | PASS | REVIEW | The supine position provides floor support. Abdominal bracing does not establish the recorded unsupported-trunk demand. | External support under the torso conflicts with the unsupported-trunk demand. |
| 25 | Cable Prone Straight-Arm Pulldown | Needs correction | PASS | REVIEW | The only primary target is the lower back. The described shoulder extension is driven by the lats, not lumbar extension. | Only trunk muscles are primary targets for a loaded shoulder action. Verify the prime mover. |
| 30 | Dumbbell Lateral Raise Overhead | Valid | REVIEW | REVIEW | The free weights permit arm elevation overhead and the library uses coarse shoulder regions. | The name says lateral raise to overhead, which is shoulder abduction/flexion; lists deltoids as primary but omits supraspinatus as a key abductor, and overhead raises may not be plausible with sternocleidomastoid—however the clearest issue is over-broad target listing without further description. |
| 42 | Ring Assisted Hanging Leg Raise | Needs correction | PASS | REVIEW | Hanging by the hands from a bar while also holding rings requires conflicting contacts. | Both hands support the body. Identify the separate assisting contact or a release phase. |
| 45 | Ring Assisted Pull-Up | Needs correction | PASS | REVIEW | The cues move from a bar hang to pulling toward the rings without describing how assistance is provided. | Both hands support the body. Identify the separate assisting contact or a release phase. |
| 56 | Single-Arm Dumbbell Front-Rack Split Squat | Needs correction | PASS | PASS | The record treats any knee travel beyond the toes as a mistake without establishing a reason to restrict it. This is a cue issue, not an equipment failure. | — |

## Unseen generation

All independently assessed candidates.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 1 | Barbell Incline Rollout | Needs correction | PASS | PASS | Incline bench support is specified but only a barbell is listed. A narrow bench also provides no track for the two plates. | — |
| 4 | Barbell Rack-Supported Pallof Press | Needs correction | PASS | PASS | Pressing a free bar straight ahead gives no lateral pull for Pallof anti-rotation. The rack cannot anchor it. | — |
| 5 | Barbell Rack-Supported Reverse Wrist Extension | Needs evidence | PASS | PASS | Rack hooks alone do not establish a stable surface for resting both forearms at the right height. Check contact and clearance. | — |
| 7 | Barbell Rack-Supported Toe Raise | Needs correction | REVIEW | REVIEW | The cue requires anchoring the bar to the forefoot. The rack has no listed foot restraint or bar-to-foot connection. | Verify load-bearing rack stops at the required starting height. |
| 8 | Barbell Rack-Supported Wall Sit | Needs evidence | PASS | PASS | A timed loaded wall sit is plausible, but placement of the bar and the rack’s role during entry and exit are unclear. | — |
| 9 | Barbell Renegade Row | Needs correction | PASS | PASS | Both plank hands grip one rigid bar. The support hand cannot stay planted while the other rows that bar to the ribs as cued. | — |
| 10 | Barbell Seated Toe Raise | Needs evidence | PASS | PASS | A bar across the feet needs sleeve or plate clearance and a stable contact point throughout dorsiflexion. Neither is established. | — |
| 13 | Barbell Standing Rollout | Needs correction | PASS | PASS | The standing variant explicitly permits kneeling, changing the lever. Its braced sagittal rollout also lacks a rotational challenge. | — |
| 14 | Bench Incline Push-Up Hold | Valid | PASS | PASS | Hands on an inclined bench permit a timed bent-elbow chest hold. | — |
| 15 | Bench One-Arm Plank with Shoulder Tap | Valid | PASS | PASS | One hand can support the inclined plank while the other taps, challenging abdominal anti-rotation. | — |
| 16 | Bench Seated Leg Extension | Needs evidence | PASS | PASS | A seated knee extension is possible. Check the upright bench field and the 35% tracking proxy against the actual lower-leg load. | — |
| 18 | Cable Ankle Eversion | Needs correction | REVIEW | REVIEW | The cue requires attachment to the outer edge of the forefoot. No secure directional foot attachment is listed. | Linked equipment does not establish FOOT_LOAD_RETENTION or ROLLER_FOOT_STRAPS. |
| 19 | Cable Ankle Inversion | Needs correction | REVIEW | REVIEW | The cue requires attachment to the inner edge of the forefoot. No secure directional foot attachment is listed. | Linked equipment does not establish FOOT_LOAD_RETENTION or ROLLER_FOOT_STRAPS. |
| 20 | Cable Jefferson Curl | Valid | PASS | PASS | A low pulley ahead can load the controlled spinal and hip movement with a single handle. | — |
| 21 | Cable Kneeling High-to-Low Woodchop | Valid | PASS | PASS | One high side pulley and a two-handed grip allow the kneeling diagonal rotation. | — |
| 22 | Cable Kneeling Overhead Triceps Extension | Valid | PASS | PASS | A rope from the low pulley behind the kneeling lifter permits resisted overhead elbow extension. | — |
| 23 | Cable Kneeling Shoulder Extension | Needs correction | REVIEW | REVIEW | The primary muscles listed omit the main shoulder extensors. The lower back stabilizes and the long head of the triceps assists. | Independent paths require a second cable and separate handles |
| 25 | Cable Standing Hip Extension | Needs evidence | PASS | PASS | A leg kickback requires secure distal contact. Whether the single handle accommodates the foot and stays in place is unknown. | — |
| 28 | Cable Wrist Roller | Needs correction | PASS | PASS | No spindle is supplied to wind the cable, and isometric tracking conflicts with the described wrist rotation. | — |
| 30 | Dumbbell Incline Fly Press | Valid | PASS | PASS | The inclined fly-to-press path uses both dumbbells and loads the chest. | — |
| 31 | Dumbbell Incline Rear Delt Raise | Valid | PASS | PASS | Prone incline horizontal abduction with two dumbbells targets the rear deltoids. | — |
| 34 | Dumbbell Prone Incline Y Raise | Needs evidence | PASS | PASS | Check whether the sole posterior-deltoid tag adequately covers scapular upward rotation and lower trapezius involvement. | — |
| 35 | Dumbbell Rack-Supported Split Squat | Needs evidence | PASS | PASS | One weight per hand leaves no ordinary grip for rack assistance. Check for a stable forearm contact or clarify the support. | — |
| 37 | Dumbbell Reverse Nordic Curl | Valid | PASS | PASS | The listed Nordic setup secures the ankles and both dumbbells can be held at the chest during the knee-controlled lean. | — |
| 39 | Dumbbell Seated External Rotation | Needs correction | REJECT | REJECT | With the elbow at the side the dumbbell moves horizontally, so gravity does not resist external rotation. The unilateral cue also uses only one weight. | Resolve the conflict between the original instructions and proposed quantity |
| 40 | Dumbbell Seated Tibialis Raise | Needs evidence | REVIEW | REVIEW | Check whether a weight can be steadied on the forefoot through dorsiflexion and whether upright bench adjustment is necessary. | Moving a limb-held load to a stationary support changes its resistance · No secure hand control for each free load · Verify how the free weight is retained on the foot throughout the motion. |
| 41 | Dumbbell Single-Leg Hip Thrust | Needs correction | REJECT | REJECT | Setup uses one dumbbell across the hip but gear specifies two. | Resolve the conflict between the original instructions and proposed quantity |
| 45 | Ring L-Pull-Up | Valid | PASS | PASS | Full suspension and a sustained horizontal leg hold fit back and abdominal work. | — |
| 46 | Ring Pseudo-Planche Push-Up | Needs correction | REVIEW | REVIEW | Hands near the hips during a forward-lean push-up contradict the overhead stability demand. | The stated overhead stability demand conflicts with the reconstructed arm position. |
| 47 | Ring Rear-Lever Row | Needs correction | PASS | PASS | The arms-forward setup describes a different lever orientation, and the straight-arm pull tag conflicts with the elbow-flexing row. | — |
| 51 | Ring Walking Plank | Valid | PASS | REVIEW | Alternating forward ring reaches challenge trunk stability with feet supporting part of the load. | Contact assessment incomplete. |
| 53 | Single-Arm Dumbbell Seated Arnold Press | Needs correction | PASS | PASS | Back support contradicts the unsupported trunk demand. The specified upright bench position also needs confirmation. | — |
| 69 | Weighted Vest Australian Pull-Up | Needs evidence | PASS | PASS | The row requires a load-bearing hip-height bar. The pull-up station's low adjustment is unconfirmed. | — |
| 70 | Weighted Vest Bench Hamstring Bridge | Valid | REVIEW | REVIEW | A vest laid across the hips can load a heel-elevated hamstring bridge. | Confirm which part of the vest rises with the pelvis and which rests on the support. |
| 71 | Weighted Vest Bench Side Plank Hip Abduction | Needs evidence | REVIEW | REVIEW | A vest can load the supporting hip during the hold. Confirm whether progression targets this demand or lifting the free leg. | A torso-mounted load does not directly oppose the recorded limb motion · No linked impact-rated platform · Verify bench height, traction and suitability for standing loads on one foot. |
| 72 | Weighted Vest Bench Single-Arm Dumbbell Row | Needs correction | PASS | PASS | The row requires an unlisted dumbbell and should track that external weight. The supported torso is not the rowing load. | — |
| 73 | Weighted Vest Bench Split Squat with Front-Foot Elevation | Needs evidence | REVIEW | REVIEW | Verify sufficient traction, standing height and stability for a loaded front foot on the adjustable pad. | Verify bench height, traction and suitability for standing loads on one foot. |
| 75 | Weighted Vest Ring Archer Row | Valid | REVIEW | REVIEW | A planted stance and asymmetric pull toward one ring permit a vest-loaded archer row. | Confirm resistance from the wearable through torso motion or bracing |
| 76 | Weighted Vest Ring Bench Dip | Needs correction | REVIEW | REVIEW | The joint action assigns hand support to both rings and bench while the setup puts both hands on rings and hips off the bench. | Hands on rings near a bench edge with hips off the bench gives rings as the only support; 'bench' setup is not used for support, so the bench tag implies support that the described position does not provide. |
| 78 | Weighted Vest Ring Inverted Row Hold | Valid | REVIEW | REVIEW | A worn and secured vest adds to the body mass supported by the ring grips during the static row. | Verify that the garment and all removable loads stay secured during inversion. |
| 79 | Weighted Vest Squat Rack Assisted Curtsy Lunge | Valid | PASS | PASS | The rack provides only light balance contact during the vested crossover step. | — |
| 80 | Weighted Vest Squat Rack Assisted Nordic Hamstring Curl | Needs correction | REVIEW | REVIEW | No rack assistance is described, and the hinge tag conflicts with the intended knee motion with hips kept extended. | The Nordic curl action is plausible with anchored ankles, but a wearable vest on a dynamically moving torso adds little resistance and free hands with no rack contact leaves the extended body unsupported during the eccentric. |
| 81 | Weighted Vest Squat Rack Assisted Sissy Squat | Needs correction | PASS | PASS | The descent cue sends knees backward. A sissy squat requires forward knee travel as the aligned thighs and torso lean back. | — |

Run `python score.py` here to recompute the comparison offline.
