"""Whole-body inverse-dynamics QP, closed loop in MuJoCo. Joint torques only; the root is never actuated."""
import time

import mujoco
import numpy as np
from scipy.interpolate import CubicSpline
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation as Rot

from .humanoid import SHOULDER
from .reference import ankle_depth_error, arm_symmetry_error, axis_error, fix_signs, quat_adr, turning
from .solver import proxsuite

# Global gains and weights: identical for every movement.
STEP_W_COM = 30.  # balance weight of a movement with steps, over that of one on planted feet
STEP_W_TRUNK = 1.  # chest orientation weight of a movement with steps, over that of one on planted feet
W_SWING_POS, W_SWING_ROT = 200., 20.  # a foot in the air goes where and how it is to land
G = dict(f_post=2.5, f_com=1.5, f_task=2.5, w_com=(60., 20., 60.), w_L=.02, w_post=1.0, w_trunk=8., w_hand=6., w_head=2.,
         w_contact=2000., kd_contact=40., w_f=2e-5, w_tau=.3, kd_L=8., mu=.8, loop_w=2000., w_internal=5e-3, w_spine=25.)


def spline_ref(M, ref, fps, h):
    m = M.m
    Q = fix_signs(M, ref['Q'].copy())
    T = len(Q)
    period = T / fps
    n = int(round(period / h))
    hh = period / n
    Q = Q - turning(M, T)
    spl = CubicSpline(np.arange(T + 1) / fps, np.vstack([Q, Q[:1]]), bc_type='periodic')
    S = spl(np.arange(n) * hh) + turning(M, n)
    for a in quat_adr(M):
        S[:, a:a + 4] /= np.linalg.norm(S[:, a:a + 4], axis=1)[:, None]
    V = np.zeros((n, m.nv))
    for i in range(n):
        lap = turning(M, n, n + 1)[n]  # across the seam a crank is a whole turn on, not back
        mujoco.mj_differentiatePos(m, V[i], 2 * hh, S[(i - 1) % n] - lap * (i == 0), S[(i + 1) % n] + lap * (i == n - 1))
    A = (np.roll(V, -1, 0) - np.roll(V, 1, 0)) / (2 * hh)
    d = mujoco.MjData(m)
    com = np.zeros((n, 3))
    L = np.zeros((n, 3))
    Am = np.zeros((3, m.nv))
    tasks = {k: np.zeros((n, 3)) for k in ('left_wrist', 'right_wrist', 'head')}
    for foot in sorted(getattr(M, 'stepping', ())):  # a set's order changes with the process: fix it
        tasks[foot.removesuffix('_foot') + '_ankle'] = np.zeros((n, 3))
    Rt = np.zeros((n, 3, 3))
    Rf = {foot: np.zeros((n, 3, 3)) for foot in sorted(getattr(M, 'stepping', ()))}
    for i in range(n):
        d.qpos[:] = S[i]
        mujoco.mj_kinematics(m, d)
        mujoco.mj_comPos(m, d)
        com[i] = d.subtree_com[M.bid['pelvis']]
        mujoco.mj_angmomMat(m, d, Am, M.bid['pelvis'])
        L[i] = Am @ V[i]
        for k in tasks:
            tasks[k][i] = M.joint_world(d, k)
        Rt[i] = d.xmat[M.bid['thorax']].reshape(3, 3)
        for foot in Rf:
            Rf[foot][i] = d.xmat[M.bid[foot]].reshape(3, 3)
    diff = lambda x: (np.roll(x, -1, 0) - np.roll(x, 1, 0)) / (2 * hh)
    feet = {}
    for foot, turns in Rf.items():
        after, before = (Rot.from_matrix(np.roll(turns, k, 0)) for k in (-1, 1))
        feet[foot] = turns, (after * before.inv()).as_rotvec() / (2 * hh)  # orientation, angular velocity
    return dict(n=n, h=hh, S=S, V=V, A=A, com=com, vcom=diff(com), acom=diff(diff(com)), L=L, dL=diff(L), Rt=Rt, feet=feet,
                tasks={k: (v, diff(v), diff(diff(v))) for k, v in tasks.items()})


TOUCH = .002  # m
# one athlete for every movement and load: what a joint MAY produce. The table in model.py stays the realistic reference:
# effort is weighed and reported against it, so a movement within it behaves as before and above it is a warning.
STRENGTH = 10.


