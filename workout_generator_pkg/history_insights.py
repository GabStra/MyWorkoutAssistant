"""Observed training exposure, distinct from prescription or current load capability."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median


def select_profile(data, profile=None):
    """Normalize one chosen app profile. Never borrow another profile's history."""
    from workout_history_mcp.loader import unpack_planning_export
    data = unpack_planning_export(data)
    if not isinstance(data.get('profiles'), list):
        selected = data.get('ProfileId')
        if profile and (not selected or profile not in (selected, data.get('ProfileName'))):
            raise ValueError('This file does not match the selected profile')
        return data, selected
    profiles = data['profiles']
    if not profile and len(profiles) != 1:
        raise ValueError('Choose a profile name or ID from list_backup_profiles')
    matches = [p for p in profiles if not profile or profile in (p.get('profileId'), p.get('profileName'))]
    if len(matches) != 1 or not matches[0].get('profileId'):
        raise ValueError('Expected exactly one matching profile; select by profile ID')
    chosen = matches[0]
    backup = chosen['backup']
    # Preserve personal settings (e.g. body mass); only catalogs are shared.
    store = dict(backup['WorkoutStore'])
    for key in ('exerciseDefinitions', 'equipments', 'accessoryEquipments', 'workouts', 'workoutPlans'):
        if key in data.get('sharedStore', {}):
            store[key] = data['sharedStore'][key]
    return {**backup, 'WorkoutStore': store}, chosen['profileId']


def _stats(by_session, as_of):
    if not by_session:
        return {'sessions': 0}
    days, weeks = Counter(), Counter()
    for day, count in by_session.values():
        days[day] += count
        weeks[day - timedelta(days=day.weekday())] += count
    latest = max(days)
    def window(length, offset=0):
        selected = [(day, count) for day, count in by_session.values()
                    if offset <= (as_of-day).days < offset+length]
        return dict(sessions=len(selected), days=len({day for day, _ in selected}),
                    workSets=sum(n for _, n in selected))
    return dict(singleSetSessions=sum(n == 1 for _, n in by_session.values()),
                sessions=len(by_session), distinctDays=len(days), activeWeeks=len(weeks),
                first=min(days).isoformat(), latest=latest.isoformat(), daysSinceLatest=(as_of-latest).days,
                workSets=sum(days.values()), medianSetsPerActiveDay=median(days.values()),
                medianSetsPerActiveWeek=median(weeks.values()), last28Days=window(28),
                preceding28Days=window(28, 28), last90Days=window(90))


def training_exposure(store, as_of=None):
    """Count recorded work even where a historical definition can no longer be resolved."""
    as_of = as_of or date.today()
    sessions, excluded = {}, Counter()
    for session in store.completed_sessions():
        if session.get('endReason') != 'COMPLETED':
            excluded['notConfirmedComplete'] += 1
            continue
        try:
            day = date.fromisoformat(session['date'])
        except (ValueError, KeyError, TypeError):
            excluded['missingDate'] += 1
            continue
        if day > as_of:
            excluded['futureDate'] += 1
            continue
        sessions[session['id']] = day
    kinds = {'WeightSetData': 'strength', 'BodyWeightSetData': 'strength',
             'TimedDurationSetData': 'timed', 'EnduranceSetData': 'timed', 'RunningSetData': 'running'}
    counts = defaultdict(Counter)
    seen = set()
    for row in store.set_histories:
        sid = row.get('workoutHistoryId')
        data = row.get('setData') or {}
        kind = kinds.get(data.get('type'))
        if sid not in sessions or not kind or row.get('skipped') or data.get('hasBeenExecuted') is False:
            continue
        if data.get('subCategory') not in (None, 'WorkSet'):
            continue
        if kind == 'strength' and (not isinstance(data.get('actualReps'), (int, float)) or data['actualReps'] <= 0):
            continue
        key = (sid, row.get('id'))
        if row.get('id') and key in seen:
            continue
        seen.add(key)
        counts[kind][sid] += 1
    recorded = set().union(*(set(ids) for ids in counts.values()))
    return dict(asOf=as_of.isoformat(), completedSessions=len(sessions), excludedSessions=dict(excluded),
                completedWithoutCountedWork=len(sessions.keys() - recorded),
                **{kind: _stats({sid: (sessions[sid], n) for sid, n in counts[kind].items()}, as_of)
                   for kind in sorted(set(kinds.values()))})


def movement_patterns(history, name=None, limit=5, as_of=None):
    """Small evidence shortlist, not a transfer rule. Compare only like completed performances."""
    as_of = as_of or date.today()
    rows = []
    for ref, groups in history.sessions.items():
        label = history.definitions[ref].get('name') or ''
        if name and name.casefold() not in label.casefold():
            continue
        dates, matched, recent = set(), defaultdict(dict), set()
        for session in groups:
            if session.get('endReason') != 'COMPLETED':
                continue
            try:
                day = date.fromisoformat(session['date'])
            except (TypeError, ValueError, KeyError):
                continue
            if day > as_of:
                continue
            for p in session['performances']:
                record = p['record']
                if (session['sessionId'], record['setHistoryId']) not in history.work_set_ids:
                    continue
                dates.add(day)
                if (as_of-day).days < 90:
                    recent.add(day)
                load, reps = record.get('loadKg'), record.get('actualReps')
                if (record['setType'] != 'WeightSetData' or not p['equipmentId'] or not load or not reps
                        or p['executionContext']['type'] != 'straightSets'):
                    continue
                key = (p['equipmentId'], tuple(sorted(p['requiredAccessoryEquipmentIds'] or [])), load)
                matched[key][day] = max(reps, matched[key].get(day, 0))
        if not dates:
            continue
        row = dict(name=label, trainingDays=len(dates), latest=max(dates).isoformat(), daysLast90=len(recent))
        series = [v for v in matched.values() if len(v) >= 2]
        if series:
            daily = max(series, key=lambda x: (max(x), len(x)))
            a, b = sorted(daily)[-2:]
            row['sameLoadBestReps'] = [[d.isoformat(), daily[d]] for d in (a, b)]
        rows.append(row)
    rows.sort(key=lambda r: (-r['trainingDays'], r['name']))
    if name:
        return rows[:limit]
    # Include recently active movements even when older logs dominate the sample.
    latest = sorted(rows, key=lambda r: r['latest'], reverse=True)[:min(2, limit)]
    return (latest + [r for r in rows if r not in latest])[:limit]
