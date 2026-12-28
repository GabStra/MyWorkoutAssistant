"""Build the local, self-contained audit explorer from the frozen decisions."""
import json
from compare import read,root,previous,gear
from html import escape as esc

def card(value,label,detail):
    return f'<div><span>{esc(label)}</span><strong>{value}</strong><small>{esc(detail)}</small></div>'

def make():
    new=read(root/'audit.json')
    old=previous()[1]
    result=read(root/'summary.json')
    match=read(root/'reconciled-overlap.json')['matched']
    prev={x['name']:x for x in old}
    now={v:k for k,v in match.items()}
    for batch in (old,new):
        for x in batch:
            x['gear']=gear(x)
            x['set']='Current' if batch is new else 'Previous'
            x['pair']=(match if batch is new else now).get(x['name'])
            x['change']=('Matched' if x['pair'] else 'Added' if batch is new else 'Absent')
            x['before']=prev[x['pair']]['verdict'] if batch is new and x['pair'] else ''
            for k in ('initialReview','id','duplicateOf'):x.pop(k,None)
    a,b=result['previous'],result['fresh']
    c,d=a['verdicts'],b['verdicts']
    cards=''.join([card(b['total'],'Generated',f"Previous {a['total']}"),
                   card(d['ok'],'Rated OK',f"Previous {c['ok']}"),
                   card(d.get('issue',0),'Confirmed issues',f"Previous {c['issue']}"),
                   card(d.get('uncertain',0),'Uncertain',f"Previous {c['uncertain']}"),
                   card(b['ok_patterns'],'OK equipment × pattern',f"Previous {a['ok_patterns']}")])
    grid=''
    for g in sorted(set(a['equipment'])|set(b['equipment'])):
        left,right=[s['equipment'].get(g,{}) for s in (a,b)]
        values=[left.get('total',0),right.get('total',0),left.get('ok',0),right.get('ok',0),
                right.get('issue',0),right.get('uncertain',0)]
        grid+='<tr><th>'+esc(g)+'</th>'+''.join(f'<td>{x}</td>' for x in values)+'</tr>'
    payload=json.dumps(new+old,ensure_ascii=False).replace('<','\\u003c')
    html=(root/'explorer.template').read_text().replace('@@CARDS@@',cards).replace('@@GRID@@',grid).replace('@@DATA@@',payload)
    (root/'audit.html').write_text(html)
if __name__=='__main__':make()
