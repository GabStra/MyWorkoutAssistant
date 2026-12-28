"""Capture only cue geometry, independently of audit labels and movement plans."""
import hashlib
import json
import time

from exercise_library_generator_pkg import spatial
from physical_publication import BASE, read, g
from workout_generator_pkg.llm_config import build_llm_client, resolve_llm_endpoint

OUT = BASE.parent/'spatial_replay_20261228'


def capture(out=OUT, workers=8):
    ep = resolve_llm_endpoint()
    if (ep.base_url, ep.model) != ('https://opencode.ai/zen/go/v1', 'deepseek-v4.1-flash'):
        raise ValueError('Expected DeepSeek V4.1 Flash on OpenCode Go')
    rows = read(BASE/'broader/library.json')['exerciseDefinitions']
    assert rows == read(BASE/'audit-input.json') + read(BASE/'broader/audit-input.json')
    out.mkdir(exist_ok=True, parents=True)
    file = out/'geometry.json'
    config = dict(model=ep.model, provider=ep.base_url, schema=spatial.SCHEMA, prompt=spatial.PROMPT,
                  inputs=hashlib.sha256(json.dumps(rows).encode()).hexdigest())
    data = read(file) if file.exists() else dict(config, readings={}, processed=[], seconds=0)
    assert all(data[k] == v for k,v in config.items())
    with build_llm_client() as client:
        for i in range(len(data['processed']), len(rows), 40):
            group = rows[i:i+40]
            start = time.monotonic()
            data['readings'].update(spatial.read(group, client, workers))
            data['processed'].extend(r['id'] for r in group)
            data['seconds'] += time.monotonic()-start
            tmp = file.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, indent=2))
            tmp.replace(file)
            print(len(data['processed']), len(data['readings']), round(data['seconds']), flush=True)

        items = g._all_equipment_items(read(BASE/'equipment.json'))
        if not (out/'checks.json').exists():
            from exercise_library_generator_pkg.movement_identity import project
            identities = read(BASE.parent/'identity_replay_20261228/identities.json')
            assert identities['inputs'] == data['inputs']
            report = dict(spatialReadings=data['readings'],
                          physicalIdentities={k:project(v) for k,v in identities['readings'].items()})
            checks = spatial.verify(spatial.disputed(rows, items, report), client, workers)
            (out/'checks.json').write_text(json.dumps(dict(prompt=spatial.VERIFY, checks=checks), indent=2))
        if not (out/'blind.json').exists():
            from compare_identity import blind
            result = blind(client, lambda messages: g.json_call_chat_max_with_loading(
                client, messages, 'Checking identity', show_loading=False))
            (out/'blind.json').write_text(json.dumps(result, indent=2))


if __name__ == '__main__':
    capture()
