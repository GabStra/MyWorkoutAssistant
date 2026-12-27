"""Reproduce the sixth comparison from saved evidence without any model calls."""
from pathlib import Path
import sys
import json
from hashlib import sha256

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[6]))
from exercise_library_generator_pkg import reconciliation


def verify(folder):
    for line in (folder / 'labels.sha256').read_text().splitlines():
        digest, name = line.split()
        if sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f'Changed benchmark input {name}')

    def read(name):
        return json.loads((folder / (name + '.json')).read_bytes())

    source = read('source')
    rows = source['exerciseDefinitions']
    items = {x['id']: x for x in source['equipments'] + source['accessoryEquipments']}
    after = read('execution')
    observations = {r['id']: r.get('reconciliation', {}).get('evidence', {}) for r in after}
    if reconciliation.apply(rows, items, read('before'), observations) != after:
        raise ValueError('Saved decisions differ from offline replay')
    print('Verified same-candidate replay for', len(rows), 'definitions')


if __name__ == '__main__':
    verify(HERE / 'live')
