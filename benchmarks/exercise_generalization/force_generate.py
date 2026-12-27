"""Generate or resume the eighth sample and verify the full validator from cached calls."""
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
HISTORY = (ROOT / 'exercise_libraries' / 'incremental_20261226_vbf6j5' / 'quality-audit'
           / 'contracts' / 'constraints' / 'physics' / 'reconciled')
sys.path.insert(0, str(HISTORY.parent))
from generate_new import generate, vest_guidance
from exercise_library_generator_pkg import resistance


def main():
    generate.OUT = HISTORY / 'generalization' / 'force' / 'live'
    generate.OUT.mkdir(parents=True, exist_ok=True)
    generate.CACHE = Path('/tmp/mwa_force7')
    # The shared runner already includes the original library and first set of drafts.
    base, previous, gear, items = generate.inputs()
    for folder, count in [
            (HISTORY.parents[2] / 'fresh', 83),
            (HISTORY.parents[1] / 'unseen', 96),
            (HISTORY.parent / 'new', 74),
            (HISTORY / 'live', 76),
            (HISTORY / 'generalization' / 'live', 90)]:
        drafts = generate.read(folder / 'inventory-drafts.json')
        if len(drafts) != count:
            raise ValueError(f'Unexpected draft count in {folder}')
        previous.extend(drafts)
    with patch.object(generate, 'inputs', return_value=(base, previous, gear, items)), \
            patch.object(generate, 'make_call', vest_guidance(generate.make_call)):
        generate.main()

    def read(name):
        return generate.read(generate.OUT / (name + '.json'))

    model = read('run')['model']

    def offline(messages):
        digest = hashlib.sha256(json.dumps([model, messages], sort_keys=True).encode()).hexdigest()
        return (generate.CACHE / digest).read_text()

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
    if [r['id'] for r in after] != [r['id'] for r in rows]:
        raise ValueError('Replay changed candidate identities')
    with patch.object(resistance, 'apply',
                      side_effect=lambda rows, items, results: results) as baseline:
        before = generate.execution.audit(rows, items, prior, offline, 5)
        baseline.assert_called_once()
    if [r['id'] for r in before] != [r['id'] for r in rows]:
        raise ValueError('Baseline changed candidate identities')
    generate.save('before.json', before)
    print('Exact replay verified', len(rows))


if __name__ == '__main__':
    main()
