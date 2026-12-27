"""Replay the four saved audits. Use --live to refresh only the new observations."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import generate
from exercise_library_generator_pkg import physical_model as checks


def main():
    if '--live' in sys.argv:
        generate.CACHE = Path('/tmp/mwa_physics_replay')
        generate.CACHE.mkdir(exist_ok=True)
        call = generate.make_call(generate.build_llm_client(max_retries=0), generate.resolve_llm_endpoint().model)
    for label, src, baseline in [
            ('unseen', '../unseen/source.json', '../unseen/execution.json'),
            ('fresh', '../../fresh/source.json', '../fresh.json'),
            ('holdout', '../../../holdout/source.json', '../holdout.json'),
            ('library', '../../../../updated.json', '../library.json')]:
        library = generate.read(HERE / src)
        rows = library['exerciseDefinitions']
        path = HERE / (label + '-observations.json')
        if '--live' in sys.argv:
            observed = checks.collect(rows, call, 7)
            path.write_text(json.dumps(observed, indent=2)+'\n')
            print(label,len(observed),flush=True)
        if hasattr(checks, 'apply'):
            items = {x['id']:x for x in library['equipments']+library['accessoryEquipments']}
            result = checks.apply(rows, items, generate.read(HERE / baseline), generate.read(path))
            (HERE / (label + '.json')).write_text(json.dumps(result, indent=2)+'\n')


if __name__ == '__main__':
    main()
