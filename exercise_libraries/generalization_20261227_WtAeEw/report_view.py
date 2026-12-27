from blind import read,root
from html import escape as e
from collections import Counter
audit=read('audit.json')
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
<p>87 generated definitions · 2 excluded during instruction checks · 85 independently reviewed</p>
<p>Two blind assessments agreed on 77 of 85 verdicts. The final review reconciled disagreements and applied the previous benchmark’s conventions. Novelty is relative to the 296 baseline movements. Uncertain quality labels are excluded from precision and recall.</p>
<table><tr><th>Movement</th><th>Total</th><th>Flagged issues</th><th>Missed</th><th>False alarms</th><th>Cleared</th><th>Uncertain</th></tr>''']
for k,g in [('all','All'),('new','New'),('repeat','Repeat'),('uncertain','Unclear')]:
 s=scores[k]['catalogueReview']
 html.append('<tr>'+''.join(f'<td>{x}</td>' for x in [g,s['n'],s['caught'],s['missed'],s['falseAlarms'],s['cleared'],s['uncertainFlagged']+s['uncertainPassed']])+'</tr>')
html.append('''</table><p>Flagged means REVIEW or REJECT, even when the validator gave a different reason. Disabling only the latest prerequisite and phase cue rules changed no decisions with upstream evidence frozen.</p>
<label><input type="checkbox" onchange="document.querySelectorAll('details').forEach(x=>x.hidden=this.checked && x.dataset.kind!='new')"> Show only new movements</label>''')
for group in groups:
 batch=[r for r in audit if outcome(r)==group]
 html.append(f'<h2>{group} ({len(batch)} total)</h2>')
 for r in batch:
  kind=r['novelty']['status']
  d=r['catalogueReview']
  html.append(f"""<details data-kind="{kind}"><summary><b>{e(r['name'])}</b> · {kind} · {d['status']}</summary>
  <p><b>Independent assessment</b> · {e(r['label']['reason'])}</p>
  <p><b>Validator</b> · {e(' '.join(d['reasons']) or 'No concerns flagged.')}</p>
  <p><b>Comparison</b> · {e(r['novelty']['reason'])}</p>
  <p><small>{e(' · '.join([r['primary'] or 'Accessory only',*r['accessories'],r['tracking']]))}</small></p>
  <p>{e(r['setupCue'])} {e(r['executionCue'])}</p><p>{e(r.get('jointAction',''))}</p></details>""")
html.append('</html>')
(root/'audit.html').write_text('\n'.join(html))
