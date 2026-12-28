"""Feet that step: where the weight goes, the way a foot takes through the air, and the legs that carry it out.

Used by the reference (``reference.py``) for any movement with stepping feet, and by none without. When each foot
lifts and lands, and where it stands, are the input's.
"""
import mujoco
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation

from ..contacts import runs_cyclic

# how near the standing foot the weight must be as the other one lifts to come back to it, weakest first: one foot can
# only brake, so what has to arrive over it on momentum is lost by a slightly weaker push. Every such demand moves the
# movement away from the input, so none is made unless the simulated body cannot carry the input's own transfer
RETURN_LIMITS_M = (None, .20, .10)
# a chest turned this much further than the input ever turns it is a twist the movement does not have
TWIST_DEG = 5.
HEADING_WEIGHT = 1.
CLOSER = .8  # "comes back": it lands this much nearer the standing foot than it lifted from
SWING_CLEARANCE_M = .04  # how high a stepping foot passes over the floor at mid swing, at least
SWING_PIN = 2.  # weight of the swing path in the pose solve; a planted point's is 4
# the swing knee bends at least this much at mid swing: a straight leg cannot lift its own foot or move it in a line
SWING_KNEE, SWING_KNEE_WEIGHT = np.radians(45), 1.
MAX_REACH = .985  # hip to ankle over the leg's length around a step: the knee keeps the room to push and to lift
REACH_AROUND_S, REACH_WEIGHT = .3, 20.  # how long before and after a step that holds, and how firmly


def sole(M, foot):
    """indices of the heel and toe points of a foot."""
    return [i for i, pt in enumerate(M.points) if pt[1] == foot and pt[0].split('_')[1] in ('heel', 'toe')]


def swings(M, on, foot):
    """runs of frames the stepping foot is in the air; none for one that never stands."""
    return [run for run in runs_cyclic(~on[:, sole(M, foot)].any(1)) if len(run) < len(on)]


def return_rows(M, com, P, on):
    """(row, bound) half planes on the horizontal centre of mass (n,2), stacked as (all x, all z): as a foot lifts to
    come back to the other, the weight is within ``M.step_return_m`` of the one that stays (None: no demand)."""
    limit = getattr(M, 'step_return_m', None)
    if limit is None:
        return []
    n = len(com)
    feet = [sole(M, f'{side}_foot') for side in ('left', 'right')]
    out = []
    for swing, stance in (feet, feet[::-1]):
        for run in runs_cyclic(~on[:, swing].any(1)):
            lift, land = (run[0] - 1) % n, (run[-1] + 1) % n
            if len(run) == n or not on[lift, stance].any():
                continue
            at = lambda t, ids: P[t, ids][:, [0, 2]].mean(0)
            stays = at(lift, stance)
            if np.linalg.norm(at(land, swing) - stays) >= CLOSER * np.linalg.norm(at(lift, swing) - stays):
                continue
            away = com[lift] - stays
            distance = np.linalg.norm(away)
            if distance < 1e-9:
                continue
            u = away / distance
            k = np.eye(n)[lift]
            out.append((np.concatenate([u[0] * k, u[1] * k]), float(u @ stays) + limit))
    return out


def swing_pins(M, P, on, pins):
    """per frame: pins that take a stepping foot from where it lifted to where it lands, over the floor. The instants
    and both places are the input's; the way between starts and ends at rest, which a leg that has just pushed off can
    follow, and clears the floor."""
    out = [[] for _ in range(len(P))]
    nrm = M.surface(P, M.pt_r)[1]
    for foot in sorted(getattr(M, 'stepping', ())):  # a set's order changes with the process: fix it
        ids = sole(M, foot)
        for run in swings(M, on, foot):
            ends = []  # where each point stands before and after: its pin, else where the pose has it
            for t in ((run[0] - 1) % len(P), (run[-1] + 1) % len(P)):
                at = P[t].copy()
                for i, x, *_ in pins[t]:
                    at[i] = x
                ends.append(at[ids])
            tau = (np.arange(len(run)) + 1) / (len(run) + 1)
            along = tau ** 3 * (10 - 15 * tau + 6 * tau * tau)  # minimum jerk
            for t, x, share in zip(run, tau, along):
                path = (1 - share) * ends[0] + share * ends[1]
                # the whole sole by the same amount: its turn is kept
                lift = max(SWING_CLEARANCE_M * np.sin(np.pi * x) ** 2 - M.surface(path, M.pt_r[ids], ids)[0].min(), 0.)
                out[t] += [(i, y + nrm[t, i] * lift, SWING_PIN, None) for i, y in zip(ids, path)]
    return out


