# Structured physical model benchmark

Each cell shows flags **before → after** on the same definitions. REVIEW and REJECT both count as flags. A flag can identify a different issue from the independent review. Cases needing evidence are excluded from detection and false-alarm rates.

| Sample | Assessed | Problems detected | False alarms | Uncertain cases flagged |
|---|---:|---:|---:|---:|
| [Original library](library.json) | 569 | 44/44 (100.0%) → 44/44 (100.0%) | 0/469 (0.0%) → 0/469 (0.0%) | 44/56 (78.6%) → 44/56 (78.6%) |
| [First generation](holdout.json) | 18 | 7/7 (100.0%) → 7/7 (100.0%) | 1/6 (16.7%) → 1/6 (16.7%) | 2/5 (40.0%) → 2/5 (40.0%) |
| [Second generation](fresh.json) | 48 | 16/17 (94.1%) → 16/17 (94.1%) | 2/25 (8.0%) → 2/25 (8.0%) | 3/6 (50.0%) → 3/6 (50.0%) |
| [Third generation](unseen.json) | 43 | 9/18 (50.0%) → 17/18 (94.4%) | 4/14 (28.6%) → 4/14 (28.6%) | 3/11 (27.3%) → 3/11 (27.3%) |
| [New generation](new/execution.json) | 40 | 9/18 (50.0%) → 12/18 (66.7%) | 3/12 (25.0%) → 3/12 (25.0%) | 5/10 (50.0%) → 6/10 (60.0%) |

The four earlier sets were available during development. The new generation produced 74 drafts and 62 definitions. The independent novelty screen retained 40 of those definitions. Only this last sample tests generalization to new candidates.

[Definitions](new/source.json) · [Novelty](new/novelty.json) · [Assessments](new/assessments.json) · [Prior decisions](new/before.json)

## Original library

Status changes, remaining misses and false alarms.

None.

## First generation

Status changes, remaining misses and false alarms.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 5 | Barbell Overhead Leg Raise | Valid | REVIEW | REVIEW | The arms stabilize the bar while the legs move. No cue claims bar mass directly loads the legs. | External support under the torso conflicts with the unsupported-trunk demand. |

## Second generation

Status changes, remaining misses and false alarms.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 18 | Bench Rotational Side Plank | Valid | REVIEW | REVIEW | A forearm on a flat bench supports timed trunk rotations while the obliques maintain the side plank. | Incomplete source profile |
| 30 | Dumbbell Lateral Raise Overhead | Valid | REVIEW | REVIEW | The free weights permit arm elevation overhead and the library uses coarse shoulder regions. | The name says lateral raise to overhead, which is shoulder abduction/flexion; lists deltoids as primary but omits supraspinatus as a key abductor, and overhead raises may not be plausible with sternocleidomastoid—however the clearest issue is over-broad target listing without further description. |
| 56 | Single-Arm Dumbbell Front-Rack Split Squat | Needs correction | PASS | PASS | The record treats any knee travel beyond the toes as a mistake without establishing a reason to restrict it. This is a cue issue, not an equipment failure. | — |

## Third generation

