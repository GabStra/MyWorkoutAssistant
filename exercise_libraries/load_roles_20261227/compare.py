"""Join only frozen independent labels to paired, same-definition decisions."""
from pathlib import Path
import json, hashlib
from collections import Counter
from benchmark import decisions
from workout_generator_pkg.library_profiles import validate_profile
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload

root=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text())
def save(p,x):p.write_text(json.dumps(x,indent=2,ensure_ascii=False)+'\n')

def stats(records,stage,findings=False):
    counts=Counter()
    for x in records:
        v=x['label']['verdict']
        result=x[stage]
        flag=bool(result['findings']) if findings else result['status']!='PASS'
        counts[v,flag]+=1
    tp,fn,fp,tn,u,w=[counts[v,b] for v in ['issue','ok','uncertain'] for b in [True,False]]
    return dict(caught=tp,missed=fn,falseAlarms=fp,cleared=tn,uncertainFlagged=u,uncertainPassed=w,
                precision=round(tp/(tp+fp),4) if tp+fp else None,recall=round(tp/(tp+fn),4) if tp+fn else None)

def compare(folder,name):
    for p,h in read(folder/'freeze.json').items():
        assert hashlib.sha256((folder/p).read_bytes()).hexdigest()==h,p
    lib=read(folder/'library.json')
    rows=lib['exerciseDefinitions']
    assert rows==read(folder/'definitions.json')
    items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
    loaded=_load_exercise_library_payload(str(folder/'library.json'))['exerciseDefinitions']
    for x,y in zip(rows,loaded,strict=True):
        assert x.items()<=y.items()
        validate_profile(x['planningProfile'],x,items)
    before=read(folder/'report.json')['catalogueReview']
    after=read(root/'blind.json') if name=='frozen' else read(folder/'revised-report.json')['catalogueReview']
    order=sorted(rows,key=lambda x:(items.get(x['equipmentId'],{}).get('name',''),x['name']))
    numbers={r['id']:n for n,r in enumerate(order,1)}
    def index(results):
        return {r['id']:dict(status=r['status'],reasons=r['reasons'],findings=r.get('findings',r['reasons']),
                             gaps=r.get('evidenceGaps',[]),peer=numbers.get(r.get('duplicateOf')))
                for r in decisions(rows,results)}
    a,b=index(before),index(after)
    audit=[]
    for x,label,blind in zip(order,read(folder/'final.json'),read(folder/'blind.json'),strict=True):
        key=x['id']
        assert numbers[key]==label['n']==blind['n'] and x['name']==blind['name']
        audit.append(dict(**blind,id=key,label=label,before=a[key],after=b[key]))
    save(root/(name+'-audit.json'),audit)
    summary={}
    for stage in ['before','after']:
        summary[stage]=dict(anyAlert=stats(audit,stage),findingsOnly=stats(audit,stage,True),
          correctLinks=[x['n'] for x in audit if x['label'].get('duplicateOf') and x[stage]['peer']==x['label']['duplicateOf']],
          missed=[x['n'] for x in audit if x['label']['verdict']=='issue' and x[stage]['status']=='PASS'])
    summary['changed']=[x['n'] for x in audit if x['before']!=x['after']]
    print(name,summary)
    return summary

if __name__=='__main__':
    save(root/'comparison.json',dict(frozen=compare(root.parent/'blind_generation_20261227','frozen'),
                                     unseen=compare(root/'live','unseen')))
