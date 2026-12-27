"""Measure reference agreement separately from coverage of missing attributes."""
from collections import Counter
from history_replay import DEST, INCREMENTAL, archives, generate, ARCHIVE, read, save, replay
from legacy_estimates_run import FOLDER
from exercise_library_generator_pkg.legacy_estimates import FIELDS, agreement, attach
from exercise_library_generator_pkg.legacy_physics import reconstruct


def score():
    library = read(INCREMENTAL / 'quality-audit/active.json')
    rows = library['exerciseDefinitions']
    records = reconstruct(rows, library, read(DEST / 'active-evidence.json'), {})
    estimates = read(FOLDER / 'estimates.json')
    assert set(records) == set(estimates['records'])
    attach(rows, library, records, estimates)
    assert all('estimates' in r for r in records.values())
    save(FOLDER / 'attributes.json', records)
    metrics = {}
    single = Counter()
    for field in FIELDS:
        counts = Counter()
        for key, record in records.items():
            reference = record['attributes'][field]
            if reference['confidence'] == 'reviewed_inference':
                readings = estimates['records'][key]['readings']
                for role, reading in readings.items():
                    value = reading['values'].get(field)
                    if value is not None and value != 'other':
                        single[role] += 1
                        single[role + '_matched'] += int(value == reference['value'])
                status, value = agreement(readings, field)
                counts['references'] += 1
                counts['compared'] += int(status == 'agreed')
                counts['matched'] += int(value == reference['value'])
            if field in record['estimates']:
                counts[record['estimates'][field]['status']] += 1
        metrics[field] = counts
    save(FOLDER / 'metrics.json', metrics)
    def has_hint(record):
        return any(h['status'] == 'agreed' for h in record['estimates'].values())
    eligible = [r for r in records.values() if not any(a['value'] is not None for a in r['attributes'].values())]
    lines = ['# Blind legacy reconstruction', '',
             f"Two separately prompted passes of {estimates['model']} reviewed {len(records)} descriptions. "
             "Each saw only the title, implement type and required accessory names. Neither saw the other's "
             "answers, the reviewed fields or any candidate comparisons.", '',
             f"{sum(map(has_hint, records.values()))} definitions have at least one new hypothesis, including "
             f"{sum(map(has_hint, eligible))} of {len(eligible)} with no previously populated attributes.",
             '', '| Attribute | New hypotheses | Disagreed | Abstained | Invalid | Multiple | Reference matches | Compared | Available references |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for field, counts in metrics.items():
        lines.append('| ' + field + ' | ' + ' | '.join(str(counts[k]) for k in (
            'agreed', 'disagreed', 'abstained', 'invalid', 'multiple', 'matched', 'compared', 'references')) + ' |')
    lines += ['', f"Setup alone matched {single['setup_matched']} of {single['setup']} attempted references. "
              f"Audit alone matched {single['audit_matched']} of {single['audit']}. "
              f"Consensus matched {sum(c['matched'] for c in metrics.values())} of "
              f"{sum(c['compared'] for c in metrics.values())} across "
              f"{sum(c['references'] for c in metrics.values())} available references.", '',
              'The first five columns describe missing applicable fields. The last three compare consensus '
              'to withheld reviewed inferences. Explicit title fields and draft hints are excluded from that check. '
              'References are model-assisted and can be wrong. Both passes use the same model. '
              'An agreement supplies an advisory estimate only.', '',
              '[Attributes](attributes.json) · [Readings](estimates.json) · [Replay](summary.json)']
    (FOLDER / 'report.md').write_text('\n'.join(lines) + '\n')
    return estimates


if __name__ == '__main__':
    estimates = score()
    generate.CACHE = ARCHIVE / 'cache'
    sources = archives()
    results = [replay(r['sample'], sources, False, estimates=estimates, destination=FOLDER)
               for r in read(DEST / 'summary.json')]
    save(FOLDER / 'summary.json', results)
