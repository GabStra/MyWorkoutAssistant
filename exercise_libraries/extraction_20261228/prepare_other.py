import json,random
def read(n): return json.load(open(n+'.json'))
names={x['id']:x['name'] for x in read('resume/midcheck')['exerciseDefinitions']}
def cue(x):return x['gear'],x['setup'],x['execution']
prior=[cue(x) for x in read('solver_blind')]
rows=[dict(x,name=names[x['key']]) for x in read('resume/blind_cues') if cue(x) not in prior]
random.Random(28).shuffle(rows)
keys={i:x.pop('key') for i,x in enumerate(rows,104)}
for i,x in enumerate(rows,104):x['n']=i
for f,x in [('other_blind',rows),('other_keys',keys)]:json.dump(x,open(f+'.json','w'),indent=2)
print(len(rows),len(names))
