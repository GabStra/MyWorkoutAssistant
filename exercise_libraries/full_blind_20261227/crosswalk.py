"""Measure label churn separately from manually confirmed equivalent movements."""
import json,sys
from collections import Counter
from compare import read,root,previous,gear,dump,audit,overlap
def main():
    old,prior=previous()
    items={e['id']:e for v in read(root/'equipment.json').values() for e in v}
    r=read(root/'audit-input.json')+read(root/'broader/audit-input.json')
    change=overlap(old,r,items)
    compact=lambda x: {k:x[k] for k in ('n','name','primary','tracking','accessories','setupCue','executionCue','jointAction','laterality') if k in x}
    pre=sorted([compact(x) for x in prior if x['name'] in change['absent']],key=lambda x:(gear(x),x['name']))
    post=sorted([compact(x) for x in read(audit/'all.json') if x['name'] in change['added']],key=lambda x:(gear(x),x['name']))
    target=root/'overlap'
    target.mkdir(exist_ok=True)
    for k,data in [('prior',pre),('current',post)]:
        dump('overlap/'+k+'.json',data)
        print(k,len(data),Counter(map(gear,data)))
    if '--apply' not in sys.argv:return
    links=read(target/'links.json')
    p={x['n']:x for x in pre};n={x['n']:x for x in post}
    assert len({x['prior'] for x in links})==len({x['current'] for x in links})==len(links)
    for link in links:
        a,b=p[link['prior']],n[link['current']]
        assert (gear(a)==gear(b) or {a['primary'],*a['accessories']}-{None} == {b['primary'],*b['accessories']}-{None}) and link['reason']
        change['matched'][b['name']]=a['name']
        change['added'].remove(b['name'])
        change['absent'].remove(a['name'])
    dump('reconciled-overlap.json',change)
    if (root/'audit.json').exists():
        current=read(root/'audit.json')
        previous_by_name={x['name']:x for x in prior}
        matched=change['matched']
        delta=Counter((previous_by_name[matched[x['name']]]['verdict'],x['verdict']) for x in current if x['name'] in matched)
        totals=dict(matched=len(matched),matched_transitions={a+' to '+b:n for (a,b),n in delta.items()},
                    current_only=Counter(x['verdict'] for x in current if x['name'] in change['added']),
                    previous_only=Counter(x['verdict'] for x in prior if x['name'] in change['absent']))
        assert sum(totals['current_only'].values())+len(matched)==len(current)
        assert sum(totals['previous_only'].values())+len(matched)==len(prior)
        dump('change-counts.json',totals)
        print(totals)
    print('confirmed alternate names',len(links))
    print({k:len(v) for k,v in change.items()})
if __name__=='__main__':main()
