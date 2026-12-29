"""Rolling plans: deterministic calendar, evidence and block policy; no model or file I/O."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import ceil, fsum
from statistics import median
import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .adaptive_rules import AdaptiveRule, propose, validate_rules
from .concurrent_schedule import ConcurrentSchedule, ExternalSession, arrange
from .training_rotation import TrainingExposure, endurance_targets, validate_training_rotation
from .weekly_progression import WeekPrescription, validate_weeks


class Inputs(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


def _concurrent_policy(schedule, external_sessions):
    """The rolling plan owns outside activities for both calendar and workload scoring."""
    if schedule.get('externalSessions') and schedule['externalSessions'] != external_sessions:
        raise ValueError('Specify outside activities once in external_sessions. The concurrent schedule conflicts.')
    return dict(schedule, externalSessions=external_sessions)


class WeekTargets(Inputs):
    adaptive_progression: list[AdaptiveRule] | None = Field(default=None, description=(
        'Opt into feedback-based weekly doses for specific session and definition pairs. '
        'Provide initial, minimum, maximum and step in the chosen metric. A phase list replaces the plan list, '
        'and [] switches adaptation off. Loads and rep progression remain app-managed.'))

    @field_validator('adaptive_progression')
    @classmethod
    def validate_adaptation(cls, rows):
        if rows:
            validate_rules(rows)
        return rows

    concurrent_schedule: ConcurrentSchedule | None = Field(
        default=None, description='One named session per generated workout, with ISO weekday availability. '
        'A phase schedule replaces the plan schedule. Supply outside activities in plan external_sessions.')
    maximum_session_seconds: int | None = Field(
        default=None, gt=0, strict=True,
        description='Hard ceiling on estimated elapsed time per generated session. A phase may tighten the plan limit.')
    training_rotation: list[TrainingExposure] | None = Field(
        default=None,
        description='Required weekly exposures by session. A phase list replaces the plan rotation, [] clears it.')

    @field_validator('training_rotation')
    @classmethod
    def validate_rotation(cls, rows):
        if rows is not None:
            validate_training_rotation(rows)
            if any(ref.startswith('LIBRARY_') for row in rows for ref in row.exerciseReferences):
                raise ValueError('Use stable definition IDs for a rolling plan. Library positions can change.')
        return rows


class Phase(WeekTargets):
    sessions_per_week: int | None = Field(default=None, ge=1, strict=True, description="Override generated frequency for this phase only.")
    weeks: int = Field(ge=1)
    focus: str = Field(min_length=1)
    weekly_strength_sets: int | None = Field(default=None, ge=0)
    weekly_timed_seconds: int | None = Field(default=None, ge=0, description='Timed work only; excludes general warmup')
    weekly_distance_meters: float | None = Field(default=None, ge=0, strict=True, allow_inf_nan=False,
        description='Preferred total meters across prescribed efforts. No speed or duration is inferred.')
    weekly_target_calories: float | None = Field(default=None, ge=0, strict=True, allow_inf_nan=False,
        description='Preferred total exercise calorie targets, not an estimate of energy expenditure.')
    mode: Literal['establish', 'develop', 'maintain', 'recover', 'taper', 'assess'] = 'develop'
    weekly_progression: list[WeekPrescription] | None = Field(default=None, description=(
        'One labeled entry per phase week. Each block starts with an unchanged base. '
        'Later weeks specify absolute changes from that base using stable exercise definition IDs.'))

    @model_validator(mode='after')
    def validate_progression(self):
        if self.weekly_progression is not None:
            if len(self.weekly_progression) != self.weeks:
                raise ValueError('Provide exactly one weekly_progression entry per phase week.')
            validate_weeks(self.weekly_progression)
            if any(change.exerciseReference.startswith('LIBRARY_')
                   for week in self.weekly_progression for change in week.changes):
                raise ValueError('Use stable definition IDs for weekly progression in a rolling plan.')
        return self


class PlanSpec(WeekTargets):
    goals: list[str] = Field(min_length=1, description='In priority order')
    start_date: date
    weeks: int = Field(ge=1, le=520)
    sessions_per_week: int = Field(ge=1)
    block_weeks: int = Field(default=4, ge=1)
    constraints: str = ''
    workload_priority: Literal['balanced', 'time_efficiency'] = 'balanced'
    recovery_volume_percent: int = Field(default=70, ge=1, le=100, description='Suggested fraction retained, not a medical threshold')
    external_sessions: list[ExternalSession] = Field(default_factory=list)
    phases: list[Phase] = Field(default_factory=list, description='Optional custom roadmap covering exactly weeks')
    event_date: date | None = Field(default=None, description='Optional end-of-plan event with a final taper.')
    taper_weeks: int | None = Field(default=None, ge=1, strict=True,
        description='Automatic roadmap only. Reserve this many final weeks for taper before an event. Default one.')
    recovery_every_weeks: int | None = Field(default=None, ge=2, strict=True,
        description='Automatic roadmap only. Make every Nth week a recovery week, excluding the final taper.')

    @model_validator(mode='after')
    def validate_calendar(self):
        if any(not goal.strip() for goal in self.goals):
            raise ValueError('Specify nonempty goals')
        if self.phases and (self.taper_weeks is not None or self.recovery_every_weeks is not None):
            raise ValueError('Specify recovery and taper directly in custom phases.')
        if self.taper_weeks and (not self.event_date or self.taper_weeks > self.weeks):
            raise ValueError('Choose taper_weeks within the horizon and supply an event_date.')
        if self.phases and sum(p.weeks for p in self.phases) != self.weeks:
            raise ValueError('Phase lengths must cover the entire planning horizon')
        for phase in self.phases:
            if phase.weekly_progression:
                for index in range(self.block_weeks, phase.weeks, self.block_weeks):
                    if phase.weekly_progression[index].changes:
                        raise ValueError(f'Phase week {index + 1} starts a new block and must be an unchanged base.')
            if (self.maximum_session_seconds is not None and phase.maximum_session_seconds is not None
                    and phase.maximum_session_seconds > self.maximum_session_seconds):
                raise ValueError('Phase maximum_session_seconds exceeds the plan ceiling')
        checked = set()
        for phase in self.phases or [self]:
            frequency = phase.sessions_per_week or self.sessions_per_week
            rules = phase.adaptive_progression if phase.adaptive_progression is not None else self.adaptive_progression
            if rules and isinstance(phase, Phase) and phase.weekly_progression:
                raise ValueError('Choose adaptive_progression or weekly_progression per phase. '
                                 'Set adaptive_progression=[] to use an explicit schedule.')
            if len({rule.session for rule in rules or []}) > frequency:
                raise ValueError('Adaptive targets name more sessions than the weekly frequency.')
            schedule = phase.concurrent_schedule or self.concurrent_schedule
            if schedule is None:
                continue
            if len(schedule.sessions) != frequency:
                raise ValueError('Provide one named concurrent_schedule session per generated session per week.')
            names = {row.session for row in schedule.sessions}
            rotation = phase.training_rotation if phase.training_rotation is not None else self.training_rotation
            requested = {row.session for row in rotation or []}
            requested.update(rule.session for rule in rules or [])
            if isinstance(phase, Phase):
                requested.update(change.session for week in phase.weekly_progression or [] for change in week.changes)
            if unknown := requested - names:
                raise ValueError(f'Unknown concurrent_schedule session names: {sorted(unknown)}')
            # Validate an inherited calendar once, even if it spans many phases.
            if id(schedule) not in checked:
                arrange(_concurrent_policy(schedule.model_dump(mode='json'),
                                           [event.model_dump(mode='json') for event in self.external_sessions]))
                checked.add(id(schedule))
        if self.event_date:
            end = self.start_date + timedelta(weeks=self.weeks)
            if not end - timedelta(weeks=1) <= self.event_date <= end:
                raise ValueError('Place the event in the final week or immediately after it')
            if self.phases and self.phases[-1].mode != 'taper':
                raise ValueError('Specify a final taper phase for an event')
        return self


class Feedback(Inputs):
    through: date = Field(description='Last training day included, inclusive')
    fatigue: Literal['unknown', 'normal', 'high'] = 'unknown'
    performance: Literal['unknown', 'declining', 'stable', 'improving'] = 'unknown'
    completed_sessions: int | None = Field(default=None, ge=0, description='Manual alternative to backup')
    external_load: Literal['unknown', 'usual', 'elevated'] = 'unknown'
    notes: str = ''


def roadmap(spec):
    phases = list(spec.phases)
    if not phases:
        taper = spec.taper_weeks or int(bool(spec.event_date))
        training_weeks = spec.weeks - taper
        cadence = spec.recovery_every_weeks
        elapsed = 0
        while elapsed < training_weeks:
            remaining = training_weeks - elapsed
            until_recovery = cadence - 1 - elapsed % cadence if cadence else remaining
            if until_recovery == 0:
                n, mode = 1, 'recover'
            else:
                n = min(remaining, spec.block_weeks, until_recovery)
                mode = 'establish' if not phases else 'assess' if n == remaining and not taper else 'develop'
            phases.append(Phase(weeks=n, mode=mode, focus='; '.join(spec.goals)))
            elapsed += n
        if taper:
            phases.append(Phase(weeks=taper, mode='taper', focus=spec.goals[0]))
    result = []
    start = spec.start_date
    for phase in phases:
        end = start + timedelta(weeks=phase.weeks)
        result.append(dict(start=start.isoformat(), end=(end-timedelta(days=1)).isoformat(),
                           **phase.model_dump(exclude={'weeks'})))
        start = end
    return result


_ENDURANCE_GOALS = ('weekly_distance_meters', 'weekly_target_calories')
_ENDURANCE_TOTALS = (*_ENDURANCE_GOALS, 'weekly_intervals')


def _exercise_summary(exercise):
    from .exercise_contracts import rep_counting_mode
    from .generation_audit import EXCLUDED_VOLUME_CATEGORIES

    work = [item for item in exercise['sets'] if item['type'] in ('WeightSet', 'BodyWeightSet')
            and item.get('subCategory', 'WorkSet') == 'WorkSet']
    intervals = [endurance_targets(exercise, item) for item in exercise['sets']
                 if item['type'] in ('TimedDurationSet', 'EnduranceSet', 'RunningSet', 'WeightedEffortSet')
                 and item.get('subCategory') not in EXCLUDED_VOLUME_CATEGORIES]
    result = dict(name=exercise['name'], sets=len(work), min_reps=exercise.get('minReps'),
                  max_reps=exercise.get('maxReps'), timed_seconds=fsum(t or 0 for t, _, _ in intervals))
    if definition := exercise.get('exerciseDefinitionId') or exercise.get('libraryDefinitionId'):
        result.update(definition_id=definition, exercise_id=exercise.get('id'),
                      exercise_type=exercise.get('exerciseType'), equipment_id=exercise.get('equipmentId'),
                      accessory_ids=sorted(exercise.get('requiredAccessoryEquipmentIds') or []),
                      rep_counting_mode=rep_counting_mode(exercise),
                      intra_set_rest=exercise.get('intraSetRestInSeconds'))
        if work and any(item.get('shouldReapplyHistoryToSet') is False for item in work):
            result['rep_targets'] = [item.get('reps') for item in work]
    if intervals:
        result['intervals'] = len(intervals)
        from .interval_targets import heart_rate_target
        if target := heart_rate_target(exercise):
            result['heart_rate_reserve_percent'] = list(target.values())
        pace = (exercise.get('runningPrescription') or {}).get('targetPaceSecondsPerKilometer')
        if pace is not None:
            result['target_pace_seconds_per_kilometer'] = pace
        distance = fsum(d or 0 for _, d, _ in intervals)
        calories = fsum(c or 0 for _, _, c in intervals)
        if distance:
            result['distance_meters'] = distance
        if calories:
            result['target_calories'] = calories
    return result


def summarize_export(payload):
    """Retain prescription continuity without copying user notes, loads or entire backups."""
    sessions = []
    for workout in payload['workouts']:
        if not workout.get('enabled', True) or not workout.get('isActive', True):
            continue
        exercises = []
        for component in workout['workoutComponents']:
            if not component.get('enabled', True):
                continue
            for x in component.get('exercises', [component]):
                if x.get('type') != 'Exercise' or not x.get('enabled', True):
                    continue
                if x.get('nameOverride') == 'Warm-up' and x.get('progressionMode') == 'OFF':
                    continue
                exercises.append(_exercise_summary(x))
        sessions.append(dict(id=workout['id'], global_id=workout.get('globalId'), name=workout['name'],
                             frequency=workout.get('timesCompletedInAWeek') or 1, exercises=exercises))
    if not sessions:
        raise ValueError('No active workouts in export')
    summary = dict(sessions=sessions, frequency=sum(s['frequency'] for s in sessions),
                   weekly_timed_seconds=fsum(s['frequency'] * x['timed_seconds'] for s in sessions for x in s['exercises']),
                   weekly_strength_sets=sum(s['frequency'] * x['sets'] for s in sessions for x in s['exercises']))
    for field in _ENDURANCE_TOTALS:
        key = field.removeprefix('weekly_')
        total = sum(s['frequency'] * x.get(key, 0) for s in sessions for x in s['exercises'])
        if total:
            summary[field] = total
    return summary


def summarize_weeks(packages, labels):
    """Retain every occurrence for history, but compare the base week with the proposed weekly dose."""
    weeks, sessions = [], []
    for ordinal, (package, label) in enumerate(zip(packages, labels, strict=True), 1):
        summary = summarize_export(package)
        identity = dict(week_ordinal=ordinal, week_label=label)
        sessions.extend(dict(session, **identity) for session in summary.pop('sessions'))
        if weeks and summary['frequency'] != weeks[0]['frequency']:
            raise ValueError('Weekly progression must keep the same session frequency.')
        weeks.append(dict(summary, **identity))
    if not weeks:
        raise ValueError('A weekly progression needs a base prescription.')
    return dict(sessions=sessions, weekly_prescriptions=weeks, weekly_summary_basis='base_week',
                **{key: value for key, value in weeks[0].items() if key not in ('week_ordinal', 'week_label')})


def observations(backup, prescription, start, through):
    """Match only selected workouts, their app versions and comparable same-load records."""
    from workout_history_mcp.loader import WorkoutHistoryStore
    from .training_history import TrainingHistory

    if not isinstance(backup.get('WorkoutHistories'), list):
        raise ValueError('Select a single-profile AppBackup with WorkoutHistories')
    store = WorkoutHistoryStore(backup)
    ids = {w['id'] for w in prescription['sessions']}
    globals_ = {w['global_id'] for w in prescription['sessions'] if w['global_id']}
    ids.update(w['id'] for w in store.workouts if w.get('globalId') in globals_)
    sessions = {s['id']: s for s in store.completed_sessions()
                if s.get('workoutId') in ids and start <= (s.get('date') or '') <= through}
    completed = {key for key, s in sessions.items() if s.get('endReason') == 'COMPLETED'}
    history = TrainingHistory(backup)
    from .adaptive_evidence import collect
    adherence, credited = collect(prescription, store, sessions, history, start, through)
    traces = defaultdict(dict)
    strength = defaultdict(dict)
    recorded_sets = 0
    for ref, groups in history.sessions.items():
        for group in groups:
            if group['sessionId'] not in credited:
                continue
            for p in group['performances']:
                record = p['record']
                if (group['sessionId'], record.get('setHistoryId')) not in history.work_set_ids:
                    continue
                kg, reps = record.get('loadKg'), record.get('actualReps')
                if p['exerciseType'] in ('WEIGHT', 'BODY_WEIGHT') and reps and reps > 0:
                    recorded_sets += 1
                if (p['exerciseType'] != 'WEIGHT' or not p['equipmentId'] or not kg or kg <= 0
                        or not reps or reps <= 0 or p['executionContext']['type'] != 'straightSets'):
                    continue
                # Different sessions can intentionally prescribe different rep ranges for the same lift.
                key = (ref, credited[group['sessionId']], p['equipmentId'], tuple(sorted(p['requiredAccessoryEquipmentIds'] or [])),
                       p['equipmentContext']['loadConvention'], p['intraSetRestInSeconds'], kg)
                if p.get('repCountingMode') == 'PER_SIDE' and p['intraSetRestInSeconds'] is None:
                    key = (*key[:-1], 'PER_SIDE', kg)
                if reps <= 12:
                    # A performance index only, never a prescribed or tested maximum.
                    daily_index = strength[key[:-1]]
                    daily_index[group['date']] = max(daily_index.get(group['date'], 0), kg * (1 + reps / 30))
                daily = traces[key]
                daily[group['date']] = max(daily.get(group['date'], 0), reps)
    changes = defaultdict(set)
    session_changes = defaultdict(set)
    for (ref, session, *_), daily in traces.items():
        if len(daily) >= 2:
            delta = daily[max(daily)] - daily[min(daily)]
            direction = 'up' if delta > 0 else 'down' if delta < 0 else 'flat'
            changes[ref].add(direction)
            session_changes[session, ref].add(direction)
    for movement in adherence['movement_evidence']:
        directions = session_changes.get((movement['session'], movement['exerciseReference']))
        if directions:
            movement['same_load_trend'] = next(iter(directions)) if len(directions) == 1 else 'mixed'
    by_definition = {ref: next(iter(v)) if len(v) == 1 else 'mixed' for ref, v in changes.items()}
    trends = Counter(by_definition.values())
    by_session = defaultdict(list)
    for visit, name in credited.items():
        session = sessions[visit]
        seconds = session.get('duration')
        if name and session.get('durationKnown') is True and type(seconds) is int and seconds > 0:
            by_session[name].append(seconds)
    durations = [seconds for values in by_session.values() for seconds in values]
    benchmarks = {}
    for key, daily in strength.items():
        values = [daily[d] for d in sorted(daily)]
        if len(values) < 2:
            continue
        identity = hashlib.sha256(json.dumps(key).encode()).hexdigest()
        benchmarks[identity] = dict(definition=key[0], session=key[1], dates=len(values), median=round(median(values), 3),
                                    first=values[0], last=values[-1])
    return dict(source='backup', benchmarks=benchmarks, recorded_work_sets=recorded_sets,
                same_load_by_definition=by_definition,
                **adherence,
                completed_sessions=len(completed) if sessions else None,
                matched_sessions=len(sessions), same_load_rep_trends=dict(trends),
                session_durations_seconds=dict(by_session),
                mean_duration_seconds=round(sum(durations)/len(durations)) if durations else None,
                history_fingerprint=history.fingerprint)


def response_summary(evidence, previous):
    # Compare like-for-like setups only. Each definition gets at most one vote.
    prior = previous.get('benchmarks', {})
    changes = defaultdict(list)
    for identity, row in evidence.get('benchmarks', {}).items():
        old = prior.get(identity)
        if old:
            changes[row['definition']].append(row['median'] / old['median'] - 1)
    trends = {}
    for ref, deltas in changes.items():
        trends[ref] = ('down' if max(deltas) < -.03 else 'up' if min(deltas) > .03
                       else 'flat' if max(map(abs, deltas)) <= .03 else 'mixed')
    counts = Counter(trends.values())
    down = counts['down']
    scope = ('unknown' if not trends else 'widespread_decline' if down >= 2 and down*2 >= len(trends)
             else 'local_decline' if down else 'no_clear_decline')
    previous_trends = previous.get('response', {}).get('trends', {})
    repeated = [ref for ref, trend in trends.items()
                if trend in ('down', 'flat') and trend == previous_trends.get(ref)]
    return dict(scope=scope, trends=trends, counts=dict(counts), repeated_limits=repeated)


def attended(completed, expected):
    """A block counts as complete at 80% of its planned sessions."""
    return expected > 0 and (completed or 0) * 5 >= expected * 4


def recommend(feedback, evidence, expected):
    """Conservative policy, not a diagnosis. Missing records do not mean missed training."""
    trends = evidence.get('same_load_rep_trends', {})
    count = evidence.get('credited_sessions', evidence['completed_sessions'])
    if feedback.fatigue == 'high':
        return 'recover', 'High reported fatigue: propose a short lower-demand block.'
    if feedback.external_load == 'elevated':
        return 'maintain', 'Limit added demand while outside training is elevated.'
    if count is None or not attended(count, expected):
        return 'maintain', 'Incomplete or unmatched training evidence; do not infer a plateau.'
    response = evidence.get('response', {})
    if response.get('scope') == 'widespread_decline':
        if (feedback.performance == 'declining'
                and len(response.get('repeated_limits', [])) >= 2
                and feedback.fatigue != 'normal'):
            return 'recover', 'Repeated widespread losses and reported decline; propose a recovery block.'
        return 'maintain', 'Several comparable lifts declined across blocks. Check recovery before increasing work.'
    if response.get('scope') == 'local_decline':
        return 'maintain', 'Review the affected movements, not a whole-program deload.'
    if feedback.performance == 'declining' or trends.get('down', 0) >= 2:
        return 'maintain', 'Check repeated declines and recovery before progressing.'
    if response.get('repeated_limits') and feedback.performance == 'unknown':
        return 'maintain', 'Review repeated stalls on comparable lifts before adding work.'
    if feedback.performance == 'improving' or (feedback.performance == 'unknown'
                                              and (trends.get('up') or response.get('counts', {}).get('up'))
                                              and not trends.get('down')):
        return 'develop', 'Progress observed; keep effective exercises and native progression.'
    return 'maintain', 'No clear case for more work. Review individual stalls rather than forcing progression.'


GUIDANCE = {
    'establish': 'Establish repeatable baseline work and calibrate unfamiliar movements.',
    'develop': 'Progress the phase priority. Prefer quality, reps or duration before adding volume.',
    'maintain': 'Keep the last sustainable dose; avoid increases. Review individual limiting movements.',
    'recover': 'Reduce demanding sets or endurance duration and effort. Avoid maximal testing.',
    'taper': 'Reduce fatigue ahead of the event. Keep familiar, specific practice; avoid novelty.',
    'assess': 'Repeat comparable submaximal benchmarks for the goals and review the training response.',
}


def hold_reduced_volume(review):
    """Reasons to keep lower volume after recovery or taper. Unknown feedback is not one."""
    evidence = review['evidence']
    return (review['fatigue'] == 'high' or review['performance'] == 'declining'
            or review['external_load'] == 'elevated'
            or not attended(evidence.get('credited_sessions', evidence['completed_sessions']), review['expected_sessions'])
            or bool(evidence.get('response', {}).get('counts', {}).get('down'))
            or bool(evidence.get('same_load_rep_trends', {}).get('down')))


def next_block(plan):
    spec = plan['spec']
    last = plan['blocks'][-1] if plan['blocks'] else None
    start = date.fromisoformat(last['review']['through']) + timedelta(days=1) if last else date.fromisoformat(spec['start_date'])
    phase = next((p for p in plan['roadmap'] if p['start'] <= start.isoformat() <= p['end']), None)
    if not phase:
        return None
    mode, why = phase['mode'], 'Scheduled phase'
    if last:
        decision = last['review']
        if mode not in ('recover', 'taper'):
            if decision['action'] == 'recover' or mode == 'develop':
                mode, why = decision['action'], decision['reason']
            elif mode == 'assess' and decision['action'] == 'maintain':
                mode, why = 'maintain', decision['reason']
    if (last and last['mode'] == 'recover' and decision['fatigue'] == 'normal'
            and decision['performance'] in ('stable', 'improving')
            and not hold_reduced_volume(decision)
            and phase['mode'] not in ('recover', 'taper')):
        mode, why = phase['mode'], 'Return to the scheduled focus after a completed recovery block.'
    progression = phase.get('weekly_progression')
    adaptive_recovery = mode == 'recover' and phase['mode'] != 'recover'
    weeks = 1 if mode == 'recover' and (adaptive_recovery or not progression) else spec['block_weeks']
    end = min(date.fromisoformat(phase['end']), start + timedelta(weeks=weeks) - timedelta(days=1))
    normal = next((b for b in reversed(plan['blocks'])
                   if b['mode'] not in ('recover', 'taper') and not b.get('reduced_volume')), last)
    reduced = bool(last) and (last['mode'] in ('recover', 'taper') or bool(last.get('reduced_volume')))
    resuming = reduced and mode not in ('recover', 'taper')
    hold = resuming and hold_reduced_volume(decision)
    if hold:
        why += ' Keep the reduced volume for now.'
    elif resuming and normal is not last:
        why += ' Use pre-recovery volume as a reference, subject to individual dose limits.'

    def suggested(field):
        requested = phase.get(field)
        baseline = normal['prescription'].get(field) if normal else None
        if not baseline:
            return requested
        if hold or (reduced and mode in ('recover', 'taper')):
            baseline = last['prescription'].get(field, 0)
        elif mode in ('recover', 'taper'):
            reduced_target = spec['recovery_volume_percent'] * baseline / 100
            baseline = reduced_target if field in _ENDURANCE_GOALS else max(1, round(reduced_target))
        if requested is None:
            return baseline
        # A planned increase is not automatic authority to override recovery feedback.
        return min(requested, baseline) if hold or mode in ('maintain', 'recover', 'taper') else requested

    block = dict(number=len(plan['blocks'])+1, start=start.isoformat(), end=end.isoformat(), mode=mode,
                workload_priority=spec.get('workload_priority', 'balanced'),
                external_sessions=spec.get('external_sessions', []),
                external_load=last['review']['external_load'] if last else 'unknown',
                focus=phase['focus'], reason=why, guidance=GUIDANCE[mode],
                suggested_weekly_strength_sets=suggested('weekly_strength_sets'),
                suggested_weekly_timed_seconds=suggested('weekly_timed_seconds'),
                sessions_per_week=phase.get('sessions_per_week') or spec['sessions_per_week'])
    for field in _ENDURANCE_GOALS:
        target = suggested(field)
        if target is not None:
            block['suggested_' + field] = target
    targets = {}
    for field, key in [('maximum_session_seconds', 'maximumSessionSeconds'), ('training_rotation', 'trainingRotation')]:
        value = phase.get(field) if phase.get(field) is not None else spec.get(field)
        if value:
            targets[key] = value
    if targets:
        block['auditTargets'] = targets
    schedule = phase.get('concurrent_schedule') or spec.get('concurrent_schedule')
    if schedule:
        block['concurrentSchedule'] = _concurrent_policy(schedule, block['external_sessions'])
        preview = arrange(block['concurrentSchedule'])
        block['schedulePreview'] = dict(
            isoWeekdays={name: day + 1 for name, day in preview['days'].items()},
            warnings=preview['warnings'])
    rules = phase.get('adaptive_progression')
    if rules is None:
        rules = spec.get('adaptive_progression')
    if rules:
        block.update(propose(rules, last, mode, ceil(((end - start).days + 1) / 7),
                             normal=normal if resuming and normal is not last else None, hold=hold,
                             maximum_session_seconds=targets.get('maximumSessionSeconds')))
        # With regular recovery, a whole phase spent restoring can preclude development forever.
        # Review one full week of restored work before considering any additional increase.
        if (phase['mode'] == 'develop' and spec.get('recovery_every_weeks') and (end - start).days >= 13
                and any(change['action'] == 'restore' and change['after'] < rule['maximum']
                        for rule, change in zip(rules, block['adaptation'], strict=True))):
            block['end'] = (start + timedelta(days=6)).isoformat()
            block['weeklyProgression'] = block['weeklyProgression'][:1]
            block['reason'] += ' Review one week of restored work before considering further progression.'
    elif progression:
        offset, extra_days = divmod((start - date.fromisoformat(phase['start'])).days, 7)
        rows = progression[offset:offset + weeks]
        if adaptive_recovery or hold or mode == 'maintain' and phase['mode'] != 'maintain':
            # Present the pause in the review before the athlete accepts the new block.
            block['weeklyProgressionPaused'] = why
        elif extra_days or rows[0].get('changes'):
            block['weeklyProgressionConflict'] = (
                'The review shifted the block away from an unchanged base week. '
                'Amend the remaining phase schedule with next_spec before starting this block.')
        else:
            block['weeklyProgression'] = rows
    if hold:
        block['reduced_volume'] = True  # not a baseline for later blocks
    return block


def generation_request(plan):
    last = plan['blocks'][-1] if plan['blocks'] else None
    context = dict(plan={k: plan['spec'][k] for k in ('goals', 'constraints', 'external_sessions', 'event_date')},
                   current_block=next_block(plan))
    # Use the same authoritative extraction path as an explicitly supplied policy.
    # The rest of the block (e.g. suggested volume) remains contextual guidance.
    structured = ''
    block = context['current_block']
    if block.get('weeklyProgressionConflict'):
        raise ValueError(block['weeklyProgressionConflict'])
    policy = {key: block.pop(key) for key in ('auditTargets', 'weeklyProgression', 'concurrentSchedule', 'adaptiveBase') if key in block}
    if policy:
        from .requirement_accounting import STRUCTURED_REQUIREMENTS_MARKER
        structured = ('\n' + STRUCTURED_REQUIREMENTS_MARKER + '\n'
                      + json.dumps(policy, ensure_ascii=False) + '\n')
    if context['current_block']['workload_priority'] == 'time_efficiency':
        context['strategy'] = 'Use the shortest sufficient week. Treat maxima as ceilings, not targets; preserve rest.'
    if last:
        evidence = last['review']['evidence']
        context['response'] = {k: evidence[k] for k in ('sets_per_completion', 'mean_duration_seconds', 'time_budget', 'dose_response')
                               if k in evidence}
        response = evidence.get('response', {})
        context['response'].update(scope=response.get('scope'), counts=response.get('counts', {}),
                                   review_movements=evidence.get('review_movements', []))
        context['previous_week'] = [{k: w[k] for k in ('name', 'frequency', 'exercises')}
                                    for w in last['prescription']['sessions'] if w.get('week_ordinal', 1) == 1]
        if last['prescription'].get('weekly_prescriptions'):
            context['previous_weekly_prescriptions'] = last['prescription']['weekly_prescriptions']
        context['review'] = {k: last['review'][k] for k in ('action', 'reason', 'notes')}
    request = ('Draft only the base week for current_block. Python applies and audits the weeklyProgression '
               'changes. Keep the requested session names and exercise IDs. '
               if 'weeklyProgression' in policy else 'Generate only the recurring week for current_block, not future phases. ')
    if 'adaptiveBase' in policy:
        request += ('Include every adaptiveBase target once in its named session. Python binds its approved dose '
                    'before review. Keep all other agreed constraints and app-native load progression. ')
    if 'concurrentSchedule' in policy:
        request += ('Use every named concurrentSchedule session exactly once. Omit generated trainingDays so '
                    'Python can assign weekdays. The preview uses ISO weekdays (Monday=1). ')
    return (request + 'Follow the goals in priority '
            'order and the user constraints. Preserve familiar exercises where appropriate. Account for external '
            'sessions in recovery, not as prescribed sessions or strength volume. Suggested volume is a preference, '
            'not permission to violate requirements. Keep progression app-native. Clarify conflicts. '
            + structured + 'Planning data: ' + json.dumps(context, ensure_ascii=False))


def review_block(plan, prescription, feedback, backup=None):
    block = plan['active']
    start = date.fromisoformat(block['start'])
    if not start <= feedback.through <= date.fromisoformat(block['end']):
        raise ValueError('Review date must be within the active block')
    if backup is not None and feedback.completed_sessions is not None:
        raise ValueError('Choose backup or manual session count, not both')
    through = feedback.through.isoformat()
    evidence = (observations(backup, prescription, block['start'], through) if backup is not None else
                dict(source='manual', completed_sessions=feedback.completed_sessions))
    if evidence['completed_sessions'] is None and feedback.fatigue == feedback.performance == 'unknown':
        raise ValueError('No matching training evidence. Supply a manual count or explicit performance or fatigue feedback.')
    from .adaptive_evidence import expected_sessions
    expected = expected_sessions(prescription, block['start'], through)
    if backup is None:
        count = feedback.completed_sessions
        evidence['credited_sessions'] = min(count, expected) if count is not None else None
    evidence['adherence'] = (min(evidence['credited_sessions'], expected) / expected
                             if expected and evidence['credited_sessions'] is not None else None)
    ceiling = block.get('auditTargets', {}).get('maximumSessionSeconds')
    if ceiling and backup is not None:
        evidence['time_budget'] = {
            name: dict(limit_seconds=ceiling, measured=len(values), longest_seconds=max(values),
                       over_limit=sum(value > ceiling for value in values))
            for name, values in evidence.get('session_durations_seconds', {}).items()}
    previous = plan.get('blocks', [])
    prior = previous[-1]['review']['evidence'] if previous else {}
    evidence['response'] = response_summary(evidence, prior)
    if evidence.get('recorded_work_sets') and evidence['credited_sessions']:
        evidence['sets_per_completion'] = round(evidence['recorded_work_sets'] / evidence['credited_sessions'], 2)
    if backup is not None:
        response = evidence['response']
        limited = set(response['repeated_limits']) | {ref for ref, status in response['trends'].items() if status == 'down'}
        evidence['review_movements'] = [d['name'] for d in backup.get('WorkoutStore', {}).get('exerciseDefinitions', [])
                                        if d.get('name') and d.get('id') in limited]
    action, reason = recommend(feedback, evidence, expected)
    complete = attended(evidence['credited_sessions'], expected)
    evidence['dose_response'] = ('recovery_requested' if action == 'recover' else
        'uncertain' if not complete or not evidence.get('sets_per_completion') else
        'review' if feedback.performance == 'declining' or evidence['response']['counts'].get('down') else
        'tolerated' if feedback.fatigue == 'normal' and feedback.performance in ('stable', 'improving')
        else 'uncertain')
    review = dict(**feedback.model_dump(mode='json', exclude={'completed_sessions'}),
                  evidence=evidence, expected_sessions=expected, action=action, reason=reason)
    return dict(block, prescription=prescription, review=review)


def compare_blocks(first, second):
    def metrics(b):
        rx, review = b['prescription'], b['review']
        weeks = {key: rx[key] for key in ('weekly_summary_basis', 'weekly_prescriptions', *_ENDURANCE_TOTALS)
                 if key in rx}
        return dict(number=b['number'], mode=b['mode'], **weeks, weekly_strength_sets=rx['weekly_strength_sets'],
                    weekly_timed_seconds=rx['weekly_timed_seconds'],
                    planned_sessions=review['expected_sessions'], completed_sessions=review['evidence']['completed_sessions'],
                    adherence=review['evidence'].get('adherence'), adaptation=b.get('adaptation', []),
                    performance=review['performance'], fatigue=review['fatigue'],
                    same_load_rep_trends=review['evidence'].get('same_load_rep_trends'),
                    response=review['evidence'].get('response'), dose_response=review['evidence'].get('dose_response'),
                    sets_per_completion=review['evidence'].get('sets_per_completion'))
    left, right = metrics(first), metrics(second)
    changes = {field + '_change': right[field] - left[field]
               for field in _ENDURANCE_TOTALS if field in left and field in right}
    return dict(first=left, second=right, **changes,
                weekly_strength_set_change=right['weekly_strength_sets'] - left['weekly_strength_sets'])


def differences(block, rx, stage='exported'):
    fields = ('weekly_strength_sets', 'weekly_timed_seconds', *_ENDURANCE_GOALS)
    actual = dict(rx)
    if 'weekly_strength_sets' in rx:
        # A reviewed exercise list with no matching goal contributes zero. Intake
        # only has frequency and cannot establish the remaining quantities yet.
        for field in _ENDURANCE_GOALS:
            actual.setdefault(field, 0)
    pairs = [('sessions_per_week', 'frequency')] + [('suggested_' + field, field) for field in fields]
    return {key: {'proposed': block[key], stage: actual[field]} for key, field in pairs
            if field in actual and block.get(key) is not None and block[key] != actual[field]}


def preview_comparison(block, messages, kind):
    from .planning_tools import _latest_result
    if kind == 'requirements':
        _, result = _latest_result(messages, 'set_workout_requirements')
        rx = {'frequency': result['requirements'].get('sessionsPerWeek')}
    else:
        _, result = _latest_result(messages, 'audit_workout_plan')
        from .generation_audit import plan_audit_package
        if weekly := result.get('weeklyPlans'):
            rx = summarize_weeks([plan_audit_package(row['planIndex']) for row in weekly],
                                 [row['label'] for row in weekly])
        else:
            rx = summarize_export(plan_audit_package(result['planIndex']))
        rx.pop('sessions')
    return dict(block=block, preview=rx, differences=differences(block, rx, 'preview'))
