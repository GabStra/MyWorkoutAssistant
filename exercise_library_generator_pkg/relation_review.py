"""One independent reading per description. An invalid extraction is never a clean bill of health."""
from concurrent.futures import ThreadPoolExecutor

from .structured_relations import PROMPT, parse


def describe(facts):
    return ' '.join(facts[k] for k in ('setupCue', 'executionCue', 'jointAction') if facts.get(k))


def collect(texts, call, workers, *, rejected=None):
    def one(text):
        messages = [dict(role='system', content=PROMPT), dict(role='user', content=text)]
        for attempt in range(2):
            raw = call(messages)
            if not isinstance(raw, str):
                return None
            try:
                discarded = []
                reading = parse(raw, rejected=discarded)
                if discarded and not reading:
                    # Use strict validation for the repair message.
                    parse(raw)
                if discarded and rejected is not None:
                    rejected[text] = discarded
                return reading
            except ValueError as exc:
                if attempt:
                    return None
                messages.extend([dict(role='assistant', content=raw),
                                 dict(role='user', content=f'{exc}. Correct the schema using allowed values only. '
                                      'Omit unsupported facts. Return the complete JSON object.')])

    unique = dict.fromkeys(t for t in texts if t)
    with ThreadPoolExecutor(workers) as pool:
        return dict(zip(unique, pool.map(one, unique), strict=True))


def audit(rows, call, workers=1, catalogue=()):
    """Return a separate report. No inferred fact can remove an existing finding."""
    from dataclasses import asdict
    from .movement_contract import _facts
    from .structured_relations import conflicts, differences

    texts = {r['id']: describe(_facts(r)) for r in rows}
    if len(texts) != len(rows):
        raise ValueError('Repeated exercise id in relation audit')
    rejected = {}
    readings = collect(texts.values(), call, workers, rejected=rejected)
    facts = {key: readings.get(text) for key, text in texts.items()}
    duplicates = {r['id']: r['duplicateOf'] for r in catalogue if r.get('duplicateOf')}
    report = []
    for key, reading in facts.items():
        reasons = conflicts(reading) if reading else []
        record = dict(id=key, facts=[asdict(f) for f in reading or ()], conflicts=reasons,
                      status='UNRESOLVED' if not reading else 'REVIEW' if reasons else 'NO_CONFLICT_FOUND')
        if texts[key] in rejected:
            record['rejectedFactIndices'] = rejected[texts[key]]
            if not reasons:
                record['status'] = 'PARTIAL'
        if key in duplicates:
            peer = facts.get(duplicates[key])
            record['duplicateOf'] = duplicates[key]
            record['differences'] = differences(reading, peer) if reading and peer else None
        report.append(record)
    return report
