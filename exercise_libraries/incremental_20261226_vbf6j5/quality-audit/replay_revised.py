"""Recompute the revised decisions from frozen profiles, proposals and contact readings."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from exercise_library_generator_pkg.execution import pending, resolve
from exercise_library_generator_pkg.contact_evidence import QUESTIONS, _valid
from replay_mechanics import replay_saved


def main():
    source = json.loads((HERE.parent / 'updated.json').read_bytes())
    rows = source['exerciseDefinitions']
    items = {r['id']: r for r in source['equipments'] + source['accessoryEquipments']}
    replay_saved('mechanics-new.json', rows, items)
    prior = json.loads((HERE / 'mechanics-new.json').read_bytes())
    saved = json.loads((HERE / 'execution-results.json').read_bytes())
    raw = (HERE / 'contact-readings.json').read_bytes()
    if sha256(raw).hexdigest() != '27e536bbdde4443a5cb4be2d0bb35a797d73dbe273dc1ba22ddca2439b45342a':
        raise ValueError('Frozen supplemental evidence changed')
    readings = json.loads(raw)

    def collect(field):
        return {r['id']: r[field] for r in saved if r.get(field)}

    flagged = pending(rows, items, prior, collect('profile'))
    if (readings['contacts'].keys() != {r['id'] for r in flagged}
            or not all(_valid(v, QUESTIONS) for v in readings['contacts'].values())):
        raise ValueError('Missing or invalid contact evidence')
    results = resolve(rows, items, prior, collect('profile'), collect('proposal'), collect('checks'),
                      collect('geometry'), **readings)
    (HERE / 'execution-revised.json').write_text(json.dumps(results, indent=2) + '\n')
    print(f'Replayed {len(results)} records with {len(flagged)} detailed checks.')


if __name__ == '__main__':
    main()
