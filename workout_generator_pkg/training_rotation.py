"""Audit explicitly mapped movement exposures against executable sets in named sessions.

Quality is the intended stimulus. Only the approved dose and movement identity are
verified here. Neither exercise names nor rep ranges establish a physiological effect.
"""

from math import isfinite
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .plan_contract import ContractValidationError


Label = Annotated[str, Field(min_length=1)]
Positive = Annotated[int, Field(gt=0)]
Goal = Annotated[float, Field(gt=0, allow_inf_nan=False)]
_UNITS = ('Reps', 'Seconds', 'DistanceMeters', 'Calories')


class TrainingExposure(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)

    session: Label = Field(description='Exact name of one recurring workout.')
    movement: Label = Field(description='Approved movement or pattern label.')
    quality: Label = Field(description='Training intent, e.g. strength or hypertrophy.')
    exerciseReferences: list[Label] = Field(min_length=1, description=(
        'Approved alternatives for this movement. Prefer stable exercise definition IDs. '
        'LIBRARY_n references apply only to the current library.'))
    minimumSets: Positive
    maximumSets: Positive | None = None
    minimumReps: Positive | None = None
    maximumReps: Positive | None = None
    minimumSeconds: Positive | None = None
    maximumSeconds: Positive | None = None
    minimumDistanceMeters: Goal | None = None
    maximumDistanceMeters: Goal | None = None
    minimumCalories: Goal | None = None
    maximumCalories: Goal | None = None

    @model_validator(mode='after')
    def check_ranges(self):
        if len(set(self.exerciseReferences)) != len(self.exerciseReferences):
            raise ValueError('Duplicate exerciseReferences in training exposure.')
        if len(self._dose_units()) != 1:
            raise ValueError('Specify exactly one per-set target in reps, seconds, distance meters or calories.')
        for unit in ('Sets', self.unit):
            low, high = getattr(self, 'minimum' + unit), getattr(self, 'maximum' + unit)
            if low is not None and high is not None and low > high:
                raise ValueError(f'minimum{unit} cannot exceed maximum{unit}.')
        return self

    def _dose_units(self):
        return [unit for unit in _UNITS
                if getattr(self, 'minimum' + unit) is not None or getattr(self, 'maximum' + unit) is not None]

    @property
    def unit(self):
        return self._dose_units()[0]

    @property
    def rep_based(self):
        return self.minimumReps is not None or self.maximumReps is not None


def _exposure_schema():
    # Keep one definition of the fields. Strict provider tools exclude Pydantic presentation metadata.
    schema = TrainingExposure.model_json_schema()
    schema.pop('title', None)
    for field in schema['properties'].values():
        field.pop('title', None)
        field.pop('default', None)
    return schema


TRAINING_ROTATION_SCHEMA = {
    'type': 'array', 'items': _exposure_schema(),
    'description': ('Explicit session and movement targets. Every working set of the mapped '
                    'exercises must meet one approved per-set range in reps, seconds, meters or calories. '
                    'Assign each exercise to at most one target per session.'),
}


def validate_training_rotation(rows, definition_by_reference=None):
    """Reject ambiguous targets before auditing, including aliases for one definition."""
    if not isinstance(rows, list):
        raise ContractValidationError('trainingRotation must be a list.')
    seen = set()
    validated = []
    for index, row in enumerate(rows):
        try:
            exposure = TrainingExposure.model_validate(row)
        except ValidationError as error:
            raise ContractValidationError(f'Invalid trainingRotation[{index}]: {error}') from error
        for reference in exposure.exerciseReferences:
            identity = (definition_by_reference or {}).get(reference, reference)
            key = exposure.session, identity
            if key in seen:
                raise ContractValidationError(
                    f'Duplicate trainingRotation assignment for {reference} in {exposure.session}.')
            seen.add(key)
        validated.append(exposure)
    return validated


def _positive_goal(value):
    if type(value) in (int, float) and value > 0 and isfinite(value):
        return value
    return None


def endurance_targets(exercise, item):
    """Return prescribed seconds, meters and calories per work set. Never infer one from another."""
    kind = item.get('type')
    if kind == 'RunningSet':
        run = exercise.get('runningPrescription') or {}
        target = _positive_goal(run.get('targetValue'))
        if run.get('targetType') == 'TIME':
            return target, None, None
        if run.get('targetType') == 'DISTANCE':
            return None, target, None
    if kind == 'WeightedEffortSet':
        return None, _positive_goal(item.get('targetDistanceMeters')), None
    if kind in ('TimedDurationSet', 'EnduranceSet'):
        millis = item.get('timeInMillis')
        seconds = millis / 1000 if type(millis) is int and millis > 0 else None
        return seconds, _positive_goal(item.get('targetDistanceMeters')), _positive_goal(item.get('targetCalories'))
    return None, None, None


