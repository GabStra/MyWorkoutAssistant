# Movement identity and metadata · 28 December 2026

The 400-exercise replay used DeepSeek V4.1 Flash through OpenCode Go. Both cue readers received only setup and execution. Plans, equipment, the original catalogue decisions and independent audit labels were held fixed. The baseline uses the preceding run's saved physical traces. The fresh control and D share new traces, including verification. The supplied library was unchanged.

| Replay | Known issues passed | Issues reviewed | Issues rejected | Good rows reviewed | Good rows rejected |
|---|---:|---:|---:|---:|---:|
| [Prior gate, previous readings](../constraint_replay_20261228/structured_summary.json) | 67 | 61 | 8 | 55 | 0 |
| [D, previous readings](fixed_summary.json) | 47 | 81 | 8 | 65 | 0 |
| [Prior gate, fresh readings](control_summary.json) | 61 | 67 | 8 | 50 | 0 |
| [D, fresh readings](identity_summary.json) | 40 | 88 | 8 | 61 | 0 |

On the same fresh traces, D withheld another 21 known problems and 11 good rows for review. Automatic rejection recall remained 8/136. The remaining 32 uncertain rows split into 14 passes and 18 reviews. The full queue contains 167 rows. The 225 passes include 171 good, 40 problematic and 14 uncertain entries. No candidate was promoted to the active library.

## Diagnosis

[All 67 prior misses](misses.json) include the evidence, missing check, original audit number, current findings and both controlled comparisons. Of these 67, 29 now require review and 38 still pass. Two previously held problems also pass on fresh evidence, #75 and #300. Both previously had a resistance path warning. The first has an unresolved spatial conflict. The second lacks the advertised reverse movement. Movement extraction changed between runs.

The biggest groups were force direction relative to a working joint (9), missing bound resources (7), setup transitions (6), primary versus stabilizing roles (6), fragmented identity (6), and incomplete stage transitions (6). Raw muscle tags can assign the same anatomical group to two roles before the app normalizes them. Different region tags can also be intentional, so ambiguous cases require review.

A held row does not establish a correct diagnosis. For example, #36 was flagged for roles and fixed joints, while the original audit identified knee clearance. Seven of the 29 new holds had missing traces, including one with a separate metadata warning. Ten of the remaining 40 issues are equipment errors and 18 are mechanics errors. The next priority is checking support allocation and joint-relative resistance through each phase.

## Checks and limitations

- [400 decisions](identity_cases.json) use [400 cue-derived identities](identities.json), [384 valid physical traces](verified_traces.json), [metadata comparisons](metadata.json) and [224 candidate pairs](pairs.json). Local Qwen embeddings retrieved neighbors. DeepSeek compared the cues. Automatic suppression of a proposed link requires corroborating physical evidence and a retained representative.
- [16 frozen synthetic identity pairs](blind.json) tested pair comparison with the candidate supplied. All eight distinct pairs were classified correctly. Six of eight equivalent pairs matched. One was unresolved and one was classified as different. This measures pair comparison, not retrieval recall.
- [Physical transfer](transfer_final.json) scored 23/24 descriptions correctly, with consistent decisions on 11/12 pairs.
- [Metadata controls](metadata_controls.json) flagged all 687 eligible single-field mutations before adjudication. The broader physical checks flagged 1,628/1,647 eligible mutations, including 360 reviews. The two suites exercise different layers and should not be pooled.
- Fresh model readings were used for the same exercises. These results do not estimate the quality of a newly generated library.

## Reproduction

From the repository root, set `export PYTHONPATH=.` and use `.venv-linux/bin/python` for the scripts under `benchmarks/exercise_generalization/`. Run `capture_identity.py` and `compare_identity.py` to reuse evidence or request missing work through the shared client. Run `physical_publication.py` with `--identity`, `--identity-fixed` and `--fresh-control` separately to reproduce the three comparisons offline.
