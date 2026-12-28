"""Reference: retarget to the anatomical model, derive the contact schedule, filter the centre of mass."""
import numpy as np
import mujoco
from scipy.ndimage import gaussian_filter1d, binary_opening, binary_closing
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation as Rot

from ..contacts import runs_cyclic
from .humanoid import FOOT_PITCH, GROUP_OF_JOINT, TWIST_LIMIT, frame, mquat
from . import hands, statics
from .rig import frame_of, norm
from .solver import proxsuite

# the input's spine follows the observed spine: it is tracked; the pull to neutral only fills what positions leave open
IKW = dict(pelvis=1., spine1=2., spine2=2., spine3=2., neck=.7, head=.35)
# pull of each vertebral angle toward neutral; only large hip-to-neck geometry overrides it
SPINE_PRIOR = dict(lumbar_flex=.08, lumbar_side=.08, lumbar_rot=.1, thoracic_flex=.08, thoracic_side=.08, thoracic_rot=.1,
                   neck_flex=.08, neck_side=.08, neck_rot=.08,
                   girdle_elev=.5, girdle_prot=.5)  # keep each collar near its observed angle
STRAIGHT_ARM = .25   # sine of the elbow bend under which an arm shows no plane to fold it in
SEED_GAIN_M = .03    # how much closer a folded start has to settle before it replaces the hanging one
for _s in ('left', 'right'):
    IKW.update({f'{_s}_{j}': w for j, w in dict(hip=1., knee=1., ankle=1., foot=.6, shoulder=.5, elbow=.8, wrist=1., hand=.4).items()})


def turning(M, n, samples=None):
    """what the cranks add over one loop, (n, nq): they keep going round, so their angle is not periodic. Everything
    periodic is done with this taken out. ``samples`` beyond ``n`` carry on past the loop."""
    at = np.arange(n if samples is None else samples)
    out = np.zeros((len(at), M.m.nq))
    for g in M.guides:
        if g.get('turns'):
            out[:, g['qadr']] = 2 * np.pi * g['turns'] * at / n
    return out


