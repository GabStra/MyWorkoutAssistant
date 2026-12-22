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


def _travel(track):
    """Robust extent of an image track (T, 2)."""
    return float(np.linalg.norm(np.percentile(track, 95, axis=0) - np.percentile(track, 5, axis=0)))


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
    return report, tuple(gaps)