def _in_range(value, low, high):
    return value is not None and (low is None or value >= low) and (high is None or value <= high)


def _valid_reps(value, exposure):
    return (type(value) is int and value > 0
            and _in_range(value, exposure.minimumReps, exposure.maximumReps))


def _qualifies(exercise, item, exposure):
    if exposure.rep_based:
        return (item.get('type') in ('WeightSet', 'BodyWeightSet')
                and _valid_reps(item.get('reps'), exposure))
    seconds, meters, calories = endurance_targets(exercise, item)
    unit = exposure.unit
    if unit == 'Seconds':
        return _in_range(seconds, exposure.minimumSeconds, exposure.maximumSeconds)
    if unit == 'DistanceMeters':
        return _in_range(meters, exposure.minimumDistanceMeters, exposure.maximumDistanceMeters)
    return _in_range(calories, exposure.minimumCalories, exposure.maximumCalories)


def rotation_dose(workout, row, definition_by_reference=None):
    """Return qualifying sets, conflicting sets and an indeterminate-rounds flag."""
    from .generation_audit import EXCLUDED_VOLUME_CATEGORIES

    exposure = TrainingExposure.model_validate(row)
    aliases = definition_by_reference or {}
    references = {aliases.get(ref, ref) for ref in exposure.exerciseReferences}
    matched = outside = 0
    unbounded = False
    for component in workout.get('workoutComponents', []):
        if component.get('enabled') is False:
            continue
        grouped = component.get('type') == 'Superset'
        members = component.get('exercises', []) if grouped else [component]
        for exercise in members:
            if (exercise.get('type') != 'Exercise' or exercise.get('enabled') is False
                    or exercise.get('nameOverride') == 'Warm-up'):
                continue
            reference = (exercise.get('libraryDefinitionId') or exercise.get('exerciseDefinitionId')
                         or exercise.get('definition_id') or aliases.get(exercise.get('id')))
            if aliases.get(reference, reference) not in references:
                continue
            if grouped and (component.get('amrap') or component.get('timeCapSeconds')):
                unbounded = True
                continue
            # The preview uses maxReps as a placeholder, while the app starts
            # unprescribed sets at minReps. Require the entire range in this case.
            check_range = (exposure.rep_based and 'numWorkSets' in exercise
                           and not exercise.get('targetSetPrescriptions'))
            range_ok = not check_range or all(
                _valid_reps(exercise.get(key), exposure)
                for key in ('minReps', 'maxReps'))
            for item in exercise.get('sets', []):
                if item.get('type') == 'RestSet' or item.get('subCategory') in EXCLUDED_VOLUME_CATEGORIES:
                    continue
                if range_ok and _qualifies(exercise, item, exposure):
                    matched += 1
                else:
                    outside += 1
    return matched, outside, unbounded


def qualifying_sets(workout, row, definition_by_reference=None):
    """Count qualifying sets in a solver candidate before assigning its session."""
    return rotation_dose(workout, row, definition_by_reference)[0]


def audit_training_rotation(report, package, rows, definition_by_reference=None):
    from .generation_audit import add_audit_issue

    aliases = definition_by_reference or {}
    validated = validate_training_rotation(rows, aliases)
    for index, exposure in enumerate(validated):
        path = f'/auditTargets/trainingRotation/{index}'
        days = [day for day in package['workouts'] if day.get('enabled') is not False
                and day.get('isActive') is not False and day.get('name') == exposure.session]
        label = f'{exposure.session} / {exposure.movement} ({exposure.quality})'
        if len(days) != 1:
            add_audit_issue(report, 'training_rotation_session',
                f'{label} requires one named session, found {len(days)}.',
                'Use the approved session name exactly once.', path=path)
            continue
        matched, outside, unbounded = rotation_dose(days[0], exposure, aliases)
        report.setdefault('trainingRotation', []).append(dict(
            session=exposure.session, movement=exposure.movement, quality=exposure.quality,
            qualifyingSets=matched, outsideBounds=outside, unbounded=unbounded))
        if (unbounded or outside or matched < exposure.minimumSets
                or exposure.maximumSets is not None and matched > exposure.maximumSets):
            reason = ('some rounds are time-capped or AMRAP' if unbounded else
                      f'{matched} qualifying sets, {outside} outside the prescribed range')
            add_audit_issue(report, 'training_rotation_mismatch', f'{label}: {reason}.',
                'Use approved exercises with finite work sets meeting the set count and each per-set bound.',
                path=path, actual=matched, target=exposure.model_dump(exclude_none=True))