def ik(M, targets, pins=None, com=None, q0=None, iters=None, axes=None, posture=None, com_w=6.):
    """periodic clip: solve past the end and cross-fade, so the loop seam is continuous."""
    T = len(next(iter(targets.values())))
    k = max(T // 3, 2)
    wrap = lambda v: np.concatenate([v, v[:k]])
    if q0 is None:
        q0 = folded_start(M, targets, axes)
    Q = ik_line(M, {j: wrap(v) for j, v in targets.items()}, None if pins is None else pins + pins[:k],
                None if com is None else wrap(com), q0, iters,
                None if axes is None else {n: wrap(v) for n, v in axes.items()},
                None if posture is None else (wrap(posture[0]), wrap(posture[1]) if posture[1].ndim == 2 else posture[1],
                                              posture[2]), com_w)
    out = Q[:T].copy()
    Q[T:] -= turning(M, T, T + 1)[T]  # past the end a crank is whole turns further on
    for t in range(k):
        x = t / k
        a, b = Q[T + t], Q[t].copy()
        dq = np.zeros(M.m.nv)
        mujoco.mj_differentiatePos(M.m, dq, 1.0, a, b)
        q = a.copy()
        mujoco.mj_integratePos(M.m, q, dq, x * x * (3 - 2 * x))
        out[t] = q
    return out


def folded_start(M, targets, axes=None):
    """The settled first frame from arms folded the way their elbows and hands are seen, where that fits clearly
    better than from arms hanging straight down; else None. From hanging arms the solver can stop short of an arm
    folded back or behind the shoulder: the elbow locks at its stop, or the trunk turns after the hand."""
    t = {k: v[0] for k, v in targets.items()}
    root = frame(t['left_hip'] - t['right_hip'], t['spine2'] - t['pelvis'])
    hanging = M.m.qpos0.copy()
    hanging[:3], hanging[3:7] = t['pelvis'], mquat(root)
    hanging[M.hq] = np.clip(0, M.lo, M.hi)
    folded = hanging.copy()
    bent = False
    for side in M.ball:
        seen = seen_arm(targets, side, 0)
        if seen is not None:
            fold_arm(M, folded, side, root, seen)
            bent = True
    if not bent:
        return None
    for start in (hanging, folded):  # a flat hand's arm starts where it has to end up, whatever the other does
        hands.seed(M, start, t, root)
    first = {j: v[:1] for j, v in targets.items()}
    first_axes = None if axes is None else {n: v[:1] for n, v in axes.items()}

    def settle(start):
        q = ik_line(M, first, q0=start, axes=first_axes)[0]
        M.d.qpos[:] = q
        mujoco.mj_kinematics(M.m, M.d)
        miss = [np.linalg.norm(M.joint_world(M.d, j) - x) for j, x in t.items()
                if j.endswith(('shoulder', 'elbow', 'wrist', 'neck'))]
        return q, float(np.mean(miss))

    (q, miss), (_, plain) = settle(folded), settle(hanging)
    return q if miss < plain - SEED_GAIN_M else None


def seen_arm(targets, side, f):
    """(upper arm direction, forearm's direction across it, elbow bend) the targets show at frame ``f``, or None where the
    arm is missing or too straight to show a plane."""
    parts = [f'{side}_{p}' for p in ('shoulder', 'elbow', 'wrist')]
    if not all(p in targets for p in parts):
        return None
    shoulder, elbow, wrist = (targets[p][f] for p in parts)
    upper, lower = ((v / max(np.linalg.norm(v), 1e-9)) for v in (elbow - shoulder, wrist - elbow))
    across = lower - (lower @ upper) * upper
    if np.linalg.norm(across) < STRAIGHT_ARM:
        return None
    return upper, across / np.linalg.norm(across), np.arccos(np.clip(upper @ lower, -1, 1))


def fold_arm(M, q, side, parent, seen):
    """turn one arm of ``q`` the way ``seen_arm`` shows it; ``parent``: orientation of the body the shoulder turns in."""
    upper, across, bend = seen
    a = M.ball[side][0]
    k = [d[0] for d in M.dofs].index(side + '_forearm_elbow_flex')
    q[a:a + 4] = mquat(parent.T @ np.column_stack([np.cross(-upper, across), -upper, across]))
    q[M.hq[k]] = np.clip(bend, M.lo[k], M.hi[k])


def unlock_elbows(M, q, targets, f):
    """A straight arm gives the solver no direction to bend it again (the wrist's distance does not change to first
    order), and its shoulder may by then be turned so the elbow cannot fold the observed way. So one frame that
    straightens an arm would keep it straight through every later one. Where ``q`` has an arm straight that the
    input shows bent, frame ``f`` starts from the arm as observed."""
    names = [d[0] for d in M.dofs]
    for side in M.ball:
        seen = seen_arm(targets, side, f)
        if seen is None or q[M.hq[names.index(side + '_forearm_elbow_flex')]] >= np.arcsin(STRAIGHT_ARM):
            continue
        M.d.qpos[:] = q
        mujoco.mj_kinematics(M.m, M.d)
        ball = next(j for j in range(M.m.njnt) if M.m.jnt_qposadr[j] == M.ball[side][0])
        fold_arm(M, q, side, M.d.xmat[M.m.body_parentid[M.m.jnt_bodyid[ball]]].reshape(3, 3), seen)


def girdle_seen(M, targets):
    """{dof: (T,) angle} of each collar bone as the targets turn it on the upper chest."""
    chest = frame_of(targets['left_collar'] - targets['right_collar'], targets['neck'] - targets['spine3'])
    out, names = {}, [n for n, *_ in M.dofs]
    for side, sign in (('left', 1), ('right', -1)):
        raised, forward = (names.index(f'{side}_girdle_girdle_{n}') for n in ('elev', 'prot'))
        b = norm(M.sk.p[side + '_shoulder'] - M.sk.p[side + '_collar'])
        v = norm(np.einsum('tji,tj->ti', chest, targets[side + '_shoulder'] - targets[side + '_collar']))
        # the bone turns by the protraction first (about the chest's up), then by the elevation (about its forward)
        reach = np.hypot(b[0], b[2])
        z = np.clip(v[:, 2], -reach, reach)
        turned = np.arctan2(z, np.copysign(np.sqrt(reach**2 - z**2), b[0]))  # on the side the bone is already on
        swing = np.angle(np.exp(1j * (np.arctan2(b[2], b[0]) - turned)))
        u = np.stack([reach * np.cos(turned), np.full(len(v), b[1])], axis=-1)
        lift = np.arctan2(v[:, 1], v[:, 0]) - np.arctan2(u[:, 1], u[:, 0])
        lift = np.angle(np.exp(1j * lift))
        for i, angle in ((raised, sign * lift), (forward, -sign * swing)):
            out[i] = np.clip(angle, M.lo[i], M.hi[i])
    return out


def axis_error(data, body, angular_jacobian, component=1):
    """Component of a segment’s transverse axis and its angular Jacobian."""
    axis = data.xmat[body].reshape(3, 3)[:, 0]
    derivative = np.cross(angular_jacobian.T, axis)
    if np.isscalar(component):
        return axis[component], derivative[:, component]
    return axis @ component, derivative @ component


def arm_symmetry_error(M, data):
    """Reflect paired joint positions across the fixed sagittal plane, leaving spread and reach free."""
    lateral, centre = M.arm_plane
    sign = np.ones(3)
    sign[lateral] = -1
    errors, rows = [], []
    for part in ('shoulder', 'elbow', 'wrist', 'hand'):
        left, right = 'left_' + part, 'right_' + part
        a, b = M.joint_world(data, left), M.joint_world(data, right)
        ja, jb = np.zeros((3, M.m.nv)), np.zeros((3, M.m.nv))
        mujoco.mj_jac(M.m, data, ja, None, a, M.joint_site[left][0])
        mujoco.mj_jac(M.m, data, jb, None, b, M.joint_site[right][0])
        error = a - sign * b
        error[lateral] -= 2 * centre
        errors.append(error)
        rows.append(ja - sign[:, None] * jb)
    return np.concatenate(errors), np.vstack(rows)


def ankle_depth_error(M, data, depth):
    """Signed separation along the fore-aft axis, shared by pose planning and swing control."""
    jac = np.zeros((3, M.m.nv))
    row = np.zeros(M.m.nv)
    gap = 0.
    for joint, sign in (('left_ankle', 1), ('right_ankle', -1)):
        point = M.joint_world(data, joint)
        mujoco.mj_jac(M.m, data, jac, None, point, M.joint_site[joint][0])
        gap += sign * point[depth]
        row += sign * jac[depth]
    return gap, row


def ik_line(M, targets, pins=None, com=None, q0=None, iters=None, axes=None, posture=None, com_w=6.):
    """targets: (T, joint names) dict of arrays; pins: per frame list of (point index, position, weight)."""
    m, d = M.m, M.d
    T = len(next(iter(targets.values())))
    nv = m.nv
    Q = np.zeros((T, m.nq))
    q = m.qpos0.copy() if q0 is None else q0.copy()
    if q0 is None:  # root from the first frame's hip and trunk axes
        t = {k: v[0] for k, v in targets.items()}
        R = frame(t['left_hip'] - t['right_hip'], t['spine2'] - t['pelvis'])
        q[:3] = t['pelvis']
        q[3:7] = mquat(R)
        q[M.hq] = np.clip(0, M.lo, M.hi)
        hands.seed(M, q, t, R)
    collar = girdle_seen(M, targets) if posture is None else {}
    jac = np.zeros((3, nv))
    for f in range(T):
        n = iters or (60 if f == 0 else 14)
        if f:  # the first frame is folded_start's: it keeps a folded seed only where that fits better
            unlock_elbows(M, q, targets, f)
        qprev = q.copy()
        for it in range(n):
            d.qpos[:] = q
            mujoco.mj_kinematics(m, d)
            mujoco.mj_comPos(m, d)
            A, b = [], []
            for j, x in targets.items():
                if j.endswith('_collar'):
                    continue  # it only says how the chest and collar bone lie: see girdle_seen
                body = M.joint_site[j][0]
                pos = M.joint_world(d, j)
                mujoco.mj_jac(m, d, jac, None, pos, body)
                if j.endswith('_foot') and j.split('_')[0] in M.free_legs:
                    continue  # an unsupported foot keeps a neutral ankle: depth and roll of the toe are not evidence
                w = IKW.get(j, .5)
                want = x[f]
                if j in M.free_joints:  # a free limb keeps its sideways offset from its own girdle, wherever that settles
                    side, part = j.split('_', 1)
                    girdle = 'hip' if part in ('knee', 'ankle', 'foot') else 'shoulder'
                    now = M.joint_world(d, 'left_' + girdle) - M.joint_world(d, 'right_' + girdle)
                    then = targets['left_' + girdle][f] - targets['right_' + girdle][f]
                    now, then = now / np.linalg.norm(now), then / np.linalg.norm(then)
                    want = want + now * ((x[f] - targets[f'{side}_{girdle}'][f]) @ then - (x[f] - M.joint_world(d, f'{side}_{girdle}')) @ now)
                A.append(w * jac)
                b.append(w * (want - pos))
            if pins is not None:
                P = M.points_world(d)
                for i, x, w, axis in pins[f]:
                    mujoco.mj_jac(m, d, jac, None, P[i], M.pt_body[i])
                    if axis is None:
                        A.append(w * jac)
                        b.append(w * (x - P[i]))
                        if M.padded:  # resting ON it matters more than where on it
                            up_ = M.surface(P[i:i + 1], M.pt_r[i:i + 1], [i])[1][0]
                            A.append(3 * w * (up_ @ jac)[None])
                            b.append(np.atleast_1d(3 * w * (up_ @ (x - P[i]))))
                    else:  # only along the support normal
                        A.append(w * (axis @ jac)[None])
                        b.append(np.atleast_1d(w * (axis @ (x - P[i]))))
            if it >= 0:  # nothing may be inside a support
                P = M.points_world(d)
                gap, nrm = M.surface(P, M.pt_r)
                for i in np.flatnonzero(gap < -.002):
                    mujoco.mj_jac(m, d, jac, None, P[i], M.pt_body[i])
                    A.append(3 * (nrm[i] @ jac)[None])
                    b.append(np.array([-3 * (gap[i] + .001)]))
            if M.padded:  # nor may a weight: the arm that holds it gives way
                for (name, axis, half, rad), kind in zip(M.implement_draw, M.implement_kind):
                    if kind not in ('DUMBBELL', 'BARBELL'):
                        continue
                    k_ = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, name)
                    along = d.xmat[k_].reshape(3, 3) @ axis
                    u = np.cross(along, [.3, .9, .3])
                    u /= np.linalg.norm(u)
                    turn = np.linspace(0, 2 * np.pi, 8, endpoint=False)[:, None]
                    ring = rad * (np.cos(turn) * u + np.sin(turn) * np.cross(along, u))
                    P = np.concatenate([d.xpos[k_] + end * half * along + ring for end in (-1., -.6, .6, 1.)])
                    gap, nrm = M.surface(P, np.zeros(len(P)))
                    for i in np.flatnonzero(gap < -.002):
                        mujoco.mj_jac(m, d, jac, None, P[i], k_)
                        A.append(3 * (nrm[i] @ jac)[None])
                        b.append(np.array([-3 * (gap[i] + .001)]))
            for strap in M.straps:  # taut strap of fixed length
                if strap['length'] is None:
                    continue
                k_ = M.bid[strap['body']]
                p1 = d.xpos[k_] + d.xmat[k_].reshape(3, 3) @ strap['local']
                u = p1 - strap['anchor']
                L = np.linalg.norm(u)
                mujoco.mj_jac(m, d, jac, None, p1, k_)
                A.append(3 * (u / L @ jac)[None])
                b.append(np.atleast_1d(3 * (strap['length'] - L)))
            for host, other, anchor, anchor2, _ in M.loops:  # both hands on one implement
                b1, b2 = M.bid[host], M.bid[other]
                p1 = d.xpos[b1] + d.xmat[b1].reshape(3, 3) @ anchor
                p2 = d.xpos[b2] + d.xmat[b2].reshape(3, 3) @ anchor2
                J2 = np.zeros((3, nv))
                mujoco.mj_jac(m, d, jac, None, p1, b1)
                mujoco.mj_jac(m, d, J2, None, p2, b2)
                A.append(3 * (jac - J2))
                b.append(3 * (p2 - p1))
            if com is not None:
                mujoco.mj_jacSubtreeCom(m, d, jac, M.bid['pelvis'])
                w = com_w
                A.append(w * jac[[0, 2]])
                b.append(w * (com[f] - d.subtree_com[M.bid['pelvis']])[[0, 2]])
            # posture regularisation toward neutral (small) and previous frame
            diff = np.zeros(nv)
            mujoco.mj_differentiatePos(m, diff, 1.0, q, qprev)
            reg = np.full(nv, .06)
            reg[:6] = .01
            A.append(np.diag(reg))
            b.append(reg * diff)
            neu = np.zeros((len(M.hv), nv))
            wn = np.array([SPINE_PRIOR.get('_'.join(n.split('_')[-2:]), .03) for n, *_ in M.dofs])
            for k_, (n_, *_) in enumerate(M.dofs):  # free leg: no ankle roll or point, no turn-out
                side = n_.split('_')[0]
                if side in M.free_legs:
                    if '_foot_ankle_' in n_:
                        wn[k_] = .3
                    elif n_.endswith('hip_rot'):
                        wn[k_] = .2
            aim = np.zeros(len(M.hv))  # neutral, except a collar bone: it lies as the input has it
            for i, angle in collar.items():
                aim[i] = angle[f]
            if posture is not None:  # the gist: each joint's intended angle, held firmly where it has no part in the movement
                angles, weight, _ = posture
                wn = np.maximum(wn, (weight[f] if weight.ndim == 2 else weight)[:len(M.hv)])
                aim = angles[f][M.hq]
            neu[np.arange(len(M.hv)), M.hv] = wn
            A.append(neu)
            b.append(wn * (aim - q[M.hq]))
            depth = getattr(M, 'step_depth_axis', None)
            if depth is not None:
                for segment in ('pelvis', 'thorax'):
                    tb = M.bid[segment]
                    Jr = np.zeros((3, nv))
                    mujoco.mj_jac(m, d, None, Jr, d.xpos[tb], tb)
                    yaw, row = axis_error(d, tb, Jr, depth)
                    A.append(5 * row[None])
                    b.append(np.atleast_1d(-5 * yaw))
                gap, row = ankle_depth_error(M, d, depth)
                A.append(5 * row[None])
                b.append(np.atleast_1d(-5 * gap))
            if M.arm_plane is not None:
                error, rows = arm_symmetry_error(M, d)
                A.append(5 * rows)
                b.append(-5 * error)
            for tb, component in M.bar_constraints:
                Jr = np.zeros((3, nv))
                mujoco.mj_jac(m, d, None, Jr, d.xpos[tb], tb)
                tilt, row = axis_error(d, tb, Jr, component)
                A.append(5 * row[None])
                b.append(np.atleast_1d(-5 * tilt))
            for side in sorted(M.flat_legs):  # sole level across: no rolling onto an edge. Sorted: rows' order is arithmetic
                k_ = M.bid[side + '_foot']
                across = d.xmat[k_].reshape(3, 3)[:, 0]
                Jr = np.zeros((3, nv))
                mujoco.mj_jac(m, d, None, Jr, d.xpos[k_], k_)
                A.append(.5 * np.cross(Jr.T, across)[:, 1][None])
                b.append(np.atleast_1d(.5 * -across[1]))
            for side in M.flat_hands:  # palm down (the hand's inward side), fingers as the targets point them
                k_ = M.bid[side + '_hand']
                R_ = d.xmat[k_].reshape(3, 3)
                along = targets[side + '_hand'][f] - targets[side + '_wrist'][f]
                Jr = np.zeros((3, nv))
                mujoco.mj_jac(m, d, None, Jr, d.xpos[k_], k_)
                for now, want in ((R_[:, 0] * (1 if side == 'left' else -1), np.array([0, 1., 0])),
                                  (-R_[:, 1], along / np.linalg.norm(along))):
                    skew = np.array([[0, -now[2], now[1]], [now[2], 0, -now[0]], [-now[1], now[0], 0]])
                    A.append(-.5 * skew @ Jr)
                    b.append(.5 * (want - now))
            if axes is not None:  # implements keep the orientation they have in the source (forearm rotation)
                for name, local, *_ in M.implement_draw:
                    if name not in axes:
                        continue
                    k_ = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, name)
                    now = d.xmat[k_].reshape(3, 3) @ local
                    want = axes[name][f] * np.sign(axes[name][f] @ now + 1e-9)
                    Jr = np.zeros((3, nv))
                    mujoco.mj_jac(m, d, None, Jr, d.xpos[k_], k_)
                    only = np.zeros(nv)  # orientation is tracked by forearm rotation and wrist, never by moving the arm
                    only[[a for a, (n_, *_) in zip(M.hv, M.dofs) if n_.endswith('forearm_pron')]] = 1
                    Jr = Jr * only
                    skew = np.array([[0, -now[2], now[1]], [now[2], 0, -now[0]], [-now[1], now[0], 0]])
                    A.append(-.25 * skew @ Jr)
                    b.append(.25 * (want - now))
            for side in ('left', 'right'):  # shoulder limits
                qa, va = M.ball[side]
                r = Rot.from_quat(q[qa:qa + 4][[1, 2, 3, 0]])
                u = r.apply([0, -1, 0])
                twist = 2 * np.arctan2(q[qa + 2], q[qa])
                twist = (twist + np.pi) % (2 * np.pi) - np.pi
                over = np.sign(twist) * max(abs(twist) - TWIST_LIMIT, 0)
                row = np.zeros((1, nv))
                row[0, va + 1] = .4
                A.append(row)
                b.append(np.array([-.4 * over]))
                row = np.zeros((3, nv))
                if posture is None:
                    row[:, va:va + 3] = .03 * np.eye(3)
                    A.append(row)
                    b.append(-.03 * r.as_rotvec() * .3)
                else:
                    w_ = posture[2][side]
                    row[:, va:va + 3] = w_ * np.eye(3)
                    A.append(row)
                    b.append(w_ * (r.inv() * Rot.from_quat(posture[0][f][qa:qa + 4][[1, 2, 3, 0]])).as_rotvec())
            A, b = np.vstack(A), np.concatenate(b)
            H = A.T @ A + np.eye(nv) * 1e-3
            g = A.T @ b
            step = np.linalg.solve(H, g)
            # active-set for joint limits: freeze hinges pushed outward at a bound
            h = q[M.hq]
            stuck = M.hv[((h <= M.lo + 1e-4) & (step[M.hv] < 0)) | ((h >= M.hi - 1e-4) & (step[M.hv] > 0))]
            if len(stuck):
                H[stuck] = 0
                H[:, stuck] = 0
                H[stuck, stuck] = 1
                g[stuck] = 0
                step = np.linalg.solve(H, g)
            step = np.clip(step, -.3, .3)
            mujoco.mj_integratePos(m, q, step, 1.0)
            q[M.hq] = np.clip(q[M.hq], M.lo, M.hi)
        Q[f] = q
    return Q


