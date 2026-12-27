# Blind legacy reconstruction

Two separately prompted passes of deepseek-v4.1-flash reviewed 540 descriptions. Each saw only the title, implement type and required accessory names. Neither saw the other's answers, the reviewed fields or any candidate comparisons.

473 definitions have at least one new hypothesis, including 250 of 255 with no previously populated attributes.

| Attribute | New hypotheses | Disagreed | Abstained | Invalid | Multiple | Reference matches | Compared | Available references |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| position | 319 | 46 | 93 | 2 | 0 | 24 | 28 | 40 |
| laterality | 301 | 26 | 10 | 1 | 0 | 107 | 111 | 127 |
| bench | 9 | 2 | 29 | 0 | 0 | 2 | 3 | 15 |
| pulley | 5 | 0 | 21 | 0 | 0 | 0 | 0 | 0 |
| travel | 23 | 2 | 307 | 11 | 0 | 0 | 0 | 2 |
| pattern | 326 | 53 | 62 | 6 | 32 | 50 | 54 | 61 |
| plane | 316 | 26 | 83 | 2 | 11 | 78 | 78 | 102 |

Setup alone matched 282 of 312 attempted references. Audit alone matched 294 of 317. Consensus matched 261 of 274 across 347 available references.

The first five columns describe missing applicable fields. The last three compare consensus to withheld reviewed inferences. Explicit title fields and draft hints are excluded from that check. References are model-assisted and can be wrong. Both passes use the same model. An agreement supplies an advisory estimate only.

[Attributes](attributes.json) · [Readings](estimates.json) · [Replay](summary.json)
