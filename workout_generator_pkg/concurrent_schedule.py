"""Plan a repeating week from declared session demands and fixed external activities."""

from itertools import combinations, permutations
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .muscle_roles import REGIONAL_MUSCLE_PARENT


Label = Annotated[str, Field(min_length=1)]
Weekday = Annotated[int, Field(ge=1, le=7)]
Intensity = Literal['easy', 'moderate', 'hard', 'variable']


class _ScheduleInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)


class ExternalSession(_ScheduleInput):
    activity: Label
    weekday: Weekday | None = Field(default=None, description='ISO weekday, Monday=1. Omit for a variable day.')
    intensity: Intensity = 'variable'
    demands: list[Label] = Field(default_factory=list, description='Muscle or support keys. Empty means general demand.')


class ScheduledSession(_ScheduleInput):
    session: Label = Field(description='Exact generated workout name. Use one name per weekly occurrence.')
    intensity: Intensity
    demands: list[Label] = Field(default_factory=list, description='Muscle or support keys. Empty means general demand.')
    weekdays: list[Weekday] | None = Field(default=None, min_length=1, max_length=7,
        description='Allowed ISO weekdays, Monday=1 through Sunday=7. Omit for any day.')


class ConcurrentSchedule(_ScheduleInput):
    sessions: list[ScheduledSession] = Field(min_length=1, max_length=7)
    externalSessions: list[ExternalSession] = Field(default_factory=list)
    minimumRecoveryDays: int | None = Field(default=None, ge=0, le=2, description=(
        'Only when explicitly requested. Full days between overlapping hard efforts, including across '
        'the weekly boundary. Zero disallows same-day overlap. Applies to pairs involving a generated session.'))
    allowSameDay: bool = Field(default=False, description=(
        'Allow named sessions explicitly pinned to the same single weekday to share it, in listed order. '
        'Use names such as AM Run and PM Strength for timing in the app.'))
    avoidExternalDays: bool = Field(default=False, description='Reserve every external activity day when explicitly required.')

    @model_validator(mode='after')
    def check_sessions(self):
        if len({s.session for s in self.sessions}) != len(self.sessions):
            raise ValueError('Use distinct session names in the concurrent schedule.')
        for s in self.sessions:
            if s.weekdays and len(set(s.weekdays)) != len(s.weekdays):
                raise ValueError(f'{s.session}: specify each available weekday only once.')
        return self


def _schedule_schema():
    schema = ConcurrentSchedule.model_json_schema()
    definitions = schema.pop('$defs')
    for key, name in [('sessions', 'ScheduledSession'), ('externalSessions', 'ExternalSession')]:
        schema['properties'][key]['items'] = definitions[name]
    for model in (schema, *definitions.values()):
        model.pop('title', None)
        for field in model['properties'].values():
            field.pop('title', None)
            field.pop('default', None)
    return schema


CONCURRENT_SCHEDULE_SCHEMA = _schedule_schema()


def _demands(session):
    keys = ('_'.join(key.casefold().split()) for key in session.demands)
    return {REGIONAL_MUSCLE_PARENT.get(key, key) for key in keys}


def _overlap(left, right):
    return not left or not right or not left.isdisjoint(right)


def _gap(a, b):
    return min(abs(a - b), 7 - abs(a - b))


def placement_groups(policy):
    """Only explicit shared weekdays share a placement. Flexible sessions stay separate."""
    groups = {}
    for i, session in enumerate(policy.sessions):
        pinned = policy.allowSameDay and len(session.weekdays or []) == 1
        key = session.weekdays[0] if pinned else session.session
        groups.setdefault(key, []).append(i)
    return list(groups.values())


