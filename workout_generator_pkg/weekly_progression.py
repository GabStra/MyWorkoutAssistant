"""Derive each approved week from one submitted draft without simulating future loads."""

from copy import deepcopy
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .plan_contract import ContractValidationError
from .interval_targets import HR_FIELDS, validate_heart_rate_bounds


Name = Annotated[str, Field(min_length=1)]
Reps = Annotated[int, Field(ge=1, le=100)]
Goal = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class PrescriptionChange(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)

    session: Name = Field(description='Exact name of one session in the base week.')
    exerciseReference: Name = Field(description='Stable exercise definition ID. LIBRARY_n is local to one library.')
    numWorkSets: Annotated[int, Field(ge=1, le=20)] | None = None
    minReps: Reps | None = None
    maxReps: Reps | None = None
    durationSeconds: Annotated[int, Field(gt=0)] | None = None
    targetDistanceMeters: Goal | None = None
    targetPaceSecondsPerKilometer: Goal | None = Field(default=None, description=(
        'Optional absolute pace for an already paced run. Seconds per kilometer, independent of the stop target.'))
    lowerBoundMaxHRPercent: float | None = Field(default=None, ge=0, le=100, description='Lower % HRR, paired with upper.')
    upperBoundMaxHRPercent: float | None = Field(default=None, ge=0, le=100, description='Upper % HRR, paired with lower.')
    targetCalories: Goal | None = None
    restBetweenSetsSeconds: Annotated[int, Field(ge=0, le=1800)] | None = None

    @model_validator(mode='after')
    def check_dose(self):
        if (self.minReps is None) != (self.maxReps is None):
            raise ValueError('Specify both minReps and maxReps.')
        if self.targetDistanceMeters is not None and self.targetCalories is not None:
            raise ValueError('Choose distance or calories for an interval.')
        if self.targetPaceSecondsPerKilometer is not None and self.targetCalories is not None:
            raise ValueError('Running pace is incompatible with a calorie target.')
        validate_heart_rate_bounds(self.lowerBoundMaxHRPercent, self.upperBoundMaxHRPercent)
        interval = any(v is not None for v in (self.durationSeconds, self.targetDistanceMeters,
                                                self.targetCalories, self.targetPaceSecondsPerKilometer, self.lowerBoundMaxHRPercent))
        if self.minReps is not None:
            if self.minReps > self.maxReps or interval or self.restBetweenSetsSeconds is not None:
                raise ValueError('Use an ordered rep range or an interval prescription.')
        elif self.numWorkSets is None and not interval and self.restBetweenSetsSeconds is None:
            raise ValueError('Specify a set count, rep range, interval goal or recovery.')
        return self


class WeekPrescription(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)

    label: Name
    changes: list[PrescriptionChange] = Field(default_factory=list, description=(
        'Absolute prescriptions relative to week one. Omit unchanged exercises. '
        'Change recovery only between straight intervals. Never edit loads, progression or effort.'))


def _week_schema():
    # Inline the single nested model for providers without JSON Schema references.
    schema = WeekPrescription.model_json_schema()
    change = schema.pop('$defs')['PrescriptionChange']
    schema['properties']['changes']['items'] = change
    for model in (schema, change):
        model.pop('title', None)
        for field in model['properties'].values():
            field.pop('title', None)
            field.pop('default', None)
    return schema


WEEKLY_PROGRESSION_SCHEMA = {
    'type': 'array', 'items': _week_schema(),
    'description': ('Ordered weeks with unique labels. Week one is the approved base and must have no changes. '
                    'Each later week starts from that same base. Omitted changes repeat the base, not the prior week. '
                    'Use only agreed doses. Keep superset round counts aligned across all members.'),
}


# Bound by the rolling plan, never authored as an inferred prescription by a provider.
_ADAPTIVE_METRICS = ('numWorkSets', 'durationSeconds', 'targetDistanceMeters', 'targetCalories')
ADAPTIVE_BASE_SCHEMA = {
    'type': 'array', 'minItems': 1,
    'items': {'type': 'object', 'additionalProperties': False,
              'required': ['session', 'exerciseReference'],
              'properties': {key: value for key, value in _week_schema()['properties']['changes']['items']['properties'].items()
                             if key in ('session', 'exerciseReference', *_ADAPTIVE_METRICS)}},
}


