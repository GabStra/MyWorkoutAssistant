"""Explicit live capture using the same structured reader and configured workout client."""
import hashlib
import json
import time

from exercise_library_generator_pkg import generator, movement_cycle, movement_trace as mt
from workout_generator_pkg.llm_config import build_llm_client, resolve_llm_endpoint
from physical_publication import BASE, OUT, read
from physical_transfer import run


def capture(out=OUT):
    def save(name, value):
        (out/name).write_text(json.dumps(value, indent=2) + "\n")

    endpoint = resolve_llm_endpoint()
    if (endpoint.base_url, endpoint.model) != ('https://opencode.ai/zen/go/v1', 'deepseek-v4.1-flash'):
        raise ValueError('This benchmark requires DeepSeek V4.1 Flash on OpenCode Go')
    rows = read(BASE/'broader/library.json')['exerciseDefinitions']
    assert rows == read(BASE/'audit-input.json') + read(BASE/'broader/audit-input.json')
    out.mkdir(exist_ok=True)
    file = out / 'verified_traces.json'
    with build_llm_client() as client:
        reader = mt.TraceReader(client)
        config = dict(model=endpoint.model, provider=endpoint.base_url, schema=reader.schema, exclusiveSchema=reader.exclusive,
                      prompt=mt._READ + mt._RETRY, inputs=hashlib.sha256(json.dumps(rows).encode()).hexdigest())
        receipt = read(file) if file.exists() else dict(config, traces={}, processed=[], seconds=0)
        if any(receipt[k] != v for k, v in config.items()):
            raise ValueError('Existing capture used different inputs or schema')
        pending = [row for row in rows if row['id'] not in receipt['processed']]
        for i in range(0, len(pending), 40):
            group = pending[i:i+40]
            start = time.monotonic()
            receipt['traces'].update(mt.collect(group, reader, 8))
            receipt['processed'].extend(r['id'] for r in group)
            receipt['seconds'] += time.monotonic() - start
            tmp = file.with_suffix('.tmp')
            tmp.write_text(json.dumps(receipt, ensure_ascii=False))
            tmp.replace(file)
            print(len(receipt['processed']), len(receipt['traces']), round(receipt['seconds']), flush=True)

        if 'checks' not in receipt:
            start = time.monotonic()
            items = generator._all_equipment_items(read(BASE/'equipment.json'))
            plans = {k: v for folder in (BASE, BASE/'broader')
                     for k, v in read(folder/'library.coverage.json')['movementPlans'].items()}
            report = dict(movementPlans=plans)

            def verify(disputed):
                receipt['verificationIds'] = [r['id'] for r in disputed]
                return mt.collect(disputed, reader, 7, prompt=mt._VERIFY)

            movement_cycle.screen(rows, report, receipt['traces'], items, verify)
            receipt.update(checks=report.get('cycleVerification', {}), extraSeconds=time.monotonic()-start)
            save(file.name, receipt)
        if not (out/'transfer_final.json').exists():
            result = run(lambda group: mt.collect(group, reader, 6))
            save('transfer_final.json', dict(result, model=endpoint.model, provider=endpoint.base_url))


if __name__ == '__main__':
    capture()