def quat_adr(M):
    return [3] + [M.ball[s][0] for s in ('left', 'right')]


def fix_signs(M, Q):
    for a in quat_adr(M):
        for t in range(1, len(Q)):
            if Q[t, a:a + 4] @ Q[t - 1, a:a + 4] < 0:
                Q[t, a:a + 4] *= -1
    return Q


def smooth_q(M, Q, sigma):
    ramp = turning(M, len(Q))
    Q = gaussian_filter1d(fix_signs(M, Q.copy()) - ramp, sigma, axis=0, mode='wrap') + ramp
    for a in quat_adr(M):
        Q[:, a:a + 4] /= np.linalg.norm(Q[:, a:a + 4], axis=1)[:, None]
    return Q


# the gist of a movement, one rule for every joint coordinate: only its slow path is kept. It takes part in the movement
# if its swing is a real share of the largest swing in the body; otherwise it is held to that path more firmly, so its
# small natural variation and its own angle (a soft knee, a bent wrist) stay. Contacts and balance may move it, by as
# little as they need.
GIST_HZ, GIST_MIN, GIST_SHARE = 1.5, np.radians(15), .2
STEP_GIST_HZ = 3.  # a step takes half a second: a slower path would drag the planted feet into it
LEG_PLANE, LEG_PLANE_WEIGHT = ('hip_abd', 'hip_rot', 'ankle_inv'), 3.


