"""Elapsed-time estimates and recovery proxies for straight-set proposal comparisons."""
from collections import Counter, defaultdict
from datetime import datetime
from statistics import median

from .muscle_roles import REGIONAL_MUSCLE_PARENT
from .profile_selection import signals
from .progression_runway import progression_evidence
from .weekly_refinement import session_recovery_seconds, movement_multiplier


SETUP_SECONDS = 20


def recorded_intervals(records):
    """Match ramp sequence to first working set; don't count calibration as training."""
    intervals, ramps, starts = {}, {}, {}
    for row in records:
        data = row.get('setData') or {}
        if (row.get('skipped') or data.get('hasBeenExecuted') is False
                or data.get('type') not in ('WeightSetData', 'BodyWeightSetData')):
            continue
        try:
            start, end = (datetime.fromisoformat(row[k]) for k in ('startTime', 'endTime'))
            seconds = (end - start).total_seconds()
        except (ValueError, KeyError, TypeError):
            continue
        if seconds <= 0:
            continue
        key = row.get('workoutHistoryId'), row.get('exerciseId')
        if data.get('subCategory') == 'WarmupSet':
            ramps.setdefault(key, []).append(start)
        elif data.get('subCategory') in ('WorkSet', None) and row.get('id'):
            starts.setdefault(key, []).append((start, row['id']))
            if 3 <= seconds <= 240:
                intervals[row['id']] = seconds
    warmups = {}
    for key in ramps.keys() & starts.keys():
        try:
            first, identifier = min(starts[key])
            span = (first - min(ramps[key])).total_seconds()
        except TypeError:
            continue
        if 0 < span <= 600:
            warmups[identifier] = span
    return intervals, warmups


def timing_samples(row, records):
    intervals, warmups = records
    per_session, ramps = [], []
    for session in row.get('sessions', []):
        if session.get('endReason') != 'COMPLETED':
            continue
        samples = []
        for p in session.get('performances', []):
            if p.get('executionContext', {}).get('type') != 'straightSets' or movement_multiplier(p) != 1:
                continue
            record = p['record']
            key = record.get('setHistoryId')
            if key in intervals and record.get('actualReps'):
                samples.append((intervals[key], record['actualReps']))
            if key in warmups:
                ramps.append(warmups[key])
        if samples:
            per_session.append((median(s for s, _ in samples), median(r for _, r in samples)))
    result = dict(recordedSessions=len(per_session), rampSamples=len(ramps))
    if len(per_session) >= 3:
        result.update(secondsPerSet=median(s for s, _ in per_session), reps=median(r for _, r in per_session))
    if len(ramps) >= 3:
        result['rampSeconds'] = round(median(ramps))
    return result


def time_terms(item, row):
    """Low/high rep scenarios; estimate logged set windows, not physiological tempo."""
    timing = row.get('timingEvidence', {})
    sides = movement_multiplier(item)
    def seconds(reps):
        if timing.get('secondsPerSet') and sides == 1:
            return max(1, round(timing['secondsPerSet'] + (reps - timing['reps']) * 3))
        return sides * reps * 3 + (20 if item.get('intraSetRestInSeconds') is not None else 10)
    return (seconds(item['minReps']), seconds(item['maxReps']),
            timing.get('rampSeconds', 120) if item.get('generateWarmUpSets') else 0)


def equipment_key(d):
    return d.get('equipmentId'), tuple(sorted(d.get('requiredAccessoryEquipmentIds') or []))


