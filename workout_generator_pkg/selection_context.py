"""Lossless request-local sharing for the full-catalog movement choice only."""
import json
from collections import Counter


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _share_repeats(roots):
    """Intern large identical facts once, without nested pointers or cross-field aliases."""
    counts = Counter()

    def visit(field, value, collect):
        if not isinstance(value, (dict, list, str)):
            return value
        serialized = _encode(value)
        if len(serialized) < 120:
            return value
        key = field, serialized
        if collect:
            counts[key] += 1
        elif counts[key] > 1:
            if key not in labels:
                labels[key] = f'F{len(labels)}'
                shared[labels[key]] = value
            return {'sharedFact': labels[key]}
        if isinstance(value, dict):
            return {k: visit(k, v, collect) for k, v in value.items()}
        if isinstance(value, list):
            return [visit(field, v, collect) for v in value]
        return value

    labels, shared = {}, {}
    for parent, key in roots:
        visit(key, parent[key], True)
    for parent, key in roots:
        parent[key] = visit(key, parent[key], False)
    return shared


def compact_selection_context(state):
    """Only mutate the decoded wire copy, after screening and tool preparation."""
    candidates = state.get('exerciseCandidates') or {}
    options = state.get('preparationSelectionOptions') or {}
    if (not (state.get('menuComparison') or {}).get('completeCatalog') or len(candidates) < 20
            or set(options.get('admissibleDefinitionIds') or []) != candidates.keys()
            or 'selectionEncoding' in state or '"sharedFact":' in _encode(state)):
        return

    # A complete mirror of identity pointers conveys no additional facts.
    demand = state.get('exerciseDemandEvidence') or {}
    for field, suffix in [('candidates', ''), ('programmingDemandFacts', '.programmingDemandFacts')]:
        mirror = {r: {'factsRef': 'exerciseCandidates.' + r + suffix} for r in candidates}
        if demand.get(field) == mirror:
            demand[field] = {'eachExerciseId': 'exerciseCandidates.<ID>' + suffix}

    # Keep exact top sets and limits next to their own movement. A related
    # record may point there only for an identical field, including provenance.
    roots = []
    for row in candidates.values():
        history = row.get('trainingEvidence')
        if not isinstance(history, dict):
            continue
        if history.get('status') == 'no_comparable_records' and set(history) <= {
                'status', 'loadHeadroom', 'relatedHistoryStatus'}:
            roots.append((row, 'trainingEvidence'))
            continue
        for related in history.get('relatedMovementHistory') or []:
            if not isinstance(related, dict):
                continue
            ref = related.get('reference')
            source = (candidates.get(ref) or {}).get('trainingEvidence') or {}
            for field in ('latestComparableSession', 'loadHeadroom'):
                if (source.get('status') == 'comparable_records' and isinstance(related.get(field), dict)
                        and _encode(related[field]) == _encode(source.get(field))):
                    related[field] = {'factsRef': f'exerciseCandidates.{ref}.trainingEvidence.{field}'}
        roots.extend((history, key) for key in ('candidateContext', 'relatedHistoryWarning', 'uncertainty',
                     'candidateConfigurationHistory', 'relatedMovementHistory') if key in history)
    for issues in (options.get('unresolvedConfigurations') or {}).values():
        if isinstance(issues, list):
            roots.extend((issue, 'message') for issue in issues if isinstance(issue, dict) and 'message' in issue)
    unavailable = (demand.get('demandDistribution') or {}).get('unavailableGroups') or {}
    for key, group in unavailable.items():
        if group == list(candidates):
            unavailable[key] = {'allIdsFrom': 'exerciseCandidates'}
    shared = _share_repeats(roots)
    defaults = {}
    for field in ('regionalMuscleFacts', 'programmingDemandFacts', 'volumeAuditNote'):
        if not all(field in row for row in candidates.values()):
            continue
        value, count = Counter(_encode(row[field]) for row in candidates.values()).most_common(1)[0]
        if count <= len(candidates) // 2 or len(value) < 30:
            continue
        defaults[field] = json.loads(value)
        for row in candidates.values():
            if _encode(row[field]) == value:
                del row[field]
    state['selectionEncoding'] = {
        'readAs': 'For each exerciseCandidates entry, fill missing fields from candidateDefaults. '
                  'Replace each {"sharedFact":"Fn"} with that exact value from sharedFacts. '
                  'eachExerciseId maps every eligible ID to the indicated factsRef. '
                  'allIdsFrom means every key of the named collection in order. '
                  'Shared facts never imply interchangeable lifts or transferable loads. '
                  'Unresolved configurations remain ineligible.',
        'candidateDefaults': defaults, 'sharedFacts': shared}
