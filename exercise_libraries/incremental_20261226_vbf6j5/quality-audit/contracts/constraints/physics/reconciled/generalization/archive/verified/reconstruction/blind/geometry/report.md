# Blind geometry benchmark

The solver validated each reference plan. The audited subset also has an archived execution pass. Only masked titles, implement types and accessory names reached the model. Identical inputs count once per attribute. Conflicting references are excluded. Diagonal travel requires every component.

| Set | Field | Eligible | Estimated | Correct | Wrong | No estimate | Majority guess |
|---|---|---:|---:|---:|---:|---:|---|
| Audited | pulley | 27 | 2 | 2 | 0 | 25 | low on 22/27 |
| Audited | travel | 96 | 1 | 0 | 1 | 95 | ['up'] on 76/96 |
| All | pulley | 89 | 13 | 13 | 0 | 76 | low on 75/89 |
| All | travel | 349 | 13 | 11 | 2 | 336 | ['up'] on 304/349 |

## By reference value across both sets

| Field | Reference | Eligible | Correct | Wrong | No estimate |
|---|---|---:|---:|---:|---:|
| pulley | high | 14 | 5 | 0 | 9 |
| pulley | low | 75 | 8 | 0 | 67 |
| travel | ['back', 'up'] | 1 | 0 | 0 | 1 |
| travel | ['back'] | 14 | 1 | 0 | 13 |
| travel | ['down', 'forward'] | 2 | 0 | 2 | 0 |
| travel | ['down'] | 12 | 1 | 0 | 11 |
| travel | ['forward', 'up'] | 1 | 0 | 0 | 1 |
| travel | ['forward'] | 15 | 1 | 0 | 14 |
| travel | ['up'] | 304 | 8 | 0 | 296 |

Excluded 2 ambiguous input–attribute pairs. The larger set includes drafts. Both passes used the same model. Historical plans describe intended mechanics and do not establish the only possible execution.

[Results](results.json) · [Plan references](references.json) · [Model readings](estimates.json)
