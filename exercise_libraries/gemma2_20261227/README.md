# Physical evidence experiments

Use `--audit-relations` with the exercise generator to add `relationReview` to the coverage JSON. This makes extra model requests. Combining it with `--audit-mechanics` also compares proposed duplicate links when both records have readings. The report never changes selection, publication or existing equipment checks. A partial reading can contain useful facts but cannot certify consistency. Rejected row indices refer to the extractor's zero-based fact list.

## Matching

Each query ranks 73 candidates. Each contrast compares the correct description with a physically different foil, counting ties as errors. The fresh set has six scenarios per category for support, direction, joint action and resistance. Models saw individual descriptions without the labels. The 72 rewrites cover 24 movements.

| Whole description | Top one /72 | Errors /72 | Earlier errors /20 | Fresh errors /24 |
|---|---:|---:|---:|---:|
| EmbeddingGemma | 72 | 7 | 5 | 5 |
| EmbeddingGemma 2 | 72 | 8 | 7 | 4 |
| MiniLM | 66 | 22 | 11 | 2 |
| BGE base | 71 | 9 | 8 | 9 |
| Qwen3 0.6B | 72 | 15 | 8 | 7 |
| Qwen3 4B | 72 | 15 | 7 | 3 |

Gemma used symmetric sentence similarity. The other models used their plain encoders. These are fresh grouped runs, so reduced-precision scores can differ slightly from earlier batch sizes. The [official Gemma 2 checkpoint](https://huggingface.co/google/embeddinggemma-2) ran locally with 768 dimensions and float32. Its asymmetric search prompt made 17 errors on 72 comparisons. The earlier Gemma used the verified BF16 GGUF and llama.cpp. Gemma 2 ranked 15/19 historical pairs in the first four versus 16/19 for Gemma. Each reached 19/19 combined with ordinary neighbors.

The model in settings.json extracted four short statements independently per input. The embedding comparison averages corresponding role cosines, using whole-cue similarity for missing roles. Gemma 2 made 22/72 and 8/24 errors on this method. A 50/50 blend made 17/72 and 6/24 errors. Extraction and aggregation are both possible sources of error. No embedding method establishes physical validity.

## Constrained facts

The seven fields are actor, side, phase, action, value, landmark and mode. Deterministic comparisons require aligned roles and overlapping phases. Missing facts cannot establish opposition. Schema checks happen after generation. The endpoint returned JSON with frequent vocabulary errors.

Of 863 distinct inputs, rejecting entire responses after one repair left 556 unresolved. Retaining only individually valid rows left 17 unusable readings, plus numerous partial readings. In the 530 historical rows there were 364 PARTIAL, 12 UNRESOLVED, 48 NO_CONFLICT_FOUND and 106 REVIEW. Reviews may themselves be partial. Of the additional flags on existing passes, 77 were labelled valid, two uncertain and two problematic. One of those two objections was unrelated to the labelled equipment problem and the other did not identify which leg was affected. Four known duplicate pairs received a spurious difference.

On the newly authored 16 coherent and 16 contradictory descriptions, one contradiction was detected, one coherent description flagged and one coherent description unresolved. Using deterministic differences as a tie breaker whenever exactly one candidate had differences worsened Gemma 2 from 4 to 6 errors on the fresh 24. A subsequent exploratory split of execution and declaration caught five contradictions with three false alarms on the same 16 pairs. That split has no independent confirmation. The new cases are synthetic, authored separately from the implementation.

Do not enable automatic rejection. The main failure is loss of phase and actor binding. Effort can contain multiple sequential actions. A comparison also needs independent evidence of what the cues imply, separate from what the joint description asserts.

## Replay

From repository root, using the existing virtual environment, local checkpoint and cached responses, run the following. The model benchmark requires CUDA. The strict and split scripts retain the diagnostic controls. Live extraction is explicitly opt-in.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:. HF_HUB_OFFLINE=1
py=.venv-linux/bin/python
b=benchmarks/exercise_generalization
g=exercise_libraries/gemma2_20261227
$py $b/score_embeddings.py
$py $g/prompts.py
$py $b/structured_benchmark.py
$py $g/strict_benchmark.py
$py $g/split.py
$py $g/check_caller.py
```