class Controller:
    def __init__(self, M, R, on, fps):
        self.M, self.R, self.on, self.fps = M, R, on, fps
        m = M.m
        self.scratch = mujoco.MjData(m)
        nv = m.nv
        self.fail = 0
        self.step_contacts = {
            name: [k for k, point in enumerate(M.points)
                   if point[0].startswith((name.replace('_ankle', '_heel'), name.replace('_ankle', '_toe')))]
            for name in R['tasks'] if name.endswith('_ankle')
        }

    def solve(self, d, i):
        M, R, m = self.M, self.R, self.M.m
        nv = m.nv
        root = M.bid['pelvis']
        Mf = np.zeros((nv, nv))
        mujoco.mj_fullM(m, d, Mf)
        h = d.qfrc_bias - d.qfrc_passive - cable_force(M, d)  # equipment pull is a known external force
        v = d.qvel.copy()
        # scratch state a little ahead, for Jdot*v
        eps = 1e-5
        s = self.scratch
        s.qpos[:] = d.qpos
        mujoco.mj_integratePos(m, s.qpos, v, eps)
        mujoco.mj_kinematics(m, s)
        mujoco.mj_comPos(m, s)

        def jac(data, pos, body, rot=False):
            Jp, Jr = np.zeros((3, nv)), np.zeros((3, nv))
            mujoco.mj_jac(m, data, Jp, Jr, pos, body)
            return Jr if rot else Jp

        def moved(pos, body):
            return s.xpos[body] + s.xmat[body].reshape(3, 3) @ (d.xmat[body].reshape(3, 3).T @ (pos - d.xpos[body]))

        def jac_dv(pos, body, J):
            return (jac(s, moved(pos, body), body) @ v - J @ v) / eps

        contacts = []  # (J world 3xnv, frame 3x3 rows n,t1,t2, Jdot v, point index)
        for con in d.contact:
            g1, g2 = con.geom1, con.geom2
            if g1 in M.pt_geom:
                pt, body, sign = M.pt_geom[g1], m.geom_bodyid[g1], -1
            elif g2 in M.pt_geom:
                pt, body, sign = M.pt_geom[g2], m.geom_bodyid[g2], 1
            else:
                continue
            if not self.sched[i, pt]:
                continue  # an unplanned touch pushes in the simulation; nothing holds it there
            fr = con.frame.reshape(3, 3).copy() * sign
            J = jac(d, con.pos, body)
            contacts.append((J, fr, jac_dv(con.pos, body, J), pt))
        # the support set is the plan's, not the collision detector's: a planned point resting on its surface (within
        # TOUCH) carries force in the QP even in the instant the solver does not list it. Stiff contacts sit at
        # zero depth, so the listed set flickers and a QP built on it sees half a foot.
        lost = []
        P = M.points_world(d)
        gap, nrm = M.surface(P, M.pt_r)
        touching = {c[3] for c in contacts}
        for pt in np.flatnonzero(self.sched[i]):
            if pt in touching or gap[pt] > TOUCH:
                continue
            body = M.pt_body[pt]
            n_ = nrm[pt]
            t1 = np.cross(n_, [1., 0, 0] if abs(n_[0]) < .9 else [0, 0, 1.])
            t1 /= np.linalg.norm(t1)
            at = P[pt] - n_ * M.pt_r[pt]
            J = jac(d, at, body)
            contacts.append((J, np.array([n_, t1, np.cross(n_, t1)]), jac_dv(at, body, J), pt))
            touching.add(pt)
        for pt in np.flatnonzero(self.sched[i]):
            if pt in touching or not 0 < gap[pt] < .1:
                continue
            body = M.pt_body[pt]
            J = jac(d, P[pt], body)
            row = nrm[pt] @ J
            lost.append((row, -100 * gap[pt] - 20 * (row @ v) - nrm[pt] @ jac_dv(P[pt], body, J)))
        loops = []
        for host, other, anchor, anchor2, _ in M.loops:
            b1, b2 = M.bid[host], M.bid[other]
            p1 = d.xpos[b1] + d.xmat[b1].reshape(3, 3) @ anchor
            p2 = d.xpos[b2] + d.xmat[b2].reshape(3, 3) @ anchor2
            J1, J2 = jac(d, p1, b1), jac(d, p2, b2)
            J = J1 - J2
            loops.append((J, jac_dv(p1, b1, J1) - jac_dv(p2, b2, J2), p1 - p2))
        straps = []  # taut straps: one pull >= 0 along the strap
        for strap in M.straps:
            k = M.bid[strap['body']]
            p = d.xpos[k] + d.xmat[k].reshape(3, 3) @ strap['local']
            u = strap['anchor'] - p
            dist = np.linalg.norm(u)
            if dist > strap['length'] - .01:
                J = jac(d, p, k)
                n_ = u / dist
                straps.append((n_ @ J, n_ @ jac_dv(p, k, J), dist - strap['length']))
        nc, nl, ns = len(contacts), 3 * len(loops), len(straps)
        hanging = bool(M.grips) and not self.sched[i].any()  # nothing but the hands holds the body
        nx = nv + 3 * nc + ns + nl
        Jf = np.zeros((nx - nv, nv))
        for k, (J, fr, _, _) in enumerate(contacts):
            Jf[3 * k:3 * k + 3] = fr @ J
        for k, (J, _, _) in enumerate(loops):
            Jf[3 * nc + ns + 3 * k:3 * nc + ns + 3 * k + 3] = J
        for k, (row, _, _) in enumerate(straps):
            Jf[3 * nc + k] = row
        dyn = np.hstack([Mf, -Jf.T])  # = tau - h

        H = np.eye(nx) * 1e-6
        g = np.zeros(nx)

        def task(J, target, w):
            nonlocal H, g
            w = np.broadcast_to(np.asarray(w, float), (len(J),))
            H[:nv, :nv] += J.T @ (w[:, None] * J)
            g[:nv] -= J.T @ (w * target)

        wc, wp, wt = 2 * np.pi * G['f_com'], 2 * np.pi * G['f_post'], 2 * np.pi * G['f_task']
        # linear momentum
        Jc = np.zeros((3, nv))
        mujoco.mj_jacSubtreeCom(m, d, Jc, root)
        Jc2 = np.zeros((3, nv))
        mujoco.mj_jacSubtreeCom(m, s, Jc2, root)
        dJv = (Jc2 @ v - Jc @ v) / eps
        com, vcom = d.subtree_com[root].copy(), Jc @ v
        a = R['acom'][i] + wc ** 2 * (R['com'][i] - com) + 2 * wc * (R['vcom'][i] - vcom)
        # Hanging, the hands are a pivot: chasing the horizontal COM with the body's shape pumps the swing it means
        # to stop. Posture and grip friction settle it, as a hanging body does.
        # on one foot the weight has only that foot to steer it: it is tracked ahead of the posture
        one_foot = STEP_W_COM if getattr(M, 'stepping', ()) else 1
        task(Jc, a - dJv, np.multiply(G['w_com'], (0, 1, 0) if hanging else one_foot))
        # angular momentum about the COM
        Am, Am2 = np.zeros((3, nv)), np.zeros((3, nv))
        mujoco.mj_angmomMat(m, d, Am, root)
        mujoco.mj_angmomMat(m, s, Am2, root)
        dAv = (Am2 @ v - Am @ v) / eps
        dL = R['dL'][i] + G['kd_L'] * (R['L'][i] - Am @ v)
        task(Am, dL - dAv, G['w_L'])
        # posture
        e = np.zeros(nv)
        mujoco.mj_differentiatePos(m, e, 1.0, d.qpos, R['S'][i])
        turning_dofs = [g_['dof'] for g_ in M.guides if g_.get('turns')]
        e[turning_dofs] = (e[turning_dofs] + np.pi) % (2 * np.pi) - np.pi  # a crank is where it is, however often it went round
        des = R['A'][i] + wp ** 2 * e + 2 * wp * (R['V'][i] - v)
        w = np.full(nv, G['w_post'])
        w[:3] = 0
        w[[g_['dof'] for g_ in M.guides]] = 0
        # a crank has a direction to keep, which the legs' angles alone do not tell at their turning points: the feet
        # still do all the pushing, since no muscle moves its axle
        w[turning_dofs] = CRANK_W
        w[3:6] = 0 if hanging else G['w_trunk']  # how it swings is not for the muscles to say
        w[[a for a, (n, *_) in zip(M.hv, M.dofs) if 'lumbar' in n or 'thoracic' in n]] = G['w_spine']  # balance with ankles and hips
        task(np.eye(nv), des, w)
        # thorax orientation
        tb = M.bid['thorax']
        Jr = jac(d, d.xpos[tb], tb, rot=True)
        err = Rot.from_matrix(R['Rt'][i] @ d.xmat[tb].reshape(3, 3).T).as_rotvec()
        steady = STEP_W_TRUNK if getattr(M, 'stepping', ()) else 1  # a swinging leg turns the body about the standing one
        task(Jr, wt ** 2 * err - 2 * wt * (Jr @ v), 0 if hanging else G['w_trunk'] / 2 * steady)
        if M.arm_plane is not None:
            error, rows = arm_symmetry_error(M, d)
            _, ahead = arm_symmetry_error(M, s)
            bias = (ahead - rows) @ v / eps
            task(rows, -wt ** 2 * error - 2 * wt * (rows @ v) - bias, G['w_contact'])
        constraints = list(M.bar_constraints)
        depth = getattr(M, 'step_depth_axis', None)
        if depth is not None:
            constraints.extend([(tb, depth), (M.bid['pelvis'], depth)])
        for body, component in constraints:
            tilt, row = axis_error(d, body, Jr if body == tb else jac(d, d.xpos[body], body, rot=True), component)
            _, ahead = axis_error(s, body, jac(s, s.xpos[body], body, rot=True), component)
            bias = (ahead - row) @ v / eps
            task(row[None], -wt ** 2 * tilt - 2 * wt * (row @ v) - bias, G['w_contact'])
        # Track the swing ankle to its landing. Once planted, contact owns the foot.
        for name, trajectory in R['tasks'].items():
            if name in self.step_contacts and self.sched[i, self.step_contacts[name]].any():
                continue
            wgt = (0 if hanging else G['w_head']) if name == 'head' else G['w_hand']
            if name in self.step_contacts:
                wgt = W_SWING_POS
                foot = name.replace('_ankle', '_foot')
                turns, spin = R['feet'][foot]
                k = M.bid[foot]
                Jf_ = jac(d, d.xpos[k], k, rot=True)
                bias = (jac(s, s.xpos[k], k, rot=True) @ v - Jf_ @ v) / eps
                off = Rot.from_matrix(turns[i] @ d.xmat[k].reshape(3, 3).T).as_rotvec()
                task(Jf_, wt ** 2 * off + 2 * wt * (spin[i] - Jf_ @ v) - bias, W_SWING_ROT)
            if name in self.step_contacts and depth is not None:
                # A lateral landing must keep its depth while the ankle is still free to move.
                gap, row = ankle_depth_error(M, d, depth)
                _, ahead = ankle_depth_error(M, s, depth)
                bias = (ahead - row) @ v / eps
                task(row[None], -wt ** 2 * gap - 2 * wt * (row @ v) - bias, G['w_contact'])
            body = M.joint_site[name][0]
            pos = M.joint_world(d, name)
            J = jac(d, pos, body)
            x, dx, ddx = (t[i] for t in trajectory)
            task(J, ddx + wt ** 2 * (x - pos) + 2 * wt * (dx - J @ v) - jac_dv(pos, body, J), wgt)
        # planted contacts do not accelerate
        for J, fr, dv, pt in contacts:
            task(J, -G['kd_contact'] * (J @ v) - dv, G['w_contact'])
        for row, a_n in lost:
            task(row[None], np.atleast_1d(a_n), G['w_contact'] / 20)
        for row, dv, over in straps:
            task(row[None], np.atleast_1d(-G['kd_contact'] * (row @ v) - dv + 100 * max(over, 0)), G['w_contact'])
        for J, dv, gap in loops:
            task(J, -40 * (J @ v) - 400 * gap - dv, G['loop_w'])
        # regularisation of forces and torques
        H[nv:, nv:] += np.eye(nx - nv) * G['w_f']
        for k, (host, other, *_) in enumerate(M.loops):  # no squeezing / pulling between the two hands
            if other in ('left_hand', 'right_hand'):
                a_ = nx - nl + 3 * k
                H[a_:a_ + 3, a_:a_ + 3] += np.eye(3) * G['w_internal']
        # torque rows, limit-normalised
        hinge = M.hv
        tmax = np.maximum(M.taun, M.taup)
        Th = dyn[hinge] / tmax[:, None]
        t0 = h[hinge] / tmax
        H += G['w_tau'] * Th.T @ Th
        g += G['w_tau'] * Th.T @ t0
        rows = [dyn[hinge]]
        lo = [-STRENGTH * M.taun - h[hinge]]
        hi = [STRENGTH * M.taup - h[hinge]]
        S = SHOULDER
        for side, k in (('left', 1), ('right', -1)):
            qa, va = M.ball[side]
            Rb = Rot.from_quat(d.qpos[qa:qa + 4][[1, 2, 3, 0]]).as_matrix()  # child in thorax frame
            u = Rb @ [0, -1, 0]
            Tp = Rb @ dyn[va:va + 3]  # torque in thorax frame
            tp0 = Rb @ h[va:va + 3]
            swing = np.eye(3) - np.outer(u, u)
            for row, neg, pos in ((u @ Tp, S['rot'], S['rot']), (np.array([-1, 0, 0]) @ swing @ Tp, S['ext'], S['flex']),
                                  (np.array([0, 0, k]) @ swing @ Tp, S['add'], S['abd'])):
                pass
            for axis, neg, pos in ((u, S['rot'], S['rot']), (swing @ [-1, 0, 0], S['ext'], S['flex']),
                                   (swing @ [0, 0, k], S['add'], S['abd'])):
                rows.append((axis @ Tp)[None])
                lo.append([-STRENGTH * neg - axis @ tp0])
                hi.append([STRENGTH * pos - axis @ tp0])
        # joint range: keep the next 60 ms inside
        T = .06
        q, qd = d.qpos[M.hq], v[hinge]
        alo = np.clip((M.lo - q - qd * T) * 2 / T ** 2, None, 50)
        ahi = np.clip((M.hi - q - qd * T) * 2 / T ** 2, -50, None)
        E = np.zeros((len(hinge), nx))
        E[np.arange(len(hinge)), hinge] = 1
        rows.append(E)
        lo.append(alo)
        hi.append(np.maximum(ahi, alo))
        # friction pyramid
        mu = G['mu'] / np.sqrt(2)
        cone = np.array([[1, 0, 0], [mu, -1, 0], [mu, 1, 0], [mu, 0, -1], [mu, 0, 1]], float)
        for k in range(nc):
            F = np.zeros((5, nx))
            F[:, nv + 3 * k:nv + 3 * k + 3] = cone
            rows.append(F)
            lo.append(np.zeros(5))
            hi.append(np.full(5, 1e20))
        for k in range(ns):
            F = np.zeros((1, nx))
            F[0, nv + 3 * nc + k] = 1
            rows.append(F)
            lo.append(np.zeros(1))
            hi.append(np.full(1, 1e20))
        C = np.vstack(rows)
        lo, hi = np.concatenate(lo), np.concatenate(hi)
        free = list(range(6)) + [g_['dof'] for g_ in M.guides]  # no muscle moves these
        Aeq = dyn[free]
        beq = -h[free]
        qp = proxsuite.proxqp.dense.QP(nx, len(free), len(C))
        qp.settings.eps_abs = 1e-4
        qp.settings.max_iter = 100
        qp.settings.max_iter_in = 100
        qp.init(H, g, Aeq, beq, C, lo, hi)
        qp.solve()
        x = qp.results.x
        self.last = x
        solved = qp.results.info.status == proxsuite.proxqp.QPSolverOutput.PROXQP_SOLVED
        if not solved or np.abs(Aeq @ x - beq).max() > 5:
            self.fail += 1
        tau = dyn @ x + h
        tau[free] = 0
        # hard clip: what a muscle cannot do is not applied
        tau[hinge] = np.clip(tau[hinge], -STRENGTH * M.taun, STRENGTH * M.taup)
        for side in ('left', 'right'):
            va = M.ball[side][1]
            Rb, A, lim = shoulder_axes(M, d, side)
            T = Rb @ tau[va:va + 3]
            for _ in range(8):  # project onto the three axis limits (the axes need not be orthogonal)
                for axis, (neg, pos) in zip(A, lim):
                    x = axis @ T
                    T -= (x - np.clip(x, -STRENGTH * neg, STRENGTH * pos)) * axis / max(axis @ axis, 1e-9)
            tau[va:va + 3] = Rb.T @ T
        return tau, nc


