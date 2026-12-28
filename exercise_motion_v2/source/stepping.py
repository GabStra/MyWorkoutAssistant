"""Feet that lift, move and replant, read from the detector's 2D ankle tracks.

A planted ankle only jitters (about 0.01 torso lengths); a step carries it a large part of a torso or more. Only
footage with such a relocation is reported: everywhere else the feet keep being treated as before.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .cycle import Cycle, ENDPOINT_GAP_BODY_RATIO, body_scale, phase_bands, smoothed_velocity, whole_clip_cycle

STILL_TORSOS = 0.1      # an ankle ranging less than this over STILL_WINDOW_S is standing
STILL_WINDOW_S = 0.34
PLACE_S = 0.3           # a standing stretch shorter than this is a turn of the motion, not a place
SAME_TORSOS = 0.15      # two standing stretches this close are one place: the foot never left it
STEP_TORSOS = 0.3       # a foot put down this far along the picture was stepped there
STEP_RISE = 0.5         # ...along the floor: a foot that mostly rose or sank rests on something else
UNDER_HIP_TORSOS = 0.8  # a standing foot is at least this far below its hip


@dataclass(frozen=True)
class Steps:
    planted: np.ndarray     # (T, 2) bool, left and right: the foot stands where it was put
    places: np.ndarray      # (T, 2, 2) where it stands (image heights); NaN while it moves
    torso: float

    def same_stance(self, a: int, b: int) -> bool:
        """Both feet standing at frames ``a`` and ``b``, each in the same place."""
        return bool(self.planted[[a, b]].all()
                    and np.linalg.norm(self.places[a] - self.places[b], axis=-1).max() < STEP_TORSOS * self.torso)


def _runs(mask) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False].astype(int)))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def _filled(times, track):
    seen = np.isfinite(track).all(axis=-1)
    if not seen.any():
        return None
    return np.stack([np.interp(times, times[seen], track[seen, k]) for k in (0, 1)], axis=-1)


def _foot(times, ankle, hip, torso):
    """(planted (T,), place (T, 2), stepped) of one ankle."""
    half = STILL_WINDOW_S / 2
    low = np.searchsorted(times, times - half)
    high = np.searchsorted(times, times + half, side="right")
    still = np.array([np.linalg.norm(np.ptp(ankle[a:b], axis=0)) for a, b in zip(low, high)]) < STILL_TORSOS * torso
    held: list[list] = []  # [start, stop, place]
    for a, b in _runs(still):
        place = np.median(ankle[a:b], axis=0)
        cut = a == 0 or b == len(times)  # the recording began or ended here: how long it stood is unknown
        away = held and np.linalg.norm(place - held[-1][2]) >= STEP_TORSOS * torso  # it went there and stopped
        if times[b - 1] - times[a] < PLACE_S and not cut and not away:
            continue
        if held and np.linalg.norm(place - held[-1][2]) < SAME_TORSOS * torso:
            held[-1][1] = b
            held[-1][2] = np.median(ankle[held[-1][0]:b], axis=0)
        else:
            held.append([a, b, place])
    planted, places = np.zeros(len(times), bool), np.full((len(times), 2), np.nan)
    there = [np.linalg.norm(ankle - place, axis=1) < STILL_TORSOS * torso for _, _, place in held]
    for (a, b, place), at in zip(held, there):
        # the still test looks STILL_WINDOW_S around a frame, so it drops the foot's last and first instants on the
        # floor: the foot stands there until it has left the place, and again from the moment it is back on it
        while a > 0 and at[a - 1] and not planted[a - 1]:
            a -= 1
        while b < len(times) and at[b]:
            b += 1
        planted[a:b], places[a:b] = True, place
    down = [np.median(hip[a:b, 1]) < place[1] - UNDER_HIP_TORSOS * torso for a, b, place in held]
    stepped = False
    for (one, under), (two, also) in zip(zip(held, down), zip(held[1:], down[1:])):
        dx, dy = np.abs(two[2] - one[2])
        stepped |= bool(under and also and dx >= STEP_TORSOS * torso and dy <= STEP_RISE * dx)
    return planted, places, stepped


def find_steps(times, ankles, hips, torso: float) -> Steps | None:
    """``ankles`` and ``hips`` (T, 2, 2): left and right in image heights, y down, NaN where unseen.

    None when neither foot is put down somewhere else. A foot that does not step counts as planted all along.
    """
    times = np.asarray(times, float)
    if len(times) < 3 or not torso > 0:
        return None
    feet = []
    for side in range(2):
        ankle, hip = _filled(times, ankles[:, side]), _filled(times, hips[:, side])
        if ankle is None or hip is None:
            return None
        feet.append((ankle, *_foot(times, ankle, hip, torso)))
    # A side view can swap the detector's left and right: two feet exchanging places is that, not two steps.
    stepping = [stepped for *_, stepped in feet]
    if all(stepping):
        first, second = (np.where(planted[:, None], places, ankle) for ankle, planted, places, _ in feet)
        # A camera pan moves both ankles together, with no change of stance.
        if np.linalg.norm(np.ptp(first - second, axis=0)) < STEP_TORSOS * torso:
            return None
        direct = np.linalg.norm(first - first[0], axis=-1) + np.linalg.norm(second - second[0], axis=-1)
        crossed = np.linalg.norm(first - second[0], axis=-1) + np.linalg.norm(second - first[0], axis=-1)
        moved = direct >= STEP_TORSOS * torso
        if moved.any() and np.all(crossed[moved] < STEP_TORSOS * torso):
            return None
    if not any(stepping):
        return None
    planted, places = [], []
    for ankle, standing, where, stepped in feet:
        planted.append(standing if stepped else np.ones(len(times), bool))
        places.append(where if stepped else np.broadcast_to(np.median(ankle, axis=0), ankle.shape))
    return Steps(np.stack(planted, axis=1), np.stack(places, axis=1), float(torso))


def steps_of(times, joints, names) -> Steps | None:
    """``find_steps`` of a detector track: ``joints`` (T, K, 2) over ``names``."""
    names = list(names)
    wanted = [f"{side}_{part}" for part in ("ankle", "hip", "shoulder") for side in ("left", "right")]
    if not set(wanted) <= set(names):
        return None
    ankles, hips, shoulders = (joints[:, [names.index(f"left_{part}"), names.index(f"right_{part}")]]
                               for part in ("ankle", "hip", "shoulder"))
    spans = np.linalg.norm(hips.mean(axis=1) - shoulders.mean(axis=1), axis=-1)
    spans = spans[np.isfinite(spans)]
    return find_steps(times, ankles, hips, float(np.median(spans))) if len(spans) else None


def settled_step(track, fps: float) -> Cycle | None:
    """A full step out and back, cut at the slowest pose in each surrounding home stance.

    A retained reconstruction can have partial neighbouring steps at its ends. Never cut a
    moving foot or offer a shorter cycle contained entirely in the wide stance.
    """
    if len(track.stepping) != 1 or not track.observed_contact:
        return None
    planted = track.observed_contact.get(track.stepping[0])
    if planted is None or len(stances := _runs(planted)) != 3:
        return None
    points, names = track.joints, track.joint_names
    speed = np.linalg.norm(smoothed_velocity(points, fps), axis=-1).mean(axis=1)
    first, away, last = (a + int(np.argmin(speed[a:b])) for a, b in stances)
    width = points[:, names.index("left_foot")] - points[:, names.index("right_foot")]
    tolerance = ENDPOINT_GAP_BODY_RATIO * body_scale(points, names)
    if (np.linalg.norm(width[first] - width[last]) > tolerance
            or np.linalg.norm(width[first] - width[away]) <= tolerance):
        return None
    window = points[first:last + 1]
    if len(window) == len(points) or phase_bands(window[:, names.index("pelvis"), 1]) != ["high", "low", "high"]:
        return None
    cycle = whole_clip_cycle(window, names, fps)
    return Cycle(first, last + 1, cycle.score, cycle.endpoint_gap_m)