def gist(M, Q, fps):
    T = len(Q)
    keep = max(int(T / fps * (STEP_GIST_HZ if getattr(M, 'stepping', ()) else GIST_HZ)), 1)

    def slow(x):
        F = np.fft.rfft(x, axis=0)
        F[keep + 1:] = 0
        return np.fft.irfft(F, T, axis=0)
    Q = fix_signs(M, Q.copy())
    hinge = slow(Q[:, M.hq])
    balls = {}
    for side in ('left', 'right'):
        a = M.ball[side][0]
        R = Rot.from_quat(Q[:, a:a + 4][:, [1, 2, 3, 0]])
        mean = R.mean()
        balls[side] = mean, slow((mean.inv() * R).as_rotvec())
    swing = np.ptp(hinge, axis=0)
    ball_swing = {s: 2 * np.linalg.norm(v - v.mean(0), axis=1).max() for s, (_, v) in balls.items()}
    bar = max(GIST_MIN, GIST_SHARE * max(swing.max(), *ball_swing.values()))
    moves = swing >= bar
    # the two trunk segments share one motion (the retargeting splits it): judge their sum, not each half
    trunk = {}
    for k, (name, *_) in enumerate(M.dofs):
        if name.startswith(('abdomen', 'thorax')):
            trunk.setdefault(name.rsplit('_', 1)[1], []).append(k)
    for ks in trunk.values():
        if np.ptp(hinge[:, ks].sum(1)) >= bar:
            moves[ks] = True
    out = Q.copy()
    out[:, M.hq] = np.clip(hinge, M.lo, M.hi)
    weight = np.where(moves, .1, .35)
    ball_weight = {}
    for side, (mean, v) in balls.items():
        a = M.ball[side][0]
        takes = ball_swing[side] >= bar
        R = mean * Rot.from_rotvec(v)
        out[:, a:a + 4] = R.as_quat()[:, [3, 0, 1, 2]]
        ball_weight[side] = .1 if takes else .35
    # the trunk as a whole: same rule for where the pelvis is and how it is turned
    R = Rot.from_quat(Q[:, 3:7][:, [1, 2, 3, 0]])
    mean = R.mean()
    turn = slow((mean.inv() * R).as_rotvec())
    if 2 * np.linalg.norm(turn - turn.mean(0), axis=1).max() < GIST_MIN:
        turn = np.zeros((T, 3))
    out[:, 3:7] = (mean * Rot.from_rotvec(turn)).as_quat()[:, [3, 0, 1, 2]]
    at = slow(Q[:, :3])
    out[:, :3] = np.where(np.ptp(at, axis=0) < .04, np.median(at, axis=0), at)
    names = [n for n, *_ in M.dofs]
    moving = [n for n, f in zip(names, moves) if f] + [f'{s}_shoulder' for s in balls if ball_swing[s] >= bar]
    return out, weight, ball_weight, moving


