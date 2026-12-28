"""Count where comparisons stop on the independent confirmation set."""
import json
from pairs import out, call
from exercise_library_generator_pkg import catalogue_review as review

cases = json.loads((out/'inputs/validation.json').read_text())
texts = {(r['id'],k):r[k] for r in cases for k in ('original','equivalent','foil')}
read = review._read
def traced(records, call, prompt, *args, **kwargs):
    rows = read(records, call, prompt, *args, **kwargs)
    if prompt == review._ALIGNMENT:
        print('alignment requests',len(records),'valid rows',len(rows))
        for k,r in records:
            row = rows.get(k)
            if row and not review.aligned_difference(row,r):
                print(k[0][0], row['a'], row['b'], row['event'])
    elif prompt == review._DELTA:
        print('cited conflicts',len(records),'reviews',len(rows))
    return rows

review._read = traced
for key in ('original','equivalent'):
    pairs = [((r['id'],key),(r['id'],'foil')) for r in cases]
    print(key,len(pairs))
    result = review.relationship_vetoes(texts,pairs,call,8)
    expected = json.loads((out/'validation-results.json').read_text())['structured']
    for a,b in pairs:
        assert result.get((a,b)) == expected[a[0]]['detected' if key=='original' else 'transferred']
    print('detected',len(result))
