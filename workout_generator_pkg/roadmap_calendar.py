"""Read-only projection of plan-relative weeks. Attendance requires separate history evidence."""

from datetime import date, timedelta

from .periodization import _concurrent_policy, next_block
from .schedule_binding import calendar_receipt


def _spans(plan):
    """Committed history wins over amended phases, only through the inclusive review date."""
    cursor = plan['spec']['start_date']
    for block in plan.get('blocks', []):
        end = block['review']['through']
        yield block, 'reviewed', block['start'], end
        cursor = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    block = plan.get('active')
    if block:
        if plan.get('prescription'):
            block = dict(block, prescription=plan['prescription'])
        status = 'active'
    else:
        block = plan['next_block'] if 'next_block' in plan else next_block(plan)
        status = 'proposed'
    if block:
        yield block, status, block['start'], block['end']
        cursor = (date.fromisoformat(block['end']) + timedelta(days=1)).isoformat()
    for phase in plan['roadmap']:
        if phase['end'] >= cursor:
            yield phase, 'planned', max(cursor, phase['start']), phase['end']


def preview(plan, *, history=None):
    """Project dated sessions from verified weekdays or the same solver used at generation."""
    spec = plan['spec']
    origin = date.fromisoformat(spec['start_date'])
    event = spec.get('event_date')
    weeks = []
    for index in range(spec['weeks']):
        start = origin + timedelta(weeks=index)
        end = start + timedelta(days=6)
        row = dict(week=index + 1, start=start.isoformat(), end=end.isoformat(), sessions=[], segments=[])
        if event and row['start'] <= event <= row['end']:
            row['event_date'] = event
        weeks.append(row)
    if event and event > weeks[-1]['end']:
        weeks[-1]['event_date'] = event

    calendars = {}
    for span, status, first, last in _spans(plan):
        external = span.get('external_sessions', spec.get('external_sessions', []))
        receipt = span.get('prescription', {}).get('approvedSchedule')
        source = 'approved' if receipt else 'preview'
        if not receipt:
            receipt = span.get('schedulePreview')
        if not receipt:
            policy = span.get('concurrentSchedule')
            if status == 'planned':
                policy = span.get('concurrent_schedule') or spec.get('concurrent_schedule')
            if policy:
                # The inherited plan calendar can recur in hundreds of phases.
                key = id(policy), id(external)
                if key not in calendars:
                    calendars[key] = calendar_receipt(dict(concurrentSchedule=_concurrent_policy(policy, external)))
                receipt = calendars[key]
        metadata = dict(status=status, focus=span['focus'], mode=span['mode'],
                        schedule_source=source if receipt else 'unscheduled')
        if 'number' in span:
            metadata['block'] = span['number']
        days = {}
        for name, weekday in (receipt or {}).get('isoWeekdays', {}).items():
            days.setdefault(weekday, []).append(name)
        if history is not None:
            index = history.index(span.get('prescription') if source == 'approved' else None)
        start = block_start = date.fromisoformat(first)
        end = date.fromisoformat(last)
        while start <= end:
            week = weeks[(start - origin).days // 7]
            until = min(end, date.fromisoformat(week['end']))
            week['segments'].append(dict(metadata, start=start.isoformat(), end=until.isoformat()))
            for warning in (receipt or {}).get('warnings', []):
                if warning not in week.setdefault('warnings', []):
                    week['warnings'].append(warning)
            while start <= until:
                weekday = start.isoweekday()
                day = start.isoformat()
                for name in days.get(weekday, []):
                    session = dict(session=name, date=day)
                    if history is not None:
                        ordinal = (start - block_start).days // 7 + 1
                        session['status'] = history.status(day, name, ordinal, index)
                    if event and day >= event:
                        session['warning'] = 'Scheduled on or after the event. Review before training.'
                    week['sessions'].append(session)
                for activity in external:
                    if activity.get('weekday') == weekday:
                        week.setdefault('external_sessions', []).append(dict(activity=activity['activity'], date=day))
                start += timedelta(days=1)
    for week in weeks:
        if history is not None:
            from .calendar_adherence import daily_goals
            week['daily_goals'] = list(daily_goals(week))
        if len(week['segments']) == 1:
            week.update(week.pop('segments')[0])
    return weeks
