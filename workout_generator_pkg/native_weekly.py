"""Pack approved weeks into independent, app-progressed session sequences."""
from copy import deepcopy

from .domain_ops import _iter_exercise_components
from .prescribed_recurrence import recurring_exercise_uuid, recurring_session_uuid
from .weekly_export import _validate_weeks


_WORKING_SET = {'WEIGHT': 'WeightSet', 'BODY_WEIGHT': 'BodyWeightSet'}


def _track_slots(day, program_key, session_key):
    for slot, exercise in enumerate(_iter_exercise_components({'workouts': [day]})):
        expected = _WORKING_SET.get(exercise['exerciseType'])
        if not expected:
            continue
        exercise['recurringExerciseId'] = recurring_exercise_uuid(program_key, session_key, str(slot))
        sets = exercise['sets']
        working = [item for item in sets if item['type'] != 'RestSet']
        prescribed = exercise.get('loadHistoryPolicy') == 'PRESCRIBED_WEIGHT'
        if working and all(item['type'] == expected for item in working):
            if not prescribed:
                exercise['loadHistoryPolicy'] = 'LAST_WORKING_LOAD'
        elif (prescribed and sets) or exercise.get('loadHistoryPolicy') == 'LAST_WORKING_LOAD':
            raise ValueError('Load history requires compatible working sets.')


def combine_weeks(packages, labels):
    """Keep compiled occurrence IDs and scope new family IDs to this export."""
    if not packages or len(packages) != len(labels):
        raise ValueError('Provide a package and label for every week.')
    _validate_weeks(packages, labels)
    first = packages[0]
    program_key = first['workouts'][0]['id']
    result = deepcopy({k: v for k, v in first.items() if k != 'workouts'})
    result['name'] = first['name'].removesuffix(' — ' + labels[0])
    result['workouts'] = []
    for ordinal, (package, label) in enumerate(zip(packages, labels, strict=True), 1):
        if package.get('schemaVersion') != 2 or any(package.get(key) != first.get(key) for key in
                ('exerciseDefinitions', 'exerciseMovements', 'equipments', 'accessoryEquipments')):
            raise ValueError('Native weeks require the same schema-v2 library and equipment.')
        for index, day in enumerate(deepcopy(package['workouts'])):
            if day.get('recurringSessionId') or day.get('timesCompletedInAWeek') not in (None, 1):
                raise ValueError('Native weekly progression requires one occurrence per session per week.')
            session_key = str(index)
            day.update(order=len(result['workouts']), timesCompletedInAWeek=None,
                       recurringSessionId=recurring_session_uuid(program_key, session_key),
                       nativeWeeklyProgression=True, prescriptionOrdinal=ordinal, prescriptionLabel=label)
            _track_slots(day, program_key, session_key)
            result['workouts'].append(day)
    return result


def split_weeks(package):
    """Return weekly views and labels for summary/reuse, or two empty lists for ordinary plans."""
    days = package.get('workouts', [])
    if not any(day.get('nativeWeeklyProgression') for day in days):
        return [], []
    groups = {}
    for day in days:
        ordinal = day.get('prescriptionOrdinal')
        if (day.get('nativeWeeklyProgression') is not True or not day.get('recurringSessionId')
                or type(ordinal) is not int or ordinal < 1):
            raise ValueError('Invalid native weekly occurrence.')
        groups.setdefault(ordinal, []).append(day)
    packages, labels = [], []
    baseline = None
    metadata = {k: v for k, v in package.items() if k != 'workouts'}
    for ordinal, week in enumerate(sorted(groups), 1):
        workouts = sorted(groups[week], key=lambda day: day['order'])
        label = workouts[0].get('prescriptionLabel')
        families = [day['recurringSessionId'] for day in workouts]
        if (week != ordinal or not isinstance(label, str) or any(day.get('prescriptionLabel') != label for day in workouts)
                or len(set(families)) != len(families) or (baseline is not None and families != baseline)):
            raise ValueError('Native weekly plans require matching sessions and consistent labels.')
        baseline = families
        view = deepcopy(dict(metadata, name=package['name'] + ' — ' + label, workouts=workouts))
        for order, day in enumerate(view['workouts']):
            day.update(order=order, timesCompletedInAWeek=1)
        packages.append(view)
        labels.append(label)
    _validate_weeks(packages, labels)
    return packages, labels
