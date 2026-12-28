"""Audit where each contrast is lost. No model requests are made."""
from pairs import *
import exercise_library_generator_pkg.catalogue_review as cr
from unittest.mock import patch
from collections import Counter

read=cr._read
def spy(req,call,prompt,*args):
    rows=read(req,call,prompt,*args)
    for k,data in req:
        row=rows.get(k)
        if prompt==cr._ALIGNMENT:
            status='invalid' if not row else ('uncited' if not cr.aligned_difference(row,data)
                    and row['a']=='required' and row['b']=='excluded' else row['a']+'/'+row['b'])
        else:
            status=row['change'] if row else 'invalid change'
        stages[k]=status
    return rows

for name,path in sets.items():
    cases=json.loads(path.read_text())
    if name=='prior':cases=cases['triplets']
    rows={(r['id'],i):r[k] for r in cases for i,k in enumerate(('original','equivalent','foil'))}
    pairs=[((r['id'],i),(r['id'],j)) for r in cases for i,j in [(0,1),(0,2),(1,2)]]
    stages={}
    with patch.object(cr,'_read',spy):
        results=cr.relationship_vetoes(rows,pairs,call,8)
    base=compare(cases)
    missed=[(k,i,stages.get(((k,i),(k,2)),'not aligned')) for k in base for i in [0,1]
            if ((k,i),(k,2)) not in results and not base[k][('detected','transferred')[i]]]
    print(name,missed)
