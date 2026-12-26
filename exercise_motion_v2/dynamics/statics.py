"""Quasi-static feasibility with any mix of support forces. Nothing here knows an exercise or a piece of equipment
by name: a support is a set of force directions at a point (friction cone of a surface, pull along a strap, any
direction at a closed grip), a known force (cable tension) or gravity and the inertia of the centre of mass."""
import numpy as np
from scipy.optimize import nnls

from .solver import proxsuite

STRAP_HEADROOM_M = .50  # inferred rig, including ring diameter and free strap above the highest grip
MU = .9 * .8 / np.sqrt(2)  # the controller's friction pyramid, with a little margin
G = np.array([0, -9.81, 0.])


def cone(n):
    t1 = np.cross(n, [1., 0, 0] if abs(n[0]) < .9 else [0, 0, 1.])
    t1 /= np.linalg.norm(t1)
    t2 = np.cross(n, t1)
    g = np.array([n + MU * t1, n - MU * t1, n + MU * t2, n - MU * t2])
    return g / np.linalg.norm(g, axis=1)[:, None]


def cable_forces(M, J):
    """per cable: (force vector per frame, point of application per frame) from the reference hand."""
    out = []
    for host, local, anchor, newtons in M.cables:
        side = host.split('_')[0]
        r = J[side + '_wrist'] + (J[side + '_hand'] - J[side + '_wrist']) * .6
        u = anchor - r
        out.append((newtons * u / np.linalg.norm(u, axis=1)[:, None], r))
    return out


def hand(J, body):
    side = body.split('_')[0]
    return J[side + '_wrist'] + (J[side + '_hand'] - J[side + '_wrist']) * .6


def generators(M, P, nrm, on, J, t, anchors):
    """(points, unit directions): every force the supports can give at frame t, as non-negative multiples."""
    pts, dirs = [], []
    for i in np.flatnonzero(on[t]):
        for g in cone(nrm[t, i]):
            pts.append(P[t, i] - nrm[t, i] * M.pt_r[i])
            dirs.append(g)
    for strap, a in zip(M.straps, anchors):  # pulls only, toward its anchor
        h = hand(J, strap['body'])[t]
        pts.append(h)
        dirs.append((a - h) / np.linalg.norm(a - h))
    for grip in M.grips:  # a closed hand on something fixed: any direction
        for axis in np.vstack([np.eye(3), -np.eye(3)]):
            pts.append(grip['point'])
            dirs.append(axis)
    return np.array(pts).reshape(-1, 3), np.array(dirs).reshape(-1, 3)


def known_force(M, J, C, acc, t):
    """(force, moment about the origin) the supports must still supply besides the moment of c x force."""
    mass = M.m.body_subtreemass[M.bid['pelvis']]
    F = mass * (acc[t] - G)
    moment = np.zeros(3)
    for f, r in cable_forces(M, J):
        F = F - f[t]
        moment -= np.cross(r[t], f[t])
    return F, moment


def accel(C, fps, hz=1.5):
    T = len(C)
    k = np.fft.rfftfreq(T, 1 / fps)
    X = np.fft.rfft(C, axis=0) * np.where(k <= hz, -(2 * np.pi * k) ** 2, 0)[:, None]
    return np.fft.irfft(X, T, axis=0)


def residual(M, P, nrm, on, J, C, acc, frames, anchors):
    """unbalanced wrench per frame as a share of body weight (moments over a 0.2 m lever)."""
    W = M.m.body_subtreemass[M.bid['pelvis']] * 9.81
    out = []
    for t in frames:
        p, d = generators(M, P, nrm, on, J, t, anchors)
        F, mo = known_force(M, J, C, acc, t)
        b = np.concatenate([F, (mo + np.cross(C[t], F)) / .2])
        if not len(p):
            out.append(np.linalg.norm(b) / W)
            continue
        A = np.vstack([d.T, np.cross(p, d).T / .2])
        out.append(nnls(A, b, maxiter=1000)[1] / W)
    return np.array(out)


