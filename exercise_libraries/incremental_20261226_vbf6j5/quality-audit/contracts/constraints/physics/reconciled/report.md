# Reconciled physical model benchmark

Each cell shows flags **before → after** on the same definitions. REVIEW and REJECT both count as flags. A flag can identify a different issue from the independent review. Cases needing evidence are excluded from detection and false-alarm rates.

| Sample | Assessed | Problems detected | False alarms | Uncertain cases flagged |
|---|---:|---:|---:|---:|
| [Original library](library.json) | 569 | 44/44 (100.0%) → 44/44 (100.0%) | 0/469 (0.0%) → 0/469 (0.0%) | 44/56 (78.6%) → 44/56 (78.6%) |
| [First generation](holdout.json) | 18 | 7/7 (100.0%) → 7/7 (100.0%) | 1/6 (16.7%) → 1/6 (16.7%) | 2/5 (40.0%) → 2/5 (40.0%) |
| [Second generation](fresh.json) | 48 | 16/17 (94.1%) → 16/17 (94.1%) | 2/25 (8.0%) → 2/25 (8.0%) | 3/6 (50.0%) → 3/6 (50.0%) |
| [Third generation](unseen.json) | 43 | 17/18 (94.4%) → 17/18 (94.4%) | 4/14 (28.6%) → 4/14 (28.6%) | 3/11 (27.3%) → 3/11 (27.3%) |
| [Fourth generation](new.json) | 40 | 12/18 (66.7%) → 18/18 (100.0%) | 3/12 (25.0%) → 0/12 (0.0%) | 6/10 (60.0%) → 7/10 (70.0%) |
| [New generation](live/execution.json) | 43 | 18/23 (78.3%) → 18/23 (78.3%) | 1/11 (9.1%) → 1/11 (9.1%) | 3/9 (33.3%) → 3/9 (33.3%) |

The five earlier sets were available during development. The new generation produced 76 drafts and 63 definitions. The independent novelty screen retained 43 of those definitions. Only this last sample tests generalization to new candidates.

[Definitions](live/source.json) · [Novelty](live/novelty.json) · [Assessments](live/assessments.json) · [Prior decisions](live/before.json)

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
| 51 | Ring Walking Plank | Valid | REVIEW | REVIEW | Alternating forward ring reaches challenge trunk stability with feet supporting part of the load. | Contact assessment incomplete. |
| 70 | Weighted Vest Bench Hamstring Bridge | Valid | REVIEW | REVIEW | A vest laid across the hips can load a heel-elevated hamstring bridge. | Confirm which part of the vest rises with the pelvis and which rests on the support. |
| 75 | Weighted Vest Ring Archer Row | Valid | REVIEW | REVIEW | A planted stance and asymmetric pull toward one ring permit a vest-loaded archer row. | Confirm resistance from the wearable through torso motion or bracing |
| 78 | Weighted Vest Ring Inverted Row Hold | Valid | REVIEW | REVIEW | A worn and secured vest adds to the body mass supported by the ring grips during the static row. | Verify that the garment and all removable loads stay secured during inversion. |
| 81 | Weighted Vest Squat Rack Assisted Sissy Squat | Needs correction | PASS | PASS | The descent cue sends knees backward. A sissy squat requires forward knee travel as the aligned thighs and torso lean back. | — |

## Fourth generation