Status changes, remaining misses and false alarms.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 1 | Barbell Incline Rollout | Needs correction | PASS | REVIEW | Incline bench support is specified but only a barbell is listed. A narrow bench also provides no track for the two plates. | Required BENCH is missing from linked equipment. |
| 4 | Barbell Rack-Supported Pallof Press | Needs correction | PASS | REVIEW | Pressing a free bar straight ahead gives no lateral pull for Pallof anti-rotation. The rack cannot anchor it. | Gravity supplies no moment about the vertical trunk axis. Verify the resistance path. |
| 9 | Barbell Renegade Row | Needs correction | PASS | REVIEW | Both plank hands grip one rigid bar. The support hand cannot stay planted while the other rows that bar to the ribs as cued. | A planted hand and a translating load share one rigid implement. Verify the pivot. |
| 13 | Barbell Standing Rollout | Needs correction | PASS | REVIEW | The standing variant explicitly permits kneeling, changing the lever. Its braced sagittal rollout also lacks a rotational challenge. | A kneeling start changes the stipulated standing support base. |
| 28 | Cable Wrist Roller | Needs correction | PASS | REVIEW | No spindle is supplied to wind the cable, and isometric tracking conflicts with the described wrist rotation. | Required winding spindle is missing from linked equipment. |
| 47 | Ring Rear-Lever Row | Needs correction | PASS | REVIEW | The arms-forward setup describes a different lever orientation, and the straight-arm pull tag conflicts with the elbow-flexing row. | Elbow flexion conflicts with a straight-arm constraint in the pulling phase. |
| 51 | Ring Walking Plank | Valid | REVIEW | REVIEW | Alternating forward ring reaches challenge trunk stability with feet supporting part of the load. | Contact assessment incomplete. |
| 53 | Single-Arm Dumbbell Seated Arnold Press | Needs correction | PASS | REVIEW | Back support contradicts the unsupported trunk demand. The specified upright bench position also needs confirmation. | A pad supports the trunk despite the unsupported-trunk demand. |
| 70 | Weighted Vest Bench Hamstring Bridge | Valid | REVIEW | REVIEW | A vest laid across the hips can load a heel-elevated hamstring bridge. | Confirm which part of the vest rises with the pelvis and which rests on the support. |
| 72 | Weighted Vest Bench Single-Arm Dumbbell Row | Needs correction | PASS | REVIEW | The row requires an unlisted dumbbell and should track that external weight. The supported torso is not the rowing load. | Required handheld dumbbell is missing from linked equipment. |
| 75 | Weighted Vest Ring Archer Row | Valid | REVIEW | REVIEW | A planted stance and asymmetric pull toward one ring permit a vest-loaded archer row. | Confirm resistance from the wearable through torso motion or bracing |
| 78 | Weighted Vest Ring Inverted Row Hold | Valid | REVIEW | REVIEW | A worn and secured vest adds to the body mass supported by the ring grips during the static row. | Verify that the garment and all removable loads stay secured during inversion. |
| 81 | Weighted Vest Squat Rack Assisted Sissy Squat | Needs correction | PASS | PASS | The descent cue sends knees backward. A sissy squat requires forward knee travel as the aligned thighs and torso lean back. | — |

## New generation

