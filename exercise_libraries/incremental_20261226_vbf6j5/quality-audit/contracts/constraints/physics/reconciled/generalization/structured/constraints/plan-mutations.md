# Physical plan contract checks

Revalidated 5 unmodified plans from the scored definitions. The solver rejected 14 of 14 one-change tests.

Each eligible control contributes one test per applicable check, with one support test per linked role. Each test starts from the original plan. A dash means no eligible case. These are deterministic invariant checks. They do not measure novelty, rendering fidelity or detection on unseen movements.

| Check | Rejected / tested | Rejection reasons |
|---|---:|---|
| Hand capacity | 5/5 | Simultaneous grips exceed two hands (5) |
| Support permission | — | — |
| Cable attachment | — | — |
| Cable direction | — | — |
| Effort travel | 5/5 | Load direction conflicts with effort or controlled return (5) |
| Single-joint moment arm | 4/4 | Load passes through the working pivot without a moment arm (4) |
| Wearable load transfer | — | — |
| Static contact | — | — |

[Per-case results](plan-mutations.json)
