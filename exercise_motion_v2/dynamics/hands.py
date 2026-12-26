"""A hand that rests on a flat surface lies on it palm down, and the body reaches for it.

The observed pose often has such a hand standing on its fingers, the wrist a hand's depth too high: laying it down moves
the wrist down, and an arm that is already straight cannot follow. The shoulder has to come down with it, so the trunk
hinges at the hips (a body in one straight line turns about its feet instead) until the arm is as long as observed.
"""
import numpy as np
from scipy.spatial.transform import Rotation as Rot

# Wrist extension while the hand bears weight (a push-up): larger than the unloaded range, like the lunge ankle (assumed)
EXTENSION_DEG = 90
NEAR = .12        # m: an observed wrist or hand this close to a surface rests on it
TRAVEL = .10      # m: and its wrist stays in one place
STRAIGHT = 30     # deg: hips bent less than this, the body is one line from head to feet
REACH = np.radians(30)  # the most the body turns to reach
DEVIATION = np.radians(25)  # fingers this far off the arm's lean: the wrist's sideways range (30) less a margin
LOOSE = np.radians(5)       # lean across the fingers that needs no turning of the hand


def side_of(name):
    return name.split('_')[0]


def resting_hands(M, spec, bearing, targets):
    """sides whose hand holds nothing and rests, in the input, on a level floor or pad that the exercise says carries it."""
    objects = spec['objects']
    held = {side_of(k) for o in objects if o['kind'] not in ('BENCH', 'RACK') for k in o.get('contacts') or ()}
    carried = {side_of(x) for x in bearing if x.endswith('_hand')}
    carried |= {side_of(j) for o in objects if o['kind'] == 'BENCH' for j in o.get('supportJoints') or ()
                if j.endswith(('_wrist', '_hand'))}
    out = []
    for side in sorted(carried - held):
        wrist, hand = targets[side + '_wrist'], targets[side + '_hand']
        gap, nrm = M.surface((wrist + hand) / 2, np.zeros(len(wrist)))
        if (np.median(np.abs(gap)) < NEAR and np.median(nrm[:, 1]) > .9
                and np.linalg.norm(np.ptp(wrist, axis=0)) < TRAVEL):
            out.append(side)
    return tuple(out)


def seed(M, q, targets, trunk):
    """turn each flat hand's arm in ``q`` to where the solver has to start: straight arm, wrist extended, palm down,
    fingers as the targets point them. From a hanging arm it settles on the hand turned the other way round and bends
    the elbow to make up for it. ``targets``: one frame; ``trunk``: the chest's rotation matrix."""
    pron = np.radians(np.linspace(-80, 75, 63))  # inside the forearm's range on either side
    for side in M.flat_hands:
        along = targets[side + '_hand'] - targets[side + '_wrist']
        along = along * [1, 0, 1] / np.linalg.norm(along[[0, 2]])
        k = 1 if side == 'left' else -1
        x = np.array([0, k, 0.])  # the palm faces the hand body's -k x
        hand = np.column_stack([x, -along, np.cross(x, -along)])
        forearm = hand @ Rot.from_euler('z', -k * EXTENSION_DEG, degrees=True).as_matrix()  # undo the wrist
        # what is left is shared between forearm and upper arm: take the least twist of the shoulder
        upper = (Rot.from_matrix(trunk.T @ forearm) * Rot.from_rotvec(np.outer(pron * k, [0, 1, 0]))).as_quat()
        twist = np.abs((2 * np.arctan2(upper[:, 1], upper[:, 3]) + np.pi) % (2 * np.pi) - np.pi)
        best = int(np.argmin(twist))
        at = M.ball[side][0]
        q[at:at + 4] = upper[best, [3, 0, 1, 2]]
        for i, (name, *_) in enumerate(M.dofs):
            if name.startswith(side + '_'):
                value = dict(elbow_flex=0, forearm_pron=pron[best], wrist_flex=-np.radians(EXTENSION_DEG), wrist_dev=0)
                for key, v in value.items():
                    if name.endswith(key):
                        q[M.hq[i]] = v
    return q


def palm_depth(M, side):
    """m from the wrist-hand line to the face of the palm (the hand body's inward side)."""
    k = 1 if side == 'left' else -1
    wrist = M.sk.p[side + '_wrist']
    return float(np.mean([-k * (M.points[i][3][0] - wrist[0]) + M.pt_r[i] for i in palm_points(M, side)]))


def palm_points(M, side):
    return [i for i, (n, *_) in enumerate(M.points) if n.startswith(side + '_palm_')]


