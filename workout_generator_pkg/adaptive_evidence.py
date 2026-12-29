"""Credit prescribed occurrences and compare work against recorded, compatible targets."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from math import ceil


def expected_sessions(prescription, start, through):
    """Count only elapsed scheduled slots, or prorate if no verified weekdays exist."""
    first = date.fromisoformat(start)
    elapsed = (date.fromisoformat(through) - first).days + 1
    weekdays = (prescription.get('approvedSchedule') or {}).get('isoWeekdays', {})
    if weekdays:
        counts = Counter(weekdays.values())
        return sum(counts[(first + timedelta(days=i)).isoweekday()] for i in range(elapsed))
    frequency = prescription.get('frequency')
    if frequency is None:
        frequency = sum(day.get('frequency', 1) for day in prescription['sessions'] if day.get('week_ordinal', 1) == 1)
    return ceil(elapsed * frequency / 7)


def _visits(prescription, store, sessions, start, through):
    """Match versions once. Native sessions follow their prescription, regular visits their date."""
    first = date.fromisoformat(start)
    elapsed = (date.fromisoformat(through) - first).days + 1
    weeks = ceil(elapsed / 7)
    by_id = {day['id']: day for day in prescription['sessions']}
    by_global = defaultdict(list)
    for day in by_id.values():
        if day.get('global_id'):
            by_global[day['global_id']].append(day)
    for workout in store.workouts:
        candidates = by_global.get(workout.get('globalId'), [])
        if len(candidates) == 1:
            by_id.setdefault(workout['id'], candidates[0])

    visits = defaultdict(list)
    matched = False
    for row in sorted(sessions.values(), key=lambda s: (s['date'], s.get('time') or '', s['id'])):
        day = by_id.get(row.get('workoutId'))
        if day is None or not start <= row['date'] <= through:
            continue
        week = day.get('week_ordinal') or (date.fromisoformat(row['date']) - first).days // 7 + 1
        if not 1 <= week <= weeks:
            continue
        matched = True
        slot = visits[week, day['id']]
        # Legacy trend-only queries carry workout IDs without any prescribed frequency.
        limit = day.get('frequency', 1 if day.get('week_ordinal') else None)
        if row.get('endReason') == 'COMPLETED' and (limit is None or len(slot) < limit):
            slot.append(row)
    return visits, matched, elapsed


def _strength_status(exercise, records, native):
    count = exercise['sets']
    targets = exercise.get('rep_targets') or [exercise.get('min_reps')] * count
    if len(native) > 1:
        return 'unknown'
    if native:
        plan = native[0]
        if plan.get('progressionState') in ('DELOAD', 'RETRY', 'FAILED'):
            return 'unknown'
        if plan.get('vsExpected') in ('BELOW', 'MIXED'):
            return 'missed'
        # The app can progress inside an approved range. Respect its actual prescription.
        if plan.get('expectedSets'):
            targets = [item.get('reps') for item in plan['expectedSets']]
    if len(targets) != count or any(type(n) is not int or n <= 0 for n in targets):
        return 'unknown'
    if any(not record.get('actualReps') for record in records):
        return 'unknown'
    return 'met' if all(r['actualReps'] >= n for r, n in zip(records, targets, strict=True)) else 'missed'


def _interval_status(exercise, records):
    # A running result describes the whole occurrence, never one measurement per repeated interval.
    # A timer reaching zero is not proof of covering a distance or reaching a machine calorie goal.
    if exercise.get('target_calories'):
        return 'unknown'
    if exercise.get('distance_meters'):
        if any(record.get('distanceMeters') is None for record in records):
            return 'unknown'
        if sum(r['distanceMeters'] for r in records) < exercise['distance_meters']:
            return 'missed'
    if exercise.get('timed_seconds'):
        if not all(record.get('actualDurationSeconds') for record in records):
            return 'unknown'
        per_set = exercise['timed_seconds'] / exercise['intervals']
        if any(r['actualDurationSeconds'] < per_set for r in records):
            return 'missed'
    return 'met' if exercise.get('timed_seconds') or exercise.get('distance_meters') else 'unknown'


def _status(day, exercise, visit, performances, progressions, snapshots):
    if not performances or len({p['exerciseId'] for p in performances}) != 1:
        return 'unknown'
    occurrence = performances[0]['exerciseId']
    if (visit['workoutId'] == day['id'] and exercise.get('exercise_id')
            and occurrence != exercise['exercise_id']):
        return 'unknown'
    for p in performances:
        snapshot = snapshots.get((visit['id'], p['record']['setHistoryId']), {})
        if (snapshot.get('exerciseDefinitionIdSnapshot') not in (None, exercise['definition_id'])
                or snapshot.get('exerciseTypeSnapshot') not in (None, exercise.get('exercise_type'))):
            return 'unknown'
        if (p['exerciseType'] != exercise.get('exercise_type') or p['equipmentId'] != exercise.get('equipment_id')
                or sorted(p['requiredAccessoryEquipmentIds']) != sorted(exercise.get('accessory_ids') or [])
                or p['repCountingMode'] != exercise.get('rep_counting_mode', 'TOTAL')
                or p['intraSetRestInSeconds'] != exercise.get('intra_set_rest')):
            return 'unknown'
    records = [p['record'] for p in performances]
    count = exercise.get('sets') or exercise.get('intervals')
    if not count or len({r['setHistoryId'] for r in records}) != len(records):
        return 'unknown'
    if len(records) != count:
        # Incomplete histories, changed set counts and aggregated runs cannot prove target attainment.
        return 'unknown'
    if exercise.get('sets'):
        return _strength_status(exercise, records, progressions.get((visit['id'], occurrence), []))
    return _interval_status(exercise, records)


def collect(prescription, store, sessions, history, start, through):
    """Aggregate only selected, normally completed visits. Missing evidence is not a failed dose."""
    visits, matched, elapsed = _visits(prescription, store, sessions, start, through)
    selected = {row['id'] for rows in visits.values() for row in rows}
    snapshots = {(row['workoutHistoryId'], row['id']): row for row in store.set_histories
                 if row.get('workoutHistoryId') in selected and row.get('id')}
    progressions = defaultdict(list)
    for row in store.progressions:
        if row.get('workoutHistoryId') in selected:
            progressions[row['workoutHistoryId'], row.get('exerciseId')].append(row)
    actual = {(group['sessionId'], ref): [p for p in group['performances']
              if (group['sessionId'], p['record']['setHistoryId']) in history.work_set_ids]
              for ref, groups in history.sessions.items() for group in groups if group['sessionId'] in selected}

    weeks, evidence, credited = [], [], {}
    weekdays = (prescription.get('approvedSchedule') or {}).get('isoWeekdays', {})
    first = date.fromisoformat(start)
    for week in range(1, ceil(elapsed / 7) + 1):
        opening = first + timedelta(weeks=week - 1)
        closing = min(opening + timedelta(days=6), date.fromisoformat(through))
        expected = expected_sessions(prescription, opening.isoformat(), closing.isoformat())
        completed = 0
        for day in prescription['sessions']:
            if day.get('week_ordinal', week) != week:
                continue
            assigned = weekdays.get(day.get('name'))
            if assigned and (assigned - opening.isoweekday()) % 7 > (closing - opening).days:
                continue
            rows = visits[week, day['id']]
            credited.update({row['id']: day.get('name') for row in rows})
            completed += len(rows)
            counts = Counter(item.get('definition_id') for item in day.get('exercises', []))
            for item in day.get('exercises', []):
                ref = item.get('definition_id')
                if not ref or counts[ref] != 1:
                    continue
                results = [_status(day, item, row, actual.get((row['id'], ref)), progressions, snapshots)
                           for row in rows]
                status = 'missed' if 'missed' in results else 'unknown'
                if results and len(results) == day.get('frequency', 1) and all(v == 'met' for v in results):
                    status = 'met'
                evidence.append(dict(session=day['name'], exerciseReference=ref, week=week, status=status))
        weeks.append(dict(week=week, expected_sessions=expected, credited_sessions=min(expected, completed)))
    return dict(credited_sessions=sum(row['credited_sessions'] for row in weeks) if matched else None,
                weekly_adherence=weeks, movement_evidence=evidence), credited
