from check import q,read,rows,lib,auto,blind,json,collections
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
from workout_generator_pkg.library_profiles import validate_profile
from html import escape as e

def save(file,content):
    (q/file).write_text(json.dumps(content,ensure_ascii=False,indent=2)+'\n')

items={i['id']:i for k in ('equipments','accessoryEquipments') for i in lib[k]}
evidence={r['n']:r for g in ('free','bar','line','support') for r in read(g+'.json')}
adjusted={int(k):v for k,v in read('adjudication.json').items()}
assert {r['id'] for r in rows}==set(auto)
result=[]
for i,row in enumerate(rows,1):
    validate_profile(row['planningProfile'],row,items)
    v=adjusted.get(i,blind[i])
    source=evidence[i]
    assert source['name']==row['name']
    for k in ('setupCue','executionCue'):
        assert source[k]==row['planningProfile']['inferred'][k]
    target=v.get('duplicateOf')
    assert not target or target in blind and target!=i
    decision=auto[row['id']]
    result.append(dict(id=row['id'],**source,validator=decision['status'],flags=decision['reasons'],
        verdict=v['verdict'],category=v['category'],reason=v['reason'],duplicateOf=target,
        duplicateName=rows[target-1]['name'] if target else None,initialReview=blind[i]))
result.sort(key=lambda r: (['issue','uncertain','ok'].index(r['verdict']),r['name']))
save('audit.json',result)
save('missed.json',[r for r in result if r['validator']=='PASS' and r['verdict']=='issue'])
save('reviewed.json',[r for r in result if r['validator']=='REVIEW'])
save('duplicates.json',[r for r in result if r['duplicateOf']])
kept={r['id'] for r in result if r['validator']=='PASS' and r['verdict']=='ok'}
short=dict(lib,exerciseDefinitions=[r for r in lib['exerciseDefinitions'] if r['id'] in kept])
assert not lib['exerciseMovements'] and not lib['planningReview']['conflicts']
save('agreement.json',short)
loaded=_load_exercise_library_payload(str(q/'agreement.json'))
assert {r['id'] for r in loaded['exerciseDefinitions']}==kept
print(collections.Counter((r['validator'],r['verdict']) for r in result))
print('Agreement library',len(kept))
labels={'ok':'Plausible','issue':'Issue','uncertain':'Unresolved'}
def card(r):
    gear=' · '.join([r['primary'] or 'Bodyweight',*r['accessories']])
    target='Likely duplicate of '+r['duplicateName']+'. ' if r['duplicateName'] else ''
    detail=[('Setup',r['setupCue']),('Execution',r['executionCue']),('Joint action',r.get('jointAction')),
            ('Tracking',r['tracking']),('Primary muscles',', '.join(r['primaryMuscles'])),
            ('Planning fields',' · '.join(str(r[k]) for k in ('bench','preparation','support','laterality') if r.get(k))+' '+' '.join(r.get('demands',[]))),
            ('Validator evidence',' '.join(r['flags']) or 'No concerns recorded.')]
    body=''.join(f'<dt>{k}</dt><dd>{e(v)}</dd>' for k,v in detail if v and v.strip())
    return f"""<details data-v="{r['validator']}" data-a="{r['verdict']}" data-d="{int(bool(r['duplicateOf']))}" data-c="{r['category']}"><summary><div><b>{e(r['name'])}</b><small>{e(gear)}</small></div><div>{r['validator']}</div><div class="{r['verdict']}">{labels[r['verdict']]}</div><div>{e(target+r['reason'])}</div></summary><dl>{body}</dl></details>"""
html="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Exercise audit</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;padding:32px 4%;max-width:1390px;background:#f7f8f6;color:#183636;font:15px/1.5 system-ui}h1{font-size:clamp(28px,4vw,48px);letter-spacing:-.04em;margin:8px 0}p{max-width:870px}small{display:block;color:#546867}button,input,select{background:white;border:1px solid #becdc9;padding:10px 14px;border-radius:7px;font:inherit;color:inherit}button{cursor:pointer}button[aria-pressed=true]{background:#164f4c;color:white}nav{display:flex;gap:7px;flex-wrap:wrap;margin:20px 0 12px}summary,.cols{display:grid;grid-template-columns:26% 11% 13% 1fr;gap:10px;align-items:start;padding:15px;cursor:pointer}summary:hover{background:#f0f6f4}.cols{font-weight:650;font-size:13px;color:#52706a;cursor:default}details{border-bottom:1px solid #dae2dd;background:white}details[open]{border-left:4px solid #156e63}dl{margin:0;padding:16px 3%;display:grid;grid-template-columns:150px 1fr;gap:6px;background:#eef4f1}dt{font-weight:600}dd{margin:0}.issue{color:#982b1a}.ok{color:#116655}.uncertain{color:#805600}#total{padding:10px}input{width:min(100%,340px)}@media(max-width:730px){summary{grid-template-columns:1fr 1fr}summary div:first-child,summary div:last-child{grid-column:1/-1}.cols{display:none}dl{grid-template-columns:1fr}select{max-width:100%}}
</style><main><small>EXERCISE LIBRARY &nbsp; / &nbsp; INDEPENDENT AUDIT</small>
<h1>Which exercises need a second look?</h1>
<p>Of 236 automated passes, 33 have a concrete issue and 16 need clarification. Of 59 reviews, 36 have an issue, 10 remain unresolved and 13 look plausible. The single rejection was justified.</p>
<p>The initial assessment used equipment, instructions and planning fields without validator decisions. The final review reconciles inconsistent judgments. An issue may concern a label, planning field or duplicate even when the movement is feasible. A flag can be justified for a different reason than the one the validator gave.</p>
<small>Open any exercise to compare the original cues with the validator’s evidence. No physical testing was performed.</small>
<nav><button data-mode="miss">Missed issues · 33</button><button data-mode="review">Reviews · 59</button><button data-mode="clear">Plausible reviews · 13</button><button data-mode="uncertain">Unresolved · 26</button><button data-mode="dup">Duplicate links · 13</button><button data-mode="all">All · 296</button></nav>
<input type="search" placeholder="Search exercises and evidence" aria-label="Search"><select aria-label="Finding category"><option value="">All categories</option>"""+''.join(f'<option value="{c}">{c.title()}</option>' for c in sorted({r['category'] for r in result}))+"""</select><span id="total" aria-live="polite"></span>
<div class="cols"><div>Exercise and equipment</div><div>Validator</div><div>Audit</div><div>Finding</div></div>"""+''.join(map(card,result))+"""</main>
<script>
const cards=[...document.querySelectorAll('details')],buttons=[...document.querySelectorAll('button')],search=document.querySelector('input'),cat=document.querySelector('select');
let mode='miss';
function filter(){let count=0;for(let el of cards){const {a,v,d,c}=el.dataset;
const match={miss:v==='PASS'&&a==='issue',review:v==='REVIEW',clear:v==='REVIEW'&&a==='ok',uncertain:a==='uncertain',dup:d==='1',all:true};
el.hidden=!(match[mode]&&(!cat.value||c===cat.value)&&el.textContent.toLowerCase().includes(search.value.trim().toLowerCase()));if(!el.hidden) count++}
buttons.forEach(b=>b.setAttribute('aria-pressed',String(mode===b.dataset.mode)));document.querySelector('#total').textContent=count+' shown'}
buttons.forEach(b=>b.onclick=()=>{mode=b.dataset.mode;cat.value=search.value='';filter()});search.oninput=cat.onchange=filter;filter()
</script></html>"""
(q/'audit.html').write_text(html)
