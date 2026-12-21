"""Choose review times from regional contact evidence."""
import numpy as np


def regional_review_time(pose, patch, side, dense):
    """Propose one review-only instant, never a support state or anchor."""
    rows = dense["feet"][side]
    states = patch["feet"][side]["states"]
    times = patch["sourceTimesSec"]
    sizes = dense["regionSizes"]
    strongest, selected = 0., None
    prior = {}
    previous_index = None
    clock = np.asarray(times, dtype=float)
    for i, frame in enumerate(pose["frames"]):
        t = frame["sourceTimeSec"]
        j = int(np.searchsorted(clock, t))
        if j and (j == len(times) or abs(times[j-1] - t) < abs(times[j] - t)):
            j -= 1
        if (j >= len(states) or abs(times[j] - t) > 1e-6 or not rows[i]
                or states[j] not in {"full_sole", "toe_only", "heel_only"}):
            prior = {}
            continue
        # A regional minority is a review heuristic, not a calibrated probability.
        # Only challenge a region expected to touch, not an unconstrained one.
        regions = {"full_sole": ("heel", "sole", "toes"), "toe_only": ("toes",),
                   "heel_only": ("heel",)}[states[j]]
        current = {k: .5 - rows[i][k] / sizes[k] for k in regions}
        if previous_index != j - 1:
            prior = {}
        previous_index = j
        for k in current:
            if k not in prior:
                continue
            strength = min(current[k], prior[k])
            if strength > strongest:
                strongest = strength
                selected = t if current[k] >= prior[k] else pose["frames"][i-1]["sourceTimeSec"]
        prior = current
    return selected
