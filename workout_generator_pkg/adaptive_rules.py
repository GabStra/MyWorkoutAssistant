"""Bounded changes to weekly volume. The app owns working loads and rep progression."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .weekly_progression import Name, PrescriptionChange, validate_weeks


Dose = Annotated[int | float, Field(gt=0, allow_inf_nan=False)]


class AdaptiveRule(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)

    session: Name
    exerciseReference: Name = Field(description='Stable exercise definition ID in this named session.')
    metric: Literal['numWorkSets', 'durationSeconds', 'targetDistanceMeters', 'targetCalories']
    initial: Dose
    minimum: Dose
    maximum: Dose
    step: Dose = Field(description='Largest change in one reviewed block, in units of the selected metric.')

    @model_validator(mode='after')
    def check_bounds(self):
        if self.exerciseReference.startswith('LIBRARY_'):
            raise ValueError('Use stable definition IDs for adaptive progression.')
        values = (self.minimum, self.initial, self.maximum, self.step)
        if self.metric in ('numWorkSets', 'durationSeconds') and any(type(v) is not int for v in values):
            raise ValueError('Set counts and durations require whole numbers.')
        if self.metric == 'numWorkSets' and max(values) > 20:
            raise ValueError('Set counts cannot exceed 20.')
        if not self.minimum <= self.initial <= self.maximum:
            raise ValueError('Adaptive bounds must include the initial dose.')
        return self

    def matches(self, row):
        return row.get('session') == self.session and row.get('exerciseReference') == self.exerciseReference

    def prescription(self, value):
        return PrescriptionChange(session=self.session, exerciseReference=self.exerciseReference,
                                  **{self.metric: value}).model_dump(exclude_none=True)


def validate_rules(rules):
    if not isinstance(rules, list) or not rules:
        raise ValueError('Provide at least one adaptive rule.')
    parsed = [AdaptiveRule.model_validate(row) for row in rules]
    if len({(rule.session, rule.exerciseReference) for rule in parsed}) != len(parsed):
        raise ValueError('Choose only one adaptive metric per session and exercise.')
    return parsed


def _previous_dose(rule, last, *, verified_only=False):
    """Only carry an override that the athlete actually reached. Each week resets to its base."""
    evidence = last['review']['evidence']
    base = next((row[rule.metric] for row in last.get('adaptiveBase', [])
                 if rule.matches(row) and row.get(rule.metric) is not None), None)
    if base is None:
        return None
    weeks = last.get('weeklyProgression', [])
    if evidence.get('source') == 'manual':
        review = last['review']
        # A partial count cannot identify which occurrences were actually trained.
        required = max(review['expected_sessions'], len(weeks) * last.get('prescription', {}).get('frequency', 1))
        full = (evidence.get('credited_sessions') or 0) >= required
        ordinal = len(weeks) if full and review.get('through') == last.get('end') else 0
    else:
        ordinal = max((row['week'] for row in evidence.get('movement_evidence', [])
                       if rule.matches(row) and row['status'] == 'met'), default=0)
    if 1 <= ordinal <= len(weeks):
        return next((row[rule.metric] for row in weeks[ordinal - 1].get('changes', [])
                     if rule.matches(row) and row.get(rule.metric) is not None), base)
    return None if verified_only else base


def _hold_reason(rule, review, rows, mode, *, restoring):
    from .periodization import attended

    evidence = review['evidence']
    if review.get('fatigue') != 'normal':
        return 'Normal fatigue has not been confirmed.'
    if review.get('external_load') == 'elevated':
        return 'Outside training demand is elevated.'
    if not attended(evidence.get('credited_sessions'), review['expected_sessions']):
        return 'Too few credited sessions to increase the dose.'
    if any(row['status'] == 'missed' for row in rows):
        return 'The prescribed work for this movement was missed.'
    ref = rule.exerciseReference
    # A strength day and a hypertrophy day may share the same exercise definition.
    multiple_sessions = any(row['session'] != rule.session and row['exerciseReference'] == ref
                            for row in evidence.get('movement_evidence', []))
    if multiple_sessions:
        trends = tuple(row.get('same_load_trend') for row in rows)
    else:
        trends = (evidence.get('same_load_by_definition', {}).get(ref),
                  evidence.get('response', {}).get('trends', {}).get(ref))
    if 'down' in trends or 'mixed' in trends:
        return 'Comparable performance for this movement declined or was mixed.'
    if review.get('performance') == 'declining':
        return 'Reported performance declined.'
    if restoring:
        if any(row['status'] != 'met' for row in rows):
            return 'Recovery work for this movement could not be verified.'
        return None
    if mode != 'develop' or review.get('action') != 'develop':
        return 'The next phase or block review calls for holding this dose.'
    if evidence.get('source') == 'manual':
        if review.get('performance') != 'improving':
            return 'Manual review did not confirm improving performance.'
    elif not rows or any(row['status'] != 'met' for row in rows):
        return 'Completed work for this movement could not be verified.'
    elif 'up' not in trends and review.get('performance') != 'improving':
        return 'No improvement confirmed for this movement.'
    return None


def _step(rule, before, direction):
    # Decimal arithmetic retains values such as 0.1 + 0.2 in user-facing prescriptions.
    value = Decimal(str(before)) + direction * Decimal(str(rule.step))
    bounded = max(Decimal(str(rule.minimum)), min(Decimal(str(rule.maximum)), value))
    return int(bounded) if rule.metric in ('numWorkSets', 'durationSeconds') else float(bounded)


def _decision(rule, last, mode, normal, hold):
    if not last:
        return rule.initial, rule.initial, 'establish', 'Start at the approved initial dose.'
    review = last['review']
    evidence = review['evidence']
    rows = [row for row in evidence.get('movement_evidence', []) if rule.matches(row)]
    before = _previous_dose(rule, last)
    if before is None or not rule.minimum <= before <= rule.maximum:
        return rule.initial, rule.initial, 'establish', 'No matching prior dose within the current bounds. Use the approved initial dose.'
    reduced = last.get('mode') in ('recover', 'taper') or last.get('reduced_volume', False)
    if mode in ('recover', 'taper') or review.get('fatigue') == 'high':
        if reduced:
            return before, before, 'hold', 'Maintain the prior reduction without stacking recovery cuts.'
        if before == rule.minimum:
            return before, before, 'hold', 'Already at the approved minimum.'
        return before, _step(rule, before, -1), 'reduce', 'Reduce one step for recovery or taper.'
    if hold:
        return before, before, 'hold', 'The block review calls for keeping the reduced dose.'
    if reason := _hold_reason(rule, review, rows, mode, restoring=reduced):
        return before, before, 'hold', reason
    if reduced:
        if _previous_dose(rule, last, verified_only=True) is None:
            return before, before, 'hold', 'Recovery work for this movement could not be verified.'
        prior = _previous_dose(rule, normal, verified_only=True) if normal and normal is not last else None
        if prior is None or prior <= before:
            return before, before, 'hold', 'No higher verified pre-recovery dose to restore.'
        restored = min(prior, _step(rule, before, 1))
        if restored == before:
            return before, before, 'hold', 'Already at the approved maximum.'
        return before, restored, 'restore', 'Resume toward the verified pre-recovery dose within one approved step.'
    if before == rule.maximum:
        return before, before, 'hold', 'Already at the approved maximum.'
    return before, _step(rule, before, 1), 'increase', 'Attendance, recovery and performance support one bounded increase.'


def propose(rules, last, mode, weeks, *, normal=None, hold=False, maximum_session_seconds=None):
    """Return a reviewable base and absolute overrides. No proposal mutates a prior block."""
    if type(weeks) is not int or weeks < 1:
        raise ValueError('Provide a positive number of weeks.')
    base, decisions = [], []
    durations = last['review']['evidence'].get('session_durations_seconds', {}) if last else {}
    schedule = [dict(label=f'Week {index + 1}', changes=[]) for index in range(weeks)]
    for rule in validate_rules(rules):
        before, after, action, reason = _decision(rule, last, mode, normal, hold)
        if (after > before and maximum_session_seconds is not None
                and any(seconds > maximum_session_seconds for seconds in durations.get(rule.session, []))):
            after, action, reason = before, 'hold', 'A recorded session exceeded the next block’s time limit.'
        delayed = action == 'increase' and weeks > 1
        base.append(rule.prescription(before if delayed else after))
        if delayed:
            for week in schedule[1:]:
                week['changes'].append(rule.prescription(after))
        decisions.append(dict(session=rule.session, exerciseReference=rule.exerciseReference,
                              metric=rule.metric, before=before, after=after, action=action,
                              effectiveWeek=2 if delayed else 1, reason=reason))
    validate_weeks(schedule)
    return dict(adaptiveBase=base, weeklyProgression=schedule, adaptation=decisions)
