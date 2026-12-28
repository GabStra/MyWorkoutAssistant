from prepare import *
ks=read(root/'aliases_key.json')
pairs=read(root/'pairs.json')
mapping=read(root/'mapping.json')
blind={r['n']:r for r in read(root/'blind.json')}
def index(r):return ks.index(str((blind[r['n']]['name'],r['setup'][1],r['setup'][2],tuple(r['setup'][3]))))
refs={g:{index(r):r['n'] for r in rs} for g,rs in mapping.items()}
pairs_in=set()
for pair in pairs:
    for x in refs.values():
        for y in refs.values():
            if pair['a'] in x and pair['b'] in y:pairs_in.add(tuple(sorted((x[pair['a']],y[pair['b']]))))
save(root/'inspect_pairs.json',[[blind[i] for i in p] for p in sorted(pairs_in)])
print(len(pairs_in))
