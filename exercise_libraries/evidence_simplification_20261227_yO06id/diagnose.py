"""Read-only screening experiments on the frozen catalogue decisions."""
from collections import Counter
import json
import re
from transition_benchmark import PRIOR, read, references
from exercise_library_generator_pkg.support_checks import _bench_role
from exercise_library_generator_pkg.evidence_gaps import Gap

cases, probes = [], {}
for cohort, (rows, labels, *_) in references():
    audit = read(PRIOR / (cohort + '.json'))
    prior = read(PRIOR / (cohort + '-execution.json'))
    for row, decision, execution in zip(rows, audit, prior, strict=True):
        key = row['id']
        assert key == decision['id'] == execution['id']
        label = labels[key]
        verdict = label['verdict']
        cues = row['planningProfile']['inferred']
        flagged = decision['status'] != 'PASS'
        check = decision.get('consistency') or {}
        proof = check.get('verification') or {}
        issue = (check.get('initial') or {}).get('issue')
        field = {'identity':row['name'], 'joint':cues.get('jointAction') or ''}.get(issue)
        quote = proof.get('left','').strip().casefold()
        off_topic = (not flagged and field is not None and proof.get('verdict') == 'compatible'
                     and quote and quote not in field.casefold())
        gaps = bool(decision.get('evidenceGaps')) and not decision.get('findings')
        equipment = bool(decision.get('equipmentQuestions')) and set(decision['reasons']) == set(decision['equipmentQuestions'])
        text = ' '.join([row['name'], *(cues.get(k) or '' for k in ('setupCue','executionCue','jointAction'))])
        text = re.sub('[^a-z0-9]+',' ',text.casefold())
        normalized = re.sub(r'\b(front|lead) foot flat\b',r'\1 foot planted',text)
        profile = decision.get('profile') or {}
        brace = (equipment and _bench_role(text,profile)=='uncertain'
                 and _bench_role(normalized,profile)=='brace')
        roller = (decision['reasons']==[Gap.ROLLER.value]
                  and (decision.get('contacts') or {}).get('roller')=='absent'
                  and (decision.get('proposal') or {}).get('contact')=='rolling_feet'
                  and not re.search(r'\b(wheel|roller|rolling|rollers)\b',text))
        for test,hit in [('clear gap-only',gaps),('equipment-only',equipment),('check cited field',off_topic),
                         ('normalize lead-foot role',brace),('proposal-only roller',roller)]:
            if hit:
                probes.setdefault(test,[]).append((cohort,row['name'],verdict))
        if (verdict,flagged) in [('issue',False),('ok',True)]:
            cases.append(dict(cohort=cohort,id=key,name=row['name'],label=verdict,
                              expected=label['reason'],execution=execution['status'],final=decision['status'],
                              gaps=decision.get('evidenceGaps',[]),findings=decision.get('findings',[]),
                              verification=proof))
print(json.dumps(dict(cases=cases,probes=probes,counts={k:dict(Counter(r[2] for r in v)) for k,v in probes.items()}),indent=2))
