# Spatial contacts and resistance · 28 December 2026

DeepSeek V4.1 Flash through OpenCode Go supplied 400 new geometry readings and 387 valid new phase traces. The final gate requested independent verification for 66 geometries. The 400 frozen exercises, independent classifications, equipment, plans, identity readings, duplicate comparisons and metadata proofs stayed fixed. No library entries changed. The new rules can request review only.

| Replay | Known issues passed | Issues reviewed | Issues rejected | Good rows reviewed | Good rows rejected |
|---|---:|---:|---:|---:|---:|
| [Prior phase traces, previous gate](../identity_replay_20261228/identity_summary.json) | 40 | 88 | 8 | 61 | 0 |
| [Prior phase traces, combined gate](fixed_summary.json) | 27 | 101 | 8 | 64 | 0 |
| [Fresh phase traces, previous gate](control_summary.json) | 44 | 84 | 8 | 72 | 0 |
| [Fresh phase traces, combined gate](fresh_summary.json) | 33 | 95 | 8 | 74 | 0 |

The [fixed comparison](fixed_cases.json) caught eight additional equipment issues and five mechanics issues. The [fresh comparison](fresh_cases.json) caught eight and three respectively. The fresh queue grew by 13, with 11 additional issues, three additional good rows and one good row released when its possible duplicate was held. The same 16 uncertain rows passed in both fresh variants. Of 136 known problems, the combined fresh gate withheld 103. Of 232 good exercises, 158 passed.

The three additional good rows involved bench use mistaken for exclusion, an ambiguous leg anchor and vest fitting conflated with later hand support. The remaining fresh misses comprise 18 mechanics, two equipment, four metadata, four duplicates and five identity issues. A single joint cannot describe compound paths. Neither a single dead point nor an anatomical rotation label establishes zero torque over a stroke. Agreement between two readings can still reflect a shared misinterpretation.

## Checks and limitations

- [Transfer cases](final_transfer.json) scored 12/16. One grounded-foot suspension case was flagged incorrectly. A level rotation, an assisted cable stroke and an axial twist escaped. An independent author froze the cases. They were inspected during development, so this is a regression set now. [Phase transfer](transfer_final.json) scored 22/24 with 10/12 consistent pairs. [Identity transfer](blind.json) scored 12/16. The latter two test separate readers.
- The fresh physical benchmark flagged 1,606 of 1,640 mutations with clear controls. Another 179 controls already triggered the baseline. For the added spatial interventions, 132 of 205 controls were initially clear and all 132 changed to alerts. These test deterministic logic before verification, excluding extraction errors.
- The [citation experiment](pilot/citation_summary.json) added 21 good reviews for nine issues. The final implementation independently rereads cue facts and checks physical constraints in code. The same frozen inputs were used during development. A new blind generation is needed to estimate generalization.
- Reproduce offline with the project Python environment and repository root on PYTHONPATH. Run benchmarks/exercise_generalization/physical_publication.py with --spatial fixed, --spatial control and --spatial fresh, then benchmarks/exercise_generalization/spatial_transfer.py. Stored receipts avoid repeat calls. capture_spatial.py collects geometry and identity transfer. capture_physical.capture with this directory collects phase traces and phase transfer.
