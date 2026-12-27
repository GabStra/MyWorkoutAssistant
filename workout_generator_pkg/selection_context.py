"""Share identical evidence, then focus reviewed weekly choices on the model wire only."""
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
        if len(serialized) < 80:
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
    comparison = state['menuComparison']
    # Preserve the selected movements inline. Intern exact repeated subtrees only,
    # including those on variants that have different implements or load histories.
    detailed = {ref for option in comparison.get('options', ()) for ref in option['definition_ids']}
    detailed.update(comparison.get('cueNeighbors', {}).values())
    for ref, row in candidates.items():
        if ref not in detailed:
            roots.extend((row, key) for key in ('planningProfile', 'reviewedExecution', 'creditsPerWorkingSet',
                         'programmingDemandFacts', 'regionalMuscleFacts') if key in row)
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


def focus_weekly_choice(messages, review, choices):
    """Narrow only the model's view after the complete menu and custom-choice checks are bound."""
    if not review or not choices:
        return messages
    for index, message in enumerate(messages):
        content = message.get('content') or ''
        if message.get('role') != 'system' or not content.startswith('Current planning state'):
            continue
        heading, serialized = content.split('\n', 1)
        state = json.loads(serialized)
        comparison = state.get('menuComparison') or {}
        candidates = state.get('exerciseCandidates') or {}
        encoding = state.get('selectionEncoding') or {}
        policy = state.get('requirements') or {}
        search = comparison.get('search') or {}
        if (not comparison.get('completeCatalog') or search.get('incomplete') is not False
                or not encoding or policy.get('requiredCoverage') or policy.get('notes')
                or policy.get('exerciseSelection') or policy.get('preferenceResolution')
                or state.get('resolvedDecisions') or review['recommended'] != comparison.get('recommendedMenuId')
                or choices != {m['menuId']: m['definition_ids'] for m in comparison['options']}
                or set(state['preparationSelectionOptions']['admissibleDefinitionIds']) != candidates.keys()):
            return messages
        keep = {ref for refs in choices.values() for ref in refs}
        keep.update(comparison.get('cueNeighbors', {}).values())
        if not keep <= candidates.keys():
            return messages
        shared = encoding.pop('sharedFacts')
        retained = {}
        # A compact directory must not hide a recorded ceiling or unsafe historical setup.
        warnings = {}
        for ref, row in candidates.items():
            if ref in keep:
                continue
            history = row.get('trainingEvidence') or {}
            history = shared.get(history.get('sharedFact'), history)
            headroom = history.get('loadHeadroom') or {}
            flags = {key: history[key] for key in ('loadSuitabilityConcerns', 'relatedCeilingRisk')
                     if history.get(key)}
            flags.update({key: headroom[key] for key in ('observedAtCurrentEquipmentMaximum',
                          'latestObservedLoadsNotSelectableNow') if headroom.get(key)})
            if flags:
                warnings[ref] = flags
        if warnings:
            state['directoryLoadWarnings'] = warnings
        state['exerciseCandidates'] = {ref: candidates[ref] for ref in sorted(keep)}

        # Follow actual evidence links, including links inside shared defaults and history.
        # A name in the directory alone never satisfies a factsRef.
        pending = [state]
        while pending:
            item = pending.pop()
            if isinstance(item, list):
                pending.extend(item)
            elif isinstance(item, dict):
                if item.get('allIdsFrom') == 'exerciseCandidates':
                    # The shorthand originally covered the entire catalog in its original order.
                    return messages
                if 'sharedFact' in item:
                    key = item['sharedFact']
                    if key not in shared:
                        return messages
                    if key not in retained:
                        retained[key] = shared[key]
                        pending.append(shared[key])
                if str(item.get('factsRef', '')).startswith('exerciseCandidates.'):
                    ref = item['factsRef'].split('.')[1]
                    if ref not in candidates:
                        return messages
                    if ref not in keep:
                        keep.add(ref)
                        state['exerciseCandidates'][ref] = candidates[ref]
                        pending.append(candidates[ref])
                pending.extend(item.values())
        encoding['sharedFacts'] = retained
        if keep == candidates.keys():
            return messages
        state['candidateDirectory'] = {ref: row.get('name') for ref, row in candidates.items() if ref not in keep}
        if warnings:
            state['directoryLoadWarnings'] = {k: v for k, v in warnings.items() if k not in keep}
        state['candidateRetrieval'].update(
            scope='Full admissible catalog screened. Detailed evidence covers the offered menus, cue neighbors '
                  'and their evidence sources. candidateDirectory lists remaining IDs by name only.',
            instruction='Compare complete menus using verified tradeoffs. Deltas are alternative minus recommended. '
                        'Directory entries convey no clearance, load, or suitability evidence. Custom IDs require '
                        'the same backend checks. Ask about material unknowns. Unresolved setups remain ineligible.')
        comparison['verifiedTradeoffs'] = review['alternatives']
        focused = _encode(state)
        if len(focused) >= len(serialized):
            return messages
        return [*messages[:index], {**message, 'content': heading + '\n' + focused}, *messages[index+1:]]
    return messages
