"""Frozen cue-only transfer pairs, using the production spatial gate."""
import hashlib
import json
from pathlib import Path

from capture_spatial import OUT, BASE, read, g, spatial, build_llm_client, resolve_llm_endpoint


FIXTURES = {'spatial_holdout': 'dc940585b53c63712ae285da8c72d43c438573423178fdf2c04dc22cbaf07652',
            'extraction_transfer': 'eaa5f1cadc8e34122c7ddecc788e180331cfc2d19aa80011b0ef7ecc9ccbd119'}


def run(fixture='spatial_holdout', *, out=OUT, engine=spatial, identities=None):
    raw = Path(__file__).with_name(fixture + '.json').read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == FIXTURES[fixture]
    cases = json.loads(raw)
    items = g._all_equipment_items(read(BASE/'equipment.json'))
    types = {v['type']:k for k,v in items.items()}
    items.update(rings={'capabilities':['GYMNASTIC_RINGS']}, flat_bench={'capabilities':['BENCH','FLAT_BENCH']})
    gear = dict(cable='PLATELOADEDCABLE', dumbbell='DUMBBELL', barbell='BARBELL')
    rows = [dict(id=c['id'], equipmentId=types[gear[c['gear']]] if c['gear'] in gear else None,
                 requiredAccessoryEquipmentIds=[] if c['gear'] in gear else [c['gear']],
                 planningProfile=dict(inferred=dict(setupCue=c['setup'], executionCue=c['execution']))) for c in cases]
    file = out/(fixture + '.results.json')
    if file.exists():
        report = read(file)
        assert report['fixture'] == digest
    else:
        ep = resolve_llm_endpoint()
        assert (ep.base_url, ep.model) == ('https://opencode.ai/zen/go/v1', 'deepseek-v4.1-flash')
        report = dict(fixture=digest, provider=ep.base_url, model=ep.model)
        with build_llm_client() as client:
            from exercise_library_generator_pkg import movement_identity
            report['spatialReadings'] = engine.read(rows, client, 5)
            report['physicalIdentities'] = identities or {k:movement_identity.project(v) for k,v in
                                            movement_identity.collect(rows, client, 5).items()}
            report['spatialChecks'] = engine.verify(engine.disputed(rows, items, report), client, 5)
    results = []
    for row, case in zip(rows, cases, strict=True):
        reasons = engine.review(row, items, report)
        observed = 'flag' if reasons else 'clear' if row['id'] in report['spatialReadings'] else 'unknown'
        results.append(dict(id=row['id'], expected=case['expected'], observed=observed, reasons=reasons))
    report.update(results=results, correct=sum(r['expected']==r['observed'] for r in results))
    file.write_text(json.dumps(report, indent=2))
    print(fixture, report['correct'], flush=True)
    return report


if __name__ == '__main__':
    run()