CRANK_W = 4.  # how much the legs care where the crank is
CRANK_SLIP = .5  # rad/s: below this a crank's friction fades out instead of flipping
GRIP_DRAG_NMS, GRIP_DRAG_MAX_NM = 200., 20.  # closed hands on a bar (assumed): bounded friction, only removes energy


def grip_friction(M, d):
    """friction of the hands on a fixed bar against the body's swing about it, as a torque the bar gives each hand.
    The rate is that of the whole body about the bar: a hand is too light to carry an explicit damper stably."""
    if not M.grips:
        return
    root = M.bid['pelvis']
    mujoco.mj_subtreeVel(M.m, d)
    pivot = np.mean([g['point'] for g in M.grips], 0)
    axis = M.grips[0]['axis']
    arm = d.subtree_com[root] - pivot
    arm = arm - axis * (arm @ axis)
    rate = float(np.cross(arm, d.subtree_linvel[root]) @ axis) / max(float(arm @ arm), .01)
    torque = -float(np.clip(GRIP_DRAG_NMS * rate / len(M.grips), -GRIP_DRAG_MAX_NM, GRIP_DRAG_MAX_NM))
    for grip in M.grips:
        d.xfrc_applied[M.bid[grip['body']], 3:] = torque * axis


def settle(M, d, ids):
    """start the simulation resting on the scheduled supports: small joint correction so each just touches."""
    m = M.m
    q0 = d.qpos.copy()
    J = np.zeros((3, m.nv))
    for _ in range(40):
        mujoco.mj_kinematics(m, d)
        mujoco.mj_comPos(m, d)
        P = M.points_world(d)
        gap, nrm = M.surface(P, M.pt_r)
        use = sorted({p for p in ids if abs(gap[p]) < .05} | set(np.flatnonzero((gap < -.0002) & (gap > -.05)).tolist()))
        if not use:
            break
        A, b = [], []
        for p in use:
            mujoco.mj_jac(m, d, J, None, P[p], M.pt_body[p])
            A.append(nrm[p] @ J)
            b.append(-.0002 - gap[p])
        back = np.zeros(m.nv)
        mujoco.mj_differentiatePos(m, back, 1.0, d.qpos, q0)
        stay = np.full(m.nv, .003)
        if M.padded:
            stay[[0, 2]] = 1.  # a small correction never slides the body along its supports
        A = np.vstack([A, np.diag(stay)])
        b = np.concatenate([b, stay * back])
        step = np.linalg.solve(A.T @ A + 1e-5 * np.eye(m.nv), A.T @ b)
        mujoco.mj_integratePos(m, d.qpos, np.clip(step, -.05, .05), 1.0)
        d.qpos[M.hq] = np.clip(d.qpos[M.hq], M.lo, M.hi)
    mujoco.mj_forward(m, d)


