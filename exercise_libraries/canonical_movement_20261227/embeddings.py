from pathlib import Path
import json
from exercise_library_generator_pkg.semantic_neighbors import similarities
from exercise_library_generator_pkg.movement_keys import load_key
root=Path(__file__).parent
gear=json.loads((root/'live/equipment.json').read_text())
items={x['id']:x for k in gear for x in gear[k]}
for f in ['frozen','unseen']:
 rows=json.loads((root/(f+'-rows.json')).read_text())
 texts=[r['name']+' '+r['movementKey'].replace('-','_').replace('_',' ') for r in rows]
 sim=similarities(texts)
 assert sim is not None
 scores=[]
 for i,r in enumerate(rows):
    for j,s in enumerate(rows[:i]):
        if load_key(r,items)==load_key(s,items) and set(r['requiredAccessoryEquipmentIds'])==set(s['requiredAccessoryEquipmentIds']):
            scores.append((round(float(sim[i,j]),4),r['name'],s['name']))
 scores.sort(reverse=True)
 (root/(f+'-scores.json')).write_text(json.dumps(scores,indent=2))
 print(f,len(scores),scores[:8],flush=True)
