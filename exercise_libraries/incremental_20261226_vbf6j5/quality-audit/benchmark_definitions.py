"""Reproduce the supplemental shadow audit with the same 569 inputs and frozen labels."""
from collections import Counter
from hashlib import sha256
import json
import sys

from benchmark_updated import HERE, OTHER, PROBLEMS, UNCERTAIN, VALID, load
from score_mechanics import cell, index

sys.path.insert(0, str(HERE.parents[2]))
from exercise_library_generator_pkg.definition_review import apply_reviews


def frozen(name, digest):
    raw = (HERE / name).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f'Changed benchmark input {name}')
    return json.loads(raw)


def main():
    source = json.loads((HERE.parent / 'updated.json').read_bytes())
    rows = source['exerciseDefinitions']
    items = index(source['equipments'] + source['accessoryEquipments'])
    before = frozen('execution-revised.json', '5de9ed5181db33401b4b7e75915fec9665b2126b0f1977feeb17346f6f121c47')
    observations = frozen('definition-evidence.json', '65f9adad7de860009822a03ed72cc303400873fd0583236c28d1f066ab72b607')
    prior = frozen('mechanics-new.json', '5fbf0e79946d9f8f2e47d3f4fee36b947d88b4b4cbd9f3f5c33e4bb3bc62fa2a')
    after = apply_reviews(rows, items, before, observations, prior)
    extra = index(frozen('independent-479.json', 'f20173f93e621b3649020ecc763ac875a3bbc26ad719c81ce51b76d9f39c2cd4'))
    labels = {PROBLEMS: 'problem', VALID: 'valid', UNCERTAIN: 'verify'}
    truth = {}
    groups = load()
    assert extra.keys() == {r['id'] for r, _, _ in groups[OTHER]}
    for group, records in groups.items():
        for old, _, prior in records:
            key = old['id']
            truth[key] = extra[key]['verdict'] if group == OTHER else labels[group]
    assert Counter(truth.values()) == dict(problem=44, valid=469, verify=56)
    assert len(index(after)) == len(rows) == 569
    lines = ['# Definition and equipment audit', '',
             'The original execution results stay fixed. New checks use the source cues, movement name, '
             'targets and linked inventory. Only the scorer reads the independent classifications. '
             'REVIEW and REJECT both count as flags. Questions about equipment do not establish a defect.', '',
             '| Independent assessment | Total | Prior flags | Revised flags | Passed |',
             '|---|---:|---:|---:|---:|']
    for label in ('problem', 'valid', 'verify'):
        pairs = [(old, new) for old, new in zip(before, after, strict=True) if truth[old['id']] == label]
        n = len(pairs)
        prev = sum(a['status'] != 'PASS' for a, _ in pairs)
        now = sum(b['status'] != 'PASS' for _, b in pairs)
        lines.append(f'| {label} | {n} | {prev} | {now} | {n-now} |')
    print('\n'.join(lines))
    lines.extend(['', 'This is a retrospective replay. The rules were developed with knowledge of the '
                  'review findings. The live model (DeepSeek V4.1 Flash) classified 132 movement names '
                  'with execution cues and 98 wearable-load records. The remaining inputs use frozen '
                  'profiles. No independent holdout was tested.', '',
                  'The check runs in the optional mechanics audit. It leaves publication unchanged. '
                  'Run `python benchmark_definitions.py` in the project environment to replay the '
                  '[saved readings](definition-evidence.json) and regenerate [all decisions](execution-definitions.json).'])
    for title, match in [
        ('Newly identified problems', lambda t, a, b: t == 'problem' and a and not b),
        ('Missed problems', lambda t, a, b: t == 'problem' and b),
        ('False alarms', lambda t, a, b: t == 'valid' and not b),
        ('Additional verification requests', lambda t, a, b: t == 'verify' and a and not b),
        ('Unresolved cases still passing', lambda t, a, b: t == 'verify' and b),
    ]:
        lines.extend(['', '## ' + title, ''])
        for n, (r, a, b) in enumerate(zip(rows, before, after, strict=True), 1):
            if match(truth[r['id']], a['status'] == 'PASS', b['status'] == 'PASS'):
                reason = ' '.join(b['reasons']) or extra[r['id']]['reason']
                lines.append(f"- #{n} {cell(r['name'])} — {cell(reason)}")
        if not lines[-1]:
            lines.append('None.')
    (HERE / 'benchmark-definitions.md').write_text('\n'.join(lines) + '\n')
    (HERE / 'execution-definitions.json').write_text(json.dumps(after, indent=2) + '\n')


if __name__ == '__main__':
    main()
