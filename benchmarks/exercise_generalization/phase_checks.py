"""Perturb clean, blind phase readings without asking a model to re-evaluate them."""
from collections import Counter
from copy import deepcopy

from benchmark import OUT, read, save
from downstream_replay import records
from exercise_library_generator_pkg.physical_frame import OPPOSITE, components
from exercise_library_generator_pkg.structured_discovery import reconstruction_errors

ROOT = OUT / 'phases/verified'


def changes(raw):
    for i, phase in enumerate(raw['phases']):
        def changed():
            copy = deepcopy(raw)
            return copy, copy['phases'][i]

        row, target = changed()
        target['connection'] = 'changed'
        yield 'contact loss', i, row
        if phase['mode'] in ('effort', 'eccentric'):
            row, target = changed()
            target['travel'] = [OPPOSITE[d] for d in components(phase['travel'])]
            yield 'reversed load travel', i, row
        for j, action in enumerate(phase['actions']):
            if action['start'] != action['end']:
                row, target = changed()
                target['actions'][j]['end'] = action['start']
                yield 'missing joint motion', i, row
    if len(raw['phases']) > 1:
        row = deepcopy(raw)
        row['phases'].pop()
        yield 'missing final phase', len(row['phases']), row


def main():
    counts = Counter()
    controls = 0
    for sample in ('paired', 'fresh'):
        generation = read(ROOT / sample / 'live/generation.json')
        for record in records(generation):
            plan = record['plan']
            for field in ('observed', 'second'):
                raw = record.get(field)
                if not raw or reconstruction_errors(plan, raw, phase_model=True):
                    continue
                controls += 1
                for reason, index, changed in changes(raw):
                    if not reconstruction_errors(plan, changed, phase_model=True):
                        raise ValueError(f"{sample} {record['description']['name']} phase {index}: {reason}")
                    counts[reason] += 1
    if not controls or len(counts) != 4:
        raise ValueError('Incomplete mutation coverage')
    save(ROOT / 'mutations.json', dict(cleanReadings=controls, rejected=counts))
    print(controls, 'clean readings,', sum(counts.values()), 'mutations rejected', counts)


if __name__ == '__main__':
    main()
