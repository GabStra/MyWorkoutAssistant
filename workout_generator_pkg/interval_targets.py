"""Resolve app-native interval targets identically for preview and export."""

from sys import float_info


# Legacy app field names denote percent of heart-rate reserve, never raw BPM or %HRmax.
HR_FIELDS = ('lowerBoundMaxHRPercent', 'upperBoundMaxHRPercent')


def validate_heart_rate_bounds(low, high):
    if low is None and high is None:
        return {}
    if not (type(low) in (float, int) and type(high) in (float, int) and 0 <= low < high <= 100):
        raise ValueError('Provide both heart-rate reserve percentages with 0 <= lower < upper <= 100.')
    return dict(zip(HR_FIELDS, (low, high)))


def heart_rate_target(entry):
    bounds = validate_heart_rate_bounds(*(entry.get(field) for field in HR_FIELDS))
    if bounds and entry.get('exerciseType') not in ('RUNNING', 'COUNTUP', 'COUNTDOWN'):
        raise ValueError('Heart-rate targets require a running or timed exercise.')
    return bounds


def positive_running_value(value):
    return type(value) in (float, int) and 0 < value <= float_info.max


def pace_label(seconds):
    """Display whole-second paces as min:sec, preserving fractional prescriptions."""
    if not float(seconds).is_integer():
        return f'{seconds} s/km'
    minutes, remainder = divmod(int(seconds), 60)
    return f'{minutes}:{remainder:02d}/km'


def weighted_effort(entry):
    if entry.get('targetDistanceMeters') is None:
        return None
    kind = entry['exerciseType']
    if kind not in ('WEIGHT', 'BODY_WEIGHT') and not (
            kind == 'COUNTDOWN' and not entry.get('durationSeconds') and not entry.get('timeInMillis')):
        return None
    distance, weight = entry['targetDistanceMeters'], entry.get('targetWeight')
    def display(value):
        return str(value).removesuffix('.0')

    effort = dict(type='WeightedEffortSet', autoStart=True, autoStop=False,
                  targetDistanceMeters=distance, note=f'{display(distance)} m')
    if weight is not None:
        effort.update(targetWeight=weight, note=f'{display(distance)} m @ {display(weight)} kg')
    return effort


def timed_goals(entry):
    return {field: entry[field] for field in ('targetDistanceMeters', 'targetCalories', 'targetWeight')
            if entry.get(field) is not None}


def running_target(entry):
    prescription = entry.get('runningPrescription')
    distance = entry.get('targetDistanceMeters')
    seconds = entry.get('durationSeconds') or (entry.get('timeInMillis') or 0) / 1000
    if distance is not None and seconds:
        raise ValueError('Running requires exactly one distance or time target.')
    if prescription is None:
        if distance is None and not seconds:
            return None
        prescription = dict(environment=entry.get('environment', 'OUTDOOR'),
                            targetType='DISTANCE' if distance is not None else 'TIME',
                            targetValue=distance if distance is not None else seconds)
    if (not isinstance(prescription, dict) or prescription.get('targetType') not in ('TIME', 'DISTANCE')
            or not positive_running_value(prescription.get('targetValue'))):
        raise ValueError('Running requires a positive distance or duration.')
    if ((distance is not None and (prescription['targetType'] != 'DISTANCE' or distance != prescription['targetValue']))
            or (seconds and (prescription['targetType'] != 'TIME' or seconds != prescription['targetValue']))):
        raise ValueError('Conflicting running stop targets.')
    pace = entry.get('targetPaceSecondsPerKilometer')
    nested = prescription.get('targetPaceSecondsPerKilometer')
    if pace is not None and nested is not None and pace != nested:
        raise ValueError('Conflicting running pace targets.')
    pace = nested if pace is None else pace
    if pace is not None:
        if not positive_running_value(pace):
            raise ValueError('Running pace must be positive finite seconds per kilometer.')
        return dict(prescription, targetPaceSecondsPerKilometer=pace)
    return prescription


def timed_cues(entry):
    """Elapsed seconds reset on each working set. Open-ended goals have no fixed end."""
    cues = entry.get('timedCues', [])
    if not isinstance(cues, list):
        raise ValueError('timedCues must be a list.')
    if not cues:
        return []
    kind = entry.get('exerciseType')
    if kind not in ('COUNTDOWN', 'COUNTUP', 'RUNNING') or weighted_effort(entry):
        raise ValueError('Timed cues require a timer or run.')
    duration = entry.get('timeInMillis') or (entry.get('durationSeconds') or 0) * 1000
    if kind == 'RUNNING':
        prescription = running_target(entry)
        if prescription and prescription['targetType'] == 'TIME':
            duration = prescription['targetValue'] * 1000
    elif entry.get('timedSetPrescriptions'):
        targets = entry['timedSetPrescriptions']
        if not isinstance(targets, list) or any(
                not isinstance(t, dict) or type(t.get('timeInMillis')) is not int for t in targets):
            raise ValueError('Each timed set needs an integer timeInMillis.')
        duration = min((t['timeInMillis'] for t in targets if t['timeInMillis']), default=0)
    previous = -1
    for cue in cues:
        if not isinstance(cue, dict) or set(cue) != {'elapsedSeconds', 'text'}:
            raise ValueError('Each timed cue needs elapsedSeconds and text.')
        at = cue['elapsedSeconds']
        if type(at) is not int or not previous < at <= 2147483647:
            raise ValueError('Cue times must be increasing nonnegative integer seconds.')
        if duration and at * 1000 >= duration:
            raise ValueError('Place each cue before the end of the timed set.')
        if not isinstance(cue['text'], str) or not cue['text'].strip():
            raise ValueError('Cue text cannot be blank.')
        previous = at
    return cues
