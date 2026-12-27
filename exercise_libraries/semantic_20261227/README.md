# Exercise cue retrieval and validation

The wording test ranks 73 candidates for each of 24 movements rewritten three ways. A separate comparison counts ties or wins by a physically altered description against the correct description. The 72 comparisons share movements.

| Encoder or combination | Correct first | Altered wins or ties |
|---|---:|---:|
| MiniLM | 66 | 22 |
| BGE base English v1.5 | 71 | 9 |
| Qwen3 0.6B plus words | 71 | 7 |
| Qwen3 4B instructed | 72 | 8 |
| EmbeddingGemma search | 72 | 15 |
| EmbeddingGemma sentence similarity | 72 | 7 |

Gemma used the same sentence similarity prefix on both sides. The BF16 GGUF metadata was adapted for llama.cpp with unchanged weight tensors. See [model details and examples](../consistency_20261227/models/gemma-similarity.json).

Across four catalogues (530 rows), 16 of 19 known pairs appeared in the original shortlist. Adding any tested top-four method, including words alone, surfaced all 19 in at least one direction. Qwen3 0.6B plus words ranked 12 first, Gemma alone 8 and Gemma plus words 10. These are candidate counts before physical checks. See [pair ranks](ranking.json).

Catalogue review uses cached Qwen3 0.6B when available and falls back to word overlap. Structured movement evidence checks compatibility before review. No automatic merge follows from similarity. Historical validation still caught 112 of 119 issues with 16 false alarms and 97 matching diagnoses. Development wording C improved from 20 to 23 correct and D from 18 to 21. Blind wording E stayed at 21 of 24 with the same three errors.

Run from the repository root with the local environment and saved benchmark inputs. Ranking requires CUDA, cached weights and the saved Gemma vectors.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:. HF_HUB_OFFLINE=1
d=exercise_libraries/semantic_20261227
bash "$d/tests.sh"
.venv-linux/bin/python "$d/compare.py"
.venv-linux/bin/python "$d/rank.py" Qwen3-Embedding-4B
.venv-linux/bin/python "$d/replay.py" --verify
```
