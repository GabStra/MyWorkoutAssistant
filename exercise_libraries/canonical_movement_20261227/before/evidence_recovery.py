"""One bounded retry for missing observations. Never infer equipment specifications."""
from concurrent.futures import ThreadPoolExecutor

from . import execution, mechanics
from .evidence_gaps import Gap, reconcile

PREFIX = 'Recover only the requested physical evidence from the original record. Do not repair cues or assume additional hardware.\n'


def _retry(row, items, source, result, call):
    key = row['id']
    gaps = set(result['evidenceGaps'])
    gear = mechanics.equipment_facts(row, items)
    if source.get('profile') and source.get('equipment') != gear:
        raise ValueError('Mismatched recovery equipment')
    data, candidate = result.get('profile'), result.get('proposal')
    checks, contacts = result.get('checks'), result.get('contacts')
    record = result['recovery'] = dict(requested=result['evidenceGaps'])
    if Gap.SOURCE in gaps:
        if not source.get('profile'):
            try:
                profile, = mechanics.classify([mechanics.evidence(row, items)], call)
            except ValueError:
                record['blocked'] = 'Invalid mechanics response.'
                return
            record['mechanics'] = profile
            source, = mechanics.assess([row], items, [profile])
            if source['status'] != 'PASS':
                return
        if not data:
            data = record['profile'] = execution.extract([row], items, call, 1).get(key)
            if not data:
                return
    if Gap.PROPOSAL in gaps:
        candidate = record['proposal'] = execution.propose([row], items, call, 1).get(key)
        if not candidate or candidate.get('unresolved'):
            return
        checks = record['checks'] = execution.check([row], items, {key: candidate}, call, 1).get(key)
    if gaps.intersection({Gap.SEAT, Gap.WEARABLE, Gap.STATIONARY}):
        field = 'clearance' if Gap.SEAT in gaps else 'height'
        question = mechanics.QUESTIONS.get(gear['coupling'], {}).get(field)
        if not question or not data or not contacts or not source.get('profile'):
            return
        questions = {field: question}
        try:
            readings = record['observations'] = [
                mechanics._observe([(row, gear, questions)], items, call, reverse)[0] for reverse in (False, True)]
        except ValueError:
            record['blocked'] = 'Invalid observation response.'
            return
        expected = 'clear' if field == 'clearance' else 'changes'
        if readings != [{field: expected}] * 2:
            record['blocked'] = 'The observations do not agree on positive evidence.'
            return
        source, = mechanics.refine_results([row], items, [source], {key: readings[0]})
        if field == 'height':
            phase = (result.get('physicalModel') or {}).get('phase') or {}
            lever = (result.get('definitionEvidence') or {}).get('lever') or {}
            if (lever.get('torso') != 'moving'
                    or phase.get('torso') != 'free' or data['translation'] != 'vertical'):
                record['blocked'] = 'Torso motion lacks corroboration across the phase and load profile.'
                return
            # Height alone cannot establish the load path or change a contact.
            if source['profile']['torso'] != 'rises':
                return
    if (not contacts or contacts.get('identity') != 'matches' or not execution._review(checks)
            or not checks['compatible'] or not data or not source.get('profile')):
        return
    if gear['coupling'] == 'torso_mount' and data['location'] not in ('chest', 'torso', 'back', 'shoulders'):
        record['blocked'] = 'The recovered load location does not establish torso mounting.'
        return
    errors = execution.validate_execution(row, gear, source, data, candidate, checks,
                                          result.get('geometry'), contacts, result.get('stance'))
    # Reuse the same contact reconciliation when a newly available profile
    # enables a constraint that the original incomplete pass could not check.
    checked = dict(result, status='REVIEW', profile=data, reasons=errors)
    reconcile(checked)
    record['remaining'] = checked['reasons']
    if checked['reasons']:
        return
    if result.get('consistency'):
        record['blocked'] = 'A recovered profile cannot settle the disputed description.'
        return
    result.update(status='PASS', reasons=[], evidenceGaps=[], findings=[])
    result.setdefault('resolvedEvidence', {}).update(
        {reason: 'Recovered observations passed execution validation.' for reason in gaps})


def recover(rows, items, sources, results, call, workers):
    def targeted(messages):
        system, *rest = messages
        return call([dict(system, content=PREFIX + system['content']), *rest])

    def review(pair):
        row, source = pair
        result = results[row['id']]
        if result['status'] != 'REVIEW' or result.get('findings') or source['status'] == 'REJECT':
            return
        supported = {Gap.SOURCE, Gap.PROPOSAL, Gap.SEAT, Gap.WEARABLE, Gap.STATIONARY}
        gaps = set(result.get('evidenceGaps', ()))
        if not gaps or gaps != set(result['reasons']) or not gaps <= supported:
            return
        _retry(row, items, source, result, targeted)

    pairs = list(zip(rows, sources, strict=True))
    if any(row['id'] != source['id'] for row, source in pairs):
        raise ValueError('Mismatched recovery source')
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(review, pairs))