def cable_force(M, d):
    """generalised force of the cable tensions (equipment, not an assist)."""
    Q = np.zeros(M.m.nv)
    J = np.zeros((3, M.m.nv))
    for host, local, anchor, newtons in M.cables:
        k = M.bid[host]
        p = d.xpos[k] + d.xmat[k].reshape(3, 3) @ local
        u = anchor - p
        mujoco.mj_jac(M.m, d, J, None, p, k)
        Q += J.T @ (newtons * u / np.linalg.norm(u))
    for g in M.guides:  # weight stack or spring on the rail
        # a weight or spring pulls one way; a crank's friction only ever opposes its turning, and drives nothing
        Q[g['dof']] -= g['resist'] * (np.tanh(d.qvel[g['dof']] / CRANK_SLIP) if g.get('turns') else 1.)
    return Q


def shoulder_axes(M, d, side):
    """(rotation child->girdle, three strength axes in the girdle frame, (toward negative, toward positive) limits)."""
    qa, _ = M.ball[side]
    Rb = Rot.from_quat(d.qpos[qa:qa + 4][[1, 2, 3, 0]]).as_matrix()
    u = Rb @ [0, -1, 0]
    swing = np.eye(3) - np.outer(u, u)
    k = 1 if side == 'left' else -1
    S = SHOULDER
    A = np.array([u, swing @ [-1, 0, 0], swing @ [0, 0, k]])
    return Rb, A, np.array([(S['rot'], S['rot']), (S['ext'], S['flex']), (S['add'], S['abd'])], float)


