# Why 23 exercise reviews disagreed with the independent labels

The [replayed scores](scores.json) match the published benchmark. Of 530 records, 119 were labelled problematic, 370 valid and 41 uncertain. Seven problematic records passed every stage. All 16 incorrectly flagged valid records were sent to review. None was rejected. Ten had gaps alone, five had findings alone and one had both. The labels are the evaluation reference, not measurements of hardware or a clinical assessment.

## Seven misses

| Cohort and exercise | Where the evidence was lost | Generic correction |
|---|---|---|
| Previous · Barbell Atlas Stone Lift | The model recorded a free bar and an extension. Neither records whether an encircling bear hug has a suitable surface. | Compare the required grasp with the implement geometry. Keep an elbow cradle distinct from encircling a bulky object. |
| Previous · Ring Inverted Row | Ring Row was retrieved. The verifier inferred a material loading difference between unspecified and specified anchor height. | Require opposing evidence on both sides before treating an attribute as different. |
| Previous · Weighted Vest Ring Dip Hold | Ring Support Hold was retrieved. The forward check said same, the reverse was uncertain over hanging versus pressing down. The identity verifier cited the joint summary. | Keep an unresolved pair and check where the hands bear weight relative to the body. Never silently merge it. |
| Fresh · Nordic Hamstring Curl Reverse Nordic Raise | Both contract readers and the consistency reader challenged the combined title. The verifier accepted the knee description instead. | Require the identity check to cite the disputed title and compare its entire claim with the motion. |
| Fresh · Weight Vest Burpee | The trace shows straight elbows throughout and no press. It lists no triceps driver. The primary targets include chest and triceps. The readers raised different objections about abs and tracking. | Check each primary target against loaded actions or explicit isometric work. Missing driver labels alone are insufficient. |
| Holdout · Weighted Reverse Lunge | The first reviewer caught the front-leg timing reversal. The verifier quoted the title and treated extension as happening on return despite the explicit simultaneous claim. | Bind each direction to its limb and event. Require the disputed joint clause as evidence. |
| Live · Spin Bike Alternate-Leg Drive | Steady-State Ride was retrieved. Signature comparison vetoed the pair before confirmation over alternating versus bilateral and a seated modifier present on only one side. | Compare which limbs participate separately from their timing. Compare posture from both cues before using a modifier as a veto. |

All three duplicate pairs appeared in each other's top four candidates. The duplicate gates in catalogue_review.duplicates and movement_signature.Signature.incompatible explain these misses. The ring hold has both an identity issue and a duplicate concern. Count it once.

## Sixteen false alarms

| Cohort and exercise | Trigger | Recommended treatment |
|---|---|---|
| Previous · Single-Arm Dumbbell Bench Press | Supine support was treated as incompatible with the unsupported-trunk tag. The cue asks for anti-rotation. | Separate surface contact from resisted rotation. Clarify the tag rather than treating the entire movement as infeasible. |
| Previous · Weighted Vest Ring Push-Up | Both recovery reads said height changes, but a stationary or incidental load interpretation persisted. | Reconcile the worn load against torso displacement during the working stroke. |
| Fresh · Barbell Skull Crusher | Seat-clearance reads disagreed. One retry said clear and the other unknown. | Check whether the described path actually crosses the seat before requiring clearance. |
| Fresh · Spin Bike Single-Leg Pedaling Drill | Retention and clearance for the resting leg were not established. | Preserve a conditional equipment question. |
| Fresh · Spin Bike Standing-to-Seated Transition Intervals | The balance objection received an uncertain answer. | Report incomplete evidence separately from contradiction. |
| Fresh · Weight Vest Glute Bridge | The model could not establish which part of the vest rises. | Preserve a load-placement question without treating it as proof of impossible movement. |
| Holdout · Barbell Bent-Over Row | The reviewer assigned shoulder extension to both travel directions. | Check directions on the same stroke and preserve the stated reversal. |
| Holdout · Barbell Hip Thrust | A generated proposal invented a front rack and wedged bar. Its contradiction was attributed to the original hip load. | Reject the proposal alone unless the original text supports the same finding. |
| Holdout · Barbell Overhead Press | The initial consistency reading was absent. | Keep a bounded retry and an explicit unknown if it fails. |
| Holdout · Dumbbell Bulgarian Split Squat | Rear foot on the bench, front foot flat. The role reader missed the floor contact and requested a standing rating. | Resolve the driving and resting foot separately. Preserve standing or stepping onto a platform as a distinct case. |
| Holdout · Dumbbell Rear-Foot-Elevated Split Squat | Same support-role error with a single load. | Apply the same role check independently of load count. |
| Holdout · Dumbbell Single-Arm Wrist Curl | A choice between thigh and bench became a mandatory bench. | Require one satisfiable support option, not all alternatives. |
| Holdout · Dumbbell Walking Lunge | The proposal described feet rolling through ground contact. The observation said roller absent, but the proposal added a rolling apparatus requirement. | Bind the action to the supporting object and original cues. |
| Holdout · Nordic Hamstring Curl | The reviewer treated an untimed knee-flexion summary as a descent claim and inferred hip flexion. | Compare only explicitly timed claims or unambiguous single strokes. |
| Holdout · Weighted Wall Sit | Recovery expected changing height in a stationary hold. | Check the sustained load path during holds separately from displacement during repetitions. |
| Live · Ab Wheel Rollout | Primary load count was zero while the proposal counted one accessory. One reader put feet on the wheel despite the hands gripping it. | Compare counts within the same equipment role and ground the contact in the cues. |

## Screening experiments

The [read-only probes](diagnose.py) scan all rows without exercise names or IDs as rules. [Case evidence and affected rows](cases.json) include the original judgments, findings, gaps and verification quotes. These are retrospective screens on stored results. They do not predict how a model will answer a corrected prompt.

| Probe | Problematic | Valid | Uncertain |
|---|---:|---:|---:|
| Reopen a passing identity or joint objection when the compatible verdict quotes the wrong field | 3 | 1 | 0 |
| Treat “front foot flat” as planted within the existing rear-foot support check | 0 | 2 | 0 |
| Identify a sole roller alert from a proposal when contact evidence says absent and source text has no roller cue | 0 | 1 | 0 |
| Clear every gap-only review | 6 | 10 | 12 |

The first probe would raise detection to 115/119 and false alarms to 17 if all four cases went to review. The extra valid case is the previous cohort's Weighted Vest Reverse Lunge. A wrong-field quote warrants a focused recheck, not an automatic finding. The two support probes identify errors for inspection. Equipment ratings and foot support still require evidence. Blanket gap suppression would lose six true detections.

## Implementation order

1. In catalogue_review.consistency, retain the disputed field with each objection. Restrict its verification quote to that field and reuse the existing retry. In execution.validate_execution, keep failed proposals separate from source findings.
2. In the existing support and contact checks, distinguish required versus alternative supports, primary versus accessory count, and support versus propulsion. Preserve unresolved hardware questions.
3. For duplicates, require a demonstrated material difference for a veto. Keep unresolved cases out of automatic merges. Test with both equivalent and deliberately different paired descriptions.
4. Only then add the missing grip and prime-mover checks. Re-evaluate the four cohorts, diagnosis accuracy, equivalent-pair vetoes and fresh blind cases before promoting changes.

Reproduce from the repository root with the local response caches available.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:.
v=exercise_libraries/evidence_simplification_20261227_yO06id
.venv-linux/bin/python exercise_libraries/relations_20261227/replay.py --verify
.venv-linux/bin/python "$v/diagnose.py" | cmp - "$v/cases.json"
```
