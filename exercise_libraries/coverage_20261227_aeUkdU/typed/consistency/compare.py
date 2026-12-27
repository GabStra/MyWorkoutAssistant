exec(open(__file__.replace('compare.py','run.py')).read().split("if '--fields'")[0])
from exercise_library_generator_pkg.movement_keys import neighbors
import json
peers=neighbors(rows,items)
names={r['id']:r['name'] for r in rows}
matches=set()
def observe(messages):
    raw=call(messages)
    if messages[0]['content']==review._MATCH:
        slots=json.loads(messages[1]['content'])['slots']
        for k,r in slots.items():
            key=next(x['id'] for x in rows if all(review._facts(x).get(f)==v for f,v in r['reference'].items()))
            for s in json.loads(raw).get(k,{}).get('matches',[]):matches.add((key,peers[key][int(s[1:])]))
    return raw
confirmed=review.duplicates(rows,items,observe,6)
for r in generate.read(root/'pairs.json'):
 if r['verdict']=='same':
    a,b=r['ids']
    print('+' if (a,b) in confirmed else '-',int((a,b) in matches)+int((b,a) in matches),names[a],names[b])
