"""Fast (<1s) offline replay of publication.screen across all 183 blind-audited candidates.

Replays frozen coverage evidence from `previous` (73), `one` (68), and `two` (42)
against their independent blind audit labels so gate, discrepancy, and spatial/cycle
changes can be measured instantly without live LLM calls.
"""
from copy import deepcopy
import json
from pathlib import Path

from exercise_library_generator_pkg import publication

ROOT = Path(__file__).resolve().parents[2]
TWO_PASS = ROOT / 'exercise_libraries' / 'two_pass_20261228'
PREV_DIR = ROOT / 'exercise_libraries' / 'blind_additive_20261228'
REF_PATH = ROOT / 'exercise_libraries' / 'full_cold_20261228' / 'architecture' / 'after' / 'reference.json'


def _read(path: Path):
    return json.loads(path.read_text())


def _usable(row: dict) -> bool:
    return (
        row['verdict'] == 'ok'
        and not row['target']
        and row['novelty']['verdict'] == 'distinct'
    )


def _cohort_inputs(name: str):
    gear = _read(TWO_PASS / 'equipment.json')
    items = {x['id']: x for group in gear.values() for x in group}
    if name == 'previous':
        folder = PREV_DIR
        cov = _read(folder / 'checkpoint.coverage.json')
        audit = _read(TWO_PASS / 'previous_audit.json')
        existing = _read(REF_PATH)['exerciseDefinitions']
        planning = _read(folder / 'planning.json')
    elif name == 'one':
        folder = TWO_PASS / 'one'
        cov = _read(folder / 'library.coverage.json')
        audit = _read(TWO_PASS / 'one_audit.json')
        existing = _read(REF_PATH)['exerciseDefinitions']
        planning = _read(folder / 'planning.json')
    elif name == 'two':
        folder = TWO_PASS / 'two'
        cov = _read(folder / 'checkpoint.coverage.json')
        audit = _read(TWO_PASS / 'two_audit.json')
        existing = _read(TWO_PASS / 'one' / 'library.json')['exerciseDefinitions']
        planning = _read(folder / 'planning.json')
    else:
        raise ValueError(f'Unknown cohort: {name}')

    # Reconstruct the rows that actually reached publication.screen (i.e. those in
    # movementPlans or movementCycles, excluding early planning discards).
    by_id = {r['id']: r for r in planning.get('exerciseDefinitions', [])}
    for item in cov.get('reviewQueue', []):
        defn = item.get('definition')
        if defn and defn.get('id'):
            by_id[defn['id']] = defn
    lib_path = folder / 'library.json'
    if lib_path.exists():
        for r in _read(lib_path)['exerciseDefinitions']:
            by_id[r['id']] = r

    # Early holds (before publication.screen) are rows with a publicationDecision
    # that never entered movementCycles/physicalIdentities.
    reached_ids = set(cov.get('movementCycles', {})) | set(cov.get('spatialReadings', {}))
    rows = [deepcopy(by_id[r['id']]) for r in audit if r['id'] in reached_ids and r['id'] in by_id]
    return name, rows, existing, items, cov, audit


def replay_cohort(name: str):
    _, rows, existing, items, cov, audit = _cohort_inputs(name)
    report = deepcopy(cov)
    # Clear output fields written by publication.screen while keeping frozen evidence.
    early_decisions = {
        k: v for k, v in report.get('publicationDecisions', {}).items()
        if k not in {r['id'] for r in rows}
    }
    early_holds = {
        k: v for k, v in report.get('publicationHolds', {}).items()
        if k not in {r['id'] for r in rows}
    }
    report['publicationDecisions'] = dict(early_decisions)
    report['publicationHolds'] = dict(early_holds)
    report['reviewQueue'] = [
        item for item in report.get('reviewQueue', [])
        if item.get('definition', {}).get('id') in early_decisions
    ]
    report.pop('instructionConcerns', None)
    report.pop('publicationReview', None)
    if 'revisitedSetups' in report and 'rejectionHistory' in report:
        known_hist = set(report['rejectionHistory'])
        report['revisitedSetups'] = {
            k: v for k, v in report['revisitedSetups'].items() if v in known_hist
        }

    # Structured discovery now skips the net-negative movement_cycle stage, so
    # publication.screen runs directly with traces=None against frozen evidence.
    publication.screen(rows, existing, items, report, traces=None)
    decisions = report['publicationDecisions']

    total = len(audit)
    usable_all = sum(_usable(r) for r in audit)
    passed = [r for r in audit if decisions.get(r['id']) == 'PASS']
    held = [r for r in audit if decisions.get(r['id']) != 'PASS']
    usable_pass = sum(_usable(r) for r in passed)
    held_pos = sum(_usable(r) for r in held)
    retention = round(100.0 * len(passed) / total, 1) if total else 0.0
    precision = round(100.0 * usable_pass / len(passed), 1) if passed else 0.0
    recovery = round(100.0 * usable_pass / usable_all, 1) if usable_all else 0.0

    flips = {'gain_usable': [], 'gain_bad': [], 'lose_usable': [], 'lose_bad': []}
    for r in audit:
        was_pass = r['status'] == 'PASS'
        now_pass = decisions.get(r['id']) == 'PASS'
        if was_pass == now_pass:
            continue
        good = _usable(r)
        if now_pass and good:
            flips['gain_usable'].append(r['name'])
        elif now_pass and not good:
            flips['gain_bad'].append(f"{r['name']} ({r['verdict']}/{r['novelty']['verdict']})")
        elif not now_pass and good:
            flips['lose_usable'].append(r['name'])
        else:
            flips['lose_bad'].append(r['name'])

    return dict(
        cohort=name,
        total=total,
        passed=len(passed),
        retention=retention,
        clears50=len(passed) * 2 >= total,
        usable_pass=usable_pass,
        precision=precision,
        held_pos=held_pos,
        recovery=recovery,
        flips=flips,
    )


def main():
    totals = dict(total=0, passed=0, usable_pass=0, usable_all=0, held_pos=0)
    for cohort in ('previous', 'one', 'two'):
        res = replay_cohort(cohort)
        totals['total'] += res['total']
        totals['passed'] += res['passed']
        totals['usable_pass'] += res['usable_pass']
        totals['held_pos'] += res['held_pos']
        totals['usable_all'] += res['usable_pass'] + res['held_pos']
        print(
            f"{cohort:8s} | PASS {res['passed']:2d}/{res['total']} ({res['retention']:4.1f}% {'OK' if res['clears50'] else 'FAIL'}) "
            f"| Usable PASS {res['usable_pass']:2d}/{res['passed']:2d} ({res['precision']:5.1f}%) "
            f"| HeldPos {res['held_pos']:2d} | Rec {res['recovery']:5.1f}%"
        )
        for k, vals in res['flips'].items():
            if vals:
                print(f"   {k}: {vals}")
    p = round(100.0 * totals['usable_pass'] / totals['passed'], 1) if totals['passed'] else 0.0
    r = round(100.0 * totals['usable_pass'] / totals['usable_all'], 1) if totals['usable_all'] else 0.0
    print(
        f"{'TOTAL':8s} | PASS {totals['passed']:2d}/{totals['total']} ({100*totals['passed']/totals['total']:4.1f}%) "
        f"| Usable PASS {totals['usable_pass']:2d}/{totals['passed']:2d} ({p:5.1f}%) "
        f"| HeldPos {totals['held_pos']:2d} | Rec {r:5.1f}%"
    )


if __name__ == '__main__':
    main()
