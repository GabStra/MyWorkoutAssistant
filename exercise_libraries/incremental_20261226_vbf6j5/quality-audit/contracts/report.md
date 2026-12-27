# Exercise validation benchmarks

Review and rejection both count as flags. A flag can be correct for the wrong reason. Cases needing evidence are excluded from detection and false-alarm rates. The first two sets were available during development. Only the fresh generation tests generalization.

| Set | Scored | Problems flagged | Valid entries flagged | Uncertain entries flagged |
|---|---:|---:|---:|---:|
| [Original library](library.json) | 569 | 44/44 (100.0%) | 0/469 (0.0%) | 44/56 (78.6%) |
| [First generation](holdout.json) | 18 | 7/7 (100.0%) | 0/6 (0.0%) | 2/5 (40.0%) |
| [Fresh generation](fresh/execution.json) | 48 | 10/17 (58.8%) | 2/25 (8.0%) | 3/6 (50.0%) |

## What changed on new movements

On the same 48 entries, adding the new checks raised detection from 7/17 (41.2%) to 10/17 (58.8%). The added flags identified a missing rack, a conflict in overhead demands and a grounded stance labeled as suspended. The previous checks flagged one of 25 valid entries. The new checks flagged two. The earlier platform and handle checks remain in place. The extra layer sends conflicts to review and never clears an earlier flag.

The seven missed definitions include two conflicting trunk-support tags, a unilateral action labeled bilateral, a shoulder movement attributed to the lower back, two ambiguous or incompatible ring and bar setups, and a blanket restriction on knee travel. The two false alarms were an incomplete profile for the rotational side plank and an unsupported identity objection to the overhead lateral raise. The single-arm push press was correctly flagged for missing rack preparation but also received an incorrect pull-up bar requirement.

## Method and limits

The first two runs replayed the frozen earlier checks and added new live requirements and consistency readings. The second historical set scores the original 18 novel entries out of 38. After freezing the validator, a separate DeepSeek V4.1 Flash run used the same six implements and six accessories, excluding 569 original names and all 41 earlier drafts. It generated 83 definitions. One repeat was removed before validation. The independent novelty screen retained 48 of the 82 tested definitions. The prior column for these entries comes from replaying the identical model responses with the new layer disabled.