def bend_swing_knees(M, on, angles, weight):
    """(angles, weight) of the posture, per frame, with each stepping leg's knee bent while its foot is in the air."""
    angles, weight = angles.copy(), np.repeat(np.atleast_2d(weight), len(angles), axis=0)
    for foot in sorted(getattr(M, 'stepping', ())):
        side = foot.removesuffix('_foot')
        k = next(k for k, (name, *_) in enumerate(M.dofs) if name.startswith(side) and name.endswith('knee_flex'))
        for run in swings(M, on, foot):
            share = np.sin(np.pi * (np.arange(len(run)) + 1) / (len(run) + 1))
            angles[run, M.hq[k]] = np.maximum(angles[run, M.hq[k]], SWING_KNEE * share)
            weight[run, k] = np.maximum(weight[run, k], SWING_KNEE_WEIGHT * share)
    return angles, weight


def around_steps(M, on, fps):
    """(T,) 1 from shortly before a stepping foot lifts to shortly after it lands, eased in and out."""
    around = np.zeros(len(on))
    pad = max(int(round(REACH_AROUND_S * fps)), 1)
    for foot in sorted(getattr(M, 'stepping', ())):
        off = np.zeros(len(on))
        for run in swings(M, on, foot):
            off[run] = 1
        around = np.maximum(around, np.max([np.roll(off, k) for k in range(-pad, pad + 1)], axis=0))
    return gaussian_filter1d(around, pad / 2, mode='wrap')


def reach_rows(M, d, frame):
    """(row, correction, weight) of the pose solve for each leg straighter than ``MAX_REACH`` around a step."""
    around = getattr(M, 'reach', None)
    if around is None:
        return []
    out = []
    for side in ('left', 'right'):
        hip, knee, ankle = (f'{side}_{joint}' for joint in ('hip', 'knee', 'ankle'))
        longest = MAX_REACH * (np.linalg.norm(M.sk.p[hip] - M.sk.p[knee]) + np.linalg.norm(M.sk.p[knee] - M.sk.p[ankle]))
        ends = [M.joint_world(d, name) for name in (hip, ankle)]
        span = np.linalg.norm(ends[0] - ends[1])
        weight = REACH_WEIGHT * around[frame % len(around)]  # the solve runs on past the end of the loop
        if span <= longest or weight <= 0:
            continue
        row = np.zeros(M.m.nv)
        jac = np.zeros((3, M.m.nv))
        for name, point, sign in zip((hip, ankle), ends, (1, -1)):
            mujoco.mj_jac(M.m, d, jac, None, point, M.joint_site[name][0])
            row += sign * (ends[0] - ends[1]) / span @ jac
        out.append((row, longest - span, weight))
    return out


def chest_headings(M, Q):
    """(T, 3, 3) which way the chest faces in each pose."""
    out = []
    for q in Q:
        M.d.qpos[:] = q
        mujoco.mj_kinematics(M.m, M.d)
        out.append(M.d.xmat[M.bid['thorax']].reshape(3, 3).copy())
    return np.array(out)


def heading_rows(M, d, frame):
    """(row, correction, weight) of the pose solve that keeps the chest facing as the movement does: turning the body
    about the vertical is one way it can move its weight, and nothing else in the solve holds it."""
    want = getattr(M, 'heading', None)
    if want is None:
        return []
    chest = M.bid['thorax']
    jac = np.zeros((3, M.m.nv))
    mujoco.mj_jac(M.m, d, None, jac, d.xpos[chest], chest)
    # the solve runs on past the end of the loop
    turn = Rotation.from_matrix(want[frame % len(want)] @ d.xmat[chest].reshape(3, 3).T).as_rotvec()
    return [(jac[1].copy(), turn[1], HEADING_WEIGHT)]


def twist_deg(made, given, names):
    """How far the shoulders of ``made`` turn about the vertical beyond the range ``given`` turns them through."""
    def heading(J):
        line = J[:, names.index('left_shoulder')] - J[:, names.index('right_shoulder')]
        return np.degrees(np.unwrap(np.arctan2(line[:, 0], line[:, 2])))
    low, high, turned = heading(given).min(), heading(given).max(), heading(made)
    turned = turned - 360 * np.round((np.median(turned) - (low + high) / 2) / 360)
    return float(max(turned.max() - high, low - turned.min(), 0))
