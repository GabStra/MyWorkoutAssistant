# Load ownership, physical support and equipment uncertainty

The revised validator caught six additional problems on the unseen 112, five from wearable load ownership and one from a supported torso. This is a concentrated improvement. The general duplicate problem remains open.

| Sample | Problems flagged | Alerts on usable entries | Precision | Recall |
|---|---:|---:|---:|---:|
| Four historical cohorts, 530 | 116 → 116 of 119 | 11 → 11 of 370 | 91.3% → 91.3% | 97.5% → 97.5% |
| Frozen 85 | 11 → 15 of 18 | 10 → 8 of 61 | 52.4% → 65.2% | 61.1% → 83.3% |
| Unseen 112 | 16 → 22 of 28 | 18 → 17 of 78 | 47.1% → 56.4% | 57.1% → 78.6% |

All non-pass statuses count as alerts. Uncertain independent verdicts are excluded from precision and recall. A flag can be unrelated to the real problem. Counting only findings and excluding verification questions, the unseen run detected 22 of 28 with 10 false alarms (68.8% precision). The frozen 85 had 14 detections with two false alarms. Verification questions remain visible. Missing supports and unknown impact ratings remain actionable.

## Duplicate quality

- Frozen set — the revised version identified both independently labeled duplicate pairs and selected the preferred records. The original identified neither.
- Unseen set — each version found one of five explicitly labeled pairs ignoring direction. The original marked the better rollout as the duplicate. The revised version lost that link and correctly linked the two wearable bridges. Two other wearable duplicates were flagged for unavailable load selection without identifying their partners. Exact directed matches went from zero to one. Neither version can reliably merge duplicates.
- The six remaining missed entries are the redundant rollout, straight versus flexed knees in a hold, rack uprights used for dips, shoulder direction during a dip, a high cable assisting a raise, and bilateral versus unilateral rowing. See the [complete blind audit](unseen.md) and [85-entry replay](frozen.md).

## Method and verification

The generation used the same six primary implements and accessory scope, same sample request and no saved responses from previous runs. The production generator produced 112 definitions. Two independent model reviewers saw the projected records and inventory, agreed on 106 verdicts and had six disagreements. Final adjudication also checked the tracking contract. Their [labels](live/final.json) were [frozen](live/freeze.json) before comparing decisions. No exercises were published to the active library.

The baseline and revision used the same generated definitions and identical mechanics and execution results. Exact prompts reused responses within the experiment. Changed prompts required fresh calls, so downstream model variation remains possible. Logical review requests rose from 553 to 568. The revised run reused the 166 generation requests. Both versions reproduced offline. The older 530 had zero status changes and passed the existing release check. The 85-entry replay and historical cohorts also reproduced offline. The focused suite passed 179 tests.

[Paired scores](comparison.json) · [Historical scores](scores.json) · [Full unseen records and decisions](unseen-audit.json) · [Generated library](live/library.json)

From the repository root with PYTHONPATH set to benchmarks/exercise_generalization:. use the project Python environment to run replay.py --verify, live/run.py --baseline --offline, live/run.py --revised --offline, compare.py and table.py in this directory. The local response cache and baseline source snapshot are required. No app build was needed for these Python-only changes.
