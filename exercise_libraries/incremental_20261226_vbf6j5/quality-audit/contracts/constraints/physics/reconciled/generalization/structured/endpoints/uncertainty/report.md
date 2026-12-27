# Reconstruction decisions

Same-candidate comparison on two development samples. REVIEW and REJECT both withhold the description. PASS still requires the separate fidelity and downstream reviews. The second reading uses the same provider with a different prompt. Agreement does not prove safety.

| Sample | Description | Blind label | Original | Revised |
|---|---|---|---|---|
| Earlier | Glute Bridge | verify | PASS | PASS |
| Earlier | Hinged Dumbbell Hip Hinge | valid | PASS | PASS |
| Earlier | Supine Dumbbell Wrist Curl | verify | Withheld | PASS |
| Earlier | Dumbbell Bench Triceps Extension | valid | PASS | PASS |
| Earlier | Dumbbell Kneeling Triceps Extension | problem | Withheld | REVIEW |
| Earlier | Dumbbell Prone Wrist Curl | problem | Withheld | REJECT |
| Earlier | Incline Dumbbell Bench Press (Eccentric) | problem | Withheld | REVIEW |
| Recent | Seated Dumbbell Lateral Raise | valid | PASS | PASS |
| Recent | Dumbbell Romanian Deadlift (Eccentric) | problem | Withheld | REVIEW |
| Recent | Dumbbell Bench Step-Up | verify | Withheld | PASS |
| Recent | Cable Reverse Wrist Curl | valid | Withheld | PASS |
| Recent | Single-Arm Dumbbell Prone Bench Row | problem | Withheld | REJECT |
| Recent | Single-Arm Dumbbell Incline Bench Press | problem | Withheld | REJECT |
| Recent | Dumbbell Plank Reach | problem | Withheld | REJECT |
| Recent | Two-Hand Dumbbell Lying Triceps Extension | valid | Withheld | REVIEW |
| Recent | Single-Arm Dumbbell Standing Single-Leg Romanian Deadlift | valid | Withheld | PASS |

## Downstream results for the recent sample

The table above stops at reconstruction. Support questions, duplicate checks and planning review still apply. The isolated run made no changes to the library.

- Held for review — Dumbbell Romanian Deadlift (Eccentric): Straight segments cannot put the distal end near the proximal joint at end | No matching hip extend in sagittal plane
- Held for review — Dumbbell Bench Step-Up: Verify bench height, traction and suitability for standing loads on one foot.
- Held for review — Two-Hand Dumbbell Lying Triceps Extension: Conflicting instructions: With the upper arms vertical and still, lowering the dumbbell behind the head cannot occur without shoulder extension; shoulder motion is required despite the instruction to keep the upper arms still. | Straight segments must lie on opposite sides of the pivot at end | Endpoint heights imply down travel, contrary to the described displacement | Cannot verify straight-limb load direction without proximal height at a fixed pivot
- Already present — Cable Reverse Wrist Curl
- PASS — Seated Dumbbell Lateral Raise
- PASS — Single-Arm Dumbbell Standing Single-Leg Romanian Deadlift

[Both readings](results.json) · [Production scopes](checked/live/generation.json)
