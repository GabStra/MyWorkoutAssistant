from prepare import *
audit=read(root/'audit.json')
groups=['saved','replay','cold']
lines=['# Blind audit findings','','The review covers supplied setup and execution text, exercise identity, linked gear, and separately the primary muscles. Rows without any concern are included in [the complete audit](audit.json). Held entries are listed separately.','']
for g in ['cold','saved','replay']:
    lines+=['## '+g.title(),'']
    for passed in [True,False]:
        lines+=['### '+('Published' if passed else 'Held or excluded'),'']
        for verdict in ['issue','uncertain','incomplete','ok']:
            for r in sorted(audit[g],key=lambda x:x['name']):
                if (r['status']=='PASS')!=passed or r['verdict']!=verdict or (verdict=='ok' and not r['target']):continue
                kind='Primary muscle' if verdict=='ok' else verdict.title()
                note=r['reason'].split(' / ')[0]
                if r['target']:note+=' '+r['target'].split(' / ')[0]
                if r['rawCue']:note+=' Only a proposed cue was available.'
                lines+=['- **'+r['name']+'** · '+kind+' · '+note.strip()]
        lines+=['']
(root/'findings.md').write_text('\n'.join(lines))
def ident(r):return str(r['identity'])
for g in groups:
    p=[r for r in audit[g] if r['status']=='PASS']
    print(g,len(p),Counter(r['verdict'] for r in p),[r['name'] for r in p if r['target']])
    if g=='cold':
        print('published issues',[r['name'] for r in p if r['verdict']=='issue'])
    print('raw',[(r['name'],r['verdict']) for r in audit[g] if r['rawCue']])
a,b=[{ident(r):r for r in audit[g]} for g in ('saved','cold')]
for label,x,y in [('lost',a,b),('added',b,a)]:
    changes=[(r,y.get(k)) for k,r in x.items() if r['status']=='PASS' and (k not in y or y[k]['status']!='PASS')]
    print(label,Counter(s['status'] if s else 'not drafted' for r,s in changes))
    print('clean',sum(r['verdict']=='ok' and not r['target'] for r,s in changes))
    print('clean omitted',sum(r['verdict']=='ok' and not r['target'] and not s for r,s in changes))
