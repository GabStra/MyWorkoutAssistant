"""Count deterministic resolutions and model fallbacks across the frozen pair replay."""
from collections import Counter
import json
from pairs import sets, out, call, previous
from exercise_library_generator_pkg import catalogue_review as review

counts = Counter()
read = review._read


def trace(records, invoke, prompt, *args, **kwargs):
    if prompt == review._DELTA:
        counts['pair_reviews'] += len(records)
    return read(records, invoke, prompt, *args, **kwargs)


def counted(messages):
    counts['calls'] += 1
    if 'and final state at the turnaround' in messages[0]['content']:
        counts['state_reads'] += 1
    if messages[0]['content'].startswith(review._ORIENTATION):
        counts['orientation_reads'] += 1
    if messages[0]['content'].startswith(review._ARTICULATION):
        counts['independent_angle_reads'] += 1
    return call(messages)


review._read = trace
for name, path in sets.items():
    if name == 'states':
        print('historical', dict(counts))
        counts.clear()
    cases = json.loads(path.read_text())
    if name == 'prior':
        cases = cases['triplets']
    descriptions = {(r['id'], i): r[k] for r in cases for i, k in enumerate(('original', 'equivalent', 'foil'))}
    metrics = {'falseVeto': (0, 1), 'detected': (0, 2), 'transferred': (1, 2)}
    pairs = [((r['id'], i), (r['id'], j)) for r in cases for i, j in metrics.values()]
    results = review.relationship_vetoes(descriptions, pairs, counted, 8)
    expected = json.loads((out / (("previous-" if previous else "") + name + "-results.json")).read_text())['structured']
    for k, row in expected.items():
        for m, (i, j) in metrics.items():
            assert row[m] == results.get(((k, i), (k, j)))
    counts['resolved_by_property'] += sum('property' in proof for proof in results.values())
    counts['orientation_vetoes'] += sum('orientations' in proof for proof in results.values())
    counts['frame_vetoes'] += sum('frames' in proof for proof in results.values())
print('blind', dict(counts))
