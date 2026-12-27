"""Build the offline, searchable exercise comparison from the reconciled data."""
from pathlib import Path
import json
here=Path(__file__).resolve().parent
data=json.loads((here/'comparison.json').read_text())
rows=[]
for key,status in [('added','Added'),('missing','Missing')]:
    for row in data[key]:
        rows.append(dict(status=status,old=row if key=='missing' else None,new=row if key=='added' else None,changes=[]))
for row in data['retained']:
    fields=row['changed']
    status=('Setup or mode' if set(fields)&{'supports','mode'} else 'Renamed' if 'name' in fields else 'Retained')
    rows.append(dict(status=status,old=row['before'],new=row['after'],changes=fields,match=row['match']))
notes={
    'Cable Pulldown':'Now split into rope and single-arm lat pulldowns.',
    'Cable Tricep Pushdown':'Rope and single-arm pushdowns cover this movement family.',
    'Cable Overhead Tricep Extension':'Rope and single-arm versions are present.',
    'Dumbbell Swing':'The single-arm swing remains. The generic label also appears with the pair.',
    'Dumbbell Woodchopper':'Compare Single-Arm Dumbbell Woodchop. Grip is unspecified in the original.',
    'Spin Bike Sprint Interval':'Timed interval ride is broader. It does not specify a sprint.',
    'Barbell Seal Row':'A chest-supported row is present. The bench position is less specific.',
    'Barbell Pin Squat':'Anderson squat overlaps, but does not confirm identical execution.',
    'Dumbbell Turkish Get-Up':'Verify use of two dumbbells. The single-dumbbell version also exists.',
    'Single-Arm Dumbbell Row':'This added entry uses the pair. A separate single-dumbbell row exists.',
    'Dumbbell Goblet Squat':'Verify the two-dumbbell requirement. Goblet Squat already uses a single dumbbell.',
    'Dumbbell Suitcase Carry':'Check unilateral loading. This entry is linked to the pair.',
    'Dumbbell Concentration Curl':'Check whether two dumbbells are actually needed.',
}
for row in rows:
    entry=row['new'] or row['old']
    if row['status'] in {'Added','Missing'} and entry['name'] in notes:
        row['note']=notes[entry['name']]
