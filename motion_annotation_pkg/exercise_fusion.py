"""Exercise-specific sensor voting and wrist-cycle interpretation for offline replay."""
from collections import defaultdict
from dataclasses import dataclass
from statistics import median
import re

import numpy as np
from scipy.signal import find_peaks


@dataclass(frozen=True)
class StrokeRun:
    centers: tuple[int, ...]

    @property
    def count(self):
        return len(self.centers)

    @property
    def period(self):
        return median(np.diff(self.centers))


def per_side_ids(node):
    """Only explicit counting cues, not equipment quantities or superset instructions."""
    if isinstance(node, list):
        for child in node:
            yield from per_side_ids(child)
    elif isinstance(node, dict):
        if node.get("type") == "Exercise":
            notes = " ".join(node.get(key) or "" for key in ("placementNotes", "notes"))
            if re.search(r"\b(?:per side|each side|per lato)\b", notes, re.I):
                yield node["id"]
        else:
            for child in node.values():
                yield from per_side_ids(child)


def exercise_key(row):
    return row.get("exerciseDefinitionIdSnapshot") or row.get("recurringExerciseId") or row["exerciseId"]


def workout_priors(backup):
    """Recover imported sessions whose sets have global order and no local timestamps."""
    days = {w["id"]: w["date"] for w in backup["WorkoutHistories"] if w.get("isDone")}
    counts = defaultdict(lambda: defaultdict(list))
    for row in backup["SetHistories"]:
        day = days.get(row.get("workoutHistoryId"))
        reps = row["setData"].get("actualReps")
        if day and not row.get("skipped") and reps and reps > 0:
            counts[exercise_key(row), row["setData"].get("subCategory")][day].append(reps)
    result = {}
    for row in backup["SetHistories"]:
        if not row.get("startTime"):
            continue
        by_day = counts[exercise_key(row), row["setData"].get("subCategory")]
        cutoff = min(row["startTime"][:10], days.get(row.get("workoutHistoryId"), row["startTime"][:10]))
        last = max((day for day in by_day if day < cutoff), default=None)
        if last:
            result[row["id"]] = round(median(by_day[last]))
    return result


def tilt_range(channels, run):
    """Learn a repeatable, large wrist tilt within the active part of a set."""
    if "GRAVITY" not in channels:
        return None
    active = channels["GRAVITY"][:, run.centers[0]:run.centers[-1]]
    low, high = np.percentile(active, [5, 95], axis=1)
    axis = int(np.argmax(high - low))
    if high[axis] - low[axis] >= 2.45:  # one g in scaled channels
        return axis, low[axis], high[axis]
    return None


def recover_paused_cycles(channels, run, templates):
    """Count complete excursions despite pauses that break the tempo detector."""
    current = tilt_range(channels, run)
    if current is None or "GYROSCOPE" not in channels:
        return None
    axis, low, high = current
    spans = [b - a for i, a, b in templates if i == axis
             and max(abs(low - a), abs(high - b)) < 0.25 * (b - a)]
    if len(spans) < 2:
        return None
    # Count the excursion away from the more vertical endpoint.
    direction = 1 if abs(low) > abs(high) else -1
    trace = direction * channels["GRAVITY"][axis]
    peaks, _ = find_peaks(trace, prominence=0.8 * median(spans), distance=12)
    # Setup can cross the same tilt range, but at a different angular speed.
    speed = np.linalg.norm(channels["GYROSCOPE"], axis=0)
    speeds = np.array([speed[max(0, p - 6):p + 7].max() for p in peaks])
    active = speeds[(peaks >= run.centers[0]) & (peaks <= run.centers[-1])]
    if len(active) < 3:
        return None
    typical = median(active)
    peaks = peaks[(speeds > 0.5 * typical) & (speeds < 1.5 * typical)]
    for group in np.split(peaks, np.flatnonzero(np.diff(peaks) > 80) + 1):
        if len(group) > run.count and group[0] <= run.centers[0] + run.period and group[-1] >= run.centers[-1] - run.period:
            return len(group)
    return None


class ExerciseFusion:
    """Learn which measurement views tracked past sets for this athlete and exercise."""

    def __init__(self):
        self.examples = defaultdict(list)

    def predict(self, key, workout, start, runs, channels, prior):
        base = runs["combined"]
        earlier = [(counts, logged, tilt) for other, end, counts, logged, tilt in self.examples[key]
                   if other != workout and end < start]
        if prior and base.count < 0.85 * prior:
            recovered = recover_paused_cycles(channels, base, [t for _, _, t in earlier if t])
            if recovered and abs(recovered - prior) < abs(base.count - prior):
                return recovered, "extended tilt sequence"
        weights = defaultdict(float)
        for name, run in runs.items():
            if not 0.7 <= run.period / base.period <= 1.4:
                continue
            errors = [abs(counts[name] - logged)
                      for counts, logged, _ in earlier if name in counts]
            # Shrink sparse results toward equal weights. Missing views abstain.
            weight = (2 + sum(1 / (1 + e) for e in errors)) / (2 + len(errors))
            weights[run.count] += weight
        winner = max(weights, key=lambda count: (weights[count], count == base.count))
        # Require raw acceleration coverage before replacing the fused estimate
        # with votes from derived channels, which can share the same errors.
        if (weights[winner] <= 1 or abs(winner - base.count) > 2
                or "acceleration" not in runs):
            return base.count, "combined"
        return winner, "sensor vote" if winner != base.count else "combined"

    def observe(self, key, workout, end, runs, logged, channels):
        if logged and logged > 0:
            counts = {k: v.count for k, v in runs.items()}
            self.examples[key].append((workout, end, counts, logged, tilt_range(channels, runs["combined"])))


def alternating_rest(channels, run):
    """Look for a recurring quiet part of the wrist cycle, not just a long set."""
    if not {"GYROSCOPE", "LINEAR_ACCELERATION"} <= channels.keys():
        return False
    energy = np.linalg.norm(np.vstack([channels["GYROSCOPE"], channels["LINEAR_ACCELERATION"]]), axis=0)
    quiet = []
    for left, right in zip(run.centers, run.centers[1:]):
        low, high = np.percentile(energy[left:right], [25, 75])
        quiet.append(high > 1 and low < 0.25 * high)
    return sum(quiet) >= 0.6 * len(quiet)


def interpret_cycles(count, prior, per_side, channels, run):
    if prior and per_side and count % 2 == 0 and abs(count // 2 - prior) <= 2 and count >= 1.6 * prior:
        return count // 2, "paired strokes per side"
    if (prior and not per_side and abs(2 * run.count - prior) <= 1
            and abs(count - prior) > 2 and alternating_rest(channels, run)):
        return 2 * run.count, "inferred alternating sides"
    return count, "wrist cycles"
