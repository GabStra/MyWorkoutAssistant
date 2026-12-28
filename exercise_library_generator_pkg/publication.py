"""One-way publication gate. Never rewrite a retained definition or merge histories."""
import json

from workout_generator_pkg.exercise_naming import setup_name_key
from . import movement_identity
from .movement_keys import physical_setup
from .plan_metadata import physical_key, prescription, working_actions
from .movement_contract import _facts


def _identity(row, items, plan):
    """Only complete solver programs or literally identical instructions stand alone."""
    facts = _facts(row)
    setup = physical_setup(row, items)
    if plan.get('source') == 'solver':
        return (setup, 'solver', key) if (key := physical_key(plan)) else None
    cues = tuple(' '.join(facts.get(k, '').casefold().split()) for k in ('setupCue', 'executionCue'))
    if all(cues):
        return setup, cues, facts.get('laterality'), facts.get('bench'), json.dumps(prescription(plan), sort_keys=True)


def _corroborated(row, peer, items, plans, reviews):
    """A suggested link still needs compatible load, contacts and a positive task match."""
    if physical_setup(row, items) != physical_setup(peer, items):
        return False
    left, right = (reviews.get(r['id'], {}) for r in (row, peer))
    for fields, key in (([r.get('contactConstraints', {}) for r in (left, right)], 'supportHands'),
                        ([r.get('physicalModel', {}).get('phase', {}) for r in (left, right)], 'force')):
        first, second = (values.get(key) for values in fields)
        if first != second and not {first, second} & {None, 'unknown'}:
            return False
    a, b = (plans.get(r['id'], {}) for r in (row, peer))
    if a and b:
        dose = prescription(a)
        if not dose or dose != prescription(b):
            return False
        if a.get('source') == b.get('source') == 'solver':
            key = physical_key(a)
            return key is not None and key == physical_key(b)
        for key in ('contact', 'bearing', 'anchor', 'gripHands', 'supportHands'):
            if a['equipment'].get(key) != b['equipment'].get(key):
                return False
        x, y = a['movement'], b['movement']
        if any(x.get(k) != y.get(k) for k in ('position', 'laterality', 'pattern', 'target', 'extension')):
            return False
        # A missing or extra stabilizer does not change the working action.
        def drivers(movement):
            return [pair for pair in working_actions(movement) if pair[1] != 'stabilization']
        return bool(drivers(x)) and drivers(x) == drivers(y)
    x, y = _facts(row), _facts(peer)
    return (row.get('exerciseType') in ('BODY_WEIGHT', 'WEIGHT')
            and all(x.get(k) and x[k] == y.get(k) for k in ('jointAction', 'laterality', 'support', 'patterns')))


def _one_hand_key(row, items, plan, report):
    """Nominate aliases only when one gripping hand is independently supported."""
    hands = plan.get('equipment', {}).get('gripHands')
    spacing = report.get('spatialReadings', {}).get(row['id'], {}).get('spacing')
    if hands != 1 and not (hands is None and spacing == 'single'):
        return None
    kind = items.get(row.get('equipmentId'), {}).get('type')
    label = setup_name_key(row['name'], kind)
    words = (' ' + label + ' ').replace(' single arm ', ' ').replace(' one arm ', ' ')
    mode = (prescription(plan) or {}).get('intent')
    return physical_setup(row, items), words.strip(), row['exerciseType'], mode


def _priority(row, plans, reviews, identities):
    """Prefer direct agreement over inferred or disputed working actions."""
    key = row['id']
    movement = plans.get(key, {}).get('movement', {})
    observed = identities.get(key, {})
    expected = {(j, a) for j, a in working_actions(movement) if a != 'stabilization'}
    actual = {tuple(pair) for pair in observed.get('actions', ())}
    return (bool(reviews.get(key, {}).get('duplicateOf')),
            len(expected - actual), -len(expected & actual), key)


