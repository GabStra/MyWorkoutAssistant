# Decision review

The five earlier sets informed development. The [comparison](report.md) counts a flag whenever a record reaches REVIEW or REJECT. That metric alone cannot tell whether the explanation matches the independent assessment.

## Fourth generation

All six newly flagged problems match a recorded defect. All went to REVIEW. The new rules leave existing REJECT decisions intact.

| Source row | Independent defect | New evidence |
|---|---|---|
| 1 | Rotation in the name contradicts the instruction to avoid it | Compared the named action with the execution cue |
| 13 and 14 | A cable strap must wrap the thigh | The specified connection is absent from the linked hardware. This finding does not resolve laterality. |
| 30 | Prone position conflicts with a face-up setup | Compared named orientation with the instruction to lie back |
| 36 | Two grips and ring support compete for the same hands | Counted simultaneous grips and found an invented suspension strap |
| 60 | Shoulder action is reversed relative to the descent | A separate reconstruction confirmed extension on descent and flexion on return |

Three valid entries cleared review. Row 22 uses one gripping hand. Row 33 permits one working arm and has no explicit bilateral requirement. Row 55 loads active trunk bracing through hand support. One uncertain case, row 35, was newly flagged because the inferred hand support would conflict with two weights. A foot-supported configuration still needs verification.

## Fresh review protocol

The [raw assessments](live/blind-reviews.json) cover every automatically eligible definition. Reviewers received names, equipment, targets, tracking and cues without decisions. The [novelty screen](live/novelty.json) compared the drafts against the original library and four previous generations. The [locked labels](live/assessments.json) cover only the retained intersection. Two judgments moved to the uncertain group before scoring. Row 18 lacks head-contact information and row 39 lacks dumbbell placement during a hang. Neither omission establishes whether the proposed interface works. These are model-assisted reviews without physical trials.

Run `python3 replay.py` from this folder to rebuild historical decisions using saved observations. Run `python3 verify.py` to check the fresh labels and replay the final layer, then `python3 score.py` to regenerate the comparison. The production integration remains opt-in via `--audit-mechanics`.

## Fifth generation after the freeze

Both versions flagged 18 of 23 problems, one of 11 valid entries and three of nine uncertain cases. No scored decision changed. Row 43 gained a relevant explanation about simultaneous grips. It had already been flagged for a quantity mismatch.

The five misses were rows 10 (rack role and axial loading), 16 (missing cable-to-body connection), 53 (unsupported ring attachment to the rack), 61 (no established opposing torque) and 63 (no loaded rowing path against a wall). Row 60 was the false alarm. The validator asked how much vest mass rose in a single-leg bridge despite a plausible partial lift.

Detection is an upper bound on correct explanations. Rows 4, 5, 6 and 12 identified the missing pivot directly. Row 30 identified the missing bench. Several inherited warnings were generic or off target. For example, row 8 cited seat clearance instead of the proposed use of a racked bar for hanging. Row 57 reported no compatible execution without identifying the fixed handles. See the [complete reasons](report.md) for all 43 entries.
