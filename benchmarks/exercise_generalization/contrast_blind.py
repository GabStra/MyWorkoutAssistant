"""Blind all screened cases, including holds, then join independent judgments by identity."""
from collections import Counter
import sys
from benchmark import read, save
from cue_fresh_score import attach_labels
from plan_generate import cue_folder, cue_inputs, screen_key, screened_records, shuffled_records


def main(join, delta=False, bearing=False, orientation=False, evidence=False, isolated=False, normalized=False, recovery=False, solver=False, targeted=False):
    folder = cue_folder(contrast=True, delta=delta, bearing=bearing, orientation=orientation, evidence=evidence, isolated=isolated, normalized=normalized, recovery=recovery, solver=solver, targeted=targeted)
    live = folder / 'live'
    generation = read(live / 'generation.json')
    gear = cue_inputs(contrast=True, delta=delta, bearing=bearing, orientation=orientation, evidence=evidence, isolated=isolated, normalized=normalized, recovery=recovery, solver=solver, targeted=targeted)[2]
    scopes = generation['inventoryScopes']
    entries = [r for s in scopes for r in s.get('noveltyScreen', [])]

    cases = screened_records(generation, gear)
    kept = screened_records(generation, gear, held=False)
    reconstructed = read(folder / 'blind.json')
    if (Counter(map(screen_key, kept)) != Counter(map(screen_key, reconstructed))
            or len(set(map(screen_key, cases))) != len(cases)):
        raise ValueError('Screen decisions and reconstruction identities disagree')
    shuffled = shuffled_records(cases)
    if not join:
        save(folder / 'screen-blind.json', shuffled)
        return
    if shuffled != read(folder / 'screen-blind.json'):
        raise ValueError('Screened inputs changed')
    labels = attach_labels(shuffled, read(folder / 'screen-answers.json'))
    by_key = {screen_key(r): r for r in labels}
    results = [dict(by_key[screen_key(case)], **{k: entry[k] for k in
                    ('held', 'difference', 'closest', 'physicalReview', 'normalizedMatch', 'recoveryReview') if k in entry})
               for case, entry in zip(cases, entries, strict=True)]
    print(Counter((r['held'], r['novel'], r['verdict']) for r in results))
    save(folder / 'screen-results.json', results)
    save(folder / 'answers.json', [dict(by_key[screen_key(r)], n=r['n']) for r in reconstructed])


if __name__ == '__main__':
    main('--join' in sys.argv, '--delta' in sys.argv, '--bearing' in sys.argv, '--orientation' in sys.argv, '--evidence' in sys.argv, '--isolated' in sys.argv, '--normalized' in sys.argv, '--recovery' in sys.argv, '--solver' in sys.argv, '--families' in sys.argv)
