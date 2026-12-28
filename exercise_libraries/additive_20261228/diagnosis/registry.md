# Physical movement registry and discovery audit

## Findings before implementation

1. The library already retained approved definitions and historical IDs. Both additive runs entered discovery with zero validated reference plans even though the two source archives could supply 145 projected plans at publication. The archived planning resume also lost the scope offer history.
2. The constraint solver already enumerated candidate configurations. The initial comparison grouped these by a different key from the final task index. Page priority reset on the next generation. Changing the order of accessory slots reduced recognized reference plans from 69 to 44.
3. Solver plans describe a joint and motion. Conventional proposals describe ordered joint actions. The old comparator read only the latter for several checks. Equivalent repetition protocols were compared as different literals. Missing contact and loading facts still need independent evidence.

## What changed

The production code reuses the existing constraint solver, incremental library and task index. It restores verified plans before the first comparison, rebinds a sole support by reviewed ID, and records scoped offer counts and approved physical fingerprints in the coverage sidecar. Multiple role assignments are never guessed. Candidate offers cannot approve or suppress a movement. Shared projection code supplies the working actions and prescription to the publication and evidence checks. Raw plan records, tracking, ordering, support roles, hand counts, load path and timing distinctions remain available.

## Deterministic discovery probe

The production generator ran with the original equipment and 145 reference definitions. The probe disabled catalogue seeding and returned no additional semantic matches and an empty selection so both paths had identical inputs without model variability. These are comparison requests in the controlled probe, not measured live savings.

| Measurement | Previous comparison path | Registry | Reloaded |
|---|---:|---:|---:|
| Retained definitions | 145 | 145 | 145 |
| Solver bindings available before comparisons | 0 | 69 | 69 |
| Options sent for semantic comparison | 358 | 247 | 247 |
| Comparison batches | 23 | 16 | 16 |
| Options offered for selection | 326 | 254 | 254 |

All 145 plan records survived reload. Of 79 solver records, nine had different compiled instructions and one had a changed candidate label. These ten and 66 conventional records remained eligible for evidence-based matching. The 69 verified records covered 70 scoped configurations because equivalent physical tasks can appear on multiple implements.

Of 598 raw configurations, 12 had unresolved transfer constraints, 261 were equivalent variants, 70 were covered and 255 remained open. The first page in each scope offered 254 unique configurations in total. The next pass included the remaining configuration. Reversing both equipment order and raw enumeration produced identical schedules and counts. All 279 controlled physical mutations of the 79 reference plans were rejected before and after the change. Two of four older controls were already invalid under both versions (wrist plane and compound joint), and the other two rejected all eight mutations.

## Publication replay

All four cohorts use the existing independent labels. Numbers are usable exercises divided by individual passes. The prior column uses the previous frozen gate for the first three cohorts and the live gate for the latest one. New joint checks sometimes lacked prior adjudications. The strict replay treats them as unresolved. The last column adds only missing action and plane decisions for 13 rows from DeepSeek V4.1 Flash via OpenCode Go (17 HTTP requests). Neither the proposals nor the audit labels changed.

| Cohort | Prior | Frozen evidence alone | Including new checks |
|---|---:|---:|---:|
| Additive 70 | 32/33 | 29/30 | 31/32 |
| Cold 157 | 81/90 | 80/89 | 81/90 |
| Earlier 205 | 122/138 | 120/136 | 122/138 |
| Latest 73 | 24/30 | 23/29 | 24/30 |

The wrist-flexion check returned a conflict verdict while its explanation said the two descriptions agreed. The gate withheld that candidate. On the 205-row cohort the selected representative changed for one pair, with no change in count. The latest cohort still falls below the required 37 of 73 passes. The previous retention threshold remains intact. These results establish repeatable configuration coverage and fewer comparison batches. They do not establish improved live precision, stable final selection, or a successful release.

Run the frozen comparison from the repository root with the saved evidence.

```bash
PYTHONPATH=. .venv-linux/bin/python exercise_libraries/additive_20261228/diagnosis/registry_benchmark.py
```

[Detailed results](registry_results.json) · [Supplemental decisions](registry_checks.json) · [Frozen input hashes](registry_inputs.json) · [Benchmark code](registry_benchmark.py)
