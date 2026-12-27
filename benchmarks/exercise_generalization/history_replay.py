"""Replay the same selections with historical evidence in alias confirmation."""
import sys
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO

from benchmark import ROOT, OUT, generate, read, save
from plan_generate import replay_space, cue_inputs, digest, discovery_history
from exercise_library_generator_pkg.historical_evidence import collect

INCREMENTAL = ROOT / 'exercise_libraries/incremental_20261226_vbf6j5'
ORIGINAL = INCREMENTAL.parent / 'live_20261226_vZClsg'
ARCHIVE = OUT / 'archive/verified'
DEST = ARCHIVE / 'reconstruction'


def archives():
    paths = [ORIGINAL / 'checkpoint.json']
    for folder in (ORIGINAL, INCREMENTAL):
        paths.extend(sorted((folder / 'cache').glob('*.json')))
    return tuple((str(path.relative_to(ROOT)), read(path)) for path in paths)


def replay(sample, sources, live, *, estimates=None, destination=DEST, resolve_geometry=False):
    folder = OUT / 'recovery/final' / sample
    info = read(folder / 'live/run.json')
    opts = dict(bearing=True, orientation=sample == 'holdout', evidence=sample == 'repeat',
                isolated=sample in ('fresh', 'previous'), normalized=sample in ('latest', 'fresh'),
                recovery=sample == 'fresh')
    base, previous, gear, _ = cue_inputs(**opts)
    history = discovery_history(gear, **opts)
    assert info['inputDigest'] == digest([previous, gear]) and info['historyDigest'] == digest(history)
    original = read(folder / 'live/generation.json')
    model = info['model']
    if live:
        assert generate.resolve_llm_endpoint().model == model
        call = generate.make_call(generate.build_llm_client(max_retries=0), model)
    def invoke(client, messages, *args, **kwargs):
        key = digest([model, messages])
        path = folder / 'cache' / key
        if path.exists():
            return path.read_text()
        if (ARCHIVE / 'cache' / key).exists():
            return (ARCHIVE / 'cache' / key).read_text()
        if live:
            return call(messages)
        return (generate.CACHE / key).read_text()

    report = {}
    with replay_space(), redirect_stdout(StringIO()):
        library = generate.generate_exercise_library(
            None, gear, request=info['request'], base_library=base, inventory_call=invoke,
            reasoner_call=invoke, chat_call=invoke, audit_passes=0, max_workers=1,
            definition_batch_size=2, coverage_report=report, structured_discovery=True,
            discovery_history=history, discovery_references=tuple(previous), discovery_archives=sources,
            legacy_estimates=estimates, resolve_geometry=resolve_geometry)
    retained = {r['id'] for r in base['exerciseDefinitions']}
    drafts = [r for r in library['exerciseDefinitions'] if r['id'] not in retained]
    assert [s.get('noveltyScreen') for s in original['inventoryScopes']] == [
        s.get('noveltyScreen') for s in report['inventoryScopes']]
    def reviews(data):
        return [r for s in data['inventoryScopes'] for r in s.get('aliasReviews', [])]
    before, after = reviews(original), reviews(report)
    assert [(r['description'], r['plan'], r['previous']) for r in before] == [
        (r['description'], r['plan'], r['previous']) for r in after]
    changed = [b['description']['name'] for a, b in zip(before, after) if a['confirmed'] != b['confirmed']]
    result = dict(sample=sample, comparisons=len(after), enriched=sum('historicalEvidence' in r for r in after),
                  changed=changed, disputes=[r['description']['name'] for r in after if r.get('disputed')],
                  sameOutput=(original['physicalPlans'] == report['physicalPlans']
                              and drafts == read(folder / 'live/drafts.json')))
    comparisons = [c for scope in report['inventoryScopes'] for c in scope.get('legacyComparisons', [])]
    if estimates is not None or resolve_geometry:
        baseline = read(DEST / (sample + '.json'))
        assert baseline['reviews'] == after and result['sameOutput']
        field = 'effortGeometry' if resolve_geometry else 'modelEstimate'
        result['withEstimates'] = sum(any(field in a for a in c['attributes'].values()) for c in comparisons)
    save(destination / (sample + '.json'), dict(result=result, reviews=after, comparisons=comparisons))
    print(result, flush=True)
    return result


def write_summary(records, results):
    from exercise_library_generator_pkg.legacy_physics import FIELDS
    supported = sum(any(a['value'] is not None for a in r['attributes'].values()) for r in records.values())
    lines = ['# Legacy physical evidence', '',
             f'{supported} of {len(records)} active definitions have at least one populated attribute. '
             'Confidence describes the source. It is not a probability. Drafts are unverified hints.',
             '', '| Attribute | Explicit | Reviewed inference | Draft | Conflict | Unknown |',
             '|---|---:|---:|---:|---:|---:|']
    for field in FIELDS:
        counts = Counter(r['attributes'][field]['confidence'] for r in records.values())
        lines.append(f"| {field} | {counts['explicit']} | {counts['reviewed_inference']} | "
                     f"{counts['draft']} | {counts['conflict']} | {counts['unknown']} |")
    lines += ['', '## Disputed comparisons', '',
              '| Candidate | Previous | Differences | Missing evidence | Draft hints |',
              '|---|---|---|---|---|']
    for sample in results:
        data = read(DEST / (sample['sample'] + '.json'))
        for review in data['reviews']:
            if not review.get('disputed'):
                continue
            name = review['description']['name']
            comparison, = [c for c in data['comparisons']
                           if c['name'] == name and c['previousId'] == review['previousId']]
            attrs = comparison['attributes']
            missing = [k for k, v in attrs.items() if v['previous'] is None]
            hints = [k + ' ' + str(v['previous']) for k, v in attrs.items() if v['confidence'] == 'draft']
            differences = [f"{k} {attrs[k]['previous']} vs {attrs[k]['proposed']}" for k in comparison['differences']]
            lines.append(f"| {name} | {review['previous']} | {', '.join(differences) or '—'} | "
                         f"{', '.join(missing) or '—'} | {', '.join(hints) or '—'} |")
    lines += ['', 'A missing bench declaration cannot establish posture. A pulley requirement cannot '
              'establish hand travel. Disagreements remain on hold.', '',
              '[Active attributes](active-physics.json) · [Archive sources](active-evidence.json) · '
              '[Replay results](summary.json)']
    (DEST / 'report.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    solver = '--solver' in sys.argv
    destination = DEST / 'blind/solver/patterns' if solver else DEST
    generate.CACHE = (destination if solver else ARCHIVE) / 'cache'
    generate.CACHE.mkdir(parents=True, exist_ok=True)
    sources = archives()
    active = read(INCREMENTAL / 'quality-audit/active.json')
    evidence = collect(active['exerciseDefinitions'], active, sources)
    from exercise_library_generator_pkg.legacy_physics import reconstruct
    DEST.mkdir(exist_ok=True)
    records = reconstruct(active['exerciseDefinitions'], active, evidence, {})
    assert len(records) == len(active['exerciseDefinitions'])
    save(DEST / 'active-physics.json', records)
    save(DEST / 'active-evidence.json', evidence)
    samples = ['latest', 'repeat', 'previous', 'paired', 'holdout', 'fresh']
    results = [replay(s, sources, '--live' in sys.argv, destination=destination, resolve_geometry=solver)
               for s in samples]
    save(destination / 'summary.json', results)
    if not solver:
        write_summary(records, results)