def lay_flat(M, targets, sides):
    """targets with each resting hand flat on its surface, fingers toward the head, and the body turned to reach it."""
    out = {j: v.copy() for j, v in targets.items()}
    level = lambda v: v * [1, 0, 1]
    norm = lambda v: v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)
    mid = lambda part: (targets['left_' + part] + targets['right_' + part]) / 2
    trunk = targets['neck'] - targets['pelvis']
    across = norm(level(targets['right_hip'] - targets['left_hip']))
    ahead = np.cross([0, 1., 0], -across)  # where the body faces, used when the trunk is upright
    lean = level(trunk)
    forward = norm(np.where(np.linalg.norm(lean, axis=1)[:, None] > .1, lean, ahead))
    for side in sides:
        wrist, hand = targets[side + '_wrist'], targets[side + '_hand']
        length = np.linalg.norm(hand - wrist, axis=1)[:, None]
        under = (wrist + hand) / 2
        gap, _ = M.surface(under, np.zeros(len(under)))
        at = wrist.copy()
        at[:, 1] = np.median(under[:, 1] - gap) + palm_depth(M, side)
        out[side + '_wrist'] = at

    # a body hinged at the hips turns about them; one straight line turns about where it stands
    thigh = mid('knee') - targets['pelvis']
    bent = np.degrees(np.arccos(np.clip((norm(thigh) * -norm(trunk)).sum(1), -1, 1)))
    straight = np.median(bent) < STRAIGHT
    pivot = mid('ankle') if straight else mid('hip')
    reach = {s: np.linalg.norm(targets[s + '_shoulder'] - targets[s + '_wrist'], axis=1) for s in sides}
    turns = np.linspace(-REACH, REACH, 241)
    best = []
    for t in range(len(trunk)):
        R = Rot.from_rotvec(turns[:, None] * across[t])
        miss = sum(np.abs(np.linalg.norm(pivot[t] + R.apply(targets[s + '_shoulder'][t] - pivot[t])
                                         - out[s + '_wrist'][t], axis=1) - reach[s][t]) for s in sides)
        best.append(turns[np.argmin(miss + 1e-3 * np.abs(turns))])
    R = Rot.from_rotvec(np.median(best) * across)
    turned = lambda j: pivot + R.apply(targets[j] - pivot)
    above = ('spine1', 'spine2', 'spine3', 'neck', 'head', 'left_shoulder', 'right_shoulder')
    below = ('pelvis', 'left_hip', 'right_hip', 'left_knee', 'right_knee') if straight else ()
    for j in above + below:
        if j in out:
            out[j] = turned(j)
    for side in ('left', 'right'):
        moved = out[side + '_shoulder'] - targets[side + '_shoulder']
        if side in sides:  # the elbow halfway between where its two ends went
            out[side + '_elbow'] = targets[side + '_elbow'] + (moved + out[side + '_wrist'] - targets[side + '_wrist']) / 2
        else:  # a free arm hangs from its shoulder as observed: what it holds keeps its path and stays plumb
            for part in ('elbow', 'wrist', 'hand'):
                out[f'{side}_{part}'] = targets[f'{side}_{part}'] + moved
    for side in sides:
        wrist = out[side + '_wrist']
        way = heading(out[side + '_shoulder'] - wrist, forward)
        length = np.linalg.norm(targets[side + '_hand'] - targets[side + '_wrist'], axis=1)[:, None]
        out[side + '_hand'] = wrist + way * length
    return out, float(np.degrees(np.median(best)))


def heading(arm, forward):
    """(T,3) level direction of a flat hand's fingers: toward the head, as far as the arm over it allows.

    A wrist bent back to 90 degrees under a palm on the floor only lets the arm lean toward the fingers; what it leans
    sideways the fingers have to turn after. ``arm``: wrist to shoulder, (T,3); ``forward``: (T,3) toward the head.
    """
    lean = -np.median(arm, axis=0) * [1, 0, 1]
    tilt = np.arctan2(np.linalg.norm(lean), np.median(arm[:, 1]))
    ahead = np.median(forward, axis=0)
    # signed angle about vertical from ahead to the lean
    off = np.arctan2(ahead[2] * lean[0] - ahead[0] * lean[2], ahead[0] * lean[0] + ahead[2] * lean[2])
    allowed = max(DEVIATION, np.arcsin(min(1., np.sin(LOOSE) / max(np.sin(tilt), 1e-9))) if tilt > LOOSE else np.pi)
    turn = np.sign(off) * max(abs(off) - allowed, 0)
    return np.tile(Rot.from_euler('y', turn).apply(ahead / np.linalg.norm(ahead)), (len(forward), 1))
