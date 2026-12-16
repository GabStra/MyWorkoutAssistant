"""Rank training opportunities, never prescribe loads or override app progression."""


from collections import defaultdict


def _per_implement(row):
    context = row.get('candidateContext', {})
    kind = context.get('equipment', {}).get('type')
    if context.get('exerciseType') != 'WEIGHT' or context.get('loadMeaning') != 'app_total_external_load':
        return None
    if kind in ('DUMBBELL', 'DUMBBELLS'):
        return 'dumbbell', 2 if kind == 'DUMBBELLS' else 1
    if context.get('equipmentId'):
        return context['equipmentId'], 1
    return None


def exceeds_related_ceiling(source, target):
    """Compare dumbbells per hand, retaining existing checks on other equipment."""
    observed = source['loadHeadroom']['latestSessionHeaviestLoadKg']
    maximum = target['loadHeadroom']['maximumSelectableLoadKg']
    src, dst = _per_implement(source), _per_implement(target)
    if src and dst and src[0] == dst[0] == 'dumbbell':
        observed /= src[1]
        maximum /= dst[1]
    return observed > maximum + .001


def annotate_ceiling_risks(rows, definitions, historical):
    """Flag shared resistance limits, never estimate a target load or capability."""
    from .profile_selection import related_action
    sources = defaultdict(list)
    for row in historical:
        gear = _per_implement(row)
        if not gear:
            continue
        profile = progression_evidence(row, {})
        high = profile['latestKg']
        if high and high > 0 and profile['latestReps']:
            sources[gear[0]].append((row, high / gear[1]))
    for row in rows:
        gear = _per_implement(row)
        maximum = (row.get('loadHeadroom') or {}).get('maximumSelectableLoadKg')
        if not gear or not maximum or maximum <= 0 or row.get('totalSessions'):
            continue
        ceiling = maximum / gear[1]
        target = definitions[row['reference']]
        for source, load in sorted(sources[gear[0]], key=lambda pair: -pair[1]):
            if load < .95 * ceiling or source['reference'] == row['reference']:
                continue
            if not related_action(target, definitions[source['reference']]):
                continue
            row['relatedCeilingRisk'] = dict(sourceReference=source['reference'],
                observedKgPerImplement=load, candidateMaximumKgPerImplement=ceiling,
                daysSinceObservation=source.get('daysSinceLatestSession'), loadTransferSupported=False)
            break


def progression_evidence(row, item):
    """Compare only like configurations. Do not extrapolate strength across variants."""
    headroom = row.get('loadHeadroom') or {}
    performances = [p for source in (row.get('candidateConfigurationHistory') or {}).get('sources', [])
        if source.get('sourceMovementRelation') == 'same_definition'
        for p in source.get('matchingConfigurationPerformances', [])]
    daily = defaultdict(dict)
    for p in performances:
        record = p.get('record', {})
        load, reps = record.get('loadKg'), record.get('actualReps')
        if p.get('date') and isinstance(load, (int, float)) and isinstance(reps, int) and reps > 0:
            daily[p['date']][load] = max(reps, daily[p['date']].get(load, 0))
    dates = sorted(daily)
    trend = None
    if len(dates) >= 2:
        first, last = daily[dates[0]], daily[dates[-1]]
        common = first.keys() & last.keys()
        if common:
            load = max(common)
            trend = last[load] - first[load]
    high = headroom.get('latestSessionHeaviestLoadKg')
    next_load = headroom.get('nextHigherSelectableLoadKg')
    increment = (next_load - high if high is not None and next_load is not None and next_load > high else None)
    count = headroom.get('higherLoadOptionCount')
    age = row.get('daysSinceLatestSession')
    # Compare ratios, not kilograms or the raw number of plates. An old PR
    # or a different configuration cannot establish today's usable runway.
    maximum = headroom.get('maximumSelectableLoadKg')
    latest = daily[dates[-1]].get(high) if dates else None
    low, top = item.get('minReps'), item.get('maxReps')
    in_range = bool(latest and low and top and low <= latest <= top)
    rep_room = top - latest if in_range else None
    margin = step = None
    status, cost = 'unknown', 4
    if latest and high is not None and high > 0 and maximum and maximum > 0:
        margin = (maximum - high) / high
        step = increment / high if increment else None
        capped = margin <= 0 or count == 0 or headroom.get('observedAtCurrentEquipmentMaximum')
        if capped or step is not None:
            # Soft equipment bands, not predictions of future performance.
            scarce = margin < .15 or (count is not None and count <= 2)
            coarse = step is not None and step > .10
            status = 'limited' if capped or scarce or coarse else 'available'
            cost = 5 if capped else (2 if scarce else int(margin < .30)) + (
                2 if coarse else int(step > .05))
            cost += int(age is None or age > 90) + int(len(dates) < 2)
            cost += int(trend is not None and trend < 0)
            if rep_room and (capped or coarse):
                cost -= 1
            if trend is not None and trend > 0 and len(dates) > 1 and not capped:
                cost = max(0, cost - 1)
    # Confidence concerns present relevance, not whether the recorded
    # equipment had headroom. Multiple old sessions are still old evidence.
    completed = {p.get('date') for p in performances if p.get('endReason') == 'COMPLETED'} & set(dates)
    confidence = 'unknown'
    if latest:
        confidence = 'low'
        if age is not None and 0 <= age <= 90 and len(completed) >= 2 and dates[-1] in completed:
            confidence = 'high' if age <= 30 and len(completed) >= 3 else 'moderate'
    risk = row.get('relatedCeilingRisk') if not daily else None
    # Retain unknown status. This is a conservative tie-break, not a measured cap.
    return dict(confidence=confidence, completedDates=len(completed),
        confidenceCost={'high': 0, 'moderate': 1, 'low': 2, 'unknown': 3}[confidence],
        cost=cost + int(bool(risk)), runway=status, relatedCeilingRisk=risk, relativeMargin=margin, relativeIncrement=step,
        latestReps=latest, repsToTop=rep_room, comparableDates=len(dates), daysSinceLatestSession=age,
        observedRepsInRange=in_range if daily else None, sameLoadRepChange=trend,
        higherLoadOptions=count if daily else None, nextIncrementKg=increment,
        latestKg=high, maximumKg=headroom.get('maximumSelectableLoadKg'),
        ceilingObserved=headroom.get('observedAtCurrentEquipmentMaximum'))