template="""<!DOCTYPE html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Exercise library comparison</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f7f4;color:#142d30;font:16px/1.48 system-ui,sans-serif}
main{width:min(1160px,94%);margin:38px auto 80px}h1{font-size:clamp(28px,4.7vw,48px);letter-spacing:-.05em;line-height:1.04;margin:12px 0}
p{margin:10px 0;max-width:84ch;color:#46605d}small{font-size:12px;letter-spacing:.11em;font-weight:700;color:#477272}
#tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:26px 0}button,input,select{background:white;border:1px solid #d5deda;border-radius:9px;color:inherit;padding:12px;font:inherit}
button{cursor:pointer;text-align:left}button:hover,button[aria-pressed=true]{border-color:#0a7060;background:#e2f4ee}b{display:block;font-size:30px;line-height:1.25}button span{font-size:14px}
#filters{display:flex;flex-wrap:wrap;gap:8px}input{flex:1;min-width:175px}
table{width:100%;border-collapse:collapse;font-size:14px;text-align:left;background:white}td,th{padding:13px;border-bottom:1px solid #e1e8e4;vertical-align:top}th{background:#234546;color:white;font-weight:600}td:first-child{width:16%}td:nth-child(2),td:nth-child(3){width:29%}
td span{display:block;font-size:12px;color:#516865;margin-top:3px}strong{font-size:13px;color:#205855}.Added{color:#00664c}.Missing{color:#a44925}
summary{cursor:pointer;color:#285d67;font-weight:600}details{font-size:13px}details p{overflow-wrap:anywhere}#count{font-size:14px;margin:18px 0 8px}footer{margin-top:24px;font-size:14px}
@media(max-width:680px){#tiles{grid-template-columns:repeat(2,1fr)}main>table thead{display:none}main>details{overflow:auto}#body tr{display:grid;grid-template-columns:1fr 1fr;border-bottom:2px solid #bdceca}td:first-child,td:last-child{grid-column:span 2}td:nth-child(n){width:auto}#body td:nth-child(2):before,#body td:nth-child(3):before{display:block;color:#567570;font-size:11px;font-weight:bold}#body td:nth-child(2):before{content:'OCTOBER'}#body td:nth-child(3):before{content:'LIVE'}}
</style>
<main><small>MY WORKOUT ASSISTANT &nbsp; / &nbsp; 14 OCT → 26 DEC 2026</small>
<h1>Exercise library comparison</h1><p id="lead"></p><p>Each row compares a movement on the same primary equipment. A missing entry means this run omitted it. An added entry may be a variant of another movement. Select Details for muscle groups, bodyweight estimates and other changes.</p>
<div id="tiles"></div>
<details><summary>What changed by equipment</summary>
<table><thead><tr><th>Equipment</th><th>October</th><th>Live</th><th>Added</th><th>Missing</th><th>Net</th></tr></thead><tbody id="counts"></tbody></table>
<p>Several old cable labels now have separate rope and single-arm variants. The single-arm row and Turkish get-up also appear with a dumbbell pair. Check the linked equipment before using those entries. See the review notes filter.</p></details>
<div id="filters"><input type="search" id="query" aria-label="Search movements and supports" placeholder="Find an exercise or accessory">
<select id="equipment" aria-label="Primary equipment"><option value="">All equipment</option></select>
<select id="filter" aria-label="Compare"><option value="">All entries</option><option>Added</option><option>Missing</option><option>Matched</option><option>Review notes</option><option>Judgment matches</option><option>Setup or mode</option><option>Renamed</option><option>Muscles changed</option><option>Bodyweight changed</option><option>Category changed</option></select></div>
<p id="count" aria-live="polite"></p>
<table><thead><tr><th>Result</th><th>October library</th><th>Live generation</th><th>Comparison</th></tr></thead><tbody id="body"></tbody></table>
<footer><p>Exact labels are matched first. Normalized matches include punctuation, equipment quantity and naming conventions. Reviewed matches are one-to-one naming judgments. Related movements with meaningful technical differences stay separate. Muscle order is ignored. The comparison measures catalogue coverage, not clinical or biomechanical validity.</p></footer></main>
<script>
const rows=DATA;
const el=id=>document.getElementById(id), filter=el('filter'), gear=el('equipment'), query=el('query');
const n=s=>rows.filter(r=>r.status===s).length, matched=rows.filter(r=>r.old&&r.new).length;
el('lead').textContent='The same 12 equipment items produced '+(matched+n('Added'))+' entries, compared with '+(matched+n('Missing'))+' in October. '+matched+' movements matched across the two libraries.';
for(const g of [...new Set(rows.map(r=>(r.old||r.new).primary))].sort())gear.add(new Option(g,g));
const fields={supports:'Accessories',mode:'Tracking',percentage:'Bodyweight %',category:'Category',primaryMuscles:'Primary muscles',secondaryMuscles:'Secondary muscles',name:'Name'};
function add(p,tag,str){let x=document.createElement(tag);x.textContent=str;p.append(x);return x}
for(const [title,num] of [['Added',n('Added')],['Missing',n('Missing')],['Matched',matched],['Setup or mode',n('Setup or mode')]]){
let b=add(el('tiles'),'button','');b.value=title;add(b,'span',title);add(b,'b',num);b.onclick=()=>{filter.value=filter.value===title?'':title;render()}}
const fmt=v=>Array.isArray(v)?v.join(', ')||'—':v??'—';
function render(){
let f=filter.value;for(let b of el('tiles').children)b.setAttribute('aria-pressed',String(f===b.value));
let list=rows.filter(r=>{
let x=r.old||r.new;if(gear.value&&gear.value!==x.primary)return false;
if(![r.old,r.new].filter(Boolean).map(z=>[z.name,z.primary,...z.supports].join(' ')).join(' ').toLowerCase().includes(query.value.toLowerCase().trim()))return false;
if(f==='Review notes')return !!r.note;if(f==='Judgment matches')return r.match==='Reviewed';if(f==='Matched')return r.old&&r.new;if(f==='Renamed')return r.changes.includes('name');
if(f==='Muscles changed')return r.changes.some(c=>c.endsWith('Muscles'));
if(f==='Bodyweight changed')return r.changes.includes('percentage');if(f==='Category changed')return r.changes.includes('category');return !f||f===r.status});
el('count').textContent=list.length+' rows';let body=el('body');body.replaceChildren();
for(let r of list){let tr=add(body,'tr',''),td=add(tr,'td','');add(td,'strong',r.status).className=r.status;add(td,'span',(r.old||r.new).primary);
for(let z of [r.old,r.new]){td=add(tr,'td',z?z.name:'—');if(z)add(td,'span',[z.mode,...z.supports].join(' · '))}
td=add(tr,'td','');let det=add(td,'details','');add(det,'summary','Details');if(r.match)add(det,'p',r.match+' match');
for(let k of Object.keys(fields).slice(0,-1)){let a=fmt(r.old?.[k]),b=fmt(r.new?.[k]);if(a==='—'&&b==='—')continue;
let p=add(det,'p','');add(p,'strong',fields[k]);add(p,'span',r.old&&r.new&&a!==b?a+' → '+b:r.new?b:a)}
if(r.note)add(td,'span',r.note);if(r.changes.length)add(td,'span',r.changes.map(k=>fields[k]).join(' · '))}}
for(let g of Array.from(gear.options).slice(1)){
let items=rows.filter(r=>(r.old||r.new).primary===g.value),a=items.filter(r=>r.old).length,b=items.filter(r=>r.new).length;
let tr=add(el('counts'),'tr','');for(let v of [g.value,a,b,items.filter(r=>!r.old).length,items.filter(r=>!r.new).length,b-a])add(tr,'td',v)}
for(let x of [filter,gear,query])x.oninput=render;render();
</script></html>"""
(here/'comparison.html').write_text(template.replace('=DATA;', '='+json.dumps(rows,ensure_ascii=False).replace('<',r'\u003c')+';'))
