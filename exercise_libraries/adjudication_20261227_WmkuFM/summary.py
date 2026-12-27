from score_three import *
root=Path(__file__).parent
for g in ROOTS:
 if not (root/(g+'.json')).exists():continue
 pending=[]
 s=compare(g,root,{},pending)
 for k in ['baseline','candidate']:
  m=s[k];print(g,k,m['detected'],m['falseAlarms'],m['duplicates']['matched'],m['duplicates']['predicted'],m['actionable']['gapOnly'])
 for r in s['changes']:
  if r['verdict']=='ok' and r['after']!='PASS':print(r['name'],r['reasons'][0][:87])
 print('pending',len(pending))