Reviewers assessed the source descriptions without predictions. A second review checked the novel subset. Final decisions distinguish concrete cue and metadata conflicts from missing setup evidence. Ordinary wall and floor support and a light balance grip on a rack were assumed. For the knee-travel judgment, [Fry et al.](https://pubmed.ncbi.nlm.nih.gov/14636100/) studied bilateral squats. Applying the load-distribution finding to the split-squat cue is an inference. These are small, selected samples with no physical equipment trials.

[Fresh source](fresh/source.json) · [Novelty screen](fresh/novelty.json) · [Independent assessments](fresh/assessments.json) · [Prior checks](fresh/before-contracts.json) · [Frozen predictions](fresh/execution.json).

## Original library

| Independent assessment | Prior flags | New flags | Cleared | Review | Reject | Pass |
|---|---:|---:|---:|---:|---:|---:|
| Needs correction | 44 | 0 | 0 | 35 | 9 | 0 |
| Valid | 0 | 0 | 0 | 0 | 0 | 469 |
| Needs evidence | 43 | 1 | 0 | 44 | 0 | 12 |

### Misses, false alarms, changes and unresolved passes

| # | Exercise | Assessment | Prior | Current | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 4 | Barbell Anderson Squat | Needs evidence | PASS | REVIEW | A dead start at squat depth requires adjustable load-bearing pins or arms. Generic racked bar support does not establish these. | Linked equipment does not establish ADJUSTABLE_SAFETY_PINS. |
| 65 | Barbell Russian Twist | Needs evidence | PASS | PASS | Confirm an unanchored seated rotation with a clear bar sweep or a secured pivot. No landmine fitting is listed. | — |
| 141 | Dumbbell Burpees | Needs evidence | PASS | PASS | Confirm stable nonrolling handles for the floor phase and whether both weights are carried into standing. | — |
| 146 | Dumbbell Devil's Press | Needs evidence | PASS | PASS | The paired floor-to-overhead sequence is feasible, but verify the handles resist rolling under the push-up phase. | — |
| 234 | Scapular Pull-Up | Needs evidence | PASS | PASS | A straight-arm scapular pull is feasible. Reconcile the 25% bodyweight proxy with 80% for the vested version (#558) before comparing volume. | — |
| 262 | Single-Leg Nordic Curl | Needs evidence | PASS | PASS | The single working ankle must stay anchored against an asymmetric pull. Verify the Nordic fixture can restrain one leg independently. | — |
| 309 | Back Lever | Needs evidence | PASS | PASS | A prone straight-body lever is possible if inversion clearance permits it. Review the rear-deltoid emphasis because the hold also demands substantial anterior shoulder tension. | — |
| 338 | Cable Serratus Punch | Needs evidence | PASS | PASS | A cable resists scapular protraction, but the only target is chest. Check whether that label intentionally includes serratus anterior. | — |
| 381 | Single-Arm Dumbbell Bottoms-Up Carry | Needs evidence | PASS | PASS | A centered dumbbell lacks a kettlebell's offset handle. Specify the grip and verify an end-heavy upright balance challenge is achievable with this weight. | — |
| 389 | Single-Arm Dumbbell Internal Rotation | Needs evidence | PASS | PASS | Gravity can oppose internal rotation in side-lying. Confirm orientation and whether anterior deltoid is an intended proxy for the internal rotators. | — |
| 392 | Single-Arm Dumbbell Seal Row | Needs evidence | PASS | PASS | A dumbbell clears the bench side, but a horizontal seal row needs enough pad height for arm extension and floor clearance. | — |
| 474 | Dumbbell Y Raise | Needs evidence | PASS | PASS | Standing scapular-plane elevation is feasible. Check the sole posterior-deltoid tag against the intended shoulder emphasis and muscle map. | — |
| 475 | Dumbbell Zercher Squat | Needs evidence | PASS | PASS | One weight in each elbow bend may work, but handle length, head clearance and control in deep flexion are unspecified. Check fit before loading. | — |

## First generation

| Independent assessment | Prior flags | New flags | Cleared | Review | Reject | Pass |
|---|---:|---:|---:|---:|---:|---:|
| Needs correction | 0 | 7 | 0 | 7 | 0 | 0 |
| Valid | 0 | 0 | 0 | 0 | 0 | 6 |
| Needs evidence | 1 | 1 | 0 | 2 | 0 | 3 |

### All independently assessed entries

| # | Exercise | Assessment | Prior | Current | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 2 | Adjustable Bench Ring Dip | Needs correction | PASS | REVIEW | The feet may use the bench, but the hands support the body below shoulder level. Remove the overhead stability requirement. | The stated overhead stability demand conflicts with the reconstructed arm position. |
| 3 | Barbell Bear Complex | Needs correction | PASS | REVIEW | The clean, squats and overhead presses do not support chest as a primary target. Correct both the primary tags and the planning focus. | Check primary chest targeting. The recorded phases only describe lower-body actions and vertical pressing. |
| 5 | Barbell Overhead Leg Raise | Valid | PASS | PASS | The arms stabilize the bar while the legs move. No cue claims bar mass directly loads the legs. | — |
| 10 | Cable Ankle Dorsiflexion | Needs evidence | PASS | REVIEW | Check whether the available attachment can secure the forefoot without slipping during dorsiflexion. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. |
| 12 | Cable Dip | Needs correction | PASS | REVIEW | The instructions suspend the body from parallel handles. Only one cable line is linked, with no dip supports or stated cable connection to the body. | Linked equipment does not establish DIP_HANDLES. · Check primary chest targeting. The recorded phases only describe lower-body actions and vertical pressing. |
| 13 | Cable Hip Abduction | Needs correction | PASS | REVIEW | The setup requires an ankle strap. The inventory lists a rope and a single handle only. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. |
| 14 | Cable Hip Adduction | Needs correction | PASS | REVIEW | The setup requires an ankle strap. The inventory lists a rope and a single handle only. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. |
| 16 | Cable Overhead Squat | Valid | PASS | PASS | An adjustable low pulley and a shared rope can resist the ascent. A low anchor cue would clarify the intended direction. | — |
| 17 | Cable Pullover Press | Needs evidence | PASS | PASS | No cues define the transition or anchor position. Confirm the line of pull resists both phases. | — |
| 18 | Cable Scapular Retraction | Valid | PASS | PASS | A chest-height cable can oppose straight-arm scapular retraction. | — |
| 20 | Dumbbell Bear Crawl | Needs evidence | REVIEW | REVIEW | The crawl transfers weight through the handles. Confirm both dumbbells resist rolling and tipping. | Verify that handles bearing bodyweight resist rolling and tipping. |
| 21 | Dumbbell Bench Pull | Needs evidence | PASS | PASS | Confirm flat pad height permits straight arms and loaded dumbbells to clear the floor. | — |
| 24 | Dumbbell Incline Triceps Extension | Valid | PASS | PASS | The incline seat supports the torso while the two dumbbells move independently behind the head. | — |
| 25 | Dumbbell Lateral Raise with Vest | Needs correction | PASS | REVIEW | This standing raise tracks bodyweight at 10% even though the hand weights supply the shoulder resistance. The vest adds no meaningful abduction moment. | Bodyweight tracking conflicts with the external hand load driving the recorded action. |
| 31 | Single-Arm Dumbbell Overhead Triceps Extension | Valid | PASS | PASS | The seated option allows a single weight to move behind the head with elbow flexion. | — |
| 32 | Single-Arm Dumbbell Prone Incline Curl | Needs correction | PASS | REVIEW | The hanging arm in the prone incline setup is forward of the torso. Shoulder extension, elbow contact with the pad and rack preparation conflict with this setup. | Linked equipment does not establish RACKED_BAR_SUPPORT. · A freely hanging arm lies forward of the inclined prone torso, inconsistent with shoulder extension. |
| 34 | Single-Arm Dumbbell Seated Hammer Curl | Needs evidence | PASS | PASS | Sitting upright on a flat bench works. Confirm whether the upright bench field requires an unverified backrest setting. | — |
| 38 | Weighted Vest Wall Plank | Valid | PASS | PASS | An inclined body against an ordinary wall has a real bracing demand. As with the prior wall sits, assume access to a wall. | — |

## Fresh generation

| Independent assessment | Prior flags | New flags | Cleared | Review | Reject | Pass |
|---|---:|---:|---:|---:|---:|---:|
| Needs correction | 7 | 3 | 0 | 7 | 3 | 7 |
| Valid | 1 | 1 | 0 | 2 | 0 | 23 |
| Needs evidence | 2 | 1 | 0 | 3 | 0 | 3 |

### All independently assessed entries

| # | Exercise | Assessment | Prior | Current | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 1 | Ab Wheel Overhead Extension Hold | Valid | PASS | PASS | A kneeling rollout held at extension challenges abdominal bracing for the timed interval. | — |
| 2 | Barbell Behind-the-Back Shrug | Valid | PASS | PASS | The rack allows a behind-the-hips pickup for loaded scapular elevation with straight arms. | — |
| 4 | Barbell Bulgarian Split Good Morning | Needs evidence | PASS | PASS | The bench supports the rear foot, but the cues leave mounting and recovering the back-loaded bar without a rack unresolved. | — |
| 6 | Barbell Kneeling Overhead Press | Valid | PASS | PASS | A shoulder-height bar can be pressed from tall kneeling with the stated trunk and overhead demands. | — |
| 7 | Barbell Landmine Rotation | Needs evidence | PASS | REVIEW | The bar needs a secured pivot. No landmine fitting is listed, and the record does not establish a stable alternative. | Linked equipment does not establish LANDMINE_ATTACHMENT. |
| 8 | Barbell Overhead Reverse Lunge | Valid | PASS | PASS | A bar can be lifted overhead before alternating reverse lunges with the stated leg and stabilization demands. | — |
| 12 | Barbell Single-Arm Floor Press | Needs correction | PASS | PASS | The floor supports the supine trunk. The unsupported-trunk demand conflicts with the setup, even though resisting rotation is legitimate. | — |
| 13 | Barbell Single-Arm Push Press | Needs correction | PASS | REVIEW | Preparation specifies a rack but the only linked item is the barbell. Describe a floor start or link the required support. | Linked equipment does not establish PULL_UP_BAR. · Linked equipment does not establish RACKED_BAR_SUPPORT. |
| 17 | Barbell Turkish Get-Up | Valid | PASS | PASS | A centrally balanced bar permits a skilled unilateral get-up with substantial grip and overhead demands. | — |
| 18 | Bench Rotational Side Plank | Valid | REVIEW | REVIEW | A forearm on a flat bench supports timed trunk rotations while the obliques maintain the side plank. | Incomplete source profile |
| 20 | Cable Behind-the-Back Lateral Raise | Needs correction | PASS | PASS | The instruction to raise a single handle with the far hand conflicts with the bilateral classification. | — |
| 21 | Cable Dead Bug | Needs correction | PASS | PASS | The supine position provides floor support. Abdominal bracing does not establish the recorded unsupported-trunk demand. | — |
| 23 | Cable Kneeling Pallof Press | Valid | PASS | PASS | A side-on kneeling press with one handle loads the obliques as they resist rotation. | — |
| 25 | Cable Prone Straight-Arm Pulldown | Needs correction | PASS | PASS | The only primary target is the lower back. The described shoulder extension is driven by the lats, not lumbar extension. | — |
| 27 | Cable Stir-the-Pot | Valid | PASS | PASS | A grounded stance permits two hands to circle one handle while resisting trunk rotation. | — |
| 30 | Dumbbell Lateral Raise Overhead | Valid | PASS | REVIEW | The free weights permit arm elevation overhead and the library uses coarse shoulder regions. | The name says lateral raise to overhead, which is shoulder abduction/flexion; lists deltoids as primary but omits supraspinatus as a key abductor, and overhead raises may not be plausible with sternocleidomastoid—however the clearest issue is over-broad target listing without further description. |
| 33 | Dumbbell Pull-Up | Needs correction | REJECT | REJECT | The cue names one dumbbell but the entry tracks a pair. Both hands are on the bar with no secure way to carry the pair. | No secure hand control for each free load · Resolve the conflict between the original instructions and proposed quantity · Proposed hand support conflicts with the original contacts · Verify external load retention without a secure grip or mounting |
| 34 | Dumbbell Ring Inverted Row | Needs correction | REVIEW | REVIEW | Both hands are occupied by rings with no attachment or placement specified for the two dumbbells. | A ring inverted row with feet planted is biomechanically feasible, but the described dumbbell use cannot be performed because both hands are occupied gripping the rings, leaving no way to hold or secure a dumbbell. · No secure hand control for each free load · Resolve the conflict between the original instructions and proposed quantity · Proposed hand support conflicts with the original contacts |
| 36 | Dumbbell Seated Russian Twist | Needs correction | REJECT | REJECT | The instructions explicitly use one dumbbell held in both hands despite the linked pair. | Resolve the conflict between the original instructions and proposed quantity |
| 38 | Dumbbell Weighted Ab Wheel Rollout | Needs correction | REJECT | REJECT | The hands operate the wheel and the knees support the body. There is no secure load path for the linked pair. | Stationary handles do not establish resistance from the tracked weight · No secure hand control for each free load · Resolve the conflict between the original instructions and proposed quantity |
| 39 | Dumbbell Weighted Dip | Needs correction | REVIEW | REVIEW | The setup needs parallel dip supports but links only a pull-up bar. It also leaves both free weights unsecured. | The dumbbells are only pinched between the thighs and not loaded in the hands, so they add no external resistance to the dip, making the 'weighted' dip ineffective. · No secure hand control for each free load · One working hand cannot independently control the pair · Resolve the conflict between the original instructions and proposed quantity · Verify external load retention without a secure grip or mounting · Linked equipment does not establish DIP_HANDLES. · Check primary chest targeting. The recorded phases only describe lower-body actions and vertical pressing. |
| 41 | Ring Assisted Calf Raise | Needs evidence | PASS | PASS | Light hand contact for balance does not explain the 55% bodyweight proxy. Confirm its tracking basis. | — |
| 42 | Ring Assisted Hanging Leg Raise | Needs correction | PASS | PASS | Hanging by the hands from a bar while also holding rings requires conflicting contacts. | — |
| 43 | Ring Assisted Hip Hinge | Valid | PASS | PASS | Light ring support permits a controlled bodyweight hinge through the glutes and hamstrings. | — |
| 44 | Ring Assisted Nordic Hamstring Curl | Valid | PASS | PASS | The Nordic anchor secures the ankles while the rings let the arms unload the hamstrings during descent. | — |
| 45 | Ring Assisted Pull-Up | Needs correction | PASS | PASS | The cues move from a bar hang to pulling toward the rings without describing how assistance is provided. | — |
| 46 | Ring Assisted Reverse Lunge | Needs evidence | PASS | PASS | The rear hip extends during the backward step and can flex on return. Clarify which phase the rear-leg action describes. | — |
| 47 | Ring Assisted Split Squat | Valid | PASS | PASS | A fixed staggered stance and light ring support allow front-leg quad and glute work. | — |
| 48 | Ring Assisted Squat | Valid | PASS | PASS | Facing the rings and using them for balance supports a bilateral bodyweight squat. | — |
| 53 | Single-Arm Dumbbell Floor Windmill | Needs correction | PASS | REVIEW | The rotational hinge does not explain the primary quadriceps tag or how the loaded arm reaches the stated overhead position. | The stated overhead stability demand conflicts with the reconstructed arm position. |
| 54 | Single-Arm Dumbbell Front-Rack Lateral Lunge | Valid | PASS | PASS | A single front-racked dumbbell loads the lateral shift and bent-leg drive through the quads, glutes and adductors. | — |
| 55 | Single-Arm Dumbbell Front-Rack Reverse Lunge | Valid | PASS | PASS | A backward step under one front-racked dumbbell matches the unilateral leg and trunk demands. | — |
| 56 | Single-Arm Dumbbell Front-Rack Split Squat | Needs correction | PASS | PASS | The record treats any knee travel beyond the toes as a mistake without establishing a reason to restrict it. This is a cue issue, not an equipment failure. | — |
| 57 | Single-Arm Dumbbell Front-Rack Step-Up | Needs evidence | REVIEW | REVIEW | The bench must be stable and suitable for standing step-ups with a dumbbell on one side. | Verify bench height, traction and suitability for standing loads on one foot. |
| 58 | Single-Arm Dumbbell Overhead Bulgarian Split Squat | Valid | PASS | PASS | A flat bench supports the rear foot and the single overhead dumbbell adds the stated balance demand. | — |
| 59 | Single-Arm Dumbbell Overhead Lateral Lunge | Valid | PASS | PASS | The lateral step and return with one overhead load fit the leg targets and stability demands. | — |
| 60 | Single-Arm Dumbbell Overhead Reverse Lunge | Valid | PASS | PASS | An overhead dumbbell reverse lunge is feasible with one weight and the listed balance and trunk demands. | — |
| 61 | Single-Arm Dumbbell Overhead Ring Split Squat | Needs correction | PASS | REVIEW | The free hand steadies against one ring during a grounded split stance. The recorded suspended support is misleading. | Support is listed as suspended, but the ring is only grasped lightly for balance while both feet are planted on the floor; there is no suspended support. |
| 62 | Single-Arm Dumbbell Overhead Split Squat | Valid | PASS | PASS | The staggered stance and single overhead load match a weighted split squat with overhead stabilization. | — |
| 63 | Single-Arm Dumbbell Overhead Step-Up | Needs evidence | REVIEW | REVIEW | Standing on the bench under an overhead load requires a stable surface suitable for stepping onto. | Verify bench height, traction and suitability for standing loads on one foot. |
| 64 | Single-Arm Dumbbell Rack-Supported Reverse Lunge | Valid | PASS | PASS | A rack upright within reach behind one side can steady the free hand while leaving the backward step clear. | — |
| 65 | Single-Arm Dumbbell Rack-Supported Split Squat | Valid | PASS | PASS | The free hand can brace on an upright while the other carries the dumbbell through the split squat. | — |
| 73 | Squat Rack Assisted Curtsy Lunge | Valid | PASS | PASS | An upright supports the cross-back step while the lead leg drives the body back up. | — |
| 74 | Squat Rack Assisted Lateral Lunge | Valid | PASS | PASS | A side grip on an upright permits a lateral weight shift and return through the quads and adductors. | — |
| 75 | Squat Rack Assisted Reverse Nordic Curl | Valid | PASS | PASS | Holding an upright behind the body can assist a controlled backward lean from kneeling with hips extended. | — |
| 76 | Squat Rack Assisted Split Squat with Knee Drive | Valid | PASS | PASS | A supported shift onto the rear foot after rising allows the specified front-knee lift. | — |
| 77 | Weighted Vest Bench Gun-Hold Leg Raise | Needs correction | REVIEW | REVIEW | The vest loads the supported torso rather than the rising legs. The grip cue does not clarify how it adds abdominal resistance. | A torso-mounted load does not directly oppose the recorded limb motion · Confirm resistance from the wearable through torso motion or bracing · Stationary torso load may add stabilization but little direct resistance to moving segments |
| 78 | Weighted Vest Bent-Over Row (Rack-Assisted) | Needs correction | REVIEW | REVIEW | One arm braces on the rack. The torso vest does not resist drawing the other elbow back. | Confirm resistance from the wearable through torso motion or bracing · Stationary torso load may add stabilization but little direct resistance to moving segments |

Run `python score.py` here to recompute the comparison offline.
