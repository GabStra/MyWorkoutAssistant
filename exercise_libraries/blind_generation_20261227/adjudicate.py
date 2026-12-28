"""Freeze manual audit decisions before joining any validator output."""
from blind import read,save,root
import hashlib
a,b,rows=[read(f+'.json') for f in ('a','b','blind')]
for batch in (a,b,rows,read('overlap.json')):
    assert [r['n'] for r in batch]==list(range(1,86))
# Resolve differences against the cues, actual load bindings and prior audit rubric.
def change(n,v,c,reason):
    b[n-1]=dict(n=n,verdict=v,category=c,reason=reason,duplicateOf=None)
change(6,'issue','tracking','The vest is an accessory with no selectable load. The reverse lunge with a primary vest offers 21 loads.')
change(10,'issue','equipment','Only the rack is linked. Its bar support requires a separate barbell for the prescribed suspended row.')
change(36,'issue','targets','The lower back stabilizes the upright seated torso. The prescribed shoulder and elbow pull lists it as a primary mover.')
change(43,'ok','tracking','The dumbbell offers 55 selectable loads including zero in addition to the bodyweight fraction. The seated rotation is feasible.')
change(44,'issue','support','The back rests on the bench despite an unsupported trunk demand. Rack preparation also has no linked rack.')
change(45,'issue','support','The floor supports the supine back throughout the press despite the unsupported trunk demand.')
change(53,'uncertain','cue','Lowering the front knee could mean ordinary front knee flexion. It is the rear knee that approaches the floor.')
change(56,'uncertain','duplicate','Heavy seated riding overlaps #58, but only #58 specifies slow cadence. The distinction needs clarification.')
change(73,'uncertain','cue','The summary combines trunk flexion with a neutral spine. It may refer to different regions, which are unspecified.')
for x in b:
    assert x['verdict'] in ('ok','uncertain','issue') and x['reason']
    if x.get('duplicateOf'):assert b[x['duplicateOf']-1]['verdict']=='ok'
save('final.json',b)
save('freeze.json',{p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in ('definitions.json','equipment.json','blind.json','reference.json','a.json','b.json','overlap.json','final.json')})
