"""Alternating-pair motion: two limb groups that take turns. One owner for source cuts and validation.

A limb is measured from its own shoulder or hip, against its most frequent (rest) position. Everything is
decided by when limbs are away from rest: the two sides of a kind move in step (mostly together) or not, and
the groups are the split that shares the least time.
One-limb-at-a-time, same-side and opposite arm/leg patterns follow from it.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import numpy as np

from .contracts import Check

LIMBS = {f"{side}_{kind}": (f"{side}_{anchor}", f"{side}_{end}")
         for side in ("left", "right") for kind, anchor, end in (("arm", "shoulder", "wrist"), ("leg", "hip", "ankle"))}
ACTIVE, RESTED = 0.5, 0.3         # fraction of a limb's own excursion: hysteresis for one excursion
REST_NEIGHBOURHOOD = 0.15         # positions this close (same fraction) count towards the rest position
MOVING_LIMB_RATIO = 0.35          # a limb moves when its excursion reaches this share of the largest
MIN_EXCURSION_RATIO = 0.1         # ... and this share of the leg length
MAX_OVERLAP = 0.15                # share of the shorter excursion during which both groups may be active
MIN_SIDE_BALANCE = 0.6            # smaller group's excursion over the larger one's
SAME_TIMES = 0.5                  # correlation of two limbs' speeds above which they travel together


@dataclass(frozen=True)
class Alternation:
    groups: tuple[tuple[str, ...], tuple[str, ...]]   # limb names taking turns
    activity: np.ndarray                              # (2, T) 0 = rest, 1 = the group's peak
    episodes: tuple[tuple[tuple[int, int], ...], ...]  # per group: [first, stop) excursions
    balance: float
    overlap: float
    problem: str                                      # "" when the two sides take turns
    shared: tuple[str, ...] = ()                      # limbs whose sides move together on every turn


def _scale(points, names):
    legs = [np.linalg.norm(points[:, names.index(f"{s}_knee")] - points[:, names.index(f"{s}_hip")], axis=1)
            + np.linalg.norm(points[:, names.index(f"{s}_ankle")] - points[:, names.index(f"{s}_knee")], axis=1)
            for s in ("left", "right")]
    return max(0.01, float(np.median(legs)))


def _from_rest(vector):
    """Distance (T,) from the densest position, and the largest such distance."""
    distance = np.linalg.norm(vector - vector[_rest(vector)], axis=-1)
    return distance, float(distance.max())


def _rest(vector):
    """Frame of the most frequent position."""
    spread = np.linalg.norm(vector[:, None] - vector[None], axis=-1)
    radius = REST_NEIGHBOURHOOD * max(float(spread.max()), 1e-9)
    return int(np.argmax((spread <= radius).sum(axis=1)))


def _together(vectors, measured):
    """Measure both sides of a kind from one shared moment when they travel at the same times.

    Each side's own most frequent position can be the opposite end of the same long holds (two hands on one weight
    resting overhead and at the chest), and the two would then read as taking turns. When they travel does not depend
    on where either rests.
    """
    for kind in ("arm", "leg"):
        pair = [f"{side}_{kind}" for side in ("left", "right")]
        step = max(1, len(vectors[pair[0]]) // 60)
        speed = [np.linalg.norm(np.roll(vectors[n], -step, axis=0) - np.roll(vectors[n], step, axis=0), axis=-1)
                 for n in pair]
        if not (min(map(np.std, speed)) > 0 and np.corrcoef(*speed)[0, 1] > SAME_TIMES):
            continue
        at = _rest(np.concatenate([vectors[n] for n in pair], axis=1))
        for name in pair:
            distance = np.linalg.norm(vectors[name] - vectors[name][at], axis=-1)
            measured[name] = (distance, float(distance.max()))
    return measured


def _episodes(activity):
    found, start = [], None
    for i, value in enumerate(activity):
        if start is None and value >= ACTIVE:
            start = i
            while start > 0 and activity[start - 1] > RESTED:
                start -= 1
        elif start is not None and value <= RESTED:
            found.append((start, i))
            start = None
    if start is not None:
        found.append((start, len(activity)))
    return tuple(found)


def _overlap(first, second):
    """Share of the shorter excursion time during which both activity rows are away from rest."""
    a, b = first >= ACTIVE, second >= ACTIVE
    return float((a & b).sum() / max(1, min(a.sum(), b.sum())))


def _combined(share, group):
    return np.max([share[n] for n in group], axis=0)


def _in_step(share, kind):
    """Whether the two sides of a moving ``kind`` are away from rest together more than one at a time."""
    left, right = (share.get(f"{side}_{kind}") for side in ("left", "right"))
    if left is None or right is None:
        return False
    a, b = left >= ACTIVE, right >= ACTIVE
    return int((a & b).sum()) > int((a ^ b).sum())


def _groups(share, moving):
    """The split of the moving limbs whose groups are least often active together; ``moving[0]`` leads.

    Sides that move in step are one unit: splitting them would read a two-sided movement as turns.
    """
    units: list[tuple[str, ...]] = []
    for limb in moving:
        kind = limb.split("_")[1]
        unit = (f"left_{kind}", f"right_{kind}") if _in_step(share, kind) else (limb,)
        if all(limb not in u for u in units):
            units.append(unit)
    splits = []
    for size in range(1, len(units)):
        for chosen in combinations(units[1:], size - 1):
            first = units[0] + sum(chosen, ())
            splits.append((first, tuple(n for n in moving if n not in first)))
    if not splits:
        return tuple(moving), ()
    return min(splits, key=lambda s: _overlap(_combined(share, s[0]), _combined(share, s[1])))


def _shared(share, moving):
    """Limbs of a kind whose two sides move in step while the other kind's sides take turns.

    They work on every turn (both hands on one weight while the legs alternate), so they belong to neither.
    """
    together = {kind: _in_step(share, kind) for kind in ("arm", "leg")
                if {f"left_{kind}", f"right_{kind}"} <= set(moving)}
    if len(together) != 2 or together["arm"] == together["leg"]:
        return ()
    kind = "arm" if together["arm"] else "leg"
    return f"left_{kind}", f"right_{kind}"


def analyse(points: np.ndarray, names) -> Alternation:
    """Split the moving limbs into two groups and say why they do not alternate, if they do not."""
    names = list(names)
    vectors = {limb: points[:, names.index(end)] - points[:, names.index(anchor)]
               for limb, (anchor, end) in LIMBS.items()}
    measured = _together(vectors, {limb: _from_rest(vector) for limb, vector in vectors.items()})
    distance = {n: m[0] for n, m in measured.items()}
    travel = {n: m[1] for n, m in measured.items()}
    floor = max(MOVING_LIMB_RATIO * max(travel.values()), MIN_EXCURSION_RATIO * _scale(points, names))
    moving = [n for n in LIMBS if travel[n] >= floor]
    empty = np.zeros((2, len(points)))
    if not moving:
        return Alternation(((), ()), empty, ((), ()), 0.0, 0.0, "no limb moves")
    share = {n: distance[n] / max(travel[n], 1e-9) for n in moving}
    shared = _shared(share, moving)
    moving = [n for n in moving if n not in shared]
    groups = _groups(share, sorted(moving, key=travel.get, reverse=True))
    if not groups[1]:
        return Alternation(groups, empty, ((), ()), 0.0, 0.0, "only one limb group moves, or all move together")
    activity = np.stack([_combined(share, group) for group in groups])
    episodes = tuple(_episodes(row) for row in activity)
    peaks = [max(travel[n] for n in group) for group in groups]
    balance = min(peaks) / max(peaks)
    overlap = _overlap(*activity)
    sides = [{n.split("_")[0] for n in group if n.endswith("arm")} or
             {n.split("_")[0] for n in group} for group in groups]
    problem = ""
    if len(sides[0]) != 1 or len(sides[1]) != 1 or sides[0] == sides[1]:
        problem = "the two groups are not opposite sides"
    elif balance < MIN_SIDE_BALANCE:
        problem = "one side barely moves compared with the other"
    elif overlap > MAX_OVERLAP:
        problem = "both sides move at the same time"
    return Alternation(groups, activity, episodes, float(balance), overlap, problem, shared)


def loop_problem(points: np.ndarray, names) -> str:
    """Why this clip is not one loop of 'one side, then the other' starting and ending at rest."""
    report = analyse(points, names)
    if report.problem:
        return report.problem
    names = list(names)
    # A limb working on every turn rests where it is while both sides rest: its most frequent position can be
    # the far end of a long hold.
    still = np.all(report.activity <= RESTED, axis=0)
    ends = []
    for anchor, tip in (LIMBS[limb] for limb in report.shared):
        vector = points[:, names.index(tip)] - points[:, names.index(anchor)]
        ends.append(np.linalg.norm(vector - np.median(vector[still], axis=0), axis=-1) if still.any()
                    else _from_rest(vector)[0])
    if np.any(report.activity[:, [0, -1]] > RESTED) or any(np.any(d[[0, -1]] > RESTED * d.max()) for d in ends):
        return "the loop does not start and end at rest"
    counts = [len(e) for e in report.episodes]
    if counts != [1, 1]:
        return f"expected one excursion per side, found {counts[0]} and {counts[1]}"
    return ""


def alternation_check(points: np.ndarray, names) -> Check:
    """Gate for an exported ``alternating_pair`` loop."""
    problem = loop_problem(points, names)
    return Check("alternation" if not problem else f"alternation:{problem}", not problem,
                 float(bool(problem)), 0.0, "alternation")