def fk(M, Q):
    m, d = M.m, M.d
    P = np.zeros((len(Q), len(M.points), 3))
    J = {j: np.zeros((len(Q), 3)) for j in M.sk.p}
    C = np.zeros((len(Q), 3))
    for t, q in enumerate(Q):
        d.qpos[:] = q
        mujoco.mj_kinematics(m, d)
        mujoco.mj_comPos(m, d)
        P[t] = M.points_world(d)
        C[t] = d.subtree_com[M.bid['pelvis']]
        for j in J:
            J[j][t] = M.joint_world(d, j)
    return P, J, C


def schedule(M, P, fps, declared):
    """per (frame, point): scheduled support. Declared pipeline contacts plus points resting near a support.

    Seen resting is enough only for what rests through most of the loop. A brief or slow approach is a limb on its way,
    and a hand with a weight in it is carrying, not resting: those are supports only if the exercise says they bear."""
    gap, nrm = M.surface(P, M.pt_r)
    speed = np.linalg.norm(np.gradient(P, axis=0) * fps, axis=-1)
    speed = gaussian_filter1d(speed, 2, axis=0, mode='wrap')
    on = (gap < .045) & (speed < .25)
    k = max(int(round(fps * .2)), 1)
    pad = np.pad(on, ((3 * k, 3 * k), (0, 0)), mode='wrap')  # the clip is a loop
    pad = binary_closing(pad, np.ones((k, 1)))
    pad = binary_opening(pad, np.ones((k, 1)))
    on = pad[3 * k:-3 * k].copy()
    # a support held almost throughout is held throughout; a foot that steps is off it while it moves
    stepping = np.array([g in getattr(M, 'stepping', ()) for _, g, *_ in M.points])
    on[:, (on.mean(0) > .75) & ~stepping] = True
    groups = [g for _, g, *_ in M.points]
    for joint, surf, start, end in declared:
        g = GROUP_OF_JOINT.get(joint)
        ids = [i for i, x in enumerate(groups) if x == g]
        if not ids:
            continue
        h = np.median(gap[start:end + 1][:, ids], axis=0)
        for i, hi in zip(ids, h):
            if hi < h.min() + .03:
                on[start:end + 1, i] = True
    passing = on.mean(0) <= .75
    on[:, [i for i, x in enumerate(groups) if x not in M.bearing and (passing[i] or x in M.weighted)]] = False
    # Only points resting on the same side of a support compete. A shank can press
    # down on the floor at the knee while the restraint holds the ankle from above.
    typical = np.median(gap, axis=0)
    overhead = np.median(nrm[..., 1], axis=0) < 0
    for body, above in set(zip(M.pt_body, overhead)):
        ids = np.flatnonzero((M.pt_body == body) & (overhead == above))
        on[:, ids[typical[ids] > typical[ids].min() + .015]] = False
    return on, gap, nrm


