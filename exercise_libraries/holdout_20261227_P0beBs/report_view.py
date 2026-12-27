from blind import read,root
from html import escape as e
from collections import Counter
audit=read('audit.json')
a,b=({r['n']:r for r in read(k+'.json')} for k in ('a','b'))
agree=sum(a[i]['verdict']==b[i]['verdict'] for i in a)
matches={r['n']:r for r in read('alignment.json')}
scores=read('scores.json')
def outcome(r):
    flagged=r['catalogueReview']['status']!='PASS'
    return dict(ok=['Cleared','False alarm'],issue=['Missed','Flagged issue'],uncertain=['Uncertain','Uncertain'])[r['label']['verdict']][flagged]
groups=['Missed','False alarm','Flagged issue','Uncertain','Cleared']
html=['''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fresh exercise audit</title><style>
body{max-width:980px;margin:3rem auto;padding:0 1rem;font:16px/1.5 system-ui;color:#172e3b}
summary{cursor:pointer;padding:.7rem 0}details{border-bottom:1px solid #c5d6dd}small{color:#37596b}td,th{padding:.45rem;text-align:right}th:first-child,td:first-child{text-align:left}th{background:#e6f4f3}button{padding:.5rem}a{color:#00655f}h2{margin-top:2rem}table{width:100%;font-size:clamp(11px,2vw,16px)}[hidden]{display:none}
</style><h1>Fresh exercise audit</h1>
<p>FRESH_COUNTS</p>
<p>AGREEMENT Novelty is relative to the 381 previously benchmarked records. Uncertain quality labels are excluded from precision and recall. A flag is either REVIEW or REJECT.</p>
<p>DIAGNOSIS The validator identified the duplicate rollout pair but flagged the opposite copy. The table keeps the original row labels.</p>
<p>Seventeen of 21 false alarms were evidence gaps alone. Of 13 flags with substantive findings, nine were on faulty rows. A replay accepting only unambiguous single-record no-issue responses removed seven false alarms. No production rules changed.</p>
<table><tr><th>Movement</th><th>Total</th><th>Flagged issues</th><th>Missed</th><th>False alarms</th><th>Cleared</th><th>Uncertain</th></tr>''']
for k,g in [('all','All'),('new','New'),('repeat','Repeat'),('uncertain','Unclear')]:
 s=scores[k]['catalogueReview']
 html.append('<tr>'+''.join(f'<td>{x}</td>' for x in [g,s['n'],s['caught'],s['missed'],s['falseAlarms'],s['cleared'],s['uncertainFlagged']+s['uncertainPassed']])+'</tr>')
html.append('''</table><p>Flagged means REVIEW or REJECT, even when the validator gave a different reason. A matched diagnosis must identify at least one independently established defect.</p>
<label><input type="checkbox" onchange="document.querySelectorAll('details').forEach(x=>x.hidden=this.checked && x.dataset.kind!='new')"> Show only new movements</label>''')
for group in groups:
 batch=[r for r in audit if outcome(r)==group]
 html.append(f'<h2>{group} ({len(batch)} total)</h2>')
 for r in batch:
  kind=r['novelty']['status']
  d=r['catalogueReview']
  match=matches.get(r['n'])
  note=e(match['match']+' · '+match['note']) if match else ''
  html.append(f"""<details data-kind="{kind}"><summary><b>{e(r['name'])}</b> · {kind} · {d['status']}</summary>
  <p><b>Independent assessment</b> · {e(r['label']['reason'])}</p>
  <p><b>Validator</b> · {e(' '.join(d['reasons']) or 'No concerns flagged.')}</p>
  {'<p><b>Diagnosis</b> · '+note+'</p>' if note else ''}<p><b>Comparison</b> · {e(r['novelty']['reason'])}</p>
  <p><small>{e(' · '.join([r['primary'] or 'Accessory only',*r['accessories'],r['tracking']]))}</small></p>
  <p>{e(r['setupCue'])} {e(r['executionCue'])}</p><p>{e(r.get('jointAction',''))}</p></details>""")
html.append('</html>')
correct=sum(r['match']=='matched' for r in matches.values())
html[0]=html[0].replace('FRESH_COUNTS',f"89 generated candidates · {89-len(audit)} excluded during planning · {len(audit)} independently reviewed").replace('AGREEMENT',f"Two blinded assessments agreed on {agree} of {len(audit)} verdicts before adjudication.").replace('DIAGNOSIS',f"Correct explanations for {correct} of {len(matches)} flagged defects.")
(root/'audit.html').write_text('\n'.join(html))
