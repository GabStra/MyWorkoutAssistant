import json,sys
names=sys.argv[1:]
sys.argv=sys.argv[:1]
from pairs import out,call,sets
from exercise_library_generator_pkg import catalogue_review as review
read=review._read
def traced(records,call,prompt,*args,**kwargs):
    rows=read(records,call,prompt,*args,**kwargs)
    if prompt.startswith(review._ALIGNMENT):
        print('focused' if 'strokes' in prompt else 'first',len(records))
        for key,r in records:
            a=rows.get(key,{})
            if 'strokes' in r or a.get('a')==a.get('b')=='required':
                print(key[0][0],a.get('axis'),a.get('a'),a.get('b'),a.get('event'))
    if prompt == review._DELTA:
        for key,r in records:
            print(key[0][0],r['axis'],rows.get(key))
    return rows
review._read=traced
for name in names:
    cases=json.loads(sets[name].read_text())
    texts={(r['id'],k):r[k] for r in cases for k in ('equivalent','foil')}
    pairs=[((r['id'],'equivalent'),(r['id'],'foil')) for r in cases]
    result=review.relationship_vetoes(texts,pairs,call,8)
    expected=json.loads((out/(name+'-results.json')).read_text())['structured']
    for a,b in pairs:assert result.get((a,b))==expected[a[0]]['transferred']
