"""Blind identity challenges and citation checks for the 400-row replay."""
import hashlib
import json
from pathlib import Path

from capture_identity import OUT, BASE, read, identity, build_llm_client, resolve_llm_endpoint
from exercise_library_generator_pkg import generator as g

FROZEN = '886f17c96210e4f5a4bbd2765519e1780ac78924d1b23fe98c4e226f858bdfeb'


def blind(client, call):
    raw = Path(__file__).with_name('identity_transfer.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == FROZEN
    cases = json.loads(raw)

    def row(cues):
        key = hashlib.sha256(json.dumps(cues).encode()).hexdigest()
        return dict(id=key, planningProfile=dict(inferred=cues))

    pairs = [(row(case['left']), row(case['right'])) for case in cases]
    readings = identity.collect([r for pair in pairs for r in pair], client, 6)
    proofs = identity.compare(pairs, call, 6)
    results = []
    for case, proof in zip(cases, proofs, strict=True):
        a, b = [identity.project(readings[proof[k]]) if proof[k] in readings else {} for k in ('id', 'peer')]
        first = (proof.get('first') or {}).get('verdict')
        verdict = 'different' if first == 'different' else 'unknown'
        if identity.compatible(a, b) and identity.same(proof):
            verdict = 'same'
        results.append(dict(expected='same' if case['same'] else 'different', observed=verdict, proof=proof))
    return dict(fixture=FROZEN, readings=readings, rows=results,
                correct=sum(r['observed'] == r['expected'] for r in results))


def metadata_controls(rows, plans, readings):
    """Single-field mutations at the discrepancy detector, before citation review."""
    from collections import Counter, defaultdict
    from copy import deepcopy
    counts = defaultdict(Counter)
    for row in rows:
        k = row['id']
        evidence = readings.get(k)
        if not evidence or identity.assess(row, plans[k], evidence)[0] != 'PASS':
            continue
        def test(field, bad):
            counts[field]['eligible'] += 1
            if identity.assess(bad, plans[k], evidence)[0] != 'PASS':
                counts[field]['flagged'] += 1

        if row.get('muscleGroups'):
            test('overlapping muscle roles', dict(row, secondaryMuscleGroups=row['muscleGroups'][:1]))
        for field, variants in [('bench', ('flat', 'incline')), ('laterality', ('bilateral','unilateral'))]:
            value = row['planningProfile']['inferred'].get(field)
            if value in variants and evidence.get(field) == value:
                changed = deepcopy(row)
                changed['planningProfile']['inferred'][field] = next(v for v in variants if v != value)
                test(field, changed)
    return counts


def main():
    rows = read(BASE/'broader/library.json')['exerciseDefinitions']
    capture = read(OUT/'identities.json')
    e = resolve_llm_endpoint()
    assert e.model == capture['model'] == 'deepseek-v4.1-flash'
    assert e.base_url == capture['provider'] == 'https://opencode.ai/zen/go/v1'
    assert capture['processed'] == [r['id'] for r in rows]
    evidence = {k: identity.project(r) for k, r in capture['readings'].items()}
    items = g._all_equipment_items(read(BASE/'equipment.json'))
    plans = {k:v for folder in (BASE,BASE/'broader') for k,v in read(folder/'library.coverage.json')['movementPlans'].items()}
    with build_llm_client() as client:
        def call(messages):
            return g.json_call_chat_max_with_loading(client, messages, 'Checking identity', show_loading=False)

        def save(name, fn):
            path = OUT/(name+'.json')
            if not path.exists():
                result = fn()
                path.write_text(json.dumps(result, indent=2)+'\n')
                print(name, len(result), flush=True)
        save('metadata_controls', lambda: metadata_controls(rows, plans, evidence))
        save('blind', lambda: blind(client, call))
        save('metadata', lambda: identity.audit(rows, plans, evidence, call, 8))
        save('pairs', lambda: identity.compare(identity.candidates(rows, [], items, evidence), call, 8))


if __name__ == '__main__':
    main()
