"""Run production execution validation on unchanged rows with cached evidence by default."""
from collections import Counter
import json
from pathlib import Path
import sys
from unittest.mock import patch
from contextlib import nullcontext

from benchmark import decisions, read
from plan_generate import digest, generate
from exercise_library_generator_pkg.execution import audit
from exercise_library_generator_pkg.movement_contract import equipment_checks
from exercise_library_generator_pkg.structured_discovery import assess_phases
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload


def replay(root, previous, *, frozen=False, live=False):
    model = generate.resolve_llm_endpoint().model
    out = root / 'typed'
    out.mkdir(exist_ok=True)
    generate.CACHE = out / 'cache'
    generate.CACHE.mkdir(exist_ok=True, mode=0o700)
    if live:
        call = generate.make_call(generate.build_llm_client(max_retries=2), model)
    library = read(root / 'broader/library.json')
    rows = library['exerciseDefinitions']
    gear = read(root / 'equipment.json')
    items = {x['id']: x for group in gear.values() for x in group}
    offset, results, changes = 0, [], []
    for stage in ('.', 'broader'):
        report = read(root / stage / 'library.coverage.json')
        batch = rows[offset:offset+len(report['execution'])]
        offset += len(batch)
        before = decisions(batch, report['execution'])
        prior = decisions(batch, report['mechanics'])

        def cached(messages):
            key = digest([model, messages])
            for folder in (previous, root):
                path = folder / stage / 'cache' / key
                if path.exists():
                    return path.read_text()
            if (generate.CACHE / key).exists():
                return (generate.CACHE / key).read_text()
            if live:
                return call(messages)
            raise ValueError(f'Uncached {stage} evidence: {messages[0]["content"][:90]} {key}')

        # A changed review status can alter the last contact batch. In the
        # controlled arm, use each row's original observations, never its verdict.
        observations = {v['id']:v.get('reconciliation', {}).get('evidence', {}) for v in before}
        def fixed(rows, *_):
            return {r['id']: observations[r['id']] for r in rows}
        with patch('exercise_library_generator_pkg.reconciliation.collect', fixed) if frozen else nullcontext():
            after = audit(batch, items, prior, cached, max_workers=6, isolated_reviews=stage == '.')
        results.extend(decisions(batch, after))
        for row, old, new in zip(batch, before, after, strict=True):
            if (old['status'],old['reasons']) != (new['status'],new['reasons']):
                changes.append(dict(id=row['id'], name=row['name'], before=old['status'], after=new['status'],
                                    removed=[r for r in old['reasons'] if r not in new['reasons']],
                                    added=[r for r in new['reasons'] if r not in old['reasons']]))
        print(stage, Counter(r['status'] for r in before), Counter(r['status'] for r in after))
    decisions(rows, results)
    print(Counter((c['before'],c['after']) for c in changes))
    if frozen:
        out = out / 'frozen'
        out.mkdir(exist_ok=True)

    def save(name, value):
        (out / f'{name}.json').write_text(json.dumps(value, indent=2)+'\n')

    save('execution', results)
    save('changes', changes)
    if not frozen:
        gate = {r['id']: errors for r in rows if (errors := equipment_checks(r, items))}
        passed = [r for r, v in zip(rows, results, strict=True) if v['status']=='PASS']
        assert all(r['id'] not in gate for r in passed)
        save('hardware', [dict(name=r['name'], id=r['id'], reasons=gate[r['id']]) for r in rows if r['id'] in gate])
        save('execution-passed', dict(library, exerciseDefinitions=passed))
        loaded = _load_exercise_library_payload(str(out/'execution-passed.json'))
        assert [r['id'] for r in loaded['exerciseDefinitions']] == [r['id'] for r in passed]
        save('phases', phase_changes(read(root/'library.coverage.json')))


def phase_changes(report):
    """Replay original first and independent readings without exposing plan names to the reader."""
    changes, counts = [], Counter()
    for scope in report['inventoryScopes']:
        for entry in scope.get('reconstructions', []):
            confirmations = iter(entry.get('confirmations', []))

            def respond(messages):
                payload = json.loads(messages[-1]['content'])
                if 'setups' in payload:
                    return json.dumps(dict.fromkeys(payload['setups'], entry['baseReading']))
                slot, = payload['slots']
                assert slot in ('slot', 'independent')
                return json.dumps({slot: entry['second'] if slot == 'slot' else next(confirmations)['observed']})

            result = assess_phases(respond, {'slot':entry}, {'slot':entry['observed']}, evidence_review=True)['slot']
            before, after = entry['status'], result['status']
            counts[before, after] += 1
            if before != after:
                changes.append(dict(name=entry['description']['name'], before=before, after=after,
                                    originalErrors=entry['errors'], resolvedContact=result.get('resolvedContact')))
    print('Phase attempts', counts)
    return changes


if __name__ == '__main__':
    replay(Path(sys.argv[1]), Path(sys.argv[2]), frozen='--frozen' in sys.argv, live='--live' in sys.argv)
