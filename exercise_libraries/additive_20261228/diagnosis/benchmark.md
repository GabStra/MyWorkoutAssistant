# Frozen publication replay

The revised gate published 32 usable entries out of 33 in the additive batch. All 25 previously usable publications survived. Seven more passed, including the more faithful of two overlapping hinges. Of the original 16 audit exclusions, 15 moved to review. The remaining mismatch lists both front and rear deltoids as primary for a pressing action. The broad shoulder classification cannot verify that distinction.

| Frozen proposals | Before | After | Usable recovery | Review queue |
|---|---:|---:|---:|---:|
| Additive, 70 | 25/41 (61.0%) | 32/33 (97.0%) | 25 → 32 of 36 | 28 → 36 |
| Cold, 157 | 77/94 (81.9%) | 81/90 (90.0%) | 77 → 81 of 121 | 61 → 65 |
| Earlier replay, 205 | 120/144 (83.3%) | 122/138 (88.4%) | 120 → 122 of 158 | 59 → 65 |

The additive audit includes novelty. Both earlier audits assess instruction quality and primary targeting only. Their net gains include turnover. The cold set gained seven usable entries and lost three. The earlier replay gained six usable entries, lost four and admitted one additional audit-negative entry. Some wording and grip checks remain conservative. See [every changed decision and reason](benchmark.json).

## Controls

- Without the two source archives the additive result was 32/35 (91.4%). Restoring the bound plans alone produced 32/33. Prior concerns remained for 12 candidates but overlapped other holds. No unique gain from history is established here.
- All 145 plans survived export and reload, including the original solver records. Reversing candidate order preserved all publication decisions in every run.
- The script verifies input hashes and matches names, IDs, setup, execution and primary groups to the labels for all 396 rows reaching publication. The remaining 36 upstream decisions stay fixed. It rechecks archived transitions, reuses independent observations and runs the production publication gate. No new extraction, candidate retrieval, model calls or generation took place. Live runtime and behavior on unseen instructions are untested.
- The additive failures informed development. These are retrospective measurements. Neither the installed library nor the frozen reference has changed.

Run from the repository root with the project environment.

```bash
PYTHONPATH=. .venv-linux/bin/python exercise_libraries/additive_20261228/diagnosis/benchmark.py
```
