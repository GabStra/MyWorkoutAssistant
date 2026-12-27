"""Measure name retrieval on two frozen samples, without using labels to build shortlists."""
from collections import Counter

from benchmark import OUT, read
from cue_fresh_score import attach_labels
from exercise_library_generator_pkg.mechanical_novelty import nearest_names


def replay(folder, expected):
    names = read(folder / 'history.json')
    labels = attach_labels(read(folder / 'blind.json'), read(folder / 'labels.json'))
    if (len(labels), len(names)) != expected or names != sorted(set(names)):
        raise ValueError(f'Unexpected sample size or historical inventory in {folder}')
    folded = {name.casefold() for name in names}
    counts = Counter()
    for row in labels:
        name = row['description']['name']
        shortlist = nearest_names(name, names, limit=12)
        cited, separator, _ = row['noveltyReason'].partition(' — ')
        if not separator or cited not in names:
            raise ValueError(f"Untraceable reference in {folder}, case {row['n']}")
        if len(shortlist) > 12 or not set(shortlist) <= set(names):
            raise ValueError('Shortlist exceeds budget or contains an unknown name')
        group = 'novel' if row['novel'] else 'repeat'
        counts[group] += 1
        counts[group + '_exact'] += name.casefold() in folded
        counts[group + '_retrieved'] += cited in shortlist
    return counts


def report(sample, counts):
    for group in ('repeat', 'novel'):
        print(f"{sample} {group}: {counts[group]} descriptions, "
              f"{counts[group + '_exact']} exact names, "
              f"{counts[group + '_retrieved']} reviewer references in top 12")


if __name__ == '__main__':
    total = Counter()
    for sample, expected in [('expanded/fresh', (53, 1205)), ('phases/verified/fresh', (19, 1248))]:
        counts = replay(OUT / sample, expected)
        report(sample, counts)
        total.update(counts)
    report('Combined', total)
