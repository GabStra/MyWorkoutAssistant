"""Carry setup-specific review obligations outside the published library."""
from .discovery import configuration
from .inventory_cache import _digest
from .movement_contract import _facts
from .plan_metadata import working_actions


def _setup(row, items):
    return _digest([configuration(row, items), row['exerciseType']])


def _evidence(row):
    facts = _facts(row)
    return {k: _digest(facts.get(k)) for k in ('setupCue', 'executionCue', 'jointAction')}


def _entry(row, report, reason, instructions=()):
    key = row['id']
    cycle = report.get('movementCycles', {}).get(key, {})
    fields = [k for k in _evidence(row) if reason.startswith(k + ' not confirmed')]
    if reason in instructions:
        fields = ['instructions']
    elif reason.startswith('laterality: observed'):
        fields = ['laterality']
    elif reason in sum((cycle.get(k, []) for k in ('missing', 'review', 'conflicts')), []):
        fields = ['cycle']
    elif reason == 'Unresolved movement identity':
        fields = ['peers']
    elif reason.startswith('Planned moving joints held fixed: '):
        fields = ['actions']
    elif reason == 'No valid independent movement identity':
        fields = ['identity']
    return dict(reason=reason, evidence=_evidence(row), fields=fields,
                peers=report.get('publicationReview', {}).get(key, []) if 'peers' in fields else [])


def _merge(history, setup, entries):
    group = history.setdefault(setup, [])
    for entry in entries:
        if entry not in group:
            group.append(entry)


def remember(rows, items, report):
    history = report.setdefault('rejectionHistory', {})
    for row in rows:
        key = row['id']
        setup = _setup(row, items)
        if report.get('publicationDecisions', {}).get(key) == 'PASS':
            history.pop(setup, None)
        elif reasons := report.get('publicationHolds', {}).get(key):
            previous = report.get('priorConcerns', {}).get(key, [])
            issues = report.get('instructionConcerns', {}).get(key, ())
            _merge(history, setup, [_entry(row, report, r, issues) for r in reasons if r not in previous])


def prepare(rows, existing, items, report, *sources):
    """Import sidecars, including review queues predating structured history."""
    from .incremental import retained_plans
    history = report.setdefault('rejectionHistory', {})
    for source in filter(None, sources):
        if 'rejectionHistory' in source:
            for setup, entries in source['rejectionHistory'].items():
                _merge(history, setup, entries)
        else:
            for hold in source.get('reviewQueue', ()):
                row = hold['definition']
                _merge(history, _setup(row, items), [_entry(row, source, r) for r in hold['reasons']])
    if 'retainedMovementPlans' not in report:
        report['retainedMovementPlans'] = retained_plans(
            existing, sources, physical_out=report.setdefault('physicalPlans', {}))
    historical_peers = {p for entries in history.values() for entry in entries for p in entry['peers']}
    report['retainedPeers'] = sorted(historical_peers.intersection(r['id'] for r in existing))
    report['revisitedSetups'] = {r['id']: setup for r in rows if (setup := _setup(r, items)) in history}


def _resolved(entry, row, report, candidates):
    key = row['id']
    facts = _facts(row)
    current = _evidence(row)
    old = entry['evidence']
    reason = entry['reason']
    identity = report.get('physicalIdentities', {}).get(key) or {}
    plan = report.get('movementPlans', {}).get(key, {})
    # Discrepancies owned by current metadata or independent readings resolve when
    # current verified evidence no longer reports that discrepancy.
    if reason.startswith('Primary and secondary share anatomical roles:'):
        from .movement_identity import role_overlap
        return not role_overlap(row)
    if reason == 'Declared bench support but observed floor support':
        from .movement_identity import discrepancies
        return bool(identity) and 'support' not in discrepancies(row, plan, identity)
    if reason.startswith('Primary muscles described only as stabilizers:'):
        from .movement_identity import discrepancies
        return bool(identity) and 'primary' not in discrepancies(row, plan, identity)
    if reason.startswith(('Planned moving joints held fixed:', 'bench: observed ', 'Observed joint motion and declared planes')):
        from .movement_identity import discrepancies
        return bool(identity) and not (set(discrepancies(row, plan, identity)) & {'actions', 'bench', 'planes'})
    if (reason == 'No valid independent movement trace' or reason.startswith(('Unclosed ', 'No distinct work and return', 'No reset after'))):
        if 'movementCycles' not in report:
            return True
        cycle = report.get('movementCycles', {}).get(key, {})
        return bool(cycle.get('transitions') and not any(cycle.get(k) for k in ('missing', 'review', 'conflicts')))
    if not entry['fields']:
        return False
    field, = entry['fields']
    if field == 'peers':
        from .movement_identity import same
        relevant = set(entry['peers']).intersection(candidates.union(report.get('retainedPeers', ())))
        for pair in report.get('identityChecks', ()):
            if key not in (pair['id'], pair['peer']):
                continue
            peer = pair['peer'] if key == pair['id'] else pair['id']
            if (pair.get('first') or {}).get('verdict') == 'different' or (peer in candidates and same(pair)):
                relevant.discard(peer)
        return bool(entry['peers']) and not relevant
    if field == 'laterality':
        from .movement_identity import discrepancies
        return bool(identity) and 'laterality' not in discrepancies(row, plan, identity)
    if field == 'cycle':
        if 'movementCycles' not in report:
            return True
        cycle = report.get('movementCycles', {}).get(key, {})
        return bool(cycle.get('transitions') and not any(cycle.get(k) for k in ('missing', 'review', 'conflicts')))
    if current == old:
        return False
    if field in current:
        return bool(facts.get(field) and current[field] != old[field]
                    and report.get('cueReviews', {}).get(key, {}).get(field) == 'ok')
    if field == 'instructions':
        return (any(current[k] != old[k] for k in ('setupCue', 'executionCue'))
                and all(report.get('cueReviews', {}).get(key, {}).get(k) == 'ok' for k in ('setupCue', 'executionCue'))
                and bool(report.get('movementCycles', {}).get(key, {}).get('transitions')))
    movement = plan.get('movement', {})
    if field == 'actions':
        joints = set(reason.partition(': ')[2].split(', '))
        observed = {j for j, a in identity.get('actions', ()) if a != 'stabilization'}
        planned = {j for j, a in working_actions(movement) if a != 'stabilization'}
        return bool(observed & planned) and (joints & planned) <= observed
    return field == 'identity' and bool(identity.get('actions'))


def check(rows, report):
    pending = report['priorConcerns'] = {}
    candidates = {r['id'] for r in rows}
    for row in rows:
        key = row['id']
        if setup := report.get('revisitedSetups', {}).get(key):
            entries = report['rejectionHistory'][setup]
            unresolved = [e['reason'] for e in entries if not _resolved(e, row, report, candidates)]
            if unresolved:
                pending[key] = list(dict.fromkeys(unresolved))
