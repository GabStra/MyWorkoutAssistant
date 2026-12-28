"""Count decisions at each comparison stage on the 40 blind contrasts, offline."""
from collections import Counter
from unittest.mock import patch

from pairs import call, json, sets
from exercise_library_generator_pkg import catalogue_review as review

cases = json.loads(sets['new'].read_text())
rows = {(r['id'], i): r[key] for r in cases for i, key in enumerate(('original', 'equivalent', 'foil'))}
contrasts = [((k, i), (k, 2)) for k, i in rows if i < 2]
compare = review._compare


def count(requests, call, prompt, verdicts, workers):
    answers = compare(requests, call, prompt, verdicts, workers)
    for i, label in enumerate(('direct', 'paraphrased')):
        results = Counter(answers.get(key, {}).get('verdict', 'unresolved')
                          for key, _ in requests if key[0][1] == i)
        print('initial' if prompt == review._RELATION_CHECK else 'reverse', label, sorted(results.items()))
    return answers


with patch.object(review, '_compare', count):
    review.relationship_vetoes(rows, contrasts, call, 5)