def pins_from(M, P, on, nrm):
    """targets for scheduled points: touching its support (1 mm in), horizontal position fixed per contact episode."""
    T = len(P)
    pos = P.copy()
    gap, _ = M.surface(P, M.pt_r)
    pos = P - nrm * (gap + .001)[..., None]
    near = np.abs(gap) < .08  # a point that has drifted off a pad's edge must not be pulled down to the floor
    on = on.copy()
    for i in range(P.shape[1]):
        for run in runs_cyclic(on[:, i]):
            r = near[run, i]
            if r.mean() <= .5:
                on[run, i] = r
            if r.any():
                pos[run, i] = np.median(pos[run[r], i], axis=0)
    return [[(i, pos[t, i], 4.0, None) for i in np.flatnonzero(on[t])] for t in range(T)]


def support_polygon(pts):
    """pts (n,2) -> half planes A p <= b (unit normals). Degenerate sets are padded by 2 cm."""
    off = np.array([[.005, 0], [-.005, 0], [0, .005], [0, -.005]])
    pts = (pts[:, None] + off[None]).reshape(-1, 2)
    H = ConvexHull(pts).equations
    return H[:, :2], -H[:, 2]


STEP_KEEP = .5
SWING_CLEARANCE_M = .04  # how high a stepping foot passes over the floor at mid swing, at least
SWING_PIN = 2.  # weight of that height in the pose solve; a planted point's is 4
# the swing knee bends at least this much at mid swing: a straight leg cannot lift its own foot or move it in a line
SWING_KNEE, SWING_KNEE_WEIGHT = np.radians(45), 1.


def bend_swing_knees(M, on, angles, weight):
    """(angles, weight) of the posture with each stepping leg's knee bent while its foot is in the air."""
    angles, weight = angles.copy(), np.repeat(np.atleast_2d(weight), len(angles), axis=0)
    for foot in sorted(getattr(M, 'stepping', ())):
        ids = [i for i, pt in enumerate(M.points) if pt[1] == foot and pt[0].split('_')[1] in ('heel', 'toe')]
        side = foot.removesuffix('_foot')
        k = next(k for k, (n, *_) in enumerate(M.dofs) if n.startswith(side) and n.endswith('knee_flex'))
        for run in runs_cyclic(~on[:, ids].any(1)):
            if len(run) == len(angles):
                continue
            share = np.sin(np.pi * (np.arange(len(run)) + 1) / (len(run) + 1))
            angles[run, M.hq[k]] = np.maximum(angles[run, M.hq[k]], SWING_KNEE * share)
            weight[run, k] = np.maximum(weight[run, k], SWING_KNEE_WEIGHT * share)
    return angles, weight


def swing_pins(M, P, on, pins):
    """per frame: pins that carry a stepping foot over the floor from where it lifted to where it lands. The path
    across the floor, the foot's turn and both instants are the input's, joined onto the two places it stands; only too
    low a pass is raised."""
    out = [[] for _ in range(len(P))]
    nrm = M.surface(P, M.pt_r)[1]
    for foot in sorted(getattr(M, 'stepping', ())):  # a set's order changes with the process: fix it
        ids = [i for i, pt in enumerate(M.points) if pt[1] == foot and pt[0].split('_')[1] in ('heel', 'toe')]
        for run in runs_cyclic(~on[:, ids].any(1)):
            if len(run) == len(P):
                continue
            tau = (np.arange(len(run)) + 1) / (len(run) + 1)
            blend = tau * tau * (3 - 2 * tau)
            # how far the input's path starts and ends from where the foot stands, per point
            ends = [(run[0] - 1) % len(P), (run[-1] + 1) % len(P)]
            off = [np.zeros((len(M.points), 3)), np.zeros((len(M.points), 3))]
            for k, t in enumerate(ends):
                for i, x, *_ in pins[t]:
                    off[k][i] = x - P[t, i]
            rise = SWING_CLEARANCE_M * np.sin(np.pi * tau) ** 2
            for t, height, share in zip(run, rise, blend):
                path = P[t, ids] + (1 - share) * off[0][ids] + share * off[1][ids]
                # the whole sole by the same amount: its turn is kept
                lift = max(height - M.surface(path, M.pt_r[ids], ids)[0].min(), 0.)
                out[t] += [(i, x + nrm[t, i] * lift, SWING_PIN, None) for i, x in zip(ids, path)]
    return out


