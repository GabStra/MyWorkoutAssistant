"""Where the exported figure lands in the source camera, against where the detector saw the person.

``source_agreement`` compares limb bend and direction; this compares positions, the left/right spread of
paired joints and whether parts the figure holds still are still in the video. One constant image offset
(scene placement) is removed first. A single camera cannot see pure depth error. Known gaps only.
"""
from __future__ import annotations

import numpy as np

SIDES = ("left", "right")
ANCHORS = tuple(f"{side}_{part}" for side in SIDES for part in ("shoulder", "hip"))
CHAINS = {"elbow": ("shoulder", "elbow"), "wrist": ("shoulder", "elbow", "wrist"),
          "knee": ("hip", "knee"), "ankle": ("hip", "knee", "ankle")}
MIN_CONFIDENCE, MIN_COVERAGE = 0.5, 0.25
STILL_FIGURE, MOVING_VIDEO = 0.05, 0.25      # travel as a fraction of the limb length
# Provisional review bounds, fractions of the limb's true length at camera scale. The seven accepted baseline
# outputs reach 0.28 (joint) and 0.42 (spread); none is verified correct, so these never gate.
JOINT_GAP, SPREAD_GAP = 0.30, 0.35
# Degrees the head may point off the face the camera saw, both measured from the trunk. Figures whose head looks
# right stay within 7; the ones visibly tipped were 23 to 33 off.
HEAD_GAP_DEG = 20.0
HEAD_MIN_COVERAGE = 0.5


def _travel(track):
    """Robust extent of an image track (T, 2)."""
    return float(np.linalg.norm(np.percentile(track, 95, axis=0) - np.percentile(track, 5, axis=0)))


def _segments(projected, names, seen, usable):
    """(label, video vectors, figure vectors, share of frames used) of each limb segment and the trunk seen."""
    bones = [(f"{side}_{a}_{b}", (f"{side}_{a}",), (f"{side}_{b}",)) for side in SIDES
             for a, b in (("shoulder", "elbow"), ("elbow", "wrist"), ("hip", "knee"), ("knee", "ankle"))]
    bones.append(("trunk", ("left_hip", "right_hip"), ("left_shoulder", "right_shoulder")))
    for label, start, end in bones:
        if not all(j in seen for j in start + end):
            continue
        keep = np.logical_and.reduce([usable[j] for j in start + end])
        if keep.mean() < MIN_COVERAGE:
            continue
        video = sum(seen[j][0][keep] for j in end) / len(end) - sum(seen[j][0][keep] for j in start) / len(start)
        ours = (sum(projected[keep, names.index(j)] for j in end) / len(end)
                - sum(projected[keep, names.index(j)] for j in start) / len(start))
        yield label, video, ours, float(keep.mean())


def _motion_unexplained(segments):
    """Segment vectors about their own mean, figure minus video, as a share of the video's own motion.

    1.0 is what a still figure scores, so at or above it the figure explains none of the movement. Vectors
    ignore placement, and only the fitted camera orients them, so a rolled or tipped figure scores high.
    """
    missed = moved = 0.0
    for _, video, ours, _ in segments:
        video, ours = video - video.mean(0), ours - ours.mean(0)
        missed += float(np.linalg.norm(ours - video, axis=-1).mean())
        moved += float(np.linalg.norm(video, axis=-1).mean())
    return missed / moved if moved and len(segments) >= 4 else None  # a few limbs do not speak for the body


def _direction_error(segments):
    """(mean over segments, trunk) image angle in degrees between figure and video; None when not observed.

    A segment counts only when seen in at least half the frames, and only in frames where it is drawn at
    half its longest length or more: a foreshortened one has no reliable direction.
    """
    errors = {}
    for label, video, ours, share in segments:
        length = np.linalg.norm(video, axis=-1)
        long = length >= 0.5 * np.percentile(length, 95)
        if share * long.mean() < 0.5:
            continue
        video, ours = video[long], ours[long]
        cross = video[:, 0] * ours[:, 1] - video[:, 1] * ours[:, 0]
        errors[label] = float(np.median(np.abs(np.degrees(np.arctan2(cross, (video * ours).sum(-1))))))
    # half the body's segments, or the mean speaks for a few limbs only
    mean = float(np.mean(list(errors.values()))) if len(errors) >= 4 else None
    return mean, errors.get("trunk")


def _extent(track):
    return float(np.linalg.norm(np.percentile(track, 95, axis=0) - np.percentile(track, 5, axis=0)))


def _limb_motion(segments):
    """Per arm and leg, from its segment vectors: how far the video limb moves (in segment lengths), the figure's
    share of that range, the correlation of the two movements and the most the figure moves beyond the video.

    "Beyond" compares each limb's movement in its own segment lengths, so a video limb that only looks shorter
    than the figure's (a turned or partly hidden arm) does not make the same swing count as a larger one.

    A segment counts only when seen in half the frames, so a hidden limb is not judged.
    """
    totals = {}
    for label, video, ours, share in segments:
        if label == "trunk" or share < 0.5:
            continue
        side, first = label.split("_")[:2]
        length = max(float(np.percentile(np.linalg.norm(video, axis=-1), 95)), 1e-9)
        x, y = video - video.mean(0), ours - ours.mean(0)
        row = totals.setdefault(f"{side}_{'arm' if first in ('shoulder', 'elbow') else 'leg'}", np.zeros((7,)))
        seen, drawn = _extent(video), _extent(ours)
        row[:5] += seen, drawn, (x * y).sum(), (x * x).sum(), (y * y).sum()
        row[5] = max(row[5], seen / length)
        own = max(float(np.percentile(np.linalg.norm(ours, axis=-1), 95)), 1e-9)
        row[6] = max(row[6], drawn / own - seen / length)
    return {limb: {"videoRange": float(most), "rangeRatio": float(drawn / max(seen, 1e-9)),
                   "timing": float(both / max(np.sqrt(a * b), 1e-9)), "excess": float(excess)}
            for limb, (seen, drawn, both, a, b, most, excess) in totals.items()}


