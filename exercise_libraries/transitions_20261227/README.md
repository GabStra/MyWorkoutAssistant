# Independent movement transitions

**Keep this audit advisory.** Adding all of its alerts to the current validator would gain one partially diagnosed issue and add 32 false alarms across 530 exercises. The library and publication rules are unchanged.

## Scope and evidence

A local llama.cpp server ran Qwen3.5-9B-Q6_K with thinking disabled, temperature zero and a finite GBNF grammar. One request sees setup and execution. Another sees only the joint description. Neither gets a title, label, peer, or the other reading. Shared code converts each permitted verb to relative start and end states and compares the same actor, side, axis and stroke. Static conditions span the movement. An untimed claim or missing comparison is inconclusive.

A negative control returned 123 without the grammar and 789 when constrained to 789. All 1,622 distinct uncached requests decoded within the grammar in 486.8 seconds on the RTX 4070 SUPER. Empty arrays are allowed. A schema-valid response can still misidentify an actor, contact or direction. Model and runtime differ from the earlier DeepSeek experiment, so these changes cannot be attributed solely to the grammar.

The [frozen inputs and rules](frozen.sha256) were scored with the prior runtime (2d8a3250). The project and shared runtime were then upgraded to b13735. Twelve independent constrained requests on each GPU passed syntax checks. The P40 reproduced 10/12 readings exactly and the RTX reproduced 11/12. Those smoke checks use the new runtime and different batching. The RTX also identified the color in a vision check.

## Results

| Cohort | Issues detected before | With additional alerts | False alarms before | With additional alerts |
|---|---:|---:|---:|---:|
| Previous, 296 | 67/70 | 67/70 | 2 | 18 |
| Fresh, 85 | 17/19 | 17/19 | 4 | 6 |
| Holdout, 85 | 18/19 | 19/19 | 9 | 16 |
| Live, 64 | 10/11 | 10/11 | 1 | 8 |
| Total, 530 | 112/119 | 113/119 | 16 | 48 |

The 41 uncertain rows are excluded from precision and recall. The extra finding concerns the timing of extension in a reverse lunge. It assigned both legs the same role, so it only partially identifies the labelled front-leg issue. The transition audit alone flagged 18 problem rows and 34 valid rows. It returned 413 unresolved readings across the 530 inputs. Seventy lacked a joint declaration. It would also veto six of 19 known duplicate pairs.

Across the original 24 descriptions and six rewrites per movement, adding alerts changes correct classifications from 163/168 to 152/168. On the earlier 20 and 24 comparison triplets the execution comparator distinguished 4 and 5 foils directly while falsely vetoing 8 and 3 equivalent descriptions. On 72 paraphrases it separated 13 from their foils and vetoed 23 equivalents. See [row-level comparisons](scores.json) and each cohort's report. These are comparison checks, separate from embedding retrieval.

| Paired contradictions | Earlier 16 | Fresh blind 24 |
|---|---:|---:|
| Contradictions flagged | 8 | 5 |
| Valid counterparts falsely flagged | 3 | 3 |
| Contradictions flagged without flagging the counterpart | 6 | 4 |
| Contradictory inputs unresolved | 4 | 17 |

The fresh pairs were written independently and reviewed by a second agent before scoring. Six were clarified. Of the 17 unresolved contradictions, seven had no shared actor, five had an empty reading, four disagreed about the side and one lacked a comparable movement axis. Two other invalid descriptions had some matching evidence. An agreement never certifies the whole movement. In T01 the cue described a moving shin but the execution reader reported shoulder movement, leaving nothing to compare with the knee claim.

## Usage

Start a local llama.cpp server with the pinned model and thinking disabled. Supply `--transition-port PORT` to the exercise generator to write `transitionReview` in the coverage report. This opt-in path uses the loopback server and makes no publication changes. Include `--audit-mechanics` to check duplicate links as well. The original `--audit-relations` remains available for comparison.

Replay the saved outputs offline from the project root.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:.
t=exercise_libraries/transitions_20261227
sha256sum -c "$t/frozen.sha256"
.venv-linux/bin/python benchmarks/exercise_generalization/transition_benchmark.py
.venv-linux/bin/python benchmarks/exercise_generalization/score_transitions.py
.venv-linux/bin/python "$t/summarize.py"
```