def filter_com(M, com, P, on, fps, margin=.045, w=None, J=None):
    """min |c - c_ref|^2 + w |(c - c_ref)''|^2  s.t. c - h/(g + y'') c'' inside the support polygon (periodic, LIPM)."""
    T = len(com)
    step = max(int(round(fps / 20)), 1)
    idx = np.arange(0, T, step)
    n = len(idx)
    dt = T / fps / n
    c = np.stack([np.interp(np.arange(n) * dt, np.arange(T) / fps, com[:, k], period=T / fps) for k in range(3)], 1)
    D = (np.roll(np.eye(n), -1, 0) - 2 * np.eye(n) + np.roll(np.eye(n), 1, 0)) / dt ** 2
    ydd = D @ c[:, 1]
    mass = M.m.body_subtreemass[M.bid['pelvis']]
    pulls = [] if J is None else [(F[idx], rr[idx]) for F, rr in cable_forces(M, J)]
    rows, ub = [], []
    stepping = getattr(M, 'stepping', ())
    for k, t in enumerate(idx):
        ids = np.flatnonzero(on[t])
        if not len(ids):
            continue
        level = P[t, ids, 1].mean() - M.pt_r[ids].mean()
        h = max(c[k, 1] - level, .05)
        pts = P[t, ids][:, [0, 2]]
        A, b = support_polygon(pts)
        inner = np.min(b - A @ pts.mean(0))
        mg = np.full(len(b), min(margin, .5 * inner))
        if stepping and len({M.points[i][1] for i in ids}) == 1:  # one foot only: the weight stays near its middle
            mg = STEP_KEEP * (b - A @ pts.mean(0))
        z = np.zeros(n)
        z[k] = 1
        zmp = z - h / (9.81 + ydd[k]) * D[k]
        vert = mass * (9.81 + ydd[k])
        moment, down = np.zeros(2), 0.
        for F, rr in pulls:
            moment += -F[k, 1] * rr[k, [0, 2]] + F[k, [0, 2]] * (rr[k, 1] - level)
            down += F[k, 1]
        net = max(vert - down, .3 * vert)  # p = vert/net * (c - h c''/g) + moment/net
        for a, bb, m_ in zip(A, b, mg):
            rows.append(vert / net * np.concatenate([a[0] * zmp, a[1] * zmp]))
            ub.append(bb - m_ - a @ moment / net)
    if not rows:
        return com.copy(), dict(moved_mean_cm=0, moved_max_cm=0, violated=False)
    w = .01 if w is None else w
    H1 = np.eye(n) + w * D.T @ D
    H = np.block([[H1, np.zeros((n, n))], [np.zeros((n, n)), H1]])
    # the CORRECTION is small and smooth, the movement itself is free (as in statics.filter_com): a reference the
    # supports already hold is not moved at all
    g = -np.concatenate([H1 @ c[:, 0], H1 @ c[:, 2]])
    C = np.array(rows)
    qp = proxsuite.proxqp.dense.QP(2 * n, 0, len(C))
    qp.settings.eps_abs = 1e-7
    qp.settings.max_iter = 2000
    qp.init(H, g, None, None, C, np.full(len(C), -1e20), np.array(ub))
    qp.solve()
    x = qp.results.x
    viol = float(np.max(C @ x - np.array(ub)))
    if stepping and viol > 1e-3:
        # no weight transfer satisfies the steps: the solver's last iterate is no plan, and pursuing it drives the feet
        # through the floor. The observed path is kept and the failure is reported (check physics_step_balance)
        return com.copy(), dict(moved_mean_cm=0, moved_max_cm=0, violated=True, infeasible_step_cm=round(viol * 100, 1))
    out = com.copy()
    tt = np.arange(T) / fps
    for k, col in ((0, x[:n]), (2, x[n:])):
        out[:, k] = com[:, k] + np.interp(tt, np.arange(n) * dt, col - c[:, k], period=T / fps)
    moved = np.linalg.norm((out - com)[:, [0, 2]], axis=1)
    return out, dict(moved_mean_cm=round(float(moved.mean()) * 100, 2), moved_max_cm=round(float(moved.max()) * 100, 2),
                     violated=bool(viol > 1e-3))


def cable_forces(M, J):
    """per cable: (force vector per frame, point of application per frame) from the reference hand."""
    out = []
    for host, local, anchor, newtons in M.cables:
        side = host.split('_')[0]
        r = J[side + '_wrist'] + (J[side + '_hand'] - J[side + '_wrist']) * .6
        u = anchor - r
        out.append((newtons * u / np.linalg.norm(u, axis=1)[:, None], r))
    return out


