"""Priors for what one camera cannot see. Pure numpy on joints + camera, so source refinement could use it too.

One rule: a limb bone's sideways (body left-right) component is measured only as far as that direction lies in the
image. In proportion to how much of it lies along the camera ray, the bone takes the simplest value: none (it moves
in a body-sagittal plane), or, where something holds the end of the limb, one constant offset (mirrored left/right).
Exception: a pair the definition declares mirrored whose two sides were reconstructed (independently) moving
sideways together keeps that motion, as the mirrored mean, in proportion to how well they agree.
"""
import numpy as np

LIMBS = (('shoulder', 'elbow', 'wrist'), ('hip', 'knee', 'ankle'))

def body_lateral(joints, names):
    i = names.index
    x = (joints[:, i('left_hip')] - joints[:, i('right_hip')] + joints[:, i('left_shoulder')] - joints[:, i('right_shoulder')])
    return x / np.linalg.norm(x, axis=1)[:, None]

def unseen(joints, names, depth_axis):
    """(T,) share of the body's left-right direction that lies along the camera ray, 0..1"""
    z = depth_axis / np.linalg.norm(depth_axis)
    return (body_lateral(joints, names) @ z) ** 2

def agreement(joints, names, root, end):
    """0..1: how much of the two ends' sideways (outward) motion is mirrored; nothing when there is hardly any."""
    x = body_lateral(joints, names)
    left, right = (sign * ((joints[:, names.index(f'{s}_{end}')] - joints[:, names.index(f'{s}_{root}')]) * x).sum(1)
                   for s, sign in (('left', 1), ('right', -1)))
    common, apart = (left + right) / 2, (left - right) / 2
    share = common.var() / max(common.var() + apart.var(), 1e-12)
    return float(np.clip((share - .5) / .3, 0, 1) * np.clip((np.ptp(common) - .05) / .05, 0, 1))

def depth_priors(joints, names, depth_axis, held=frozenset(), grip=None, mirrored=frozenset()):
    """held: end joint names fixed by a support or an implement. grip: seen distance between the hands on one implement.
    mirrored: end joint kinds ('wrist', 'ankle') of declared mirrored pairs. Returns (lateral (T,3), weight (T,),
    [(child, parent, target metres along lateral per frame)], {end kind: agreement})."""
    i = names.index; x = body_lateral(joints, names); terms = []
    agreed = {}
    for chain in LIMBS:
        root, mid, end = chain
        w = agreed[end] = agreement(joints, names, root, end) if end in mirrored else 0.
        bones = ((mid, root), (end, mid))
        med = {(side, child): float(np.median(((joints[:, i(f'{side}_{child}')] - joints[:, i(f'{side}_{parent}')]) * x).sum(1)))
               for side in ('left', 'right') for child, parent in bones}
        for side, sign in (('left', 1), ('right', -1)):
            for child, parent in bones:
                if grip is not None and end == 'wrist':
                    half = np.median(np.linalg.norm(joints[:, i('left_shoulder')] - joints[:, i('right_shoulder')], axis=1)) / 2
                    target = sign * (grip / 2 - half) / 2
                elif f'{side}_{end}' in held:
                    left, right = med['left', child], -med['right', child]
                    target = sign * (left + right) / 2 if abs(left - right) < .08 else med[side, child]
                else:
                    target = 0.
                left, right = (((joints[:, i(f'{s}_{child}')] - joints[:, i(f'{s}_{parent}')]) * x).sum(1) for s in ('left', 'right'))
                target = (1 - w) * target + w * sign * (left - right) / 2
                terms.append((i(f'{side}_{child}'), i(f'{side}_{parent}'), target))
    return x, unseen(joints, names, depth_axis), terms, agreed
