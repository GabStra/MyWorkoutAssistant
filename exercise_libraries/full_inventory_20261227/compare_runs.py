"""Re-use the pinned audit and app-loader checks from the preceding full benchmark."""
import sys,json
from collections import Counter
from pathlib import Path
from prepare import root, read
last=root.parent/'full_blind_20261227'
sys.path.insert(0,str(last))
import compare as c
import report
c.root=root
c.audit=root/'audit'
report.root=root

def compare_to(name,raw,labels,new,items):
    alignment=c.overlap(raw,new,items)
    by_name={r['name']:r for r in labels}
    fresh=read(root/'audit.json')
    current={x['name']:x for x in fresh}
    matched=alignment['matched']
    # Preserve the reviewed one-to-one crosswalk, only if both endpoints are free.
    rename=read(last/'reconciled-overlap.json')['matched']
    if name=='260':
        rename={v:k for k,v in rename.items()}
    for key in list(alignment['added']):
        prior=rename.get(key)
        if prior in alignment['absent']:
            matched[key]=prior
            alignment['absent'].remove(prior)
            alignment['added'].remove(key)
    counts=Counter(by_name[v]['verdict']+' to '+current[k]['verdict'] for k,v in matched.items())
    a=Counter(current[k]['verdict'] for k in alignment['added'])
    b=Counter(by_name[k]['verdict'] for k in alignment['absent'])
    assert len(set(matched.values()))==len(matched)
    assert sum(a.values())+len(matched)==len(new)
    assert sum(b.values())+len(matched)==len(raw)
    c.dump('overlap-'+name+'.json',alignment)
    c.dump('reconciled-overlap.json',alignment)
    result=read(root/'summary.json')
    result['previous']=c.summarize(labels)
    c.dump('summary.json',result)
    report.previous=lambda:(raw,labels)
    report.make()
    html=(root/'audit.html').read_text().replace('Full exercise library audit','New generation vs. '+name+' exercises')
    (root/('audit-'+name+'.html')).write_text(html)
    return dict(matched=len(matched),transitions=counts,added=a,absent=b)

if __name__=='__main__':
    c.score()
    raw,labels=c.previous()
    recent=read(last/'broader/library.json')
    recent_labels=read(last/'audit.json')
    assert all(recent[k]==v for k,v in read(root/'equipment.json').items())
    assert {r['id'] for r in recent_labels}=={r['id'] for r in recent['exerciseDefinitions']}
    new,_,items=c.current()
    original=read(root/'summary.json')
    result={k:original[k] for k in ('fresh','alerts','stages')}
    for name,rows,judgments in [('296',raw,labels),('260',recent['exerciseDefinitions'],recent_labels)]:
        result[name]=c.summarize(judgments)
        result['versus'+name]=compare_to(name,rows,judgments,new,items)
    review=read(root/'audit.json')
    inv=read(root/'preview.json')['movementInventory']
    targets=set(inv['targets'])
    selected={r['name'] for r in review}
    result['inventory']=dict(eligible=len(targets),held=inv['needsReview'],absent=sorted(targets-selected),
        regenerated=Counter(r['verdict'] for r in review if r['name'] in targets),
        other=Counter(r['verdict'] for r in review if r['name'] not in targets))
    c.dump('comparison.json',result)
    c.dump('summary.json',original)
    print(result['versus296'],result['versus260'])
