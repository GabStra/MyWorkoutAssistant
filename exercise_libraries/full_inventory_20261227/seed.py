from pathlib import Path
import json
from score_three import cohort
root=Path(__file__).resolve().parent
last=root.parent/'full_blind_20261227'
def load(p):return json.loads(p.read_text())
old,labels,*_=cohort('previous')
lib=load(last/'broader/library.json')
approved={r['id'] for r in load(last/'audit.json') if r['verdict']=='ok'}
rows=[r for r in lib['exerciseDefinitions'] if r['id'] in approved]
match=load(last/'reconciled-overlap.json')['matched']
covered={match.get(r['name']) for r in rows}
rows.extend(r for r in old if labels[r['id']]['verdict']=='ok' and r['name'] not in covered)
assert len(rows)==len(set(x['id'] for x in rows))==270
out={k:lib[k] for k in ('schemaVersion','equipments','accessoryEquipments')}
(root/'inventory.json').write_text(json.dumps(dict(out,exerciseDefinitions=rows),indent=2))