def validate_adaptive_base(base, weeks):
    if not weeks:
        raise ContractValidationError('Adaptive targets require a weekly sequence.')
    seen = set()
    for change in base:
        key = change['session'], change['exerciseReference']
        metrics = [field for field in _ADAPTIVE_METRICS if change.get(field) is not None]
        if len(metrics) != 1 or key in seen or key[1].startswith('LIBRARY_'):
            raise ContractValidationError('Use one adaptive metric per session and stable definition ID.')
        seen.add(key)
        PrescriptionChange.model_validate(change)


def _week(row):
    try:
        return WeekPrescription.model_validate(row)
    except ValidationError as error:
        raise ContractValidationError(f'Invalid weeklyProgression prescription: {error}') from error


def validate_weeks(rows):
    if not isinstance(rows, list):
        raise ContractValidationError('weeklyProgression must be a list.')
    weeks = [_week(row) for row in rows]
    if weeks and weeks[0].changes:
        raise ContractValidationError('The first week must keep the approved base unchanged.')
    if len({week.label for week in weeks}) != len(weeks):
        raise ContractValidationError('Weekly prescription labels must be unique.')
    for week in weeks:
        targets = {(change.session, change.exerciseReference) for change in week.changes}
        if len(targets) != len(week.changes):
            raise ContractValidationError(f'{week.label}: duplicate weekly exercise target.')
    return weeks


def _apply_change(item, definition, change, context):
    def reject(message):
        raise ContractValidationError(f'{context}: {message}')

    if change.numWorkSets is not None:
        count = change.numWorkSets
        bounds = item.get('allocationBounds')
        if bounds and not bounds['minimum'] <= count <= bounds['maximum']:
            reject('Working sets fall outside the approved allocation bounds.')
        if any(item.get(key) and len(item[key]) != count for key in ('targetSetPrescriptions', 'timedSetPrescriptions')):
            reject('Cannot resize indexed set prescriptions.')
        if any(note['workSetIndex'] >= count for note in item.get('setTextOverrides', [])):
            reject('The new count would discard a set-specific cue.')
        item['numWorkSets'] = count
    goal = any(item.get(key) is not None for key in ('targetDistanceMeters', 'targetCalories'))
    if change.minReps is not None:
        if goal or definition['exerciseType'] not in ('WEIGHT', 'BODY_WEIGHT'):
            reject('A rep range requires a rep-based movement.')
        if (item['minReps'] < item['maxReps']) != (change.minReps < change.maxReps):
            reject('Switching between a range and fixed reps would change app-native progression.')
        targets = item.get('targetSetPrescriptions') or []
        if item.get('workSetTemplate'):
            targets = [item['workSetTemplate']]
        if any(not change.minReps <= target['reps'] <= change.maxReps for target in targets):
            reject('The range conflicts with an exact rep prescription.')
        item.update(minReps=change.minReps, maxReps=change.maxReps)
    interval = definition['exerciseType'] in ('COUNTDOWN', 'COUNTUP', 'RUNNING')
    if change.restBetweenSetsSeconds is not None:
        if item.get('superset') or not (interval or goal) or item['numWorkSets'] < 2:
            reject('Recovery changes require at least two straight intervals.')
        item['restBetweenSetsSeconds'] = change.restBetweenSetsSeconds
    if change.lowerBoundMaxHRPercent is not None:
        if not interval or any(item.get(field) is None for field in HR_FIELDS):
            reject('An HRR change requires a running or timed base with both heart-rate bounds.')
        item.update(change.model_dump(include=set(HR_FIELDS)))
    if change.targetPaceSecondsPerKilometer is not None and definition['exerciseType'] != 'RUNNING':
        reject('Only running exercises support a pace target.')
    for field in ('durationSeconds', 'targetDistanceMeters', 'targetCalories', 'targetPaceSecondsPerKilometer'):
        value = getattr(change, field)
        if value is None:
            continue
        if field == 'durationSeconds' and (not interval or not item.get(field)):
            reject('Duration changes require a bounded timer.')
        if not item.get(field):
            reject(f'Cannot add or switch interval goals. The base must include {field}.')
        if item.get('timedSetPrescriptions') or item.get('durationProgression') or item.get('progressionMode', 'OFF') != 'OFF':
            reject('Cannot replace indexed timers or app-managed duration progression.')
        item[field] = value


