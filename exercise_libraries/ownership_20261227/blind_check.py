"""Score frozen support interpretation and signature vetoes, without model calls."""
import importlib.util
import json
from collections import Counter
from pathlib import Path
import re
import sys
from exercise_library_generator_pkg import support_checks, movement_trace, movement_signature

root = Path(__file__).parent
cases = json.loads((root/(sys.argv[1] if len(sys.argv)>1 else 'blind.json')).read_text())


def before(module):
    name = module.__name__.split('.')[-1]
    spec = importlib.util.spec_from_file_location('exercise_library_generator_pkg.original_'+name,root/'pre'/(name+'.py'))
    saved = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(saved)
    return saved


def evaluate(support, trace, signature):
    results = {}
    for case in cases['supports']:
        cues = ' '.join(case[k] or '' for k in ('setupCue','executionCue')).casefold()
        role = support._bench_role(re.sub('[^a-z0-9]+',' ',cues), {})
        if getattr(support,'optional_bench',lambda _:False)(cues):
            role = 'optional'
        facts = {k: case[k] for k in ('setupCue', 'executionCue', 'jointAction')}
        row = dict(name='Movement', requiredAccessoryEquipmentIds=['seat'], planningProfile=dict(inferred=facts))
        questions = support.questions(row, {'seat':dict(capabilities=['FLAT_BENCH'])})
        results[case['id']] = dict(expected=case['benchRole'], observed=role, correct=role==case['benchRole'],
                                    ratingRequested=bool(questions))
    pairs = {}
    for case in cases['triplets']:
        a,b,c = [signature.signature(dict(exerciseType='BODY_WEIGHT', planningProfile=dict(inferred=case[k])),{}, {})
                 for k in ('original','equivalent','foil')]
        pairs[case['id']] = dict(falseVeto=a.incompatible(b),detected=a.incompatible(c),transferred=b.incompatible(c))
    return dict(correct=sum(r['correct'] for r in results.values()),supports=results,
                counts=dict(Counter(k for row in pairs.values() for k,v in row.items() if v)),pairs=pairs)


modules = support_checks, movement_trace, movement_signature
print(json.dumps(dict(before=evaluate(*map(before,modules)),after=evaluate(*modules)),indent=2))
