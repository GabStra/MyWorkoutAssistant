"""Recompute every verdict offline. Use --live to request fresh profiles in a separate file."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from exercise_library_generator_pkg.mechanics import assess, screen, corroborate, refine_results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    source = json.loads((HERE.parent / 'updated.json').read_bytes())
    rows = source['exerciseDefinitions']
    items = {r['id']: r for r in source['equipments'] + source['accessoryEquipments']}
    if args.live:
        from workout_generator_pkg.llm_config import build_llm_client, resolve_llm_endpoint
        client = build_llm_client(max_retries=0)
        model = resolve_llm_endpoint().model

        def call(messages):
            return client.chat.completions.create(
                model=model, messages=messages, timeout=65, max_tokens=4000,
                response_format={'type': 'json_object'},
                extra_body={'thinking': {'type': 'disabled'}}).choices[0].message.content

        results = screen(rows, items, call, max_workers=5)
        (HERE / 'mechanics-new.json').write_text(json.dumps(results, indent=2) + '\n')
    else:
        for name in ('mechanics-results.json', 'mechanics-new.json'):
            if not (HERE / name).exists():
                continue
            replay_saved(name, rows, items)


def replay_saved(name, rows, items):
    saved = json.loads((HERE / name).read_bytes())
    def recompute(source, records):
        initial = assess(source, items, [r.get('initialProfile', r['profile']) for r in records])
        if not any('observations' in r for r in records):
            return initial
        return refine_results(source, items, initial, {r['id']: r.get('observations', {}) for r in records})

    replay = recompute(rows, saved)
    rechecks = [r for r in saved if 'reassessment' in r]
    by_id = {r['id']: r for r in rows}
    second = recompute([by_id[r['id']] for r in rechecks], [r['reassessment'] for r in rechecks])
    replay = corroborate(replay, second)
    if replay != saved:
        raise ValueError('Frozen verdicts or equipment differ from replay')
    print(f'{name} reproduced all {len(saved)} verdicts using frozen profiles.')

if __name__ == '__main__':
    main()
