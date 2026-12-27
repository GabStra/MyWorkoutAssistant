"""Descriptive strength evidence, separate from equipment feasibility and current capacity."""
import json
from collections import defaultdict
from datetime import date, datetime
from statistics import median

# Same decision horizon as the existing progression confidence rule.
RECENT_DAYS = 90


def age_days(value, today):
    try:
        return (today - date.fromisoformat(value)).days
    except (ValueError, TypeError):
        return None


def recent(days):
    return days is not None and 0 <= days <= RECENT_DAYS


def expected_reps_by_occurrence(rows):
    """Count a saved prescription once. Conflicting expectations cannot establish intent."""
    grouped = defaultdict(dict)
    for row in rows:
        key = row.get('workoutHistoryId'), row.get('exerciseId')
        if not all(key):
            continue
        sets = row.get('expectedSets') or []
        grouped[key][json.dumps(sets, sort_keys=True)] = sets
    result = {}
    for key, variants in grouped.items():
        if len(variants) != 1:
            continue
        sets = next(iter(variants.values()))
        if isinstance(sets, list) and sets and all(isinstance(s, dict) and type(s.get('reps')) is int and s['reps'] > 0 for s in sets):
            result[key] = sets[0]['reps']
    return result, dict(rows=sum(1 for r in rows if r.get('workoutHistoryId') and r.get('exerciseId')),
        distinctOccurrences=len(grouped), conflictingExpectations=sum(len(v) > 1 for v in grouped.values()),
        usableFirstRepTargets=len(result))


def strength_recency(sessions, today):
    dates = [s['date'] for group in sessions.values() for s in group
             if s.get('endReason') == 'COMPLETED' and recent_or_past(s.get('date'), today)
             and any(p['record'].get('actualReps') for p in s['performances'])]
    last = max(dates, default=None)
    age = age_days(last, today)
    return dict(lastCompletedStrengthDate=last, daysSinceCompletedStrength=age,
                recentCompletedStrength=recent(age), referenceWindowDays=RECENT_DAYS)


def recent_or_past(value, today):
    days = age_days(value, today)
    return days is not None and days >= 0


def _matched_first(session, trend):
    sets = session['performances']
    if len({p['exerciseId'] for p in sets}) != 1 or any(
            p['executionContext']['type'] != 'straightSets'
            or p.get('repCountingMode') != trend['repCountingMode']
            or p.get('intraSetRestInSeconds') != trend.get('intraSetRestInSeconds') for p in sets):
        return
    try:
        starts = [datetime.fromisoformat(p['startTime']) for p in sets]
        if len(set(starts)) != len(sets) or any(t.date().isoformat() != session.get('date') for t in starts):
            return
        return sets[starts.index(min(starts))]
    except (ValueError, TypeError, KeyError):
        return


def _snapshot(p):
    return p['equipmentContext']['source'] == 'set_snapshot' and not (
        p.get('requiredAccessoryEquipmentIds') and p.get('accessoryContextSource') == 'definition_fallback')


def _matched_reps(session, load, trend):
    if session.get('endReason') != 'COMPLETED' or not _matched_first(session, trend):
        return
    reps = []
    for p in session['performances']:
        record = p['record']
        if (not _snapshot(p) or record.get('loadKg') != load
                or type(record.get('actualReps')) is not int or record['actualReps'] <= 0):
            return
        reps.append(record['actualReps'])
    return reps


def _recent_visits(sessions, load, trend, today):
    """Consecutive comparable visits only. Never bridge a changed dose or an early stop."""
    totals = []
    sets = None
    last_age = -1
    for index, session in enumerate(sessions[:3]):
        age = age_days(session.get('date'), today)
        if not recent(age) or age <= last_age:
            break
        if index + 1 < len(sessions) and session['date'] == sessions[index + 1].get('date'):
            break
        reps = _matched_reps(session, load, trend)
        if not reps or (sets is not None and len(reps) != sets):
            break
        sets, last_age = len(reps), age
        totals.append(sum(reps))
    if totals:
        return dict(loadKg=load, setsPerVisit=sets, totalRepsLatestFirst=totals)


