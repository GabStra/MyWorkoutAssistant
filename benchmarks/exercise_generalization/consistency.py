"""Measure wording sensitivity on isolated, independently labelled physical movements."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from benchmark import decisions, read, save
from plan_generate import digest, generate
from exercise_library_generator_pkg import catalogue_review, execution, mechanics

FIELDS = ('setupCue', 'executionCue', 'jointAction')
ROOT = Path(__file__).resolve().parents[2] / 'exercise_libraries'
REFERENCE = ROOT / 'signatures_20261227_VMihSk/new'


def render(row, original, variant):
    copy = deepcopy(row)
    facts = copy['planningProfile']['inferred']
    if (variant.keys() != original.keys() or variant['n'] != original['n']
            or any(original[k] != facts.get(k) for k in FIELDS)):
        raise ValueError('Source or variant mismatch')
    for key in FIELDS:
        value = variant[key]
        if value is None and original[key] is None:
            continue
        if not original[key] or not isinstance(value, str) or not value.strip():
            raise ValueError('Changed evidence availability')
        facts[key] = value
    return copy


def validate(row, items, call):
    # No neighbors or batch peers can leak a paraphrase or affect its interpretation.
    source = mechanics.screen([row], items, call, 1)
    prior = execution.audit([row], items, source, call)
    result, = decisions([row], catalogue_review.audit([row], items, prior, call, sources=source))
    return dict(mechanics=source[0], execution=prior[0], catalogue=result)


def run(folder, variant, stage, live, workers):
    lib = read(REFERENCE / 'library.json')
    items = {v['id']: v for k in ('equipments', 'accessoryEquipments') for v in lib[k]}
    rows = {r['id']: r for r in lib['exerciseDefinitions']}
    labels = {r['n']: r for r in read(REFERENCE / 'audit.json')}
    source = read(folder / 'source.json')
    variants = read(folder / ('source.json' if variant == 'repeat' else variant + '.json'))
    model = read(REFERENCE / 'settings.json')['model']
    generate.CACHE = folder / ('repeat-cache' if variant == 'repeat' else 'cache')
    generate.CACHE.mkdir(exist_ok=True, mode=0o700)
    if live:
        if model != generate.resolve_llm_endpoint().model:
            raise ValueError('Reference model changed')
        call = generate.make_call(generate.build_llm_client(max_retries=2), model)
    else:
        def call(messages):
            return (generate.CACHE / digest([model, messages])).read_text()

    def evaluate(pair):
        original, wording = pair
        label = labels[original['n']]
        row = render(rows[label['id']], original, wording)
        result = validate(row, items, call)
        print(variant, label['n'], result['catalogue']['status'], flush=True)
        return dict(n=label['n'], name=row['name'], expected=label['label']['verdict'],
                    inputHash=digest([row, items, model]), **result)

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(evaluate, zip(source, variants, strict=True)))
    path = folder / stage / (variant + '.json')
    path.parent.mkdir(exist_ok=True)
    if path.exists() and read(path) != results:
        raise ValueError(f'Cannot reproduce {path}')
    save(path, results)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('stage')
    parser.add_argument('variants', nargs='+', choices=['source', 'a', 'b', 'repeat', 'c', 'd', 'e', 'f'])
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--workers', type=int, default=8)
    args = parser.parse_args()
    for variant in args.variants:
        run(args.folder, variant, args.stage, args.live, args.workers)
