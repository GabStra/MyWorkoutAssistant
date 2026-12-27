"""Cue retrieval and sensitivity to a single physical change, with cached local models."""
import argparse
from pathlib import Path
import re

import numpy as np

from workout_generator_pkg import semantic_retrieval as semantic
from consistency import FIELDS, REFERENCE, read, save


def description(record):
    return ' '.join(record[k] for k in FIELDS if record.get(k))


def corpus(folder, variants):
    library = {r['n']: description(r) for r in read(REFERENCE / 'blind.json')}
    changes = {int(k): pair for k, pair in read(folder / 'contrasts.json').items()}
    changed = {}
    for key, (old, new) in changes.items():
        text = library[key]
        if text.count(old) != 1 or old == new:
            raise ValueError(f'Bad contrast {key}')
        changed[key] = text.replace(old, new)
    queries = []
    for variant in variants:
        rows = read(folder / f'{variant}.json')
        if len(rows) != len(changes) or {r['n'] for r in rows} != changes.keys():
            raise ValueError(f'Incomplete wording set {variant}')
        queries.extend((variant, r['n'], description(r)) for r in rows)
    return library, changed, queries


def score(library, changed, queries, vectors, *, extended=True):
    texts = [*library.values(), *changed.values(), *(q[2] for q in queries)]
    tokens = [set(re.findall(r'\w+', text.lower())) for text in texts]
    width = len(library) + len(changed)
    scores = vectors[width:] @ vectors[:width].T
    targets = {n: i for i, n in enumerate(library)}
    rivals = {n: i for i, n in enumerate(changed, len(library))}
    results = []
    for i, (variant, n, _) in enumerate(queries):
        target, rival = targets[n], rivals[n]
        words = tokens[width + i]
        lexical = np.array([len(words & t) / len(words | t) for t in tokens[:width]])
        embedding = scores[i]
        row = dict(n=n, variant=variant, same=float(embedding[target]), altered=float(embedding[rival]))
        for method, values in [('lexical', lexical), ('embedding', embedding), ('hybrid', embedding + lexical)]:
            rank = np.argsort(-values[:len(library)], kind='stable')
            row[method + 'Hit'] = bool(rank[0] == target)
            row[method + 'Top4'] = target in rank[:4]
            row[method + 'Altered'] = bool(values[rival] >= values[target])
        results.append(row)
    counts = {method + suffix: sum(r[method + key] for r in results)
              for method in ('lexical', 'embedding', 'hybrid')
              for key, suffix in [('Hit', 'Hits'), ('Top4', 'Top4'), ('Altered', 'PreferredAltered')]}
    counts['preferredAltered'] = counts.pop('embeddingPreferredAltered')
    if not extended:
        counts = {k: v for k, v in counts.items() if not k.endswith('Top4') and k != 'lexicalPreferredAltered'}
        results = [{k: v for k, v in row.items() if not k.endswith('Top4') and k not in ('lexicalAltered', 'embeddingAltered')}
                   for row in results]
    return dict(queries=len(results), **counts, records=results)


def evaluate(folder, model=None, revision=None, device='cpu', instructed=False):
    variants = 'abc' if model else 'ab'
    library, changed, queries = corpus(folder, variants)
    documents = [*library.values(), *changed.values()]
    texts = documents + [q[2] for q in queries]
    if not model:
        # Keep the original MiniLM entry point and report layout.
        result = score(library, changed, queries, semantic._encode(texts), extended=False)
        save(folder / 'similarity.json', dict(model=semantic.MODEL_NAME, revision=semantic.MODEL_REVISION, **result))
        return
    from sentence_transformers import SentenceTransformer

    bf16 = device.startswith('cuda') and model.startswith('Qwen/')
    encoder = SentenceTransformer(model, revision=revision, local_files_only=True, device=device,
                                  model_kwargs={'dtype': 'bfloat16'} if bf16 else {})
    prompt = ('Instruct: Retrieve the exercise description with the same physical movement, equipment, '
              'contacts and joint actions.\nQuery: ') if instructed else ''
    vectors = encoder.encode(documents + [prompt + q[2] for q in queries], batch_size=16,
                             convert_to_tensor=True, show_progress_bar=False)
    # Compute cosine similarity in float32 even for reduced-precision model weights.
    vectors = vectors.float().cpu().numpy()
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.any(norms == 0) or not np.isfinite(norms).all():
        raise ValueError('Invalid embedding vectors')
    vectors /= norms
    result = dict(model=model, revision=revision, prompt=prompt, device=device,
                  dtype=str(encoder.dtype), dimensions=vectors.shape[1])
    for split in ('ab', 'c'):
        mask = [True] * len(documents) + [q[0] in split for q in queries]
        result[split] = score(library, changed, [q for q in queries if q[0] in split], vectors[mask])
        print(split, {k: v for k, v in result[split].items() if k != 'records'})
    output = folder / 'models'
    output.mkdir(exist_ok=True)
    save(output / (model.split('/')[-1] + ('-instruction' if instructed else '') + '.json'), result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--model')
    parser.add_argument('--revision')
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--instructed', action='store_true')
    args = parser.parse_args()
    if args.instructed and not args.model:
        parser.error('Choose the model with --model before applying a retrieval prompt')
    if args.model and not args.revision:
        parser.error('Pin the cached model with --revision')
    evaluate(**vars(args))