def head_error_deg(projected, names, times, obs, seen, usable):
    """Signed median angle between trunk->head in the figure and trunk->face in the video; None when unseen.

    Measured from each one's own trunk, so a camera or a trunk that is turned is not counted again here.
    """
    trunk = [f"{side}_{part}" for side in SIDES for part in ("shoulder", "hip")]
    if obs.head is None or "head" not in names or not all(j in seen for j in trunk):
        return None
    known = obs.head[:, 2] > 0
    if not known.any():
        return None
    scale = np.asarray(obs.similarity) / np.hypot(*obs.similarity)  # the camera orientation ``observed`` uses
    x, y = (np.interp(times, obs.times_s[known], obs.head[known, a]) for a in (0, 1))
    face = np.stack([scale[0] * x + scale[1] * y, scale[1] * x - scale[0] * y], -1)
    keep = np.interp(times, obs.times_s, obs.head[:, 2], left=0.0, right=0.0) >= MIN_CONFIDENCE
    keep &= np.logical_and.reduce([usable[j] for j in trunk])
    if keep.mean() < HEAD_MIN_COVERAGE:
        return None

    def bend(at, head):
        shoulders, hips = ((at(f"left_{p}") + at(f"right_{p}")) / 2 for p in ("shoulder", "hip"))
        a, b = shoulders - hips, head - shoulders
        return np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(-1))

    video = bend(lambda j: seen[j][0], face)
    ours = bend(lambda j: projected[:, names.index(j)], projected[:, names.index("head")])
    off = np.angle(np.exp(1j * (ours - video)))[keep]
    return float(np.degrees(np.median(off)))


def video_match(points, names, times, obs, observed):
    """(diagnostics, known gaps). ``observed(obs, joint, times)`` -> (camera-oriented track, confidence)."""
    scale = float(np.hypot(*obs.similarity))
    projected = (points @ obs.world_to_camera.T)[..., :2] * scale
    seen = {j: observed(obs, j, times) for j in names if j in obs.names}
    usable = {j: (c >= MIN_CONFIDENCE) & np.isfinite(xy).all(-1) for j, (xy, c) in seen.items()}
    residual = [seen[j][0][usable[j]] - projected[usable[j], names.index(j)] for j in ANCHORS if j in seen]
    residual = np.concatenate(residual) if residual else np.empty((0, 2))
    if len(residual) < 6:
        return {"judged": False}, ("video_match_unjudged:trunk_not_seen",)
    projected = projected + np.median(residual, axis=0)

    def length(part):
        ids = [[names.index(f"{side}_{p}") for p in CHAINS[part]] for side in SIDES]
        return scale * float(np.mean([np.median(np.linalg.norm(np.diff(points[:, i], axis=1), axis=-1).sum(-1))
                                      for i in ids]))

    report, gaps = {"judged": True, "joints": {}, "spread": {}}, []
    for part in CHAINS:
        pair = [f"{side}_{part}" for side in SIDES]
        if not all(j in seen for j in pair):
            continue
        size = length(part)
        for joint in pair:
            keep, k = usable[joint], names.index(joint)
            if keep.mean() < MIN_COVERAGE:
                continue
            track, ours = seen[joint][0][keep], projected[keep, k]
            error = float(np.median(np.linalg.norm(ours - track, axis=-1))) / size
            figure, video = _travel(ours) / size, _travel(track) / size
            report["joints"][joint] = {"error": error, "figureTravel": figure, "videoTravel": video}
            if error > JOINT_GAP:
                gaps.append(f"video_mismatch:{joint}:position:{error:.2f}_of_limb")
            if part in ("wrist", "ankle") and figure < STILL_FIGURE and video > MOVING_VIDEO:
                gaps.append(f"video_mismatch:{joint}:held_still_but_moves:{video:.2f}_of_limb")
        both = usable[pair[0]] & usable[pair[1]]
        if both.mean() >= MIN_COVERAGE:
            left, right = (names.index(j) for j in pair)
            video = seen[pair[1]][0][both] - seen[pair[0]][0][both]
            ours = projected[both, right] - projected[both, left]
            error = float(np.median(np.linalg.norm(ours - video, axis=-1))) / size
            report["spread"][part] = error
            if error > SPREAD_GAP:
                gaps.append(f"video_mismatch:{part}s:left_right_spread:{error:.2f}_of_limb")
    head = head_error_deg(projected, names, times, obs, seen, usable)
    report["headErrorDeg"] = head
    report["headOffFace"] = head is not None and abs(head) > HEAD_GAP_DEG
    if report["headOffFace"]:
        gaps.append(f"video_mismatch:head:direction:{abs(head):.0f}deg")
    segments = list(_segments(projected, names, seen, usable))
    report["motionUnexplained"] = _motion_unexplained(segments)
    report["limbMotion"] = _limb_motion(segments)
    report["directionErrorDeg"], report["trunkDirectionErrorDeg"] = _direction_error(segments)
    return report, tuple(gaps)