def shoulder_use(M, d, tau, side):
    va = M.ball[side][1]
    Rb, A, lim = shoulder_axes(M, d, side)
    x = A @ (Rb @ tau[va:va + 3])
    return float(np.max(np.where(x >= 0, x / lim[:, 1], -x / lim[:, 0])))


def support_margin(points, cop):
    """signed distance of cop (2,) inside (+) the convex hull of contact points (n,2)."""
    if len(points) < 3:
        return None
    try:
        H = ConvexHull(points).equations
    except Exception:
        return None
    return float(-np.max(H[:, :2] @ cop + H[:, 2]))


def bench_reaction(m, d, pads, floor_y):
    """Resultant from the bench onto the lifter, and its moment about the floor origin (world axes)."""
    wrench = np.zeros(6)
    local = np.zeros(6)
    for i, contact in enumerate(d.contact):
        if contact.geom1 not in pads and contact.geom2 not in pads:
            continue
        mujoco.mj_contactForce(m, d, i, local)
        # MuJoCo reports the wrench on geom2, in contact coordinates.
        world = local.reshape(2, 3) @ contact.frame.reshape(3, 3)
        if contact.geom2 in pads:
            world *= -1
        force, torque = world
        wrench[:3] += force
        wrench[3:] += torque + np.cross(contact.pos - [0., floor_y, 0.], force)
    return wrench


