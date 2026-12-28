"""Fresh synthetic cases. Hide plans, labels and paraphrases from the reader."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from exercise_library_generator_pkg import movement_cycle, movement_trace


FROZEN = 'c34fdd0f98e718228e60626831084ffca5792f0bb4937bd333f6df5aecac438c'


def run(collect):
    fixture = Path(__file__).with_suffix('.json').read_bytes()
    if hashlib.sha256(fixture).hexdigest() != FROZEN:
        raise ValueError('Transfer fixtures changed after labels were frozen')
    cases = json.loads(fixture)
    results, confusion = [], {}
    for arm in (0, 1):
        inputs, truth = [], {}
        for expected, case, kind, intent, contact, grips, supports, anchor, *versions in cases:
            setup, execution = versions[arm]
            key = hashlib.sha256(json.dumps(versions[arm]).encode()).hexdigest()
            cues = dict(setupCue=setup, executionCue=execution)
            inputs.append(dict(id=key, planningProfile=dict(inferred=cues)))
            plan = dict(movement=dict(pattern='isolation', mode='brace' if intent == 'hold' else 'effort'),
                        equipment=dict(contact=contact, gripHands=grips, supportHands=supports, anchor=anchor),
                        prescription=dict(intent=intent))
            truth[key] = (case, expected, kind, plan)
        # Separate requests prevent seeing the other wording in the same context.
        traces = collect(sorted(inputs, key=lambda row: row['id']))
        for key, (case, expected, kind, plan) in truth.items():
            trace = traces.get(key)
            outcome = movement_cycle.check(plan, trace, kind)
            valid = movement_trace._valid_trace(trace)
            status = ('REJECT' if outcome['conflicts'] else 'REVIEW' if outcome['missing'] or outcome['review']
                      else 'PASS')
            confusion.setdefault(expected, Counter())[status if valid else 'INVALID'] += 1
            results.append(dict(id=key, case=case, arm=arm, expected=expected, observed=status,
                                valid=valid, correct=valid and status == expected, trace=trace, evidence=outcome))
    pairs = list(zip(results[:len(cases)], results[len(cases):], strict=True))
    return dict(fixtureSha256=FROZEN, total=len(results), pairs=len(cases), confusion=confusion,
                correct=sum(r['correct'] for r in results), valid=sum(r['valid'] for r in results),
                consistent=sum(a['valid'] and b['valid'] and a['observed'] == b['observed'] for a, b in pairs),
                bothCorrect=sum(a['correct'] and b['correct'] for a, b in pairs), rows=results)
