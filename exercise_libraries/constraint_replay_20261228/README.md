# Physical validation replay · 28 December 2026

DeepSeek V4.1 Flash on OpenCode Go read the setup and execution cues of the same 400 exercises. Inventory, names, prior assessments and audit labels were withheld from the reader. The comparison reuses the saved plans, catalogue decisions and independent labels. The active library was unchanged.

| Decision | Good | Confirmed problem | Uncertain | Total |
|---|---:|---:|---:|---:|
| PASS | 177 | 67 | 18 | 262 |
| REVIEW | 55 | 61 | 14 | 130 |
| REJECT | 0 | 8 | 0 | 8 |

All eight rejections matched a problem label. This measures row classification, not whether the reason matches the audit. Only 5.9% of confirmed problems received a hard rejection. Including the review queue, 50.7% were held and 23.7% of good exercises were withheld. The earlier gate held 26 confirmed problems, four good rows and three uncertain rows. Its single hold bucket combined different kinds of evidence.

On identical old OpenCode readings the new gate passes 67 confirmed problems and 182 good rows. With new readings and verification it still passes 67 problems and passes five fewer good rows. The larger queue accounts for much of the change from the original pipeline.

## Evidence

- [400 decisions](structured_cases.json) and [totals](structured_summary.json). Audit numbers are shuffled relative to the input ordinals.
- [OpenCode readings](verified_traces.json). The final capture took 128 seconds plus 11 seconds for targeted recovery and checks. Of 17 initially unresolved rows, a mutually exclusive muscle-role schema recovered nine. Eight incomplete rows remained in REVIEW. Five potential physical conflicts received a second reading from the same model. These timings exclude development runs and the separate wording test.
- [Previous OpenCode readings rescored](opencode_summary.json) and [cue-only annotations rescored](annotated_summary.json). Both use the new gate without new independent verification calls.
- [Fresh synthetic transfer](transfer_final.json). Labels were frozen before inference. The comparator scored 23 of 24 descriptions correctly, with matching decisions for 11 of 12 pairs. One reading invented a return. This small test does not estimate full-library quality.
- The controlled mutations exercise individual checks before independent verification. Of 1,818 pairs, 156 controls already failed or needed review. Among the remaining 1,662, 1,267 mutations triggered rejection, 362 triggered review and 33 passed. The set includes 392 renamed exact copies.

## Reproduction

From the repository root, use `PYTHONPATH=. .venv-linux/bin/python benchmarks/exercise_generalization/physical_publication.py --structured` for offline replay. Use `--opencode` for the preceding provider readings, or no flag for the separately annotated inputs. The capture script reuses completed receipts and calls the configured provider only for missing work.
