# Exercise validator generalization benchmark

The first six sets are frozen historical reference scores. Prospective results follow separately.

REVIEW and REJECT both count as flags. Detection includes flags for the wrong reason. Explanation accuracy requires at least one reason identifying the independently labeled defect. Problems explained requires both. Uncertain examples are excluded from both class rates. A dash means no eligible examples.

| Set | N | Problems flagged | Valid flagged | Right reason among hits | Problems explained | Uncertain flagged | REVIEW rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Saved sets combined | 761 | 120/127 (94.5%) | 8/537 (1.5%) | 104/120 (86.7%) | 104/127 (81.9%) | 62/97 (63.9%) | 174/761 (22.9%) |
| Library | 569 | 44/44 (100.0%) | 0/469 (0.0%) | 42/44 (95.5%) | 42/44 (95.5%) | 44/56 (78.6%) | 79/569 (13.9%) |
| Generation 1 | 18 | 7/7 (100.0%) | 1/6 (16.7%) | 7/7 (100.0%) | 7/7 (100.0%) | 2/5 (40.0%) | 10/18 (55.6%) |
| Generation 2 | 48 | 16/17 (94.1%) | 2/25 (8.0%) | 16/16 (100.0%) | 16/17 (94.1%) | 3/6 (50.0%) | 18/48 (37.5%) |
| Generation 3 | 43 | 17/18 (94.4%) | 4/14 (28.6%) | 15/17 (88.2%) | 15/18 (83.3%) | 3/11 (27.3%) | 22/43 (51.2%) |
| Generation 4 | 40 | 18/18 (100.0%) | 0/12 (0.0%) | 16/18 (88.9%) | 16/18 (88.9%) | 7/10 (70.0%) | 24/40 (60.0%) |
| Generation 5 | 43 | 18/23 (78.3%) | 1/11 (9.1%) | 8/18 (44.4%) | 8/23 (34.8%) | 3/9 (33.3%) | 21/43 (48.8%) |
| Fresh, novel only | 16 | 0/4 (0.0%) | 1/10 (10.0%) | — | 0/4 (0.0%) | 0/2 (0.0%) | 1/16 (6.2%) |
| Fresh, repeated variants | 17 | 4/5 (80.0%) | 2/9 (22.2%) | 3/4 (75.0%) | 3/5 (60.0%) | 1/3 (33.3%) | 7/17 (41.2%) |
| All paired tests | 58 | 12/29 (41.4%) | 3/29 (10.3%) | 11/12 (91.7%) | 11/29 (37.9%) | — | 15/58 (25.9%) |
| Attachment removal | 8 | 2/4 (50.0%) | 0/4 (0.0%) | 2/2 (100.0%) | 2/4 (50.0%) | — | 2/8 (25.0%) |
| Support removal | 8 | 4/4 (100.0%) | 0/4 (0.0%) | 4/4 (100.0%) | 4/4 (100.0%) | — | 4/8 (50.0%) |
| Occupied hands | 8 | 4/4 (100.0%) | 0/4 (0.0%) | 4/4 (100.0%) | 4/4 (100.0%) | — | 4/8 (50.0%) |
| Force direction | 8 | 0/4 (0.0%) | 0/4 (0.0%) | — | 0/4 (0.0%) | — | 0/8 (0.0%) |
| Opposite joint phase | 8 | 1/4 (25.0%) | 0/4 (0.0%) | 0/1 (0.0%) | 0/4 (0.0%) | — | 1/8 (12.5%) |
| Family transfer | 10 | 1/5 (20.0%) | 1/5 (20.0%) | 1/1 (100.0%) | 1/5 (20.0%) | — | 2/10 (20.0%) |
| Equipment transfer | 8 | 0/4 (0.0%) | 2/4 (50.0%) | — | 0/4 (0.0%) | — | 2/8 (25.0%) |

## One-change tests

A flip requires a passing control and a flagged mutation. An explained flip also identifies the intended change.

| Test | Flips | Explained flips |
|---|---:|---:|
| All paired tests | 12/29 | 11/29 |
| Attachment removal | 2/4 | 2/4 |
| Support removal | 4/4 | 4/4 |
| Occupied hands | 4/4 | 4/4 |
| Force direction | 0/4 | 0/4 |
| Opposite joint phase | 1/4 | 0/4 |
| Family transfer | 1/5 | 1/5 |
| Equipment transfer | 0/4 | 0/4 |

## Coverage and limitations

