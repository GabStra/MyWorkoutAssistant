"""Generate an isolated sixth sample and replay both validators on identical evidence."""
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generate_new import generate, vest_guidance
from exercise_library_generator_pkg import reconciliation


def main():
    generate.OUT = HERE / 'live'
    generate.CACHE = Path('/tmp/mwa_reconciled5')
    base, previous, gear, items = generate.inputs()
    for folder, count in [
            (HERE.parents[2] / 'fresh', 83),
            (HERE.parents[1] / 'unseen', 96),
            (HERE.parent / 'new', 74)]:
        drafts = generate.read(folder / 'inventory-drafts.json')
        if len(drafts) != count:
            raise ValueError(f'Unexpected draft count in {folder}')
        previous.extend(drafts)
    with patch.object(generate, 'inputs', return_value=(base, previous, gear, items)), \
            patch.object(generate, 'make_call', vest_guidance(generate.make_call)):
        generate.main()

    def offline(messages):
        digest = hashlib.sha256(json.dumps([model, messages], sort_keys=True).encode()).hexdigest()
        return (generate.CACHE / digest).read_text()

    def read(name):
        return generate.read(generate.OUT / (name + '.json'))

    model = read('run')['model']
    source = read('source')
    if any(source[key] != value for key, value in gear.items()):
        raise ValueError('Inventory changed')
    rows = source['exerciseDefinitions']
    prior = generate.mechanics.screen(rows, items, offline, 5)
    if prior != read('mechanics'):
        raise ValueError('Mechanics replay differs')
    after = generate.execution.audit(rows, items, prior, offline, 5)
    if after != read('execution'):
        raise ValueError('Execution replay differs')
    with patch.object(reconciliation, 'apply',
                      side_effect=lambda rows, items, results, observations: results) as baseline:
        before = generate.execution.audit(rows, items, prior, offline, 5)
        baseline.assert_called_once()
    if [r['id'] for r in before] != [r['id'] for r in rows]:
        raise ValueError('Baseline changed candidate identities')
    generate.save('before.json', before)
    print('Exact replay verified', len(rows))


if __name__ == '__main__':
    main()
