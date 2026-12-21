"""Conservative source-image bilateral association, never contact evidence."""
from copy import deepcopy
import math
import statistics


POLICY = "isolated-bilateral-continuity-v1"


def associate_source_pose_frames(frames):
    """Relabel only well-separated, isolated detector reversals.

    Two preceding observations establish velocity, not a screen-left rule.
    Interior corrections additionally require the next raw observation to agree.
    Close approaches, gaps and large motion cannot establish identity: retain
    raw evidence but withhold suspicious joints from canonical consumers.
    No coordinates are interpolated and detector confidence is never increased.
    """
    result = deepcopy(frames)
    if not result:
        return result
    for frame in result:
        if "detectorJoints" in frame:
            frame["joints"] = deepcopy(frame["detectorJoints"])
            frame["jointConfidence"] = deepcopy(frame["detectorJointConfidence"])
    times = [float(frame["sourceTimeSec"]) for frame in result]
    deltas = [b - a for a, b in zip(times, times[1:]) if b > a]
    cadence = statistics.median(deltas) if deltas else 0.
    pairs = sorted({name[5:] for frame in result for name in frame["joints"]
                    if name.startswith("left_") and
                    "right_" + name[5:] in frame["joints"]})

    def distance(a, b):
        return math.dist(a[:2], b[:2])

    def points(frame, names):
        joints, confidence = frame["joints"], frame.get("jointConfidence", {})
        values = [joints.get(name) for name in names]
        if any(value is None or len(value) < 2 or
               not all(math.isfinite(x) for x in value[:2]) or
               confidence.get(name, 0.) < .5
               for name, value in zip(names, values)):
            return None
        return values

    for frame in result:
        frame["detectorJoints"] = deepcopy(frame["joints"])
        frame["detectorJointConfidence"] = deepcopy(frame.get("jointConfidence", {}))
        frame["bilateralAssociation"] = {"policy": POLICY, "pairs": {}}
    for suffix in pairs:
        names = ("left_" + suffix, "right_" + suffix)
        for i, frame in enumerate(result):
            audit = frame["bilateralAssociation"]["pairs"]
            current = points(frame, names)
            audit[suffix] = {"status": "detector_labels_unverified"}
            if current is None or i < 2:
                continue
            previous, older = points(result[i - 1], names), points(result[i - 2], names)
            dt, old_dt = times[i] - times[i - 1], times[i - 1] - times[i - 2]
            if (previous is None or older is None or cadence <= 0. or
                    not 0. < dt <= 1.5 * cadence or not 0. < old_dt <= 1.5 * cadence):
                continue
            separation = min(distance(*previous), distance(*older))
            if separation <= 1e-8:
                continue
            predicted = [[p[k] + (p[k] - o[k]) * dt / old_dt for k in range(2)]
                         for p, o in zip(previous, older)]
            same = max(distance(p, c) for p, c in zip(predicted, current))
            swapped = max(distance(p, c) for p, c in zip(predicted, reversed(current)))
            if same <= .6 * separation or swapped >= same:
                continue
            # Over a coarse sample step, a sharp single-limb acceleration/reversal
            # while the opposite limb remains anchored near its previous position can
            # overshoot linear extrapolation so that ``swapped < same`` even when
            # neither hypothesis matches prediction. That is not a swap signal.
            displacements = [distance(p, c) for p, c in zip(previous, current)]
            if (swapped > separation
                    and min(displacements) < .25 * separation
                    and max(displacements) > .6 * separation):
                continue
            identifiable = (
                swapped < .25 * separation and
                max(distance(p, o) for p, o in zip(previous, older)) < .2 * separation
                and distance(*current) > .6 * separation
            )
            if i + 1 < len(result):
                following_frame = result[i + 1]
                following = points(following_frame, names)
                identifiable = identifiable and (
                    following is not None and 0. < times[i + 1] - times[i] <= 1.5 * cadence
                    and max(distance(c, n) for c, n in zip(reversed(current), following))
                    < .35 * separation
                )
            audit[suffix] = {
                "status": "inferred_swap" if identifiable else "unknown",
                "sameResidual": same, "swapResidual": swapped,
                "referenceSeparation": separation,
                "referenceSourceTimesSec": times[i - 2:i],
                "contactAuthority": False,
            }
            if identifiable:
                joints, confidence = frame["joints"], frame["jointConfidence"]
                left, right = names
                joints[left], joints[right] = joints[right], joints[left]
                confidence[left], confidence[right] = confidence[right], confidence[left]
            else:
                for name in names:
                    frame["joints"].pop(name, None)
                    frame["jointConfidence"].pop(name, None)
    for frame in result:
        for derived, suffix in (("pelvis", "hip"), ("hips", "hip"), ("shoulders", "shoulder")):
            names = ("left_" + suffix, "right_" + suffix)
            if not all(name in frame["joints"] for name in names):
                frame["joints"].pop(derived, None)
                frame["jointConfidence"].pop(derived, None)
    return result