def build_reference(M, targets, fps, declared, axes=None):
    M.free_joints, M.free_legs, M.flat_legs = set(), set(), set()
    Q = ik(M, targets, axes=axes)
    Q = smooth_q(M, Q, max(.05 * fps, .5))
    Qg, weight, ball_weight, moving = gist(M, Q, fps)
    P, J, C = fk(M, Q)
    on, gap, nrm = schedule(M, P, fps, declared)  # supports: what the observation shows
    for side in M.flat_hands:
        on[:, hands.palm_points(M, side)] = True
    M.anchor_report = None
    if M.straps:  # the anchors are not in the picture: they are where the observed movement is possible from
        anchors, M.anchor_report = statics.solve_anchors(M, P, nrm, on, J, C, fps)
        for strap, a in zip(M.straps, anchors):
            strap['anchor'] = a
            M.m.site_pos[mujoco.mj_name2id(M.m, mujoco.mjtObj.mjOBJ_SITE, strap['name'].replace('_strap', '_anchor'))] = a
    for strap in M.straps:
        side = strap['body'].split('_')[0]
        hand = J[side + '_wrist'] + (J[side + '_hand'] - J[side + '_wrist']) * .6
        strap['length'] = float(np.linalg.norm(hand[0] - strap['anchor']))  # as long as the reference starts with
        M.m.tendon_range[mujoco.mj_name2id(M.m, mujoco.mjtObj.mjOBJ_TENDON, strap['name'])] = 0, strap['length']
    for side in ('left', 'right'):  # limbs that never touch a support
        for parts, joints in ((('foot', 'ankle', 'shank', 'thigh', 'knee', 'heel', 'toe', 'instep', 'malleolus'), ('knee', 'ankle', 'foot')),
                              (('hand', 'forearm', 'palm', 'elbow'), ('elbow', 'wrist'))):
            ids = [k for k, pt in enumerate(M.points) if pt[0].startswith(side) and any(x in f'{pt[0]} {pt[1]}' for x in parts)]
            if not on[:, ids].any():
                M.free_joints |= {f'{side}_{j}' for j in joints if f'{side}_{j}' in targets}
                # a foot on a pedal is held: its ankle follows the target instead of resting at neutral
                if 'foot' in parts and not any(o['kind'] == 'CRANK' for o in getattr(M, 'guide_draw', ())):
                    M.free_legs.add(side)
    # a foot that bears weight rests flat: heel and toe on the support, unless the input clearly lifts the heel
    for side in ('left', 'right'):
        ids = [k for k, pt in enumerate(M.points) if pt[0].startswith(side + '_heel') or pt[0].startswith(side + '_toe')]
        planted = on[:, ids].any(1)
        # ...only when it stands on its sole. On its edge or side (sole turned more than 45 deg from the support)
        # the points that actually touch stay as scheduled, and nothing turns the foot flat.
        at = {M.points[k][0].split('_', 1)[1]: k for k in ids}
        sole = lambda X: np.cross(X[..., at['toe_i'], :] - X[..., at['heel_i'], :], X[..., at['heel_o'], :] - X[..., at['heel_i'], :])
        rest = sole(np.array([p[3] for p in M.points]))
        up = sole(P) * np.sign(rest[1])
        up /= np.linalg.norm(up, axis=-1, keepdims=True)
        planted &= (up * nrm[:, at['heel_i']]).sum(-1) > np.cos(np.radians(45))
        if not planted.any():
            continue
        a, f = targets[side + '_ankle'], targets[side + '_foot']
        bone = f - a
        pitch = -np.arctan2(bone[:, 1], np.linalg.norm(bone[:, [0, 2]], axis=1)) - FOOT_PITCH  # >0: heel above toe
        raised = pitch > np.radians(15)
        for k in ids:
            on[:, k] = np.where(planted, ~raised | ('_toe' in M.points[k][0]), on[:, k])
        if not raised[planted].any():
            M.flat_legs.add(side)
    if M.padded:
        # like a weight-bearing foot, a lying trunk rests on its whole back (a bearing hand is NOT forced flat: the arm of
        # the input cannot lay it down and the simulation then bounces it)
        back = [k for k, pt in enumerate(M.points) if pt[0].startswith(('back_', 'midback_', 'pelvis_b', 'pelvis_u')) or pt[0] == 'head_b']
        trunk = [k for k in back if not M.points[k][0].startswith(('pelvis', 'head'))]
        lying = on[:, trunk].any(1)
        on[:, back] = np.where(lying[:, None], True, on[:, back])
        if lying.all():
            # the legs of a lying body carry nothing, so their plane is held firmer than the bend within it: supports
            # that do not agree exactly with the gisted angles are taken up by flexion, never by tilting a leg sideways
            still = [n.endswith(LEG_PLANE) and n not in moving for n, *_ in M.dofs]
            weight[still] = LEG_PLANE_WEIGHT
    pins = pins_from(M, P, on, nrm)
    _, Jg, _ = fk(M, Qg)
    targets = {j: Jg[j] for j in targets}
    posture = (Qg, weight, ball_weight)
    if getattr(M, 'stepping', ()):
        swing = swing_pins(M, P, on, pins)
        pins = [a + b for a, b in zip(pins, swing)]
        posture = (*bend_swing_knees(M, on, Qg, weight), ball_weight)
    Qc = ik(M, targets, pins=pins, axes=axes, q0=Qg[0], posture=posture)
    Qc = smooth_q(M, Qc, max(.05 * fps, .5))
    P, J, C = fk(M, Qc)
    pins = pins_from(M, P, on, M.surface(P, M.pt_r)[1])
    if getattr(M, 'stepping', ()):
        pins = [a + b for a, b in zip(pins, swing_pins(M, P, on, pins))]
    held_down = (M.surface(P, M.pt_r)[1][..., 1][on] < 0).any()  # a pad that holds from above
    if M.grips and not on.any():  # hanging: a body at rest under a pivot has its weight straight below it
        com = C.copy()
        com[:, [0, 2]] = np.mean([g['point'] for g in M.grips], 0)[[0, 2]]
        moved = np.linalg.norm((com - C)[:, [0, 2]], axis=1) * 100
        info = dict(moved_mean_cm=round(float(moved.mean()), 2), moved_max_cm=round(float(moved.max()), 2))
    elif M.straps or M.grips or held_down:  # held from elsewhere than under the feet
        com, info = statics.filter_com(M, C, P, M.surface(P, M.pt_r)[1], on, J, fps)
    elif M.guides:
        com, info = C.copy(), dict(moved_mean_cm=0, moved_max_cm=0)
    else:
        com, info = filter_com(M, C, P, on, fps, J=J)
    if M.anchor_report:
        info['anchors'] = M.anchor_report
    Qf = ik(M, targets, pins=pins, com=com, q0=Qc[0], axes=axes, posture=posture)
    Qf = smooth_q(M, Qf, max(.05 * fps, .5))
    Pf, Jf, Cf = fk(M, Qf)
    if np.linalg.norm((Cf - com)[:, [0, 2]], axis=1).max() > .01:  # tracking gives way to balance
        Qf = ik(M, targets, pins=pins, com=com, q0=Qc[0], axes=axes, posture=posture, com_w=20.)
        Qf = smooth_q(M, Qf, max(.05 * fps, .5))
        Pf, Jf, Cf = fk(M, Qf)
    if M.on_back and getattr(M, 'stepping', ()):
        # the hands hold a bar lying on the trunk: the arms keep their own angles, wherever balance takes the trunk
        for side in ('left', 'right'):
            a = M.ball[side][0]
            arm = [*range(a, a + 4), *(q for q, (n, *_) in zip(M.hq, M.dofs) if n.startswith(side) and
                                       any(x in n for x in ('elbow', 'forearm', 'wrist')))]
            Qf[:, arm] = Qg[:, arm]
        Pf, Jf, Cf = fk(M, Qf)
    info['moving_joints'] = moving
    info['com_target_left_cm'] = round(float(np.linalg.norm((Cf - com)[:, [0, 2]], axis=1).max()) * 100, 2)
    g2, _ = M.surface(Pf, M.pt_r)
    # the plan is what the solved pose really does: a point it keeps above its support is not a support, and must
    # never be pulled down to it (that rolls the segment)
    touch = np.full(len(M.points), .01)
    if M.padded:  # a pad under the trunk is laid against the body: what is still above it there does not rest on it
        touch[back] = .002
    on &= g2 < touch
    info['ref_contact_gap_cm_p95'] = round(float(np.percentile(np.abs(g2[on]), 95)) * 100, 2) if on.any() else None
    info['ref_worst_penetration_cm'] = round(float(-g2.min()) * 100, 1)
    return dict(Q=Qf, P=Pf, J=Jf, com=Cf, on=on, info=info, contacts=sorted({M.points[i][0] for i in np.flatnonzero(on.any(0))}),
                source_fit_cm=float(np.mean([np.linalg.norm(Jf[j] - targets[j], axis=1).mean() for j in targets
                                             if not j.endswith('_collar')]) * 100))
