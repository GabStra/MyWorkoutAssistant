from score_four import references,read,LIB
from exercise_library_generator_pkg.semantic_neighbors import shortlist
from exercise_library_generator_pkg.movement_keys import neighbors
import json
from pathlib import Path
out=Path(__file__).parent
items={v['id']:v for vs in read(LIB/'signatures_20261227_VMihSk/new/equipment.json').values() for v in vs}
for g,(rows,labels,pairs,*_) in references():
 old=neighbors(rows,items)
 peers=shortlist(rows)
 (out/(g+'-peers.json')).write_text(json.dumps(peers,indent=2))
 for a,b in sorted(pairs):
  print(g,labels[a]['name'],labels[b]['name'],*[min([v[k].index(l)+1 for k,l in [(a,b),(b,a)] if l in v.get(k,[])] or [0]) for v in [old,peers]])
