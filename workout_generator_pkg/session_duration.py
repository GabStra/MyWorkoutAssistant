"""Estimate elapsed time from the actual executable session, before or after UUID conversion."""

from math import ceil, isfinite


def _positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _set_seconds(exercise, item, tempo, evidence):
    from .session_estimates import time_terms
    from .weekly_refinement import movement_multiplier

    kind = item['type']
    sides = movement_multiplier(exercise)
    if kind in ('WeightSet', 'BodyWeightSet'):
        reps = item.get('reps')
        if not _positive(reps):
            return None
        # The app can progress a recurring prescription up to the approved upper bound.
        high = max(reps, exercise.get('maxReps') or 0)
        if tempo is not None:
            if not _positive(tempo):
                return None
            return ceil(high * sides * tempo) + (20 if exercise.get('intraSetRestInSeconds') is not None else 10)
        return time_terms(dict(exercise, minReps=reps, maxReps=high), evidence)[1]
    if kind in ('TimedDurationSet', 'EnduranceSet'):
        millis = item.get('timeInMillis')
        return ceil(millis * sides / 1000) if _positive(millis) else None
    if kind == 'RunningSet':
        run = exercise.get('runningPrescription') or {}
        seconds = run.get('targetValue')
        if run.get('targetType') == 'TIME' and _positive(seconds):
            return ceil(seconds)
    # No pace assumption for distance, calorie targets or open-ended count-ups.
    return None


def estimate_session(workout, rep_durations=None, timing_evidence=None):
    """Estimate a validated session. Optional timing maps are keyed by occurrence ID.

    minimumSeconds excludes equipment switches and between-block rests so the
    solver can safely sum independent recipe costs before choosing an order.
    Unbounded work prevents certification even if the known portions fit.
    """
    from .session_estimates import SETUP_SECONDS, equipment_key, time_terms

    parts = dict(workSeconds=0, warmupSeconds=0, calibrationSeconds=0, recoverySeconds=0,
                 setupSeconds=0, transitionSeconds=0, timedBlockSeconds=0)
    reasons = []
    previous = None
    for component in workout.get('workoutComponents', []):
        if not component.get('enabled', True):
            continue
        kind = component.get('type')
        if kind == 'Rest':
            parts['transitionSeconds'] += component['timeInSeconds']
            continue
        if kind not in ('Exercise', 'Superset'):
            reasons.append(f'Unsupported component {kind}')
            continue
        grouped = kind == 'Superset'
        members = [x for x in component['exercises'] if x.get('enabled', True)] if grouped else [component]
        cap, cadence = component.get('timeCapSeconds'), component.get('roundDurationSeconds')
        counts = []
        for exercise in members:
            key = equipment_key(exercise)
            if previous is not None and key != previous:
                parts['setupSeconds'] += SETUP_SECONDS
            previous = key
            ref = exercise['id']
            tempo = (rep_durations or {}).get(ref, exercise.get('repDurationSeconds'))
            evidence = {'timingEvidence': (timing_evidence or {}).get(ref, {})}
            sets = exercise.get('sets', [])
            categories = {s.get('subCategory') for s in sets if s['type'] != 'RestSet'}
            if exercise.get('generateWarmUpSets') and 'WarmupSet' not in categories:
                parts['warmupSeconds'] += time_terms(dict(exercise, minReps=1, maxReps=1), evidence)[2]
            calibrate = (exercise.get('requiresLoadCalibration') and 'CalibrationSet' not in categories
                         and exercise.get('loadHistoryPolicy') != 'PRESCRIBED_WEIGHT')
            count = 0
            for item in sets:
                if item['type'] == 'RestSet':
                    if not grouped:  # The app replaces member RestSets with the round schedule.
                        parts['recoverySeconds'] += item['timeInSeconds']
                    continue
                category = item.get('subCategory')
                prep = category in ('WarmupSet', 'CalibrationSet')
                if not prep:
                    count += 1
                seconds = _set_seconds(exercise, item, tempo, evidence)
                side_rest = exercise.get('intraSetRestInSeconds') or 0
                if count == 1 and not prep and calibrate and item['type'] in ('WeightSet', 'BodyWeightSet'):
                    parts['calibrationSeconds'] += (seconds or 0) + side_rest
                if (cap or cadence) and not prep:
                    continue
                if seconds is None:
                    reasons.append(f"{exercise.get('name') or ref} has no bounded duration for {item['type']}")
                    continue
                parts['recoverySeconds'] += side_rest
                if category == 'CalibrationSet':
                    parts['calibrationSeconds'] += seconds
                elif category == 'WarmupSet' or exercise.get('nameOverride') == 'Warm-up':
                    parts['warmupSeconds'] += seconds
                else:
                    parts['workSeconds'] += seconds
            counts.append(count)
        if not counts or not min(counts) or len(set(counts)) > 1:
            reasons.append('Missing work or unequal superset rounds')
        elif cap or cadence:
            slots = len(members) if component.get('cadenceMode') == 'MEMBER' else 1
            parts['timedBlockSeconds'] += cap or cadence * slots * counts[0]
        elif grouped:
            rests = component.get('restSecondsByExercise') or {}
            for i, member in enumerate(members):
                repeats = counts[0] - int(i == len(members) - 1)
                parts['recoverySeconds'] += repeats * rests.get(member['id'], 0)
    total = sum(parts.values())
    return dict(seconds=None if reasons else total, breakdown=parts, reasons=list(dict.fromkeys(reasons)),
                minimumSeconds=total - parts['setupSeconds'] - parts['transitionSeconds'])
