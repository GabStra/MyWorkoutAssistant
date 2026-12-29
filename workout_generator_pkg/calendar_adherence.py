"""Date-specific attendance for approved training calendars, independent of load progression."""
from collections import Counter, defaultdict
from datetime import date, timedelta

from workout_history_mcp.loader import WorkoutHistoryStore


class CalendarHistory:
    """Index a selected profile once. A visit belongs to its actual local date."""

    def __init__(self, backup, as_of):
        if not isinstance(backup.get('WorkoutHistories'), list):
            raise ValueError('Calendar tracking requires workout histories for one selected profile')
        self.as_of = as_of.isoformat()
        store = WorkoutHistoryStore(backup)
        self.versions = defaultdict(set)
        self.known = set()
        for workout in store.workouts:
            if workout.get('id'):
                self.known.add(workout['id'])
                if workout.get('globalId'):
                    self.versions[workout['globalId']].add(workout['id'])
        self.by_day = defaultdict(dict)
        # Repeated or conflicting copies of the same visit cannot satisfy multiple slots.
        for visit in store.sessions_by_id().values():
            day, workout_id = visit.get('date'), visit.get('workoutId')
            if not visit.get('id') or not workout_id or not isinstance(day, str) or day > self.as_of:
                continue
            self.known.add(workout_id)
            key = self.by_day[day]
            if visit.get('isDone') is True and visit.get('endReason') == 'COMPLETED':
                key[workout_id] = 'complete'
            elif visit.get('endReason') == 'FINISHED_EARLY' or visit.get('isDone') is False:
                key.setdefault(workout_id, 'partial')
            else:
                key.setdefault(workout_id, 'unknown')

    def index(self, prescription):
        """Use exact IDs first. Permit a version only when its global ID is unambiguous."""
        sessions = (prescription or {}).get('sessions', [])
        ids = Counter(s['id'] for s in sessions)
        groups = Counter(s.get('global_id') for s in sessions)
        result = defaultdict(set)
        for session in sessions:
            key = (session['name'], session.get('week_ordinal'))
            workout_id, group = session['id'], session.get('global_id')
            if workout_id and ids[workout_id] == 1:
                result[key].add(workout_id)
            if group and groups[group] == 1:
                result[key].update(self.versions.get(group, set()).difference(ids))
        return result

    def status(self, day, name, ordinal, index):
        if day > self.as_of:
            return 'upcoming'
        candidates = index.get((name, ordinal)) or index.get((name, None))
        if not candidates or self.known.isdisjoint(candidates):
            return 'unknown'
        statuses = {self.by_day[day].get(workout_id) for workout_id in candidates}
        for status in ('complete', 'partial', 'unknown'):
            if status in statuses:
                return status
        return 'due' if day == self.as_of else 'missed'


def daily_goals(week):
    """External activities never count toward the app session goal."""
    days = defaultdict(list)
    for session in week['sessions']:
        days[session['date']].append(session['status'])
    external = {entry['date'] for entry in week.get('external_sessions', [])}
    first = date.fromisoformat(week['start'])
    for offset in range(7):
        day = (first + timedelta(days=offset)).isoformat()
        statuses = days[day]
        completed = statuses.count('complete')
        if not statuses:
            status = 'external' if day in external else 'unscheduled'
        elif completed == len(statuses):
            status = 'complete'
        elif completed or 'partial' in statuses:
            status = 'partial'
        elif 'unknown' in statuses:
            status = 'unknown'
        else:
            status = statuses[0]
        yield dict(date=day, scheduled=len(statuses), completed=completed, status=status)