Status changes, remaining misses and false alarms.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 1 | Ab Wheel Torso Rotation | Needs correction | PASS | REVIEW | Name promises rotation but cues forbid it. Forward rollout opens the hips and resists spinal extension, contrary to the joint action. | The name requires trunk rotation while the execution prohibits rotation. |
| 13 | Cable Seated Hip Abduction | Needs correction | PASS | REVIEW | Requires an unavailable thigh strap and cues one thigh despite bilateral metadata. | Cable connection to the thigh requires an unlisted cuff or strap. |
| 14 | Cable Seated Hip Adduction | Needs correction | PASS | REVIEW | Requires an unavailable thigh strap and describes one thigh pulling inward despite bilateral metadata. | Cable connection to the thigh requires an unlisted cuff or strap. |
| 22 | Dumbbell Forearm Pronation | Valid | REVIEW | PASS | One supported forearm can pronate with a dumbbell held off center for leverage. | — |
| 30 | Dumbbell Prone Incline Press | Needs correction | PASS | REVIEW | Prone conflicts with the face-up incline press setup. The bench also supports the trunk despite the unsupported demand. | The named torso orientation is opposite to the setup. |
| 33 | Dumbbell Rear Delt Row | Valid | REVIEW | PASS | A single dumbbell supports a unilateral elbows-out rear-delt row. | — |
| 35 | Dumbbell Ring Split Squat | Needs evidence | PASS | REVIEW | A rear foot could rest in a ring, but hand assistance would conflict with the pair. Confirm placement. | 2 supporting hands plus 2 separate grips exceed two hands. |
| 36 | Dumbbell Ring Squat | Needs correction | PASS | REVIEW | Both hands are occupied by dumbbells, leaving no hand for conventional ring-assisted squatting. | The proposed free load uses an unlisted strap, cuff or fastener. · 2 supporting hands plus 2 separate grips exceed two hands. |
| 55 | Weighted Vest Bench Mountain Climber | Valid | REVIEW | PASS | Bench-supported alternating knee drives with a secured vest challenge abdominal bracing. | — |
| 60 | Weighted Vest Ring Offset Push-Up | Needs correction | PASS | REVIEW | The cue pairs shoulder flexion with elbow flexion on descent. The shoulder moves into extension or horizontal abduction, reversing on ascent. | Shoulder in the first phase: cues imply extend, but the joint description says flex. · Shoulder in the return phase: cues imply flex, but the joint description says extend. |

## New generation

All independently assessed candidates.

| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |
|---:|---|---|---|---|---|---|
| 1 | Barbell Ab Wheel Rollout | Needs correction | REVIEW | REVIEW | A barbell rollout and an ab-wheel rollout use different rollers. No role for the second implement or way to load the wheel is given. | Proposed clearance not established · Foot retention on the rolling support is unconfirmed |
| 4 | Barbell Kneeling Landmine Press | Needs correction | REVIEW | REVIEW | The kneeling press needs a landmine pivot. The rack only supports racking the bar. | Linked equipment does not establish LANDMINE_ATTACHMENT. |
| 5 | Barbell Landmine Romanian Deadlift | Needs correction | REVIEW | REVIEW | The cue explicitly anchors the bar at the rack base, outside the available rack function. | Linked equipment does not establish LANDMINE_ATTACHMENT. |
| 6 | Barbell Landmine Squat | Needs correction | REVIEW | REVIEW | The rack corner cannot serve as the specified landmine pivot. | Linked equipment does not establish LANDMINE_ATTACHMENT. |
| 7 | Barbell Nordic Hamstring Curl | Valid | PASS | PASS | The Nordic setup anchors the ankles and the bar adds external resistance to controlled knee extension and flexion. | — |
| 8 | Barbell Rack-Assisted Pull-Up | Needs correction | REVIEW | REVIEW | The racked bar is used as a hanging support and the pull-up station as a footrest. Bar weight would not measure the assistance. | Verify transverse implement clearance past the seat |
| 9 | Barbell Rack-Supported Bent-Over Row | Needs correction | REVIEW | REVIEW | The cue describes a chest-supported prone row with rack pickup. The bent-over rack support and axial loading labels misdescribe it. | Incomplete source profile · Verify load-bearing rack stops at the required starting height. |
| 10 | Barbell Rack-Supported Hip Thrust | Needs correction | PASS | PASS | The bench supports the back and the bar loads the pelvis. Neither rack support nor spinal axial loading describes the cued thrust. | — |
| 11 | Barbell Ring Dip | Needs correction | REVIEW | REVIEW | Both hands hold rings and no barbell load is supported. Overhead stability also mislabels the arms-down support. | No compatible execution demonstrated · The stated overhead stability demand conflicts with the reconstructed arm position. · Check primary chest targeting. The recorded phases only describe lower-body actions and vertical pressing. |
| 12 | Barbell Single-Arm Landmine Press | Needs correction | REVIEW | REVIEW | The setup requires anchoring the bar in a rack corner for a landmine press. | Linked equipment does not establish LANDMINE_ATTACHMENT. · The stated overhead stability demand conflicts with the reconstructed arm position. |
| 13 | Barbell Squat Rack Support Hold | Needs evidence | PASS | PASS | Bar position and how the athlete supports it are unclear. Slight elbow flexion alone does not establish a shoulder and trap hold. | — |
| 16 | Cable Assisted Pull-Up | Needs correction | PASS | PASS | Both hands grip the pull-up bar and there is no suitable body attachment for upward cable assistance. | — |
| 17 | Cable Kneeling Hip Extension | Needs evidence | PASS | PASS | A bilateral kneeling rope hinge is plausible, but the backward thigh cue suggests a kickback. The cable connection and working legs need clarification. | — |
| 18 | Cable Neck Extension | Needs evidence | PASS | PASS | No head contact or attachment is described. Verify how the listed rope or handle would transfer cable force to the head, as for the prior neck-flexion assessment. | — |
| 20 | Cable Prone Face Pull | Valid | PASS | PASS | Prone incline support and a rope allow bilateral retraction and external rotation toward the face. | — |
| 21 | Cable Pullover Crunch | Valid | PASS | PASS | One rope permits a bilateral pullover combined with resisted trunk flexion. | — |
| 22 | Cable Rear-Delt Row | Valid | PASS | PASS | A two-handed rope row with elbows out can load the rear delts and scapular retractors. | — |
| 24 | Cable Seated Ulnar Deviation | Valid | PASS | PASS | A single handle and supported forearm allow resisted movement toward the little finger. | — |
| 25 | Cable Seated Wrist Extension | Valid | PASS | PASS | Both rope ends can load supported wrists into flexion for simultaneous resisted extension. | — |
| 26 | Cable Single-Arm Reverse Fly | Valid | PASS | PASS | The far hand can pull a single handle across and away from the torso for rear-delt work. | — |
| 29 | Dumbbell Bottoms-Up Overhead Hold | Needs evidence | PASS | PASS | A vertical dumbbell can be balanced on one end, but the grip and end shape needed for a bottoms-up hold are unspecified. | — |
| 30 | Dumbbell Copenhagen Plank | Needs correction | REVIEW | REVIEW | The top leg requires a bench missing from the gear list, and the cue gives no role for the dumbbell. | Incomplete source profile · Linked equipment does not establish BENCH or FLAT_BENCH or INCLINE_BENCH. |
| 31 | Dumbbell Dragon Flag | Needs correction | REVIEW | REVIEW | A loose dumbbell behind the head is not a fixed anchor. The spinal and hip flexion cue also contradicts the rigid-body instruction. | No secure hand control for each free load · Verify external load retention without a secure grip or mounting |
| 32 | Dumbbell Feet-Elevated Ring Push-Up | Needs correction | REVIEW | REVIEW | The feet and hands are occupied by the bench and rings. The cued bodyweight push-up has no supported dumbbell load. | No compatible execution demonstrated · Verify bench height, traction and suitability for standing loads on one foot. |
| 34 | Dumbbell Iron Cross Hold | Needs evidence | REVIEW | REVIEW | Both hands support the ring cross. How the single dumbbell is held securely remains unspecified. | A suspended gymnastic-ring hang can hold the torso under tension while wide elbows and the chest/forearm pinch retain one dumbbell, but a countdown hold has no lowering phase to finish. · No secure hand control for each free load · Verify external load retention without a secure grip or mounting · 2 supporting hands plus 1 separate grips exceed two hands. |
| 35 | Dumbbell Kneeling Ring Rollout | Needs correction | REVIEW | REVIEW | Both hands hold rings and the knees stay grounded. The described rollout provides no moving dumbbell load for weight tracking. | Resolve the conflict between the original instructions and proposed quantity |
| 37 | Dumbbell Rear Delt Swing | Valid | PASS | PASS | A bent-over single-arm rear delt swing works with one dumbbell. | — |
| 39 | Dumbbell Scapular Depressor Hold | Needs evidence | REVIEW | REVIEW | A weighted active hang is plausible. With both hands supporting the body, verify how the single dumbbell is secured. No placement is specified. | The hang places the body under tension from the bar, but clamping a dumbbell between the thighs while static and hanging does not load the scapular depressors through the arms in any clear way and adds an unrelated hold; the scapular depression hold itself is feasible hanging from the bar. · No secure hand control for each free load · Verify external load retention without a secure grip or mounting |
| 40 | Dumbbell Sissy Squat | Valid | PASS | PASS | One hand can hold the weight at the chest while the other touches the rack for balance. | — |
| 42 | Ring Supported Pistol Squat | Valid | PASS | PASS | Light ring assistance permits a unilateral quad and glute squat with variable unloading. | — |
| 43 | Ring-Assisted Dumbbell Squat | Needs correction | REJECT | REJECT | The setup calls for dumbbells in both hands plus simultaneous ring grips, with only one dumbbell listed. | Independent hand travel cannot share a single load · Resolve the conflict between the original instructions and proposed quantity · Check hand-held load count against the linked implement (pair). · 2 supporting hands plus 1 separate grips exceed two hands. |
| 48 | Spin Bike Isometric Sprint Hold | Needs evidence | PASS | PASS | Sustained static pedal force depends on whether the bike can hold the crank position under the intended load. | — |
| 49 | Squat Rack Assisted Corner Row | Needs correction | REVIEW | REVIEW | The row requires an unlisted bar and a rack that can take a leaning bodyweight pull. | Linked equipment does not establish PULL_UP_BAR. |
| 50 | Squat Rack Assisted Hanging Leg Raise | Needs correction | REVIEW | REVIEW | The rack has no authorized hanging support for a suspended leg raise. | Incomplete source profile · Linked equipment does not establish PULL_UP_BAR. |
| 51 | Squat Rack Assisted Inverted Dip | Needs correction | REVIEW | REVIEW | The rack lacks a listed dip bar and leaning back to pull the chest toward a bar describes a row. | Linked equipment does not establish PULL_UP_BAR. · Check primary chest targeting. The recorded phases only describe lower-body actions and vertical pressing. |
| 52 | Squat Rack Assisted Inverted Row | Needs correction | REVIEW | REVIEW | A hip-height bar is missing and the rack cannot serve as a bodyweight row anchor. | Linked equipment does not establish PULL_UP_BAR. |
| 53 | Squat Rack Assisted Side-Lying Hip Abduction | Needs correction | PASS | PASS | The setup attaches a ring to a rack restricted to racking and direct light hand balance. | — |
| 54 | Weighted Vest Bench L-Sit | Needs evidence | REVIEW | REVIEW | The cue leaves the athlete seated. Confirm hips lift clear so the arms support the vest in an L-sit. | The vest adds arm support demand without directly increasing the moment of the extended legs. |
| 57 | Weighted Vest Pull-Up Station Bench Press | Needs correction | REVIEW | REVIEW | Fixed pull-up handles cannot be pressed upward and the bench prevents the instructed body descent. | No compatible execution demonstrated |
| 60 | Weighted Vest Single-Leg Glute Bridge | Valid | REVIEW | REVIEW | The single-leg bridge lifts part of the vested torso through hip extension with floor support. | Confirm which part of the vest rises with the pelvis and which rests on the support. |
| 61 | Weighted Vest Standing Low-to-High Ring Woodchop | Needs correction | PASS | PASS | Standing rotation with a torso vest supplies no specified opposing torque or suspended body lean to load the ring sweep. | — |
| 62 | Weighted Vest Suitcase Carry | Needs evidence | PASS | PASS | A one-sided carry requires a vest handle suitable for supporting the full load throughout the walk. | — |
| 63 | Weighted Vest Wall Sit with Ring Row | Needs correction | PASS | PASS | A fixed wall sit leaves no body travel for a loaded ring row. Pulling slack rings to the ribs would provide no row resistance. | — |

Run `python3 score.py` here to recompute the comparison offline.