WATCHED = ('pelvis', 'neck', 'head', 'left_wrist', 'right_wrist', 'left_elbow', 'right_elbow', 'left_knee', 'right_knee',
           'left_ankle', 'right_ankle')  # joints compared between one cycle and the next


def simulate(M, ref, fps, cycles=2, every=None, push=None, verbose=False, until=None):
    """until = (fewest cycles, m): stop, at or before ``cycles``, once no watched joint is that far from where it was at
    the same moment one cycle before.
    push = (start s, duration s, force vector N): an external disturbance on the thorax, for the push test only."""
    every = every or max(int(round(.004 / M.m.opt.timestep)), 1)  # control at 250 Hz
    m, d = M.m, M.d
    dt = m.opt.timestep
    R = spline_ref(M, ref, fps, dt * every)
    n, T = R['n'], len(ref['Q'])
    ctl = Controller(M, R, ref['on'], fps)
    ctl.sched = ref['on'][(np.arange(n) * len(ref['on']) / n).astype(int) % len(ref['on'])]
    mujoco.mj_resetData(m, d)
    d.qpos[:] = R['S'][0]
    d.qvel[:] = R['V'][0]
    mujoco.mj_kinematics(m, d)
    settle(M, d, np.flatnonzero(ctl.sched[0]))
    low = M.surface(M.points_world(d), M.pt_r)[0]
    low = float((low[ctl.sched[0]] if M.padded and ctl.sched[0].any() else low).min())  # a limb hanging beside a pad is not an overlap
    d.qpos[1] += -low - .002 if low < -.01 else 0  # only a real overlap moves the whole body
    root = M.bid['pelvis']
    frames = dict(q=[], com=[], cop=[], forces=[], contacts=[], margin=[], t=[], points=[])
    pads = {m.geom(g.get('name')).id for g in M.supports if g.get('name').startswith('bench')}
    # A ring buffer retains only the delivered cycle, including every physics substep across the seam.
    bench_loads = np.zeros((n * every, 6)) if pads else None
    first_measured_lap = min(until[0], cycles) if until else cycles
    tau = np.zeros(m.nv)
    util, taus = [], []
    fell = None
    t0 = time.time()
    total = int(cycles * n)
    next_frame = 0.0
    now_at, before, changes = np.zeros((n, len(WATCHED), 3)), None, []
    slip_net = {}
    hinge_taumax = lambda t: np.where(t >= 0, t / M.taup, -t / M.taun)
    for k in range(total):
        i = k % n
        mujoco.mj_forward(m, d)
        now_at[i] = [M.joint_world(d, name) for name in WATCHED]
        tau, nc = ctl.solve(d, i)
        taus.append(tau[M.hv].copy())
        util.append(np.concatenate([hinge_taumax(tau[M.hv]), [shoulder_use(M, d, tau, s) for s in ('left', 'right')]]))
        # friction slip: tangential velocity of the body material at each loaded contact point (zero when rolling)
        Jp = np.zeros((3, m.nv))
        for c, con in enumerate(d.contact):
            pt = M.pt_geom.get(con.geom1, M.pt_geom.get(con.geom2))
            F6 = np.zeros(6)
            if pt is None:
                continue
            mujoco.mj_contactForce(m, d, c, F6)
            if F6[0] < 5:
                continue
            mujoco.mj_jac(m, d, Jp, None, con.pos, M.pt_body[pt])
            v = Jp @ d.qvel
            nrm = con.frame[:3]
            v -= nrm * (v @ nrm)
            slip_net.setdefault(pt, []).append((float(d.time), v * dt * every, float(F6[0])))
        assert not np.any(tau[:6])  # no root actuation
        d.qfrc_applied[:] = tau + cable_force(M, d)
        for sub in range(every):
            now = d.time
            d.xfrc_applied[:] = 0
            grip_friction(M, d)
            if push and push[0] <= now < push[0] + push[1]:
                d.xfrc_applied[M.bid['thorax'], :3] = push[2]
            mujoco.mj_step(m, d)
            if pads and k // n + 1 >= first_measured_lap:
                bench_loads[i * every + sub] = bench_reaction(m, d, pads, M.floor_y)
        if not np.isfinite(d.qpos).all() or np.abs(d.qvel).max() > 100:
            fell = dict(t=round(d.time, 2), why='numerical')
            break
        if d.time >= next_frame - 1e-9:
            next_frame += 1 / 30
            mujoco.mj_forward(m, d)
            F = np.zeros(6)
            pts, fs = [], []
            for c, con in enumerate(d.contact):
                pt = M.pt_geom.get(con.geom1, M.pt_geom.get(con.geom2))
                if pt is None:
                    continue
                mujoco.mj_contactForce(m, d, c, F)
                if F[0] > 1:
                    pts.append(con.pos.copy())
                    fs.append(F[0])
            com = d.subtree_com[root].copy()
            cop = margin = None
            if fs:
                pts_a = np.array(pts)
                cop = (np.array(fs)[:, None] * pts_a).sum(0) / sum(fs)
                margin = support_margin(pts_a[:, [0, 2]], cop[[0, 2]])
            frames['q'].append(d.qpos.copy())
            frames['com'].append(com)
            frames['cop'].append(cop if cop is not None else np.full(3, np.nan))
            frames['margin'].append(np.nan if margin is None else margin)
            frames['contacts'].append(pts)
            frames['t'].append(d.time)
            frames['points'].append(M.points_world(d).copy())
        # fall test
        e = np.zeros(m.nv)
        mujoco.mj_differentiatePos(m, e, 1.0, d.qpos, R['S'][(i + 1) % n])
        com = d.subtree_com[root]
        if np.linalg.norm(com - R['com'][i]) > .25 or np.linalg.norm(e[3:6]) > 1.0:
            fell = dict(t=round(float(d.time), 2), why='com' if np.linalg.norm(com - R['com'][i]) > .25 else 'pelvis tilt',
                        com_err_cm=[round(float(x) * 100) for x in (com - R['com'][i])])
            break
        if i == n - 1:  # a cycle is complete
            if before is not None:
                changes.append(float(np.linalg.norm(now_at - before, axis=-1).max()))
                if until and len(changes) + 1 >= until[0] and changes[-1] < until[1]:
                    break
            before = now_at.copy()
    d.xfrc_applied[:] = 0
    last = max(d.time - n * R['h'], 0)
    slip = {}
    for pt, rows in slip_net.items():
        rows = [r for r in rows if r[0] >= last and r[0] > .3]  # skip the initial settling
        if len(rows) > 50:
            step = np.array([r[1] for r in rows])
            slip[M.points[pt][0]] = dict(net_mm=round(float(np.linalg.norm(step.sum(0))) * 1000, 2),
                                         path_mm=round(float(np.linalg.norm(step, axis=1).sum()) * 1000, 2),
                                         mean_mm_s=round(float(np.linalg.norm(step, axis=1).sum() / (len(rows) * dt * every)) * 1000, 2),
                                         mean_normal_N=round(float(np.mean([r[2] for r in rows]))))
    return dict(bench_loads=bench_loads, slip=slip, frames=frames, util=np.array(util), taus=np.array(taus), fell=fell, seconds=time.time() - t0, R=R, sim_s=float(d.time),
                qp_fail=ctl.fail, period=n * R['h'], lap_s=n * every * dt, cycle_change_m=changes)
