"""Rolling plans: deterministic calendar, evidence and block policy; no model or file I/O."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import ceil
from statistics import median
import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Inputs(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class ExternalSession(Inputs):
    activity: str = Field(min_length=1)
    weekday: int | None = Field(default=None, ge=1, le=7, description='ISO weekday, omit for variable day')
    intensity: Literal['easy', 'moderate', 'hard', 'variable'] = 'variable'
    demands: list[str] = Field(default_factory=list, description='Muscle or support keys, e.g. chest, hamstrings, unsupported_trunk. Empty means general demand.')


class Phase(Inputs):
    weeks: int = Field(ge=1)
    focus: str = Field(min_length=1)
    weekly_strength_sets: int | None = Field(default=None, ge=0)
    weekly_timed_seconds: int | None = Field(default=None, ge=0, description='Timed work only; excludes general warmup')
    mode: Literal['establish', 'develop', 'maintain', 'recover', 'taper', 'assess'] = 'develop'


class PlanSpec(Inputs):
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
    event_date: date | None = Field(default=None, description='Optional end-of-plan event; reserve a final taper week')

    @model_validator(mode='after')
    def validate_calendar(self):
        if any(not goal.strip() for goal in self.goals):
            raise ValueError('Specify nonempty goals')
        if self.phases and sum(p.weeks for p in self.phases) != self.weeks:
            raise ValueError('Phase lengths must cover the entire planning horizon')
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
        remaining = spec.weeks - int(bool(spec.event_date))
        while remaining:
            n = min(remaining, spec.block_weeks)
            mode = 'establish' if not phases else 'assess' if n == remaining and not spec.event_date else 'develop'
            phases.append(Phase(weeks=n, mode=mode, focus='; '.join(spec.goals)))
            remaining -= n
        if spec.event_date:
            phases.append(Phase(weeks=1, mode='taper', focus=spec.goals[0]))
    result = []
    start = spec.start_date
    for phase in phases:
        end = start + timedelta(weeks=phase.weeks)
        result.append(dict(start=start.isoformat(), end=(end-timedelta(days=1)).isoformat(),
                           **phase.model_dump(exclude={'weeks'})))
        start = end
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
                timed = sum(s.get('timeInMillis', 0) for s in x['sets']
                            if s['type'] in ('TimedDurationSet', 'EnduranceSet'))
                work = [s for s in x['sets'] if s['type'] in ('WeightSet', 'BodyWeightSet')
                        and s.get('subCategory', 'WorkSet') == 'WorkSet']
                exercises.append(dict(name=x['name'], sets=len(work), timed_seconds=timed / 1000, min_reps=x.get('minReps'),
                                      max_reps=x.get('maxReps')))
        sessions.append(dict(id=workout['id'], global_id=workout.get('globalId'), name=workout['name'],
                             frequency=workout.get('timesCompletedInAWeek') or 1, exercises=exercises))
    if not sessions:
        raise ValueError('No active workouts in export')
    return dict(sessions=sessions, frequency=sum(s['frequency'] for s in sessions),
                weekly_timed_seconds=sum(s['frequency']*sum(x['timed_seconds'] for x in s['exercises']) for s in sessions),
                weekly_strength_sets=sum(s['frequency']*sum(x['sets'] for x in s['exercises']) for s in sessions))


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
    traces = defaultdict(dict)
    strength = defaultdict(dict)
    recorded_sets = 0
    for ref, groups in history.sessions.items():
        for group in groups:
            if group['sessionId'] not in completed:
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
                key = (ref, p['equipmentId'], tuple(sorted(p['requiredAccessoryEquipmentIds'] or [])),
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
    for (ref, *_), daily in traces.items():
        if len(daily) >= 2:
            delta = daily[max(daily)] - daily[min(daily)]
            changes[ref].add('up' if delta > 0 else 'down' if delta < 0 else 'flat')
    trends = Counter(next(iter(v)) if len(v) == 1 else 'mixed' for v in changes.values())
    durations = [s['duration'] for k, s in sessions.items() if k in completed and s.get('durationKnown')
                 and (s.get('duration') or 0) > 0]
    benchmarks = {}
    for key, daily in strength.items():
        values = [daily[d] for d in sorted(daily)]
        if len(values) < 2:
            continue
        identity = hashlib.sha256(json.dumps(key).encode()).hexdigest()
        benchmarks[identity] = dict(definition=key[0], dates=len(values), median=round(median(values), 3),
                                    first=values[0], last=values[-1])
    return dict(source='backup', benchmarks=benchmarks, recorded_work_sets=recorded_sets,
                completed_sessions=len(completed) if sessions else None,
                matched_sessions=len(sessions), same_load_rep_trends=dict(trends),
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
    return (completed or 0) * 5 >= expected * 4


def recommend(feedback, evidence, expected):
    """Conservative policy, not a diagnosis. Missing records do not mean missed training."""
    trends = evidence.get('same_load_rep_trends', {})
    count = evidence['completed_sessions']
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
            or not attended(evidence['completed_sessions'], review['expected_sessions'])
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
    weeks = 1 if mode == 'recover' else spec['block_weeks']
    end = min(date.fromisoformat(phase['end']), start + timedelta(weeks=weeks) - timedelta(days=1))
    normal = next((b for b in reversed(plan['blocks'])
                   if b['mode'] not in ('recover', 'taper') and not b.get('reduced_volume')), last)
    reduced = bool(last) and (last['mode'] in ('recover', 'taper') or bool(last.get('reduced_volume')))
    resuming = reduced and mode not in ('recover', 'taper')
    hold = resuming and hold_reduced_volume(decision)
    if hold:
        why += ' Keep the reduced volume for now.'
    elif resuming and normal is not last:
        why += ' Restore the volume from before the reduction.'

    def suggested(field):
        requested = phase.get(field)
        baseline = normal['prescription'][field] if normal else None
        if not baseline:
            return requested
        if hold or (reduced and mode in ('recover', 'taper')):
            baseline = last['prescription'][field]
        elif mode in ('recover', 'taper'):
            baseline = max(1, round(spec['recovery_volume_percent'] * baseline / 100))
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
                sessions_per_week=spec['sessions_per_week'])
    if hold:
        block['reduced_volume'] = True  # not a baseline for later blocks
    return block


def generation_request(plan):
    last = plan['blocks'][-1] if plan['blocks'] else None
    context = dict(plan={k: plan['spec'][k] for k in ('goals', 'constraints', 'external_sessions', 'event_date')},
                   current_block=next_block(plan))
    if context['current_block']['workload_priority'] == 'time_efficiency':
        context['strategy'] = 'Use the shortest sufficient week. Treat maxima as ceilings, not targets; preserve rest.'
    if last:
        evidence = last['review']['evidence']
        context['response'] = {k: evidence[k] for k in ('sets_per_completion', 'mean_duration_seconds', 'dose_response')
                               if k in evidence}
        response = evidence.get('response', {})
        context['response'].update(scope=response.get('scope'), counts=response.get('counts', {}),
                                   review_movements=evidence.get('review_movements', []))
        context['previous_week'] = [{k: w[k] for k in ('name', 'frequency', 'exercises')}
                                    for w in last['prescription']['sessions']]
        context['review'] = {k: last['review'][k] for k in ('action', 'reason', 'notes')}
    return ('Generate only the recurring week for current_block, not future phases. Follow the goals in priority '
            'order and the user constraints. Preserve familiar exercises where appropriate. Account for external '
            'sessions in recovery, not as prescribed sessions or strength volume. Suggested volume is a preference, '
            'not permission to violate requirements. Keep progression app-native. Clarify conflicts. '
            'Planning data: ' + json.dumps(context, ensure_ascii=False))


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
    expected = ceil(((feedback.through - start).days + 1) * prescription['frequency'] / 7)
    previous = plan.get('blocks', [])
    prior = previous[-1]['review']['evidence'] if previous else {}
    evidence['response'] = response_summary(evidence, prior)
    if evidence.get('recorded_work_sets') and evidence['completed_sessions']:
        evidence['sets_per_completion'] = round(evidence['recorded_work_sets'] / evidence['completed_sessions'], 2)
    if backup is not None:
        response = evidence['response']
        limited = set(response['repeated_limits']) | {ref for ref, status in response['trends'].items() if status == 'down'}
        evidence['review_movements'] = [d['name'] for d in backup.get('WorkoutStore', {}).get('exerciseDefinitions', [])
                                        if d.get('name') and d.get('id') in limited]
    action, reason = recommend(feedback, evidence, expected)
    complete = attended(evidence['completed_sessions'], expected)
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
        return dict(number=b['number'], mode=b['mode'], weekly_strength_sets=rx['weekly_strength_sets'],
                    weekly_timed_seconds=rx['weekly_timed_seconds'],
                    planned_sessions=review['expected_sessions'], completed_sessions=review['evidence']['completed_sessions'],
                    performance=review['performance'], fatigue=review['fatigue'],
                    same_load_rep_trends=review['evidence'].get('same_load_rep_trends'),
                    response=review['evidence'].get('response'), dose_response=review['evidence'].get('dose_response'),
                    sets_per_completion=review['evidence'].get('sets_per_completion'))
    return dict(first=metrics(first), second=metrics(second),
                weekly_strength_set_change=second['prescription']['weekly_strength_sets']
                - first['prescription']['weekly_strength_sets'])


def differences(block, rx, stage='exported'):
    return {key: {'proposed': block[key], stage: rx[field]}
            for key, field in [('sessions_per_week', 'frequency'),
                               ('suggested_weekly_strength_sets', 'weekly_strength_sets'),
                               ('suggested_weekly_timed_seconds', 'weekly_timed_seconds')]
            if field in rx and block[key] is not None and block[key] != rx[field]}


def preview_comparison(block, messages, kind):
    from .planning_tools import _latest_result
    if kind == 'requirements':
        _, result = _latest_result(messages, 'set_workout_requirements')
        rx = {'frequency': result['requirements'].get('sessionsPerWeek')}
    else:
        _, result = _latest_result(messages, 'audit_workout_plan')
        index = result['planIndex']
        sets = {x['id']: x['numWorkSets'] for x in index['exercises']
                if x['exerciseType'] in ('WEIGHT', 'BODY_WEIGHT')}
        timed = {}
        for x in index['exercises']:
            if x['exerciseType'] not in ('COUNTDOWN', 'COUNTUP'):
                continue
            if x.get('timedSetPrescriptions'):
                seconds = sum(t['timeInMillis'] for t in x['timedSetPrescriptions']) / 1000
            else:
                seconds = x['numWorkSets'] * ((x.get('timeInMillis') or 0) / 1000 or x.get('durationSeconds') or 0)
            timed[x['id']] = seconds
        rx = dict(weekly_timed_seconds=sum(w['timesCompletedInAWeek'] * sum(timed.get(i, 0) for i in w['exerciseIds'])
                                          for w in index['workouts']),
                  frequency=sum(w['timesCompletedInAWeek'] for w in index['workouts']),
                  weekly_strength_sets=sum(w['timesCompletedInAWeek'] * sum(sets.get(i, 0) for i in w['exerciseIds'])
                                           for w in index['workouts']))
    return dict(block=block, preview=rx, differences=differences(block, rx, 'preview'))