def elapsed(day, definitions, evidence, policy):
    if any(not x.get('minReps') or not x.get('maxReps') or x.get('superset') is not None
           or x.get('repDurationSeconds') or x.get('targetSetPrescriptions') or x.get('durationSeconds')
           for x in day['exercises']):
        return None
    recovery = session_recovery_seconds(day)
    if recovery is None:
        return None
    low = high = ramps = measured = switches = measured_ramps = 0
    last = None
    for x in day['exercises']:
        ref, count = x['definition_id'], x['numWorkSets']
        row = evidence.get(ref, {})
        a, b, ramp = time_terms(x, row)
        low += a * count
        high += b * count
        ramps += ramp
        samples = row.get('timingEvidence', {})
        if samples.get('secondsPerSet') and movement_multiplier(x) == 1:
            measured += count
        measured_ramps += int(bool(ramp and samples.get('rampSeconds')))
        key = equipment_key(definitions[ref])
        switches += int(last is not None and last != key)
        last = key
    # Extra overhead allowance, not a claim that setup never overlaps rest.
    setup = switches * SETUP_SECONDS
    warm = policy.get('generalWarmupSeconds') or 0
    fixed = recovery + warm + ramps + setup
    return dict(lowSeconds=low + fixed, highSeconds=high + fixed, recoverySeconds=recovery,
                warmupSeconds=warm, rampSeconds=ramps, setupSeconds=setup,
                measuredSetWindows=measured, measuredRamps=measured_ramps)


def tissue_weights(definition):
    """Quarter units. Stabilizers never grant direct weekly muscle credit."""
    muscles = definition.get('trainingMuscles') or {}
    from .week_quality import demands
    def parents(keys):
        return {REGIONAL_MUSCLE_PARENT.get(k, k) for k in keys}
    exposure = dict.fromkeys(parents(signals(definition)), 1)
    exposure.update(dict.fromkeys(parents(demands(definition)) | parents(muscles.get('secondary', [])), 2))
    exposure.update(dict.fromkeys(parents(muscles.get('primary', [])), 4))
    return exposure


def recovery_edges(days):
    calendar = [(d['trainingDays'][0], i) for i, d in enumerate(days) if len(d.get('trainingDays') or []) == 1]
    if len(calendar) != len(days) or len(calendar) < 2:
        return []
    calendar.sort()
    return [(i, j, (b-a) % 7) for (a, i), (b, j) in zip(calendar, calendar[1:] + calendar[:1])]


def priority_load(definition, row, item):
    from .week_quality import demands
    profile = progression_evidence(row, item)
    return int(definition.get('exerciseCategory') == 'HEAVY_COMPOUND') + int(
        bool(demands(definition)) and profile['confidence'] in ('unknown', 'low'))


def sequence_cost(profiles):
    adjacent = sum(sum((a['exposure'] & b['exposure']).values()) for a, b in zip(profiles, profiles[1:]))
    late = sum(i * p['delayWeight'] for i, p in enumerate(profiles))
    return adjacent, late


def assess(days, definitions, history, policy):
    evidence = {r['reference']: r for r in history}
    exposures, timing, late, adjacent = [], [], 0, 0
    confidence = Counter()
    for day in days:
        total, sequence = Counter(), []
        timing.append(elapsed(day, definitions, evidence, policy))
        for item in day['exercises']:
            ref = item['definition_id']
            confidence[progression_evidence(evidence.get(ref, {}), item)['confidence']] += item['numWorkSets']
            weights = Counter(tissue_weights(definitions[ref]))
            sequence.append(dict(exposure=weights, delayWeight=priority_load(definitions[ref], evidence.get(ref, {}), item)))
            total.update({key: value * item['numWorkSets'] for key, value in weights.items()})
        local, delay = sequence_cost(sequence)
        adjacent += local
        late += delay
        exposures.append(total)
    links = []
    for i, j, gap in recovery_edges(days):
        shared = exposures[i] & exposures[j]
        links.append(dict(source=i, target=j, daysApart=gap, overlap=dict(shared),
                         pressure=sum(shared.values()) * max(0, 4-gap)))
    from .block_policy import outside_load
    external = outside_load(days, exposures)
    pressure = sum(link['pressure'] for link in external)
    return dict(externalLinks=external, externalPressure=pressure, timing=timing, confidenceSets=dict(confidence), exposures=[dict(t) for t in exposures], recoveryLinks=links,
                carryover=pressure + sum(edge['pressure'] for edge in links), adjacent=adjacent, late=late,
                peak=max((max(t.values(), default=0) for t in exposures), default=0))


def fits_time(before, after):
    return len(before) == len(after) and all(a and b and all(b[k] <= a[k] for k in ('lowSeconds', 'highSeconds'))
        for a, b in zip(before, after))