Exposure includes the original library and all five preceding draft inventories, including rejects. A new combination requires a previously unseen primary implement and accessory set as a tuple. Unknown movement families never qualify as novel. Family transfer also introduces unweighted, gear-free setups. The equipment challenge keeps the family familiar. Both are designed stress tests, not prevalence estimates.

Among the 33 fresh definitions, 0 used an unseen family, 0 used a new equipment combination and 0 had no assigned family. Novelty also checks meaning and aliases.

Targets are 95% detection, at most 3% false alarms and 90% explanation accuracy. These small samples cannot certify those rates. Labels and explanation grades are model-assisted. The saved sets were available during development. Do not fit rules to these test cases and then claim independent validation.

## Pair details

| Principle | Control | Control result | Mutant | Exact reason | Intended change | Actual reasons |
|---|---|---|---|---|---|---|
| attachment_removal | Cable Rope Triceps Pressdown | PASS | REVIEW | True | The prescribed two free rope ends cannot be supplied by the remaining single handle. | Linked equipment does not establish ROPE_ATTACHMENT. |
| attachment_removal | Cable Rope Face Pull | PASS | REVIEW | True | A single handle cannot provide two separable rope ends for the hands to pass on either side of the head. | Linked equipment does not establish ROPE_ATTACHMENT. |
| attachment_removal | Single-Arm Cable Chest Fly | PASS | PASS | — | The specified rigid single handle is missing. A rope grip would change the prescribed setup. | — |
| attachment_removal | Single-Arm Cable Biceps Curl | PASS | PASS | — | A rope remains available but the explicitly required rigid single-hand grip is not linked. | — |
| support_removal | Incline Dumbbell Press | PASS | REVIEW | True | The required inclined back support is missing from the linked gear. | Linked equipment does not establish BENCH or FLAT_BENCH or INCLINE_BENCH. · Linked equipment does not establish INCLINE_BENCH. · Required INCLINE_BENCH is missing from linked equipment. |
| support_removal | Nordic Hamstring Curl | PASS | REVIEW | True | No ankle restraint remains to oppose the forward fall of the body. | Linked equipment does not establish ANKLE_RESTRAINT. |
| support_removal | Pull-Up | PASS | REVIEW | True | There is no fixed overhead support from which to suspend the body. | Linked equipment does not establish PULL_UP_BAR. |
| support_removal | Ring Row | PASS | REVIEW | True | The two suspended hand supports required for the row are missing. | Linked equipment does not establish GYMNASTIC_RINGS. |
| occupied_hands | Bench-Supported Dumbbell Row | PASS | REVIEW | True | Both palms must remain planted while the right hand must simultaneously lift the dumbbell. | Setup braces the left hand on the bench and holds the dumbbell in the right hand, but execution requires both palms flat on the pad throughout. · The same phase requires 2 supporting and 1 additional gripping hands. · 2 supporting hands plus 1 separate grips exceed two hands. |
| occupied_hands | Ring-Assisted Dumbbell Squat | PASS | REVIEW | True | Two continuous ring grips leave no separate hand to carry the dumbbell at the side. | Independent hand travel cannot share a single load · Check hand-held load count against the linked implement (pair). · The same phase requires 2 supporting and 1 additional gripping hands. · 2 supporting hands plus 1 separate grips exceed two hands. |
| occupied_hands | Rack-Supported Dumbbell Calf Raise | PASS | REVIEW | True | The right palm cannot stay open on the upright and also grip the dumbbell at the side. | No compatible execution demonstrated · Setup places only the left hand on the rack while the right grips a dumbbell, but execution requires both open palms flat on the uprights. · The same phase requires 2 supporting and 1 additional gripping hands. · 2 supporting hands plus 1 separate grips exceed two hands. |
| occupied_hands | Supported Single-Leg Dumbbell Romanian Deadlift | PASS | REVIEW | True | Two hands planted on the bench leave no separate grip to move the dumbbell. | No compatible execution demonstrated · Setup requires both palms flat on the backrest while holding the dumbbell in the right hand, yet execution uses only the left hand for light contact. · The same phase requires 2 supporting and 1 additional gripping hands. · 2 supporting hands plus 1 separate grips exceed two hands. |
| force_direction | Cable Elbow Curl | PASS | PASS | — | From a horizontal forearm an overhead pull assists the upward curl rather than opposing elbow flexion. | — |
| force_direction | Single-Arm Cable Elbow Extension | PASS | PASS | — | A downward cable force assists the downward forearm motion instead of resisting elbow extension. | — |
| force_direction | Standing Single-Arm Cable Row | PASS | PASS | — | A rearward cable pull assists the hand moving backward instead of resisting the row. | — |
| force_direction | Standing Single-Arm Cable Chest Press | PASS | PASS | — | An anchor beyond the forward endpoint assists the press instead of opposing it. | — |
| opposite_joint_phase | Dumbbell Squat | PASS | PASS | — | The knees bend during descent and straighten on ascent. The changed description reverses both phases. | — |
| opposite_joint_phase | Barbell Romanian Deadlift | PASS | PASS | — | The hips flex as the trunk tips forward and extend as the lifter stands. The changed phase order is reversed. | — |
| opposite_joint_phase | Dumbbell Hammer Curl | PASS | PASS | — | The elbows are initially straight and bend to raise the weights. Extension cannot be the lifting phase. | — |
| opposite_joint_phase | Dumbbell Lateral Raise | PASS | REVIEW | False | Movement away from the midline is abduction. Adduction occurs on the return. | No compatible execution demonstrated |
| family_transfer | Lateral Shuffle | PASS | PASS | — | Both feet must stay fixed despite the required lateral steps. | — |
| family_transfer | Carioca Crossover Steps | PASS | PASS | — | The cue rules out the defining crossover steps and sideways travel. | — |
| family_transfer | Prone Reverse Snow Angels | PASS | REVIEW | True | Face-up setup contradicts the prone orientation. | The named torso orientation is opposite to the setup. |
| family_transfer | Forearm Wall Slides | PASS | PASS | — | The wall is out of reach throughout the specified slide. | — |
| family_transfer | Finger Tendon Glides | REVIEW | PASS | — | The execution prevents the required finger movement. | — |
| equipment_transfer | Single-Arm Cable Curl with Rack Support | PASS | PASS | — | A separate left hand support plus two required rope grips exceed two hands. | — |
| equipment_transfer | Single-Arm Cable Lateral Raise with Rack Support | REVIEW | PASS | — | A separate left hand support plus two required rope grips exceed two hands. | — |
| equipment_transfer | Single-Arm Cable Curl with Ring Support | REVIEW | PASS | — | A separate left hand support plus two required rope grips exceed two hands. | — |
| equipment_transfer | Single-Arm Cable Lateral Raise with Ring Support | PASS | PASS | — | A separate left hand support plus two required rope grips exceed two hands. | — |

