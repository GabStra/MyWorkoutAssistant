"""Re-evaluate the execution gate alone, keeping every model observation frozen."""
from benchmark import OUT, generate, read, save

FOLDER = OUT / 'downstream/checked/live'


def main():
    source = read(FOLDER / 'source.json')
    items = {x['id']: x for k in ('equipments', 'accessoryEquipments') for x in source[k]}
    rows = source['exerciseDefinitions']
    prior = read(FOLDER / 'mechanics.json')
    old = read(FOLDER / 'execution.json')
    if [r['id'] for r in rows] != [r['id'] for r in old]:
        raise ValueError('Execution evidence changed identity')

    def evidence(field):
        return {r['id']: r[field] for r in old if field in r}

    results = generate.execution.resolve(rows, items, prior, *map(evidence, (
        'profile', 'proposal', 'checks', 'geometry', 'contacts', 'stance', 'alternative')))
    save(FOLDER.parent / 'execution-gate.json', results)
    for row, original, current in zip(rows, old, results, strict=True):
        if original.get('unresolved') != current.get('unresolved'):
            print(row['name'], original.get('unresolved'), '->', current.get('unresolved'))


if __name__ == '__main__':
    main()
