from blind import read,root
from html import escape as e
rows=read('audit.json')
old=read('../adjudication_20261227_WmkuFM/live/audit.json')
parts=['''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Equipment library audit</title>
<style>body{font:16px/1.5 system-ui;color:#172e35;background:#f7f9f8;margin:3% auto;padding:0 4%;max-width:980px}h1{line-height:1.15}details{background:white;margin:6px 0;padding:13px;border-left:4px solid #22806a}details.issue{border-color:#b13824}details.uncertain{border-color:#ca8515}summary{cursor:pointer}small{display:block;color:#465961}input,select{font:inherit;padding:6px;margin:3px;max-width:90%}section{position:sticky;top:0;background:#f7f9f8;padding:12px 0}article{padding:0 12px}b{color:#184e5b}</style>
<h1>Exercise audit · 27 December 2026</h1><p>85 exercises reviewed independently. 61 usable, 18 with issues, 6 uncertain. Open an entry to compare its instructions with the audit and the automated review. New means absent from the previous 64.</p>
<section><input id="q" placeholder="Search name or evidence" aria-label="Search">
<select id="v" aria-label="Verdict"><option value="">All verdicts</option><option>ok</option><option>issue</option><option>uncertain</option></select>
<select id="m" aria-label="Match"><option value="">All matches</option><option>new</option><option>repeat</option><option>uncertain</option></select>
<select id="f" aria-label="Review"><option value="">All reviews</option><option>missed</option><option>false alarm</option><option>flagged issue</option><option>cleared</option><option>unresolved</option></select> <output id="count">85</output></section>''']
for x in rows:
    a=x['label'];v=a['verdict']; m=x['match']; s=m['status']; ref=m['ref']; review=x['review']
    flag=review['status']!='PASS'
    f={'issue':'flagged issue' if flag else 'missed','ok':'false alarm' if flag else 'cleared','uncertain':'unresolved'}[v]
    peer=' · '+old[ref-1]['name'] if ref else ''
    parts.append(f"""<details class="{v}" data-match="{s}" data-review="{f}"><summary><strong>{x['n']}. {e(x['name'])}</strong><small>{v.upper()} · {s} · {f}</small>{e(a['reason'])}</summary><article>""")
    for title,value in [('Equipment',', '.join([x['primary'] or 'No primary']+x['accessories'])+' · '+x['tracking']),('Setup',x['setupCue']),('Execution',x['executionCue']),('Joint action',x.get('jointAction')),('Primary targets',', '.join(x['primaryMuscles'])),('Profile',' · '.join(str(x[k]) for k in ('preparation','support','demands','patterns','planes') if k in x)),('Previous sample'+peer,m['reason']),('Validator',review['status']+' '+ ' '.join(map(str,review['reasons'])))]:
        if value:parts.append(f'<p><b>{e(title)}</b><br>{e(value)}</p>')
    parts.append('</article></details>')
parts.append("""<script>const get=id=>document.getElementById(id);document.addEventListener('input',()=>{let n=0;for(const d of document.querySelectorAll('details')){d.hidden=!(d.textContent.toLowerCase().includes(get('q').value.toLowerCase())&&['v','m','f'].every((id,i)=>!get(id).value||get(id).value===[d.className,d.dataset.match,d.dataset.review][i]));if(!d.hidden)n++}get('count').value=n})</script></html>""")
(root/'audit.html').write_text('\n'.join(parts))