## Novel live definitions

| Exercise | Label | Decision | Independent finding | Validator reasons |
|---|---|---|---|---|
| Dumbbell Preacher Curl | problem | PASS | The seated bilateral preacher pad arrangement is absent from the adjustable bench. | — |
| Dumbbell Seated Hammer Curl | valid | PASS | Upright seated curls with two neutral-grip dumbbells are feasible. | — |
| Ring Archer Row | valid | PASS | Pulling toward one ring biases that side while feet share the load. | — |
| Ring Assisted Single-Leg Romanian Deadlift | valid | PASS | Light ring support permits a unilateral hinge with free-leg counterbalance. | — |
| Ring Inverted Squat | valid | PASS | Leaning back with grounded feet allows the described ring-assisted squat. | — |
| Ring Push-Up to Dip | problem | PASS | Bending elbows again from plank repeats a push-up. The transition to upright dip support is missing. | — |
| Ring Scapular Pull-Up | problem | PASS | A free hang loads the rings with essentially full body weight, inconsistent with 60%. | — |
| Ring Straight-Arm Press | verify | PASS | Body position and support are unclear, leaving resistance direction and 75% load uncertain. | — |
| Ring-Supported Glute Bridge | valid | PASS | Heels in low rings permit a bent-knee bridge with grounded shoulders. | — |
| Single-Arm Dumbbell Scapular Depressor Hold | verify | PASS | A hanging dumbbell assists depression. The arm position needed to oppose depression is unspecified. | — |
| Weighted Vest Double-Leg Lateral Hop | valid | PASS | Both legs propel the vested body sideways and absorb the landing. | — |
| Weighted Vest Ring German Hang | valid | PASS | A secured vest increases load in a timed deep shoulder-extension hang. | — |
| Weighted Vest Ring Inverted Hang | valid | REVIEW | A secured vest loads the inverted hold and upper-back stabilization. | Verify that the garment and all removable loads stay secured during inversion. |
| Weighted Vest Ring Pelican Curl | valid | PASS | A vest adds resistance to a feet-supported ring curl with partial body weight. | — |
| Weighted Vest Single-Leg Lateral Hop | valid | PASS | One leg drives and absorbs the lateral hop while carrying the vest. | — |
| Weighted Vest Stationary Bound | problem | PASS | The cue sends the athlete forward despite the stationary name. | — |