def decisions(rows, existing, items, report, *, pending=None):
    """Return blockers by candidate ID. Ambiguous links stay visible for review."""
    plans = {**report.get('retainedMovementPlans', {}), **report.get('movementPlans', {})}
    reviews = {r['id']: r for name in ('retainedCatalogueReview', 'catalogueReview') for r in report.get(name, ())}
    blocked, uncertain, seen = {}, {}, {}
    kept = {r['id']: r for r in existing}
    matches = movement_identity.links(report)
    identities = report.get('physicalIdentities', {})
    aliases = {}
    for row in sorted(existing, key=lambda r: r['id']):
        if alias := _one_hand_key(row, items, plans.get(row['id'], {}), report):
            aliases[alias] = row
        if key := _identity(row, items, plans.get(row['id'], {})):
            seen[key] = row
    # Assess nominated representatives before their alternatives. Never drop a row
    # for a representative that was rejected or itself dropped as a duplicate.
    for row in sorted(rows, key=lambda r: _priority(r, plans, reviews, identities)):
        k = row['id']
        review = reviews.get(k, {})
        if review.get('status') == 'REJECT':
            blocked[k] = review.get('reasons') or ['Rejected by catalogue review']
            continue
        key = _identity(row, items, plans.get(k, {}))
        peer = seen.get(key)
        alias = _one_hand_key(row, items, plans.get(k, {}), report)
        if alias in aliases:
            uncertain[k] = [aliases[alias]['id']]
        for other in sorted(matches.get(k, ())):
            if peer or other not in kept or physical_setup(row, items) != physical_setup(kept[other], items):
                continue
            if row['exerciseType'] != kept[other]['exerciseType']:
                continue
            left, right = (prescription(plans.get(i, {})) for i in (k, other))
            if left != right:
                if not left or not right:
                    uncertain.setdefault(k, []).append(other)
                continue
            signature = movement_identity.signature(identities[k])
            if (signature and signature == movement_identity.signature(identities[other])
                    and _corroborated(row, kept[other], items, plans, reviews)):
                peer = kept[other]
            else:
                uncertain.setdefault(k, []).append(other)
        link = review.get('duplicateOf')
        if not peer and link:
            if link in kept and _corroborated(row, kept[link], items, plans, reviews):
                peer = kept[link]
            else:
                uncertain[k] = [link]
        if peer:
            blocked[k] = [f"Duplicate of {peer['name']} ({peer['id']})"]
            continue
        if review.get('equivalenceReview'):
            uncertain.setdefault(k, []).extend(review['equivalenceReview'])
        if k in uncertain:
            uncertain[k] = sorted(set(uncertain[k]))
        if pending is not None:
            if review.get('status') == 'REVIEW':
                pending.setdefault(k, []).extend(review.get('reasons') or ['Unresolved catalogue evidence'])
            if k in uncertain:
                pending.setdefault(k, []).append('Unresolved movement identity')
            if k in pending:
                continue  # An unpublished candidate cannot suppress a later representative.
        if key:
            seen[key] = row
        if alias:
            aliases[alias] = row
        kept[k] = row
    report['publicationReview'] = uncertain
    return blocked


def record(report, row, decision, reasons):
    key = row['id']
    report.setdefault('publicationDecisions', {})[key] = decision
    if reasons:
        report.setdefault('publicationHolds', {})[key] = reasons
    if decision == 'REVIEW':
        report.setdefault('reviewQueue', []).append(dict(definition=row, reasons=reasons))


def screen(rows, existing, items, report, traces=None, *, verify=None):
    """Apply the same gates to live rows and frozen receipts, before choosing representatives."""
    from . import movement_cycle
    pending, rejected = {}, {}
    if traces is not None:
        movement_cycle.screen(rows, report, traces, items, verify)
        for row in rows:
            key = row['id']
            outcome = report['movementCycles'].get(key)
            if not outcome:
                pending[key] = ['Missing movement plan']
            elif outcome['conflicts']:
                rejected[key] = outcome['conflicts']
            elif reasons := outcome['missing'] + outcome['review']:
                pending[key] = reasons
    if 'spatialReadings' in report:
        from . import spatial
        for row in rows:
            if row['id'] in report.get('physicalPlans', {}) and row['id'] not in report['spatialReadings']:
                continue
            if not report['spatialReadings'].get(row['id']):
                pending.setdefault(row['id'], []).append('Missing independent spatial reading')
            elif reasons := spatial.review(row, items, report):
                pending.setdefault(row['id'], []).extend(reasons)
    if 'physicalIdentities' in report:
        for row in rows:
            key = row['id']
            if key in report.get('titleRequirements', {}):
                if gaps := movement_identity.requirement_gaps(report['titleRequirements'][key]):
                    pending.setdefault(key, []).extend(gaps)
            evidence = report['physicalIdentities'].get(key, {})
            reasons = movement_identity.discrepancies(row, report['movementPlans'].get(key, {}), evidence)
            proof = report.get('metadataChecks', {}).get(key, {})
            agreed = movement_identity.legacy_targets(row.get('muscleGroups')).intersection(
                evidence.get('confirmedBraces', ()))
            for field, reason in reasons.items():
                # Legacy receipts can only address the property they actually quote.
                check = proof.get(field, {})
                if proof.get('left', '').startswith(field + ':'):
                    check = proof
                if (field == 'primary' and agreed) or check.get('verdict') != 'compatible':
                    pending.setdefault(key, []).append(reason)
    from . import history, instruction_evidence
    history.check(rows, report)
    for row in rows:
        key = row['id']
        concerns = list(report.get('priorConcerns', {}).get(key, ()))
        plan = report.get('movementPlans', {}).get(key)
        movement = (plan or {}).get('movement', {})
        if plan and ('physicalIdentities' in report or movement.get('actions') or movement.get('joint')):
            if issues := instruction_evidence.concerns(row, plan, items, report):
                report.setdefault('instructionConcerns', {})[key] = issues
                concerns.extend(issues)
        if concerns:
            pending.setdefault(key, []).extend(concerns)
    eligible = [r for r in rows if r['id'] not in rejected]
    rejected.update(decisions(eligible, existing, items, report, pending=pending if traces is not None or pending else None))
    for row in rows:
        key = row['id']
        status = 'REJECT' if key in rejected else 'REVIEW' if key in pending else 'PASS'
        reasons = rejected.get(key) or pending.get(key)
        record(report, row, status, list(dict.fromkeys(reasons)) if reasons else None)
    return {**pending, **rejected}
