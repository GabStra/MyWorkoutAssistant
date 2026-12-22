"""Alternating movements whose second side the camera could not measure.

One side's repetition is cleanly reconstructed; the far side is occluded, so its turn is missing or given
to the wrong limbs. The loop is then that repetition followed by its mirror image, with the far limbs held
at the mirrored rest pose. Everything inferred is marked: low confidence, unobserved, and a known gap.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..alternation import LIMBS, MIN_EXCURSION_RATIO, RESTED, _episodes, _scale, analyse, loop_problem
from ..contracts import PoseTrack
from .clean import enforce_anatomy
from .cycle import MIN_CYCLE_SECONDS

PARTS = {"arm": ("elbow", "wrist", "hand"), "leg": ("knee", "ankle", "foot")}
INFERRED_CONFIDENCE = 0.5


def _other(name: str) -> str:
    if name.startswith(("left_", "right_")):
        side, part = name.split("_", 1)
        return f"{'right' if side == 'left' else 'left'}_{part}"
    return name


def _lateral(points, names) -> np.ndarray:
    axis = np.median(points[:, names.index("left_hip")] - points[:, names.index("right_hip")], axis=0)
    return axis / np.linalg.norm(axis)


def _reflect(vectors, axis):
    return vectors - 2.0 * (vectors @ axis)[..., None] * axis


def _mirror(points, names, axis):
    """The pose seen in the body's sagittal plane, left and right exchanged."""
    root = points[:, names.index("pelvis"), None]
    return root + _reflect(points[:, [names.index(_other(n)) for n in names]] - root, axis)


def _symmetric_loop(rep, names, held):
    """``rep`` (rest to rest) with ``held`` limbs still, followed by its mirror image."""
    axis = _lateral(rep, names)
    rep = rep.copy()
    for limb in held:
        side, kind = limb.split("_")
        anchor, working = LIMBS[limb][0], _other(LIMBS[limb][0])
        for part in PARTS[kind]:
            joint, source = f"{side}_{part}", _other(f"{side}_{part}")
            if joint in names:
                rest = (rep[[0, -1], names.index(source)] - rep[[0, -1], names.index(working)]).mean(axis=0)
                rep[:, names.index(joint)] = rep[:, names.index(anchor)] + _reflect(rest, axis)
    # start and end on one symmetric pose, so the halves and the wrap join without a step
    middle = (rep[:1] + rep[-1:]) / 2
    seam = (middle + _mirror(middle, names, axis)) / 2
    u = np.linspace(0.0, 1.0, len(rep))[:, None, None]
    rep = rep + (1 - u) * (seam - rep[:1]) + u * (seam - rep[-1:])
    return enforce_anatomy(np.concatenate([rep[:-1], _mirror(rep[:-1], names, axis)]), names)


def find_clean_side(points, names, fps) -> tuple[int, int, tuple[str, ...]] | None:
    """(start, stop, held limbs) of the best rest-to-rest repetition of the working side, or None.

    Rest is judged against the other side's usual pose: a limb waiting its turn is at rest, while the
    working limb's own most frequent pose can be the far end of a long hold.
    """
    names = list(names)
    if len(points) < 6 or not np.isfinite(points).all():
        return None
    report = analyse(points, names)
    if not report.groups[0]:
        return None
    working = report.groups[0]  # led by the limb that travels furthest: the best observed one
    held = tuple(_other(limb) for limb in working)
    if set(held) & set(working):
        return None
    axis = _lateral(points, names)

    def relative(limb):
        anchor, end = LIMBS[limb]
        return points[:, names.index(end)] - points[:, names.index(anchor)]

    lead = max(working, key=lambda limb: np.ptp(relative(limb), axis=0).max())
    away = np.linalg.norm(relative(lead) - np.median(_reflect(relative(_other(lead)), axis), axis=0), axis=-1)
    # the far limb is noisy: it only says which end is rest; the working limb's own frames there say where
    resting = relative(lead)[away <= np.percentile(away, 98) / 2]
    if not len(resting):
        return None
    away = np.linalg.norm(relative(lead) - np.median(resting, axis=0), axis=-1)
    reach = float(np.percentile(away, 98))
    if reach < MIN_EXCURSION_RATIO * _scale(points, names):
        return None
    episodes = _episodes(away / reach)
    moving = [names.index(joint) for limb in (*working, *report.shared) for joint in LIMBS[limb]]
    found = []
    for i, (first, stop) in enumerate(episodes):
        if first == 0 or stop == len(points) or stop - first < MIN_CYCLE_SECONDS * fps:
            continue
        before = range(episodes[i - 1][1] if i else 0, first)
        after = range(stop + 1, (episodes[i + 1][0] if i + 1 < len(episodes) else len(points)) + 1)
        starts = [a for a in before if away[a] <= RESTED * reach]
        ends = [b for b in after if away[b - 1] <= RESTED * reach]
        # ends that match each other and are fully at rest, so the repetition keeps its whole range
        found += [(float(np.linalg.norm(points[a, moving] - points[b - 1, moving], axis=-1).max()
                         + away[a] + away[b - 1]), a - b, a, b)
                  for a in starts for b in ends]
    # Every window is put to the gate: the seam cost only orders them, so a cap would drop ones that pass.
    for _, _, start, end in sorted(found):
        if not loop_problem(_symmetric_loop(points[start:end], names, held), names):  # the gate itself
            return start, end, held
    return None


def mirrored_loop(track: PoseTrack, held: tuple[str, ...]) -> PoseTrack:
    """``track`` (the working side's repetition) followed by the other side's inferred one."""
    names = list(track.joint_names)
    joints = _symmetric_loop(track.joints, names, held)
    half, swap = len(track.times_s) - 1, [names.index(_other(n)) for n in names]
    guessed = [names.index(f"{limb.split('_')[0]}_{part}") for limb in held
               for part in PARTS[limb.split("_")[1]] if f"{limb.split('_')[0]}_{part}" in names]

    def doubled(first, second):
        return np.concatenate([first[:half], second[:half]])

    confidence = track.confidence.copy()
    confidence[:, guessed] = INFERRED_CONFIDENCE
    observed = track.observed_joints
    if observed is not None:
        observed = observed.copy()
        observed[:, guessed] = False
        observed = doubled(observed, np.zeros_like(observed))
    contact = track.observed_contact
    if contact:
        contact = {joint: doubled(mask, contact.get(_other(joint), mask)) for joint, mask in contact.items()}
    step = float(track.times_s[-1] - track.times_s[0]) / half
    return replace(track, times_s=np.arange(2 * half) * step, joints=joints,
                   confidence=doubled(confidence, np.full_like(confidence, INFERRED_CONFIDENCE)),
                   observed_joints=observed, observed_contact=contact)


def inferred_clock(meta: dict) -> dict:
    """The inferred half has no frames of its own: it stays on the repetition's last observed one."""
    observed = len(meta["sourceTimesSec"]) - 1
    columns = ("sourceTimesSec", "sourceFrameIndices", "inferenceFrameIndices")
    held = {key: np.concatenate([np.asarray(meta[key])[:observed],
                                 np.full(observed, np.asarray(meta[key])[observed - 1])]) for key in columns}
    return {**meta, **held, "observedFrames": observed}
