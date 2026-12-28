"""Hold chronological interpretation and declaration constant. Withhold the actor list."""
from collections import Counter
import sys
from focused_benchmark import OUT, focus, paired, read, reader, save, tr

pairs = read(OUT / 'blind.json')
records = [dict(id=i, planningProfile=dict(inferred=row))
           for i,row in enumerate(r[k] for r in pairs for k in ('valid','invalid'))]
decode = reader(focus, int(sys.argv[1]) if len(sys.argv)>1 else None)


def no_targets(kind, text):
    if kind == 'execution':
        _, movement = text.split('\n',1)
        text = 'Actors: all relevant actors\n' + movement
    return decode(kind, text)


def summary(rows):
    overlap = Counter()
    for r in rows[1::2]:
        actors = [{t['actor'] for t in r[k]} for k in ('declaration','execution')]
        overlap['sharedActor' if actors[0] & actors[1] else 'disjoint' if all(actors) else 'empty'] += 1
    return dict(paired('unseen', rows), **overlap)


untargeted = focus.audit(records,no_targets,12)
targeted = read(OUT/'unseen-report.json')
control = read(OUT/'unseen-control-report.json')
assert all(a['declaration']==b['declaration'] for a,b in zip(targeted,untargeted,strict=True))
save(OUT/'untargeted-report.json',untargeted)
for name,rows in [('original',control),('chronological',untargeted),('focused',targeted)]:
    print(name,summary(rows))
