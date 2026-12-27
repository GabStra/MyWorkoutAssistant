"""Generate once, then compare the exact same candidates with the additional checks disabled."""
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import generate
from exercise_library_generator_pkg import contact_constraints


def main():
    generate.OUT = HERE / 'unseen'
    generate.CACHE = Path('/tmp/mwa_constraints_unseen')
    base, previous, gear, items = generate.inputs()
    previous += generate.read(HERE.parent / 'fresh/inventory-drafts.json')
    with patch.object(generate, 'inputs', return_value=(base, previous, gear, items)):
        generate.main()

    def offline(messages):
        digest = hashlib.sha256(json.dumps([model, messages], sort_keys=True).encode()).hexdigest()
        return (generate.CACHE / digest).read_text()

    def read(name):
        return generate.read(generate.OUT / (name + '.json'))

    model = read('run')['model']
    rows = read('source')['exerciseDefinitions']
    prior = generate.mechanics.screen(rows, items, offline, 5)
    if prior != read('mechanics'):
        raise ValueError('Mechanics replay differs')
    after = generate.execution.audit(rows, items, prior, offline, 5)
    if after != read('execution'):
        raise ValueError('Execution replay differs')
    with patch.object(contact_constraints, 'apply', side_effect=lambda rows, items, results, evidence: results):
        before = generate.execution.audit(rows, items, prior, offline, 5)
    generate.save('before.json', before)
    print('Exact replay verified', len(rows))


if __name__ == '__main__':
    main()
