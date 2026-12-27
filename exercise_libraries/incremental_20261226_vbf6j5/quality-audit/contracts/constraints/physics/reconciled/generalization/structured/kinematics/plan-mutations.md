# Physical plan contract checks

Revalidated 3 unmodified plans from the scored definitions. The solver rejected 11 of 11 one-change tests.

Each eligible control contributes one test per applicable check, with one support test per linked role. Each test starts from the original plan. A dash means no eligible case. These are deterministic invariant checks. They do not measure novelty, rendering fidelity or detection on unseen movements.

| Check | Rejected / tested | Rejection reasons |
|---|---:|---|
| Hand capacity | 2/2 | Simultaneous grips exceed two hands (2) |
| Support permission | 3/3 | Unsupported role on linked equipment (3) |
| Cable attachment | — | — |
| Cable direction | — | — |
| Effort travel | 2/2 | Load direction conflicts with effort or controlled return (2) |
| Single-joint moment arm | 3/3 | Load passes through the working pivot without a moment arm (3) |
| Wearable load transfer | — | — |
| Static contact | 1/1 | Hold and displacement disagree (1) |

[Per-case results](plan-mutations.json)
