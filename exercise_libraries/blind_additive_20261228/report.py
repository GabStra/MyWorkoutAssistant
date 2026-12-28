from prepare import *
s=read(root/'summary.json')
audit=read(root/'audited.json')
d=read(root/'checkpoint.coverage.json')
retained=read(root/'retained_audit.json')
def clean(r):
    return r['verdict']=='ok' and not r['target'] and r['novelty']['verdict']=='distinct'
def note(r):
    return ' · '.join(x for x in (r['reason'].split(' / ')[0],r['target'],r['novelty']['reason'] if r['novelty']['verdict']!='distinct' else '') if x)
assert len(audit)==73 and len(retained)==145
assert s['current']['passed']['usable']==24 and s['current']['held']['usable']==16
assert len(s['movementOverlap'])==5 and len(s['movementGains'])==19 and len(s['movementLosses'])==20
assert {x['id'] for x in audit if x['status']=='PASS'}=={k for k,v in d['publicationDecisions'].items() if v=='PASS'}
assert not any(r['status']=='PASS' and (not r['setup'] or not r['execution']) for r in audit)
assert all(read(root/'attempt1/checkpoint.json')[k]==read(root/'planning.json')[k] for k in ('discoverySnapshot','sourceExerciseDefinitions','physicalPlans'))
lines=['''# Fresh generation and blind review

**Publication was blocked.** Of 73 proposals, 30 passed individually, 42 were held and one was excluded before planning. Production requires 37 passes. No library was released or installed. The unchanged base contains 145 definitions.

| Measure | Previous as originally audited | Previous with new reviewers | Fresh |
|---|---:|---:|---:|
| Proposed | 70 | 70 | 73 |
| Individual passes | 41 | 41 | 30 |
| Usable passes | 25 | 23 | 24 |
| Precision | 61.0% | 56.1% | 80.0% |
| Audit-positive candidates | 36 | 36 | 40 |
| Audit-positive but withheld | 11 | 13 | 16 |
| Share of audit-positive candidates passed | 69.4% | 63.9% | 60.0% |
| Usable passes per proposal | 35.7% | 32.9% | 32.9% |
| Requests | 1,082 | same run | 1,177 |
| Elapsed including recovery | 11m 49s | same run | 13m 11s |

The 97% frozen replay (32/33) did not transfer to fresh proposals. Different samples, review variation and a small denominator limit inference. The two live runs produced similar numbers of usable movements. The new gate sent more entries to review. These audits cover the text, equipment, primary muscle labels and novelty. They cannot establish actual clearance, safety or all internal programming requirements.

## Six provisional passes needing work
''']
for r in audit:
    if r['status']=='PASS' and not clean(r):lines.append(f"- **{r['name']}** ({r['n']}) — {note(r)}")
lines+=['','## Coverage against the previous 25 accepted additions','',
'Five movements recur, 19 are new to that set and 20 were missing from the usable passes. Thirteen of the 20 had no proposed counterpart, one match was ambiguous, five were held and one passed with a target concern. These are differences between batches. No existing exercises were removed. The shared movements include two renamed variants that a normalized setup label alone missed.','',
'| Main equipment or first linked support | Previous | Fresh |','|---|---:|---:|']
l,r=[s[k]['equipment'] for k in ('previousCoverage','currentCoverage')]
for k in sorted(l.keys()|r.keys()):lines.append(f'| {k} | {l.get(k,0)} | {r.get(k,0)} |')
lines+=['','### Shared movements','']+['- '+v['current']+(' (previously '+v['previous']+')' if v['current']!=v['previous'] else '') for v in s['movementOverlap']]
lines+=['','### Newly covered','']+['- '+x for x in sorted(s['movementGains'])]
lines+=['','### Missing from usable passes','']
for entry in sorted(s['movementLosses'],key=lambda x:x['name']):
    match=entry['current']
    reason='no counterpart proposed'
    if match:
        x=match[0]
        reason='ambiguous overlap' if x['match']=='uncertain' else 'passed with target concern' if x['status']=='PASS' else 'held for review'
    lines.append('- '+entry['name']+' — '+reason)
lines+=['','## Audit-positive holds','',
'These 16 descriptions passed the external checks. Each still needs its separate internal concern resolved before release.','']
for r in audit:
    if r['status']!='PASS' and clean(r):lines.append(f"- **{r['name']}** ({r['n']}) — "+' / '.join(d['publicationHolds'][r['id']]))
lines+=['','## Retained library','',
'The separate blind review found seven unclear or incomplete descriptions, three primary-target concerns and one possible overlap in the 145 unchanged entries. Two additional raw flags interpreted FRONT_CALVES as the shin. The app maps it to calves and uses FRONT_TIBIALIS separately. Correcting those two leaves 134/145 usable. Including the 30 provisional passes would give 158/175 usable. The three serratus concerns reflect a limitation in the available muscle labels.','']
for r in retained:
    if not clean(r) and 'FRONT_CALVES' not in r['target']:lines.append(f"- **{r['name']}** — {note(r)}")
lines+=['','''## Method and verification

DeepSeek V4.1 Flash ran through OpenCode Go with the same six implements, six accessories, 17 capabilities, seven scopes, one omission pass and no cap. The run started with an empty response cache. Reference plans and previous review evidence came from the two historical source archives used for the frozen test. All 145 plans were recovered. No previous candidate drafts were reused at first emission.

A malformed planning response stopped the first attempt. The retry used the same bounded slot retry as the previous batch. The discovery snapshot, source definitions and physical plans matched exactly. Rechecking feasibility changed two outcomes. Incline Barbell Scapular Protraction was ultimately held. Seated Barbell Curl passed but the blind reviewers disputed its starting position. The 1,177 HTTP requests include recovery and exclude independent review. The final retention check prevented export. The saved planning rows match all 72 individual decisions. Six proposals lacked complete cues and all six were held. Two non-passes used available draft text.

Two independent AI reviewers scored all 143 new and previous proposals mixed and shuffled, without generation labels or publication decisions. A third scored the 23 disagreements. Two independent reviewers compared the 73 fresh proposals with each other and the 145 references. A third resolved three disagreements. The earlier cohort kept its original duplicate labels. A separate reviewer matched physical coverage to the original 25 accepted additions. The 145 retained entries had two separate blind quality reviews, five tie breaks and a duplicate review. Every reviewed entry was compared with the saved input before scoring. The counts reflect majority judgments, with unresolved three-way differences graded uncertain.

[Summary](summary.json) · [All 73 new assessments](audited.json) · [All 145 retained assessments](retained_audit.json) · [Previous 70 reassessed](regraded.json) · [Physical overlap](cross.json) · [Gate evidence](checkpoint.coverage.json) · [Runtime](stats.json) · [All votes on new and previous proposals](mixed_a.json) · [Second votes](mixed_b.json) · [Tie breaks](mixed_c.json)
''']
(root/'README.md').write_text('\n'.join(lines))
