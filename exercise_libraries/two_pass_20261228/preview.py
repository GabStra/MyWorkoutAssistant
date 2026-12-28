from prepare import _candidate_key
from prepare import *
import sys
group=sys.argv[1]
folder=root/group
selection=read(folder/'selection.json')['selection']
data=read(folder/'planning.json')
bykey={_candidate_key(r):r for r in data['sourceExerciseDefinitions']+rows(data)}
pool=[entry(bykey[_candidate_key(c)],(plan or {}).get('cues')) for c,plan in selection]
random.Random(28794+len(pool)).shuffle(pool)
blind=[dict(n=i,**r) for i,r in enumerate(pool,1 if group=='one' else 1001)]
save(root/(group+'_preview.json'),blind)
save(root/(group+'.json'),blind)
prior=rows(read(root/'one/library.json')) if group=='two' and (root/'one/library.json').exists() else base
save(root/(group+'_comparison.json'),[dict(n=-i,**entry(r)) for i,r in enumerate(prior,1)])
print(len(pool),sum(not (x['setup'] and x['execution']) for x in pool))
if group=='one':
    save(root/'previous.json',[dict(r,n=r['n']+2000) for r in read(previous/'blind.json')])
    mix(['previous','one'],'mixed')
