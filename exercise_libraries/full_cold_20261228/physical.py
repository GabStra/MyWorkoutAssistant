from prepare import *
audit=read(root/'audit.json')
pairs=read(root/'equivalents.json')
assert Counter((p['a'],p['b']) for p in pairs)==Counter((a['n'],b['n']) for a,b in read(root/'inspect_pairs.json'))
def key(r):return str(r['identity'])
parent={}
def find(k):
    if k not in parent:parent[k]=k
    if parent[k]!=k:parent[k]=find(parent[k])
    return parent[k]
def join(k,l):parent[find(k)]=find(l)
def describe(r):return r['name']+' ('+(', '.join(r['equipment']) or 'bodyweight')+')'
def groups(rows):
    out={}
    for r in rows:out.setdefault(find(key(r)),[]).append(r)
    return out
lines=['# Movement coverage after checking naming aliases','', 'Each match starts with the same normalized name, tracking type and linked equipment. A separate reviewer compared plausible aliases using both instructions. This estimates coverage within the two inventories. It cannot establish every possible movement.','']
for group in ('saved','replay'):
    parent.clear()
    rows=[r for g in (group,'cold') for r in audit[g] if r['status']=='PASS']
    byid={r['n']:r for r in rows}
    for p in pairs:
        if p['equivalent'] and p['a'] in byid and p['b'] in byid:
            join(key(byid[p['a']]),key(byid[p['b']]))
    a,b=[groups([r for r in audit[g] if r['status']=='PASS']) for g in ('cold',group)]
    print(group,len(a),len(b),len(a.keys()&b.keys()),len(a.keys()-b.keys()),len(b.keys()-a.keys()))
    lines+=['## Compared with '+group,'']
    for label,x,y in [('New',a,b),('Lost',b,a)]:
        diff=x.keys()-y.keys()
        lines+=[f'### {label} ({len(diff)})','',*sorted('- '+', '.join(describe(r) for r in x[k]) for k in diff),'']
    lines+=['### Retained under different names','']
    for k in sorted(a.keys()&b.keys()):
        if not {key(r) for r in a[k]}&{key(r) for r in b[k]}:
            lines+=['- '+describe(b[k][0])+' → '+describe(a[k][0])]
    for label,x in [('Fresh',a),(group,b)]:
        lines+=['',f'### {label} duplicate groups','']
        hits=[', '.join(describe(r) for r in rs) for rs in x.values() if len(rs)>1]
        print(label,hits)
        lines+=['- '+h for h in hits] or ['None found.']
        lines+=['']
(root/'movement_coverage.md').write_text('\n'.join(lines))
