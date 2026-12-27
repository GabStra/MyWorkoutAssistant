from collections import Counter
import json
from pathlib import Path
root = Path(__file__).parent
scores = json.loads((root/'scores.json').read_text())
for keys in [('previous','fresh','holdout','live'), ('source','a','b','c','d','e','f')]:
    counts = Counter()
    statuses = Counter()
    for key in keys:
        r = scores[key]
        counts.update(r['counts'])
        statuses.update(r['statuses'])
        print(key,r['counts'],r.get('duplicateVetoes',[]))
    print('aggregate',counts,statuses)
for key in ('internal','blind','pairs','triples','contrasts'):
    print(key,scores[key])
