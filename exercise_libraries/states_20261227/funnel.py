"""Measure which frozen duplicate pairs reach each production review stage."""
from collections import defaultdict
from pathlib import Path
import json, sys
from score_four import references
from exercise_library_generator_pkg import catalogue_review as c
stages = defaultdict(set)
def mark(stage, pairs):
    stages[stage].update(frozenset(pair) for pair in pairs)
neighbors, compare, vetoes = c.neighbors, c._compare, c.relationship_vetoes
def peers(*args, **kwargs):
    result = neighbors(*args, **kwargs)
    mark('neighbors', ((a,b) for a,items in result.items() for b in items))
    return result
def comparisons(requests, call, prompt, *args, **kwargs):
    name = 'confirm' if prompt == c._CONFIRM else 'reverse'
    mark(name, (key for key, data in requests))
    result = compare(requests, call, prompt, *args, **kwargs)
    mark(name+'Same', (key for key, row in result.items() if row['verdict']=='same'))
    return result
def relationships(descriptions, pairs, *args, **kwargs):
    mark('reviewed', pairs)
    result = vetoes(descriptions, pairs, *args, **kwargs)
    mark('vetoed', result)
    return result
c.neighbors, c._compare, c.relationship_vetoes = peers, comparisons, relationships
additional = c._additional_pairs
signatures_by_id = {}
def extras(rows, peers, signatures, motions):
    signatures_by_id.update(signatures)
    for a,b in additional(rows, peers, signatures, motions):
        mark('extra', [(a,b)])
        if signatures[a].load != signatures[b].load:
            mark('differentLoad', [(a,b)])
        yield a,b
c._additional_pairs = extras
sys.argv[1:] = ['--verify']
import runpy
from types import SimpleNamespace
replay = SimpleNamespace(out=runpy.run_path(str(Path(__file__).with_name("replay.py")))["out"])
report = []
for group, (rows, _, known, _, _) in references():
    names = {r['id']:r['name'] for r in rows}
    linked = {frozenset((r['id'],r['duplicateOf'])) for r in json.loads((replay.out/(group+'.json')).read_text()) if r.get('duplicateOf')}
    for a,b in sorted(known):
        pair = frozenset((a,b))
        if pair in stages['reverseSame'] and pair not in stages['reviewed']:
            x,y = signatures_by_id[a], signatures_by_id[b]
            if not x.can_link(y):
                mark('signatureBlocked', [(a,b)])
            if {x.limbs,y.limbs} == {'alternating','bilateral'}:
                mark('alternatingVsBilateral', [(a,b)])
            if x.path == y.path == 'vertical' and not x.grips.intersection(y.grips):
                mark('noSharedVerticalGrip', [(a,b)])
        report.append(dict(group=group, names=[names[a],names[b]], linked=pair in linked,
                           stages=[s for s in sorted(stages) if pair in stages[s]]))
(replay.out/'funnel.json').write_text(json.dumps(report,indent=2))
for r in report:
    if not r['linked']:print(r)
