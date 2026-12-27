# Blind geometry benchmark

The solver validated each reference plan. The audited subset also has an archived execution pass. Only masked titles, implement types and accessory names reached the model. Identical inputs count once per attribute. Conflicting references are excluded. Diagonal travel requires every component.

| Set | Field | Eligible | Estimated | Correct | Wrong | No estimate | Majority guess |
|---|---|---:|---:|---:|---:|---:|---|
| Audited | pulley | 27 | 16 | 16 | 0 | 11 | low on 22/27 |
| Audited | travel | 96 | 76 | 73 | 3 | 20 | ['up'] on 76/96 |
| All | pulley | 89 | 47 | 46 | 1 | 42 | low on 75/89 |
| All | travel | 349 | 284 | 277 | 7 | 65 | ['up'] on 304/349 |

## By reference value across both sets

| Field | Reference | Eligible | Correct | Wrong | No estimate |
|---|---|---:|---:|---:|---:|
| pulley | high | 14 | 10 | 1 | 3 |
| pulley | low | 75 | 36 | 0 | 39 |
| travel | ['back', 'up'] | 1 | 0 | 0 | 1 |
| travel | ['back'] | 14 | 3 | 0 | 11 |
| travel | ['down', 'forward'] | 2 | 0 | 1 | 1 |
| travel | ['down'] | 12 | 10 | 0 | 2 |
| travel | ['forward', 'up'] | 1 | 0 | 0 | 1 |
| travel | ['forward'] | 15 | 1 | 5 | 9 |
| travel | ['up'] | 304 | 263 | 1 | 40 |

Excluded 2 ambiguous input–attribute pairs. The larger set includes drafts. Both passes used the same model. Historical plans describe intended mechanics and do not establish the only possible execution.

[Results](results.json) · [Plan references](references.json) · [Model readings](estimates.json)

## Source of each prediction

| Field | Source | Correct | Wrong |
|---|---|---:|---:|
| pulley | solver | 15 | 0 |
| pulley | consensus | 31 | 1 |
| travel | solver | 242 | 0 |
| travel | consensus | 35 | 7 |

The solver restricted each description to available single-effort paths. Only ambiguous descriptions went to both model passes with a menu of feasible paths and associated patterns. These are conditional estimates. [Blind control](../../report.md)
