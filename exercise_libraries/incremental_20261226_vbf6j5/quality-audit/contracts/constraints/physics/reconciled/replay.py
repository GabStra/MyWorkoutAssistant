"""Replay the frozen five sets without re-generating upstream evidence."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
import generate
from exercise_library_generator_pkg import reconciliation as checks

SOURCES = {'new': 'new/source.json', 'unseen': '../unseen/source.json',
           'fresh': '../../fresh/source.json', 'holdout': '../../../holdout/source.json',
           'library': '../../../../updated.json'}


def main():
    if '--live' in sys.argv:
        generate.CACHE = Path('/tmp/mwa_reconcile_replay5')
        generate.CACHE.mkdir(exist_ok=True)
        call = generate.make_call(generate.build_llm_client(max_retries=0), generate.resolve_llm_endpoint().model)
    for label, src in SOURCES.items():
        library = generate.read(HERE.parent / src)
        rows = library['exerciseDefinitions']
        prior = generate.read(HERE.parent / ('new/execution.json' if label == 'new' else label + '.json'))
        items = {x['id']:x for x in library['equipments']+library['accessoryEquipments']}
        path = HERE / (label + '-observations.json')
        if '--live' in sys.argv:
            observed = checks.collect(rows, items, prior, call, 7)
            path.write_text(json.dumps(observed, indent=2)+'\n')
            print(label,len(observed),flush=True)
        if hasattr(checks, 'apply'):
            result = checks.apply(rows, items, prior, generate.read(path))
            (HERE / (label + '.json')).write_text(json.dumps(result, indent=2)+'\n')


if __name__ == '__main__':
    main()
