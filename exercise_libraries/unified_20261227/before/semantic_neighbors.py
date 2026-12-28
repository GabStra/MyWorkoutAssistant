"""Cue-based candidate retrieval, independent of catalogue names and classifications."""
import logging
import re

MODEL = 'Qwen/Qwen3-Embedding-0.6B'
REVISION = '97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3'


def _encode(texts):
    import torch
    from sentence_transformers import SentenceTransformer

    gpu = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    encoder = SentenceTransformer(MODEL, revision=REVISION, local_files_only=True,
                                  device='cuda' if gpu else 'cpu',
                                  model_kwargs={'dtype': 'bfloat16'} if gpu else {})
    vectors = encoder.encode(texts, batch_size=16, convert_to_tensor=True, show_progress_bar=False)
    return torch.nn.functional.normalize(vectors.float()).cpu().numpy()


def similarities(texts):
    try:
        from workout_generator_pkg.semantic_retrieval import cached_vectors
        vectors = cached_vectors(texts, MODEL, REVISION, 1024, _encode)
        return vectors @ vectors.T
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        logging.getLogger(__name__).warning('Using word overlap only for cue retrieval: %s', error)
        return None


def shortlist(rows, limit=4):
    keys, texts = [], []
    for row in rows:
        facts = (row.get('planningProfile') or {}).get('inferred') or {}
        if facts.get('setupCue') and facts.get('executionCue'):
            keys.append(row['id'])
            texts.append(' '.join(facts[k] for k in ('setupCue', 'executionCue', 'jointAction') if facts.get(k)))
    if len(keys) < 2:
        return {}
    cosine = similarities(texts)
    words = [set(re.findall(r'\w+', text.casefold())) for text in texts]
    result = {}
    for i, key in enumerate(keys):
        ranked = []
        for j, peer in enumerate(keys):
            if i == j:
                continue
            overlap = len(words[i] & words[j]) / max(1, len(words[i] | words[j]))
            ranked.append((-(overlap + (float(cosine[i, j]) if cosine is not None else 0)), peer))
        result[key] = [peer for _, peer in sorted(ranked)[:limit]]
    return result


def inventory_pairs(proposals):
    """Reciprocal semantic neighbors can recover differently encoded transitions."""
    if len(proposals) < 2:
        return
    keys, values = zip(*proposals)
    scores = similarities([name + ' ' + re.sub('[-_]', ' ', key) for name, key in values])
    if scores is None:
        return
    nearest = [sorted((j for j in range(len(keys)) if j != i), key=lambda j: -row[j])[:2]
               for i, row in enumerate(scores)]
    for i, others in enumerate(nearest):
        for j in others:
            if i < j and i in nearest[j]:
                yield keys[i], keys[j]