def solve_anchors(M, P, nrm, on, J, C, fps):
    """where the unseen strap anchors must be: the observed movement has to be physically possible from them and a
    strap keeps its length. All straps hang from one rig, so they shift together. -> anchors, report"""
    if not M.straps:
        return None
    T = len(C)
    frames = np.arange(0, T, max(T // 12, 1))
    acc = accel(C, fps)
    hands = [hand(J, s['body']) for s in M.straps]
    base = np.array([s['anchor'] for s in M.straps])
    # Fit the unseen rig horizontally. Letting height compete on force residual alone
    # sends the inferred suspension points arbitrarily far above the hands.
    height = max(h[:, 1].max() for h in hands) + STRAP_HEADROOM_M

    def place(dx, dz):
        a = base + [dx, 0, dz]
        a[:, 1] = height
        return a

    def cost(x):
        a = place(*x)
        length = float(np.mean([np.std(np.linalg.norm(h - ai, axis=1)) for h, ai in zip(hands, a)]))
        res = residual(M, P, nrm, on, J, C, acc, frames, a)
        # balance first, then the strap keeping its observed length, then staying near the drawn guess
        return float(np.sqrt((res ** 2).mean()) * 4 + length * 2 + .005 * (abs(x[0]) + abs(x[1])))

    best = min(((x, z) for x in np.arange(-1.6, 1.61, .2) for z in np.arange(-.6, .61, .2)), key=cost)
    best = min(((best[0] + i, best[1] + j) for i in np.arange(-.15, .16, .05) for j in np.arange(-.1, .11, .1)), key=cost)
    anchors = place(*best)
    before, after = residual(M, P, nrm, on, J, C, acc, frames, base), residual(M, P, nrm, on, J, C, acc, frames, anchors)
    return anchors, dict(moved_cm=np.round(100 * (anchors - base)).tolist(), unbalanced_before=round(float(before.max()), 3),
                         unbalanced_after=round(float(after.max()), 3),
                         strap_length_change_cm=round(float(max(np.ptp(np.linalg.norm(h - a, axis=1)) for h, a in zip(hands, anchors))) * 100, 1))


def filter_com(M, C, P, nrm, on, J, fps):
    """the centre of mass nearest to the reference that the supports can actually hold, when they are not only
    surfaces (straps, grips): min |c - c_ref|^2 + w |(c - c_ref)''|^2 + wrench residual, over c (horizontal) and forces."""
    T = len(C)
    n = max(int(round(T / fps * 12)), 8)
    idx = (np.arange(n) * T / n).astype(int)
    dt = T / fps / n
    c = C[idx]
    acc = accel(C, fps)
    W = M.m.body_subtreemass[M.bid['pelvis']] * 9.81
    D = (np.roll(np.eye(n), -1, 0) - 2 * np.eye(n) + np.roll(np.eye(n), 1, 0)) / dt ** 2
    gens = [generators(M, P, nrm, on, J, t, [s['anchor'] for s in M.straps]) for t in idx]
    sizes = [len(p) for p, _ in gens]
    nx = 2 * n + sum(sizes)
    H = np.eye(nx) * 1e-9
    g = np.zeros(nx)
    S = np.eye(n) + .01 * D.T @ D
    for k, col in enumerate((0, 2)):
        H[k * n:(k + 1) * n, k * n:(k + 1) * n] += S
        g[k * n:(k + 1) * n] -= S @ c[:, col]  # the correction is small and smooth; the movement itself is free
    at = 2 * n
    for k, t in enumerate(idx):
        p, d = gens[k]
        m_ = len(p)
        F, mo = known_force(M, J, C, acc, t)
        A = np.zeros((6, nx))
        if m_:
            A[:3, at:at + m_] = d.T / W
            A[3:, at:at + m_] = np.cross(p, d).T / W
        # moment: sum p x f - c x F = mo, c = (cx, c_ref_y, cz)
        A[3:, k] = -np.cross([1., 0, 0], F) / W
        A[3:, n + k] = -np.cross([0, 0, 1.], F) / W
        b = np.concatenate([F, mo + np.cross([0, c[k, 1], 0], F)]) / W
        w = 100. * np.array([1, 1, 1, 25, 25, 25])
        H += A.T @ (w[:, None] * A)
        g -= A.T @ (w * b)
        H[at:at + m_, at:at + m_] += np.eye(m_) * 1e-8
        at += m_
    Cm = np.zeros((nx - 2 * n, nx))
    Cm[:, 2 * n:] = np.eye(nx - 2 * n)
    qp = proxsuite.proxqp.dense.QP(nx, 0, len(Cm))
    qp.settings.eps_abs = 1e-6
    qp.settings.max_iter = 500
    qp.init(H, g, None, None, Cm, np.zeros(len(Cm)), np.full(len(Cm), 1e20))
    qp.solve()
    x = qp.results.x
    out = C.copy()
    tt = np.arange(T) / fps
    for k, col in ((0, 0), (1, 2)):
        out[:, col] = C[:, col] + np.interp(tt, idx / fps, x[k * n:(k + 1) * n] - c[:, col], period=T / fps)
    moved = np.linalg.norm((out - C)[:, [0, 2]], axis=1)
    return out, dict(moved_mean_cm=round(float(moved.mean()) * 100, 2), moved_max_cm=round(float(moved.max()) * 100, 2))
