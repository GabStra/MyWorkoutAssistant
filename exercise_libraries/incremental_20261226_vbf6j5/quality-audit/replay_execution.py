"""Reapply the execution checks from frozen evidence, or request a new shadow run."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from exercise_library_generator_pkg.execution import audit, resolve
from replay_mechanics import replay_saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Request new independent profiles and proposals')
    args = parser.parse_args()
    source = json.loads((HERE.parent / 'updated.json').read_bytes())
    rows = source['exerciseDefinitions']
    items = {r['id']: r for r in source['equipments'] + source['accessoryEquipments']}
    replay_saved('mechanics-new.json', rows, items)
    prior = json.loads((HERE / 'mechanics-new.json').read_bytes())
    if args.live:
        from workout_generator_pkg.api_client import json_call_chat_max_with_loading
        from workout_generator_pkg.llm_config import build_llm_client
        client = build_llm_client()

        def call(messages):
            return json_call_chat_max_with_loading(client, messages, show_loading=False)

        results = audit(rows, items, prior, call, max_workers=5)
        (HERE / 'execution-new.json').write_text(json.dumps(results, indent=2) + '\n')
        return
    saved = json.loads((HERE / 'execution-results.json').read_bytes())

    def collect(field):
        return {r['id']: r[field] for r in saved if r.get(field)}

    results = resolve(rows, items, prior, collect('profile'), collect('proposal'), collect('checks'), collect('geometry'))
    if results != saved:
        raise ValueError('Frozen verdicts differ from current execution validation')
    print(f'Reproduced all {len(saved)} execution decisions.')


if __name__ == '__main__':
    main()