def apply_week(draft, week, equipment):
    """Apply one independently validated prescription to a fresh copy of the base."""
    from .recipe_contracts import library_definitions_by_reference

    result = deepcopy(draft)
    week = _week(week)
    definitions = library_definitions_by_reference(equipment)
    seen = set()
    for change in week.changes:
        context = f'{week.label} / {change.session} / {change.exerciseReference}'
        days = [day for day in result['workouts'] if day['name'] == change.session]
        if len(days) != 1:
            raise ContractValidationError(f'{context}: expected one matching session, found {len(days)}.')
        day = days[0]
        matches = [(index, item, definitions[item['definition_id']])
                   for index, item in enumerate(day['exercises'])
                   if item['definition_id'] in definitions and change.exerciseReference in
                   (item['definition_id'], definitions[item['definition_id']]['id'])]
        if len(matches) != 1:
            raise ContractValidationError(f'{context}: expected one matching exercise, found {len(matches)}.')
        index, item, definition = matches[0]
        key = change.session, index
        if key in seen:
            raise ContractValidationError(f'{context}: duplicate weekly exercise target.')
        seen.add(key)
        if item.get('superset') and any(mode['superset'] == item['superset']
                and (mode.get('amrap') or mode.get('timeCapSeconds')) for mode in day.get('supersetModes', [])):
            raise ContractValidationError(f'{context}: cannot prescribe an exact dose in an unbounded round block.')
        _apply_change(item, definition, change, context)
    for day in result['workouts']:
        rounds = {}
        for item in day['exercises']:
            group = item.get('superset')
            if group and rounds.setdefault(group, item['numWorkSets']) != item['numWorkSets']:
                raise ContractValidationError(
                    f"{week.label} / {day['name']}: change all members of superset {group} to equal round counts.")
    return result


def verify_adaptive_packages(packages, base, progression):
    """Check the actual exercise targets, including the first week, before publishing or reusing."""
    from .generation_audit import EXCLUDED_VOLUME_CATEGORIES
    from .training_rotation import endurance_targets

    validate_adaptive_base(base, progression)
    for package, week in zip(packages, validate_weeks(progression), strict=True):
        changes = {(c.session, c.exerciseReference): c for c in week.changes}
        for target in base:
            key = target['session'], target['exerciseReference']
            metric = next(field for field in _ADAPTIVE_METRICS if target.get(field) is not None)
            changed = getattr(changes.get(key), metric, None)
            expected = target[metric] if changed is None else changed
            days = [d for d in package['workouts'] if d['name'] == key[0]
                    and d.get('enabled', True) and d.get('isActive', True)]
            exercises = [x for day in days for component in day['workoutComponents'] if component.get('enabled', True)
                         for x in component.get('exercises', [component]) if x.get('enabled', True)
                         and x.get('exerciseDefinitionId') == key[1] and x.get('nameOverride') != 'Warm-up']
            if len(days) != 1 or len(exercises) != 1:
                raise ContractValidationError(f'{week.label}: ambiguous or missing adaptive target {key}.')
            exercise = exercises[0]
            work = [s for s in exercise['sets'] if s['type'] != 'RestSet'
                    and s.get('subCategory') not in EXCLUDED_VOLUME_CATEGORIES]
            if metric == 'numWorkSets':
                values = [len(work)]
            else:
                index = ('durationSeconds', 'targetDistanceMeters', 'targetCalories').index(metric)
                values = [endurance_targets(exercise, item)[index] for item in work]
            if not values or any(value != expected for value in values):
                raise ContractValidationError(f'{week.label}: adaptive target {key} requires {metric}={expected}.')