def _repeated_dose(sessions, load, trend, today):
    """Bound optional work by two recent matched weeks, never infer recovery or a growth rate."""
    latest = age_days(sessions[0].get('date'), today)
    if latest is None or not 0 <= latest <= 7:
        return
    weeks = [[], []]
    seen = set()
    for session in sessions:
        age = age_days(session.get('date'), today)
        if age is None or age < latest:
            return
        if age - latest >= 14:
            continue
        reps = _matched_reps(session, load, trend)
        if age in seen or not reps:
            return
        seen.add(age)
        weeks[(age - latest) // 7].append(reps)
    current, previous = weeks
    if not previous or sorted(map(len, current)) != sorted(map(len, previous)):
        return
    totals = [sum(map(sum, week)) for week in weeks]
    if totals[0] >= totals[1]:
        return dict(weeklySets=sum(map(len, current)), peakSessionSets=max(map(len, current)),
                    latestWeekReps=totals[0], previousWeekReps=totals[1], loadKg=load)


def supported_dose(row):
    """Only direct-work allowances use this evidence. Explicit minimums always stand."""
    reference = ((row.get('trainingEvidence') or {}).get('loadHeadroom') or {}).get('strengthReference') or {}
    if reference.get('referenceOnly') is False and not reference.get('recordedStrengthGapDays'):
        return reference.get('repeatedDose') or {}
    return {}


def strength_reference(sessions, headroom, expected, today):
    """Use actual first sets once per date. Never substitute planned reps for observations."""
    latest = sessions[0]
    completed = next((s for s in sessions if s.get('endReason') == 'COMPLETED'
                      and recent_or_past(s.get('date'), today)), None)
    last = completed['date'] if completed else None
    age = age_days(last, today)
    snapshots = all(p['equipmentContext']['source'] == 'set_snapshot' for p in latest['performances'])
    accessory_fallback = any(p.get('requiredAccessoryEquipmentIds')
                             and p.get('accessoryContextSource') == 'definition_fallback'
                             for p in latest['performances'])
    trend = headroom.get('progression') or {}
    load = headroom.get('latestSessionHeaviestLoadKg')
    reference = dict(lastCompletedDate=last, completedAgeDays=age,
        equipmentSource='snapshot' if snapshots else 'includesFallback',
        accessoryDefinitionFallback=accessory_fallback,
        referenceOnly=not (latest is completed and recent(age) and snapshots and not accessory_fallback
            and all(p['executionContext']['type'] == 'straightSets' for p in latest['performances'])
            and not headroom.get('latestObservedLoadsNotSelectableNow')))
    if (not load or trend.get('context') != 'straightSets' or not trend.get('repCountingMode')
            or headroom.get('latestObservedLoadsNotSelectableNow')):
        return reference
    if not reference['referenceOnly'] and (visits := _recent_visits(sessions, load, trend, today)):
        reference['recentVisits'] = visits
    if not reference['referenceOnly'] and (dose := _repeated_dose(sessions, load, trend, today)):
        reference['repeatedDose'] = dose
    by_date = {}
    for s in sessions:
        day = s.get('date')
        if s.get('endReason') != 'COMPLETED' or not recent_or_past(day, today):
            continue
        first = _matched_first(s, trend)
        if not first:
            continue
        rec = first['record']
        if rec.get('loadKg') != load or type(rec.get('actualReps')) is not int or rec['actualReps'] <= 0:
            continue
        # Ambiguous repeated sessions on a date cannot supply independent evidence.
        if day in by_date:
            by_date[day] = None
        else:
            by_date[day] = (rec['actualReps'], _snapshot(first),
                            expected.get((s['sessionId'], first['exerciseId'])))
    observations = [(day, v) for day, v in by_date.items() if v]
    if len(observations) >= 2:
        current = [v[0] for day, v in observations if v[1] and recent(age_days(day, today))]
        match = dict(loadKg=load, dates=len(observations), medianReps=median(v[0] for _, v in observations),
                     datesWithRecordedTarget=sum(v[2] is not None for _, v in observations),
                     recentSnapshotDates=len(current))
        if not reference['referenceOnly'] and len(current) >= 2:
            match['recentMedianReps'] = median(current)
        reference['sameLoadFirstSets'] = match
    return reference


def recorded_strength_gap(exposure):
    strength = (exposure or {}).get('strength') or {}
    age = strength.get('daysSinceLatest')
    return age if type(age) is int and age > RECENT_DAYS and strength.get('latest') else None


def return_to_training(plan, requirements, exposure):
    """Assess the approved strength dose against recorded exposure, never infer detraining."""
    strength = (exposure or {}).get('strength') or {}
    age = recorded_strength_gap(exposure)
    if age is None:
        return None
    work = {item['id']: item['numWorkSets'] for item in plan['exercises']
            if item.get('exerciseType') in ('BODY_WEIGHT', 'WEIGHT')}
    sets = [sum(work.get(ref, 0) for ref in day['exerciseIds']) for day in plan['workouts']]
    total = sum(n * day.get('timesCompletedInAWeek', 1) for n, day in zip(sets, plan['workouts']))
    if not total:
        return None
    effort = requirements.get('workingSetRIR') or {}
    return dict(lastCompletedStrengthDate=strength['latest'], gapDays=age,
                weeklyStrengthSets=total, peakSessionStrengthSets=max(sets),
                historicalMedianActiveWeekSets=strength.get('medianSetsPerActiveWeek'),
                historicalMedianActiveDaySets=strength.get('medianSetsPerActiveDay'),
                initialRIR=effort.get('maximum'), currentTolerance='unverified')


def return_guidance(check):
    if not check:
        return ''
    text = (f"The last completed strength work on record was {check['lastCompletedStrengthDate']} "
            f"({check['gapDays']} days ago). This plan has {check['weeklyStrengthSets']} strength sets "
            f"per week and up to {check['peakSessionStrengthSets']} in one session. ")
    median_week = check.get('historicalMedianActiveWeekSets')
    if median_week is not None:
        text += f"Recorded active weeks had a median of {median_week} sets. "
    text += "Current tolerance is unknown. Use fresh load calibration where available. "
    if check.get('initialRIR') is not None:
        text += f"Start at {check['initialRIR']} RIR within the approved target. "
    return text + 'Check effort and recovery after the first session before progressing.'
