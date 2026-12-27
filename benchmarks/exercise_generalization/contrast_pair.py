"""Replay just the novelty screen on frozen blind descriptions before joining labels."""
from collections import Counter
import sys

from benchmark import OUT, generate, read, save
from cue_fresh_score import attach_labels
from plan_generate import digest
from exercise_library_generator_pkg.mechanical_novelty import screen
from exercise_library_generator_pkg.structured_discovery import _ask


def main(live):
    folder = OUT / 'contrast/paired'
    generate.CACHE = folder / 'cache'
    generate.CACHE.mkdir(parents=True, exist_ok=True)
    model = read(OUT / 'contrast/fresh/live/run.json')['model']
    if live:
        if model != generate.resolve_llm_endpoint().model:
            raise ValueError('Model changed')
        invoke = generate.make_call(generate.build_llm_client(max_retries=0), model)
    else:
        def invoke(messages):
            return (generate.CACHE / digest([model, messages])).read_text()

    def ask(prompt, data, expected):
        return _ask(invoke, prompt, data, expected)

    results = []
    for sample in ['expanded/fresh', 'phases/verified/fresh']:
        path = OUT / sample
        blind = read(path / 'blind.json')
        names = read(path / 'history.json')
        decisions = []
        for start in range(0, len(blind), 6):
            slots = {f'P{i}': dict(plan=row['plan'], description=row['description'])
                     for i, row in enumerate(blind[start:start + 6])}
            receipt = {}
            kept = screen(slots, names, ask, receipt)
            decisions.extend(k in kept for k in slots)
        labels = attach_labels(blind, read(path / 'labels.json'))
        for label, kept in zip(labels, decisions, strict=True):
            results.append(dict(sample=sample, **label, kept=kept))
    save(folder / 'results.json', results)
    print(Counter((r['novel'], r['kept']) for r in results))
    print(Counter((r['verdict'], r['kept']) for r in results if r['novel']))


if __name__ == '__main__':
    main('--live' in sys.argv)