def arrange(schedule, fixed=None, approved_days=None, spacing=None):
    """Choose one distinct day per placement group. Inputs use ISO days except the app's zero-based fixed/approved days.

    Search at most 7! assignments. Only explicit constraints remove choices. The ranking is a
    repeatable preference for fewer adjacent hard conflicts, less overlap and even distribution.
    """
    policy = ConcurrentSchedule.model_validate(schedule)
    sessions = policy.sessions
    names = [s.session for s in sessions]
    groups = placement_groups(policy)
    fixed = {} if fixed is None else fixed
    if set(fixed) - set(names):
        raise ValueError('Fixed weekdays must reference exact concurrent session names.')
    approved = list(range(7)) if approved_days is None else list(approved_days)
    if any(type(day) is not int or day not in range(7) for day in [*approved, *fixed.values()]):
        raise ValueError('Fixed and approved days must be Monday=0 through Sunday=6.')
    if approved_days is not None and (len(approved) != len(groups) or len(set(approved)) != len(groups)):
        raise ValueError('Provide exactly one distinct approved training day per placement group.')
    if spacing is not None and (type(spacing) is not int or not 0 <= spacing <= 6):
        raise ValueError('Minimum rest days between generated sessions must be an integer from 0 to 6.')

    demands = [_demands(s) for s in sessions]
    recovery = policy.minimumRecoveryDays
    warnings = []
    external = []
    for event in policy.externalSessions:
        targets = _demands(event)
        if event.weekday is None:
            if policy.avoidExternalDays or (recovery is not None and event.intensity == 'hard'
                    and any(s.intensity == 'hard' and _overlap(d, targets) for s, d in zip(sessions, demands))):
                raise ValueError(f'{event.activity}: specify a weekday to verify the requested recovery constraints.')
            warnings.append(f'{event.activity}: variable weekday. Calendar spacing could not be verified.')
        else:
            external.append((event.weekday - 1, event.intensity, targets))
    if any(s.intensity == 'variable' for s in [*sessions, *policy.externalSessions]):
        warnings.append('Variable intensity is ranked as moderate. Hard-session spacing applies only to declared hard efforts.')

    # Combine external costs once per possible placement, independent of the number of permutations.
    intensity = {'easy': 1, 'moderate': 2, 'variable': 2, 'hard': 3}
    costs = []
    for session, tissues in zip(sessions, demands):
        options = {}
        for day in approved:
            if day != fixed.get(session.session, day) or session.weekdays and day + 1 not in session.weekdays:
                continue
            adjacent = collisions = pressure = 0
            for other, level, targets in external:
                gap = _gap(day, other)
                if policy.avoidExternalDays and not gap:
                    break
                collisions += int(not gap)
                if not _overlap(tissues, targets):
                    continue
                if session.intensity == level == 'hard':
                    if recovery is not None and gap <= recovery:
                        break
                    adjacent += int(gap <= 1)
                pressure += intensity[session.intensity] * intensity[level] * (3 - gap) ** 2
            else:
                options[day] = (adjacent, collisions, pressure)
        if not options:
            raise ValueError(f'{session.session}: no allowed weekday satisfies fixed days, availability and external recovery rules.')
        costs.append(options)

    pairs = [(i, j, sessions[i].intensity == sessions[j].intensity == 'hard',
              intensity[sessions[i].intensity] * intensity[sessions[j].intensity])
             for i, j in combinations(range(len(names)), 2) if _overlap(demands[i], demands[j])]
    best = None
    assignments = ([tuple(fixed[names[group[0]]] for group in groups)] if len(fixed) == len(names)
                   else permutations(approved, len(groups)))
    for placements in assignments:
        if len(set(placements)) != len(groups):
            continue
        days = [None] * len(names)
        for group, day in zip(groups, placements):
            for index in group:
                days[index] = day
        if any(day not in options for day, options in zip(days, costs)):
            continue
        days = tuple(days)
        ordered = sorted(days)
        gaps = [b - a for a, b in zip(ordered, ordered[1:] + [ordered[0] + 7])]
        if spacing and min(gaps) <= spacing:
            continue
        adjacent, collisions, pressure = map(sum, zip(*(options[day] for day, options in zip(days, costs))))
        for i, j, hard, weight in pairs:
            gap = _gap(days[i], days[j])
            if hard and recovery is not None and gap <= recovery:
                break
            adjacent += int(hard and gap <= 1)
            pressure += weight * (3 - gap) ** 2
        else:
            score = (adjacent, collisions, pressure, -min(gaps), sum(g * g for g in gaps), days)
            if best is None or score < best:
                best = score
    if best is None:
        raise ValueError('No distinct weekly placement satisfies availability, fixed training days and recovery spacing, '
                         'including Sunday to Monday. Check the requested calendar.')
    adjacent, collisions, *_, days = best
    if adjacent:
        warnings.append(f'{adjacent} overlapping hard session pair(s) fall on the same or adjacent days.')
    if collisions:
        warnings.append(f'{collisions} external activity occurrence(s) coincide with generated training.')
    return dict(days=dict(zip(names, days)), warnings=warnings)
