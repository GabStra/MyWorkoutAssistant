from prepare import *
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload as load
from exercise_library_generator_pkg.incremental import Update, persist_plans
d=read(root/'library.coverage.json')
lib=read(root/'library.json')
stats=read(root/'stats.json')
pool=read(root/'audit.json')
dup=read(root/'duplicates.json')
assert sorted(x['n'] for x in dup)==sorted(x['n'] for x in pool)
other={x['n']:x for x in dup}
assert {x['n']:(x['peer'],x['verdict']) for x in dup}=={x['n']:(x['peer'],x['verdict']) for x in read(root/'pairs_check.json')}
prior={r['n']:r for r in read(root/'comparison_set.json')}
all_rows={**prior,**{r['n']:r for r in pool}}
for r in pool:
    x=other[r['n']]
    assert x['verdict'] in ('duplicate','distinct','uncertain')
    if x['verdict']!='distinct':
        assert x['peer'] in all_rows and x['peer']!=x['n']
    r['novelty']=x
    r['accepted']=r['status']=='PASS' and r['verdict']=='ok' and not r['target'] and x['verdict']=='distinct'
accepted={r['id'] for r in pool if r['accepted']}
subset=dict(lib,exerciseDefinitions=[r for r in rows(lib) if r['id'] in accepted])
previous=read(baseline/'after/reference.json')
final=Update(previous,gear).merge(subset) if accepted else previous
assert rows(final)==base+rows(subset) and len(rows(subset))==len(accepted)
report={}
persist_plans(final,report,d)
save(root/'reviewed.coverage.json',report)
save(root/'reviewed.json',final)
assert {r['id'] for r in rows(load(str(root/'reviewed.json'),gear))}=={r['id'] for r in rows(final)}
assert rows(Update(final,gear).merge(subset))==rows(final) if accepted else True
save(root/'audited.json',pool)
def stats_for(rs):
    return dict(total=len(rs),verdicts=Counter(x['verdict'] for x in rs),targets=sum(bool(x['target']) for x in rs),novelty=Counter(x['novelty']['verdict'] for x in rs),newSetup=sum(not x['seen'] for x in rs),accepted=sum(x['accepted'] for x in rs))
result={'all':stats_for(pool),'published':stats_for([r for r in pool if r['status']=='PASS']),'held':stats_for([r for r in pool if r['status']!='PASS']),'accepted':stats_for([r for r in pool if r['accepted']]),'gear':Counter((r['equipment'] or ['bodyweight'])[0] for r in pool if r['accepted'])}
save(root/'summary.json',result)
print(result)
lines=['# Independent audit of new proposals','','Each exercise is listed once. The existing 145 exercises were used for matching only.','']
for title,rs in [('Included additions',[r for r in pool if r['accepted']]),('Published but excluded after review',[r for r in pool if r['status']=='PASS' and not r['accepted']]),('Held or rejected by the generator',[r for r in pool if r['status']!='PASS'])]:
    lines.extend([f'## {title} ({len(rs)})',''])
    for r in sorted(rs,key=lambda x:x['name']):
        x=r['novelty']
        notes=[r['verdict'],r['reason'].split(' / ')[0],r['target']]
        if x['verdict']!='distinct':
            notes.extend([x['verdict']+' vs '+all_rows[x['peer']]['name'],x['reason']])
        notes.append('previously proposed' if r['seen'] else 'new setup label')
        if r['usedDraft']:notes.append('draft only')
        lines.append('- **'+r['name']+'** · '+' · '.join(y for y in notes if y))
    lines.append('')
(root/'findings.md').write_text('\n'.join(lines))
