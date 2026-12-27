"""Re-audit the three prospective cohorts, withholding judgments and expected defects."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from benchmark import OUT, ROOT, decisions, generate, read, save, verify_manifest


def evaluate(folder=None):
    verify_manifest(OUT / 'inputs.sha256', OUT)
    if folder is None:
        verify_manifest(OUT / 'validator.sha256', ROOT)
    else:
        folder.mkdir(parents=True, exist_ok=False)
        generate.CACHE = Path(tempfile.mkdtemp(prefix='exercise-eval-'))
        client = generate.build_llm_client(max_retries=0)
    for name in ('control', 'mutation', 'live'):
        path = OUT / name
        source = read(path / 'source.json')
        rows = source['exerciseDefinitions']
        if name == 'live':
            model = read(path / 'run.json')['model']
            items = {x['id']: x for x in source['equipments'] + source['accessoryEquipments']}
            cache = Path('/tmp/mwa_generalization6')
        else:
            model, items = source['model'], source['items']
            cache = Path('/tmp/mwa_transfer6')

        def cached(messages):
            key = hashlib.sha256(json.dumps([model, messages], sort_keys=True).encode()).hexdigest()
            return (cache / key).read_text()

        call = cached if folder is None else generate.make_call(client, model)
        initial = generate.mechanics.screen(rows, items, call, max_workers=5)
        audit = generate.execution.audit(rows, items, initial, call, max_workers=5)
        decisions(rows, audit)
        if folder is None:
            if initial != read(path / 'mechanics.json') or audit != read(path / 'execution.json'):
                raise ValueError(f'Exact replay failed: {name}')
        else:
            (folder / name).mkdir()
            save(folder / name / 'mechanics.json', initial)
            save(folder / name / 'execution.json', audit)
        print(name, len(rows), 'verified' if folder is None else 'evaluated')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--live-output', type=Path, help='Make live calls and write a new result directory')
    evaluate(parser.parse_args().live_output)