All independently assessed candidates.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 1 | Ab Wheel Torso Rotation | Needs correction | PASS | PASS | Name promises rotation but cues forbid it. Forward rollout opens the hips and resists spinal extension, contrary to the joint action. | — |
| 3 | Barbell Rack-Supported Standing Rollout | Needs correction | PASS | REVIEW | A bar racked at hip height has no horizontal rolling track on a racking-only rack. | Gravity supplies no moment about the vertical trunk axis. Verify the resistance path. |
| 5 | Bench Step-Over | Needs evidence | REVIEW | REVIEW | Step-over mechanics fit, but the adjustable bench must be stable and rated for standing and lateral stepping. | Verify bench height, traction and suitability for standing loads on one foot. |
| 7 | Cable Hip Flexion | Needs correction | REVIEW | REVIEW | Requires an unavailable ankle strap. Driving the knee up primarily trains hip flexors, with only rectus femoris from the quads assisting. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. · Linked equipment does not establish RACKED_BAR_SUPPORT. |
| 8 | Cable Kneeling Hamstring Curl | Needs correction | REVIEW | REVIEW | Requires an unavailable ankle strap. Upright kneeling also limits heel travel as the knee is already bent. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. |
| 11 | Cable Prone Hamstring Curl | Needs correction | REVIEW | REVIEW | An ankle strap is unavailable and the single-ankle setup does not explain bilateral resistance. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. |
| 12 | Cable Resisted Neck Flexion | Needs evidence | PASS | PASS | No setup explains how the rope or handle safely applies resistance to the head during seated flexion. | — |
| 13 | Cable Seated Hip Abduction | Needs correction | PASS | PASS | Requires an unavailable thigh strap and cues one thigh despite bilateral metadata. | — |
| 14 | Cable Seated Hip Adduction | Needs correction | PASS | PASS | Requires an unavailable thigh strap and describes one thigh pulling inward despite bilateral metadata. | — |
| 17 | Cable Standing Hip External Rotation | Needs correction | REVIEW | REVIEW | The prescribed ankle cuff is unavailable for loading external rotation. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. |
| 18 | Cable Standing Hip Internal Rotation | Needs correction | REVIEW | REVIEW | The prescribed ankle cuff is unavailable for loading internal rotation. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. |
| 19 | Cable Standing Leg Extension | Needs correction | REVIEW | REVIEW | Ankle cuff is unavailable and a front pulley pulls the ankle toward extension instead of resisting it with the hip neutral. | Linked equipment does not establish ANKLE_STRAP_ATTACHMENT. |
| 22 | Dumbbell Forearm Pronation | Valid | REVIEW | REVIEW | One supported forearm can pronate with a dumbbell held off center for leverage. | Independent hand travel cannot share a single load |
| 23 | Dumbbell Forearm Supination | Valid | PASS | PASS | One supported forearm can supinate with a dumbbell held off center for leverage. | — |
| 25 | Dumbbell Isometric Internal Rotation | Needs correction | PASS | REVIEW | With the elbow at the side and torso upright, gravity loads elbow flexion without resisting inward shoulder rotation. | Gravity supplies no moment about the vertical shoulder axis. Verify the resistance path. |
| 26 | Dumbbell Kneeling Hip Flexor Lift | Needs evidence | PASS | PASS | No setup identifies where the dumbbell acts on the lifting leg or how the kneeling knee lift loads the quadriceps. | — |
| 27 | Dumbbell Overhead Lateral Flexion | Valid | PASS | PASS | One overhead dumbbell increases the lateral bending moment as the obliques control the bend and return. | — |
| 28 | Dumbbell Overhead Shoulder External Rotation | Needs evidence | PASS | REVIEW | The upper-arm angle is unclear. A vertical humerus provides no gravitational torque about its rotation axis, unlike a raised elbow at shoulder height. | Gravity supplies no moment about the vertical shoulder axis. Verify the resistance path. |
| 29 | Dumbbell Prone Cobra | Needs evidence | REVIEW | REVIEW | No cue establishes how one dumbbell loads a bilateral prone cobra while preserving its arm action. | No secure hand control for each free load · Verify external load retention without a secure grip or mounting |
| 30 | Dumbbell Prone Incline Press | Needs correction | PASS | PASS | Prone conflicts with the face-up incline press setup. The bench also supports the trunk despite the unsupported demand. | — |
| 32 | Dumbbell Rack-Supported Curl | Needs evidence | PASS | PASS | Check whether the rack uprights are spaced to support both upper arms during the curl. A racking capability alone does not establish that geometry. | — |
| 33 | Dumbbell Rear Delt Row | Valid | REVIEW | REVIEW | A single dumbbell supports a unilateral elbows-out rear-delt row. | A hinged standing row with both hands on a dumbbell is plausible, but two elbows-high pulls to rear delts cannot be completed as one single repetition for a count of 1. · Shared grip conflicts with two required independent hand paths |
| 34 | Dumbbell Ring Reverse Lunge | Needs evidence | REVIEW | REVIEW | Both hands carry weights. The ring role during the backward step is unspecified. | No secure hand control for each free load · Verify external load retention without a secure grip or mounting |
| 35 | Dumbbell Ring Split Squat | Needs evidence | PASS | PASS | A rear foot could rest in a ring, but hand assistance would conflict with the pair. Confirm placement. | — |
| 36 | Dumbbell Ring Squat | Needs correction | PASS | PASS | Both hands are occupied by dumbbells, leaving no hand for conventional ring-assisted squatting. | — |
| 37 | Dumbbell Ring Step-Up | Needs correction | REVIEW | REVIEW | The cue places both dumbbells at the sides while expecting ring support with no free hand. | A ring suspended from above can provide hand support while one arm holds a dumbbell, and the step-up remains plausible only if the planned loading is reduced to one dumbbell rather than the specified two. · No secure hand control for each free load · No linked impact-rated platform · Verify bench height, traction and suitability for standing loads on one foot. |
| 38 | Dumbbell Scapular Depressor | Needs correction | REJECT | REJECT | The bilateral cue calls for two dumbbells despite one listed. Hanging weights also assist depression. | Shared grip conflicts with two required independent hand paths · Resolve the conflict between the original instructions and proposed quantity · Check hand-held load count against the linked implement (pair). |
| 40 | Dumbbell Seated Hip External Rotation | Needs correction | REVIEW | REVIEW | Gravity on a dumbbell at the outer knee does not oppose seated outward thigh rotation. | No secure hand control for each free load · Gravity supplies no moment about the vertical hip axis. Verify the resistance path. |
| 41 | Dumbbell Seated Hip Internal Rotation | Needs evidence | REVIEW | REVIEW | Confirm a way to load the rotating lower leg with one dumbbell and justify adductors as primary over the hip internal rotators. | The torso and nonworking leg are resting/steadying while the dumbbell is pinched between the thighs, so only isometric adductor squeeze is produced rather than unilateral hip internal rotation against a dumbbell load. · No secure hand control for each free load · Verify external load retention without a secure grip or mounting · Gravity supplies no moment about the vertical hip axis. Verify the resistance path. |
| 42 | Dumbbell Standing Knee Flexion | Needs evidence | REVIEW | REVIEW | The heel curl is sound, but no secure unilateral dumbbell placement through the arc is established. | Proposed hand support conflicts with the original contacts · The same phase requires 2 supporting and 1 additional gripping hands. |
| 44 | Dumbbell Suitcase Hold | Valid | PASS | PASS | One-sided timed loading challenges the obliques and lumbar stabilizers against side bending. | — |
| 45 | Dumbbell Supine Shoulder Flexion | Valid | PASS | PASS | A supine single-arm raise from the side toward vertical loads the anterior deltoid. | — |
| 46 | Dumbbell Wrist Deviation | Valid | PASS | PASS | A single dumbbell held off center can resist wrist deviation through the forearm muscles. | — |
| 55 | Weighted Vest Bench Mountain Climber | Valid | REVIEW | REVIEW | Bench-supported alternating knee drives with a secured vest challenge abdominal bracing. | A torso-mounted load does not directly oppose the recorded limb motion · Proposed motion removes the original torso support · Only trunk muscles are primary targets for a loaded hip action. Verify the prime mover. |
| 56 | Weighted Vest Bench One-Arm Plank with Shoulder Tap | Valid | PASS | PASS | One hand supports the incline plank while the free hand taps, challenging trunk rotation control. | — |
| 57 | Weighted Vest Rack-Supported Pallof Press | Needs correction | PASS | REVIEW | The cue assumes an anchored handle. Neither the vest nor the rack supplies a lateral pull. | Gravity supplies no moment about the vertical trunk axis. Verify the resistance path. |
| 58 | Weighted Vest Rack-Supported Sissy Squat | Valid | PASS | PASS | Light hand balance allows a vest-loaded knee-dominant squat with hips held extended. | — |
| 59 | Weighted Vest Ring Kneeling Rollout | Valid | PASS | PASS | Knees on floor and hands on rings allow a partial-body-weight anti-extension rollout. | — |
| 60 | Weighted Vest Ring Offset Push-Up | Needs correction | PASS | PASS | The cue pairs shoulder flexion with elbow flexion on descent. The shoulder moves into extension or horizontal abduction, reversing on ascent. | — |
| 62 | Weighted Vest Squat Rack Assisted Split Squat with Knee Drive | Valid | PASS | PASS | Light rack contact leaves the front leg driving the vest-loaded rise and rear knee lift. | — |

Run `python3 score.py` here to recompute the comparison offline.
