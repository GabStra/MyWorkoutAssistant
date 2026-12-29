"""Bind the approved recurring calendar to named workouts and their exported descriptions."""

from calendar import day_name


def resolve_schedule(requirements, workouts=None):
    from .concurrent_schedule import arrange

    policy = requirements['concurrentSchedule']
    names = {row['session'] for row in policy['sessions']}
    if any(name != name.strip() for name in names):
        raise ValueError('Remove leading or trailing spaces from calendar session names.')
    if requirements.get('sessionsPerWeek') not in (None, len(names)):
        raise ValueError('Provide one named calendar entry per generated session per week.')
    referenced = {row['session'] for row in requirements.get('auditTargets', {}).get('trainingRotation', [])}
    referenced.update(change['session'] for week in requirements.get('weeklyProgression', [])
                      for change in week.get('changes', []))
    referenced.update(row['session'] for row in requirements.get('adaptiveBase', []))
    if referenced - names:
        raise ValueError('Calendar is missing sessions from rotation or progression: ' + ', '.join(sorted(referenced - names)))
    fixed = {}
    if workouts is not None:
        if len(workouts) != len(names) or {day['name'] for day in workouts} != names:
            raise ValueError('Use each approved session name exactly once: ' + ', '.join(sorted(names)))
        for day in workouts:
            if day.get('timesCompletedInAWeek', 1) != 1:
                raise ValueError('Name repeated sessions separately so each can have its own weekday.')
            if 'trainingDays' in day:
                if len(day['trainingDays']) != 1:
                    raise ValueError(f"{day['name']} needs exactly one weekday.")
                fixed[day['name']] = day['trainingDays'][0]
    return arrange(policy, fixed=fixed, approved_days=requirements.get('trainingDays'),
                   spacing=requirements.get('minimumRestDaysBetweenSessions'))


def calendar_receipt(requirements, workouts=None):
    result = resolve_schedule(requirements, workouts)
    if workouts is not None and any('trainingDays' not in day for day in workouts):
        raise ValueError('The concurrent schedule is missing an assigned weekday.')
    return dict(isoWeekdays={name: day + 1 for name, day in result['days'].items()},
                warnings=result['warnings'])


def verify_export_schedule(requirements, package, receipt):
    """The app displays the generated schedule suffix. Never infer a weekday from free text."""
    from .planning_tools import workout_schedule_suffix

    days = receipt.get('isoWeekdays', {})
    active = [day for day in package['workouts'] if day.get('isActive', True) and day.get('enabled', True)]
    rows = []
    for day in active:
        iso = days.get(day['name'])
        if type(iso) is not int or not 1 <= iso <= 7:
            raise ValueError('Missing verified weekday for ' + day['name'])
        if not day.get('description', '').endswith(workout_schedule_suffix([iso - 1])):
            raise ValueError('Exported weekday differs from the schedule for ' + day['name'])
        rows.append(dict(name=day['name'], trainingDays=[iso - 1],
                         timesCompletedInAWeek=day.get('timesCompletedInAWeek', 1)))
    return calendar_receipt(requirements, rows)


def render_schedule(policy, receipt):
    days = receipt['isoWeekdays']

    def cell(text):
        return text.replace('|', '/').replace('\n', ' ').replace('\r', ' ')

    lines = ['', '### Concurrent training calendar', '',
             '| Day | Session | Intensity | Demands | Allowed days |', '|---|---|---|---|---|']
    entries = [(days[row['session']], row['session'], row) for row in policy['sessions']]
    entries.extend((row.get('weekday'), row['activity'] + ' (external)', row)
                   for row in policy.get('externalSessions', []))
    for weekday, name, row in sorted(entries, key=lambda x: x[0] or 8):
        when = day_name[weekday - 1] if weekday else 'Variable'
        demands = ', '.join(row.get('demands', [])) or 'General'
        allowed = ', '.join(day_name[d - 1] for d in sorted(row.get('weekdays') or []))
        availability = (allowed or 'Any') if 'session' in row else '—'
        lines.append(f"| {when} | {cell(name)} | {row.get('intensity', 'variable')} | {cell(demands)} | {availability} |")
    lines.append('')
    if policy.get('allowSameDay'):
        lines.append('Sessions pinned to the same weekday share it in the order shown.')
    if policy.get('avoidExternalDays'):
        lines.append('Keep generated sessions off days with external activities.')
    if policy.get('minimumRecoveryDays') is not None:
        gap = policy['minimumRecoveryDays']
        if gap:
            lines.append(f"Allow at least {gap} full {'day' if gap == 1 else 'days'} between overlapping hard "
                         "efforts involving a generated session.")
        else:
            lines.append('Keep overlapping hard efforts on different days when either session is generated.')
    lines.extend(f"- {warning}" for warning in receipt['warnings'])
    return lines


def block_window(requirements):
    """Only dated rolling blocks own calendar targets. Never guess a start from today's date."""
    from .block_policy import current
    block = current.get() or {}
    if requirements.get('concurrentSchedule') and block.get('start') and block.get('end'):
        return (block['start'], block['end'])
    return None


def session_dates(window, iso_weekday, week_index=None):
    """Map ISO weekdays to dates in an inclusive, potentially non-Monday anchored block."""
    from datetime import date, timedelta
    start, end = map(date.fromisoformat, window)
    if start > end or not 1 <= iso_weekday <= 7:
        raise ValueError('Invalid dated training schedule')
    if week_index is not None:
        start += timedelta(weeks=week_index)
        end = min(end, start + timedelta(days=6))
    first = start + timedelta(days=(iso_weekday - start.isoweekday()) % 7)
    return [(first + timedelta(days=offset)).isoformat() for offset in range(0, (end - first).days + 1, 7)]


def bind_session_dates(workouts, calendar, window, week_index=None, *, verify=False):
    if not window:
        return
    for workout in workouts:
        dates = session_dates(window, calendar['isoWeekdays'][workout['name']], week_index)
        if verify and workout.get('scheduledDates') != dates:
            raise ValueError(f"Scheduled dates changed for {workout['name']}. Re-audit the block.")
        if not verify:
            workout['scheduledDates'] = dates
