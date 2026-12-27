"""Generate an isolated fifth sample and replay both validators on identical evidence."""
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import generate
from exercise_library_generator_pkg import physical_model


def vest_guidance(make_call):
    def factory(client, model):
        call = make_call(client, model)

        def invoke(messages):
            content = messages[1]['content'] if len(messages) > 1 else ''
            if ('whose primary equipment is Weight Vest' in content
                    and 'Required JSON candidate schema' in content):
                messages = [dict(message) for message in messages]
                messages[1]['content'] += (
                    '\nUse BODY_WEIGHT and BODY_WEIGHT resistance for rep-based wearable loads. '
                    'Provide a distinct biomechanical estimate of the percentage of body mass actually '
                    'moved based on supports, limb loading and posture for each. Never default every '
                    'movement to 100. Use countdown for holds. Return fewer candidates if needed.')
            return call(messages)

        return invoke
    return factory


def main():
    generate.OUT = HERE / 'new'
    generate.CACHE = Path('/tmp/mwa_physics_new')
    base, previous, gear, items = generate.inputs()
    for folder, count in [(HERE.parents[1] / 'fresh', 83), (HERE.parent / 'unseen', 96)]:
        drafts = generate.read(folder / 'inventory-drafts.json')
        if len(drafts) != count:
            raise ValueError(f'Unexpected draft count in {folder}')
        previous.extend(drafts)
    with patch.object(generate, 'inputs', return_value=(base, previous, gear, items)), \
            patch.object(generate, 'make_call', vest_guidance(generate.make_call)):
        generate.main()

    def offline(messages):
        digest = hashlib.sha256(json.dumps([model, messages], sort_keys=True).encode()).hexdigest()
        return (generate.CACHE / digest).read_text()

    def read(name):
        return generate.read(generate.OUT / (name + '.json'))

    model = read('run')['model']
    source = read('source')
    if any(source[key] != value for key, value in gear.items()):
        raise ValueError('Inventory changed')
    rows = source['exerciseDefinitions']
    prior = generate.mechanics.screen(rows, items, offline, 5)
    if prior != read('mechanics'):
        raise ValueError('Mechanics replay differs')
    after = generate.execution.audit(rows, items, prior, offline, 5)
    if after != read('execution'):
        raise ValueError('Execution replay differs')
    with patch.object(physical_model, 'apply', side_effect=lambda rows, items, results, observations: results):
        before = generate.execution.audit(rows, items, prior, offline, 5)
    if [r['id'] for r in before] != [r['id'] for r in rows]:
        raise ValueError('Baseline changed candidate identities')
    generate.save('before.json', before)
    print('Exact replay verified', len(rows))


if __name__ == '__main__':
    main()
