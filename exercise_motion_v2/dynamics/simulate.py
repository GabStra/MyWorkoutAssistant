"""Build the simulated scene for one smooth motion, run the controller on it, measure and resample the result."""
import copy
import time
from types import SimpleNamespace

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation as Rot

from ..contracts import SMPL_NAMES
from ..implements import square_to_axis
from ..motion_change import motion_change
from ..physics.clearance import drawn_body
from ..physics.drawn_body import _surface_samples
from ..physics.pedals import PEDAL_TOP_M, PLATFORM_HALF_M, platform_parts
from ..physics.torso import upper_back_correction
from .quality import PAD_GAP_M
from .control import simulate
from .scene import is_level
from .humanoid import ANCHOR_RADIUS, ANCHOR_UP, FIXTURES, FOOT_PITCH, GROUP_OF_JOINT, Model, Skeleton, vec
from . import hands, steps
from .reference import build_reference, fk

DT = .0005  # s, simulation step
CYCLES = 4  # loops always simulated; the last one is the result
MAX_CYCLES = 16  # loops after which a motion that still changes from one to the next has not settled
STEADY_M = .005  # the largest change between the same moment of two successive loops of a settled motion
NAMES = list(SMPL_NAMES)
TRACK = ['pelvis', 'neck', 'head', 'left_wrist', 'right_wrist', 'left_elbow', 'right_elbow', 'left_knee', 'right_knee',
         'left_ankle', 'right_ankle']


def align_flat_bench(M, pads):
    """Flat seat and backrest form one support. The lowest non-penetrating height wins."""
    if sorted(o.get('surfaceId', '') for o in pads) != ['backrest', 'seat']:
        return
    geoms = [g for g in M.supports if not g.get('name').startswith(('restraint', 'seat'))]
    if len(geoms) != 2:
        return
    indices = [M.m.geom(g.get('name')).id for g in geoms]
    for k in indices:
        normal = Rot.from_quat(M.m.geom_quat[k, [1, 2, 3, 0]]).apply([0., 1., 0.])
        if not is_level(normal):
            return
    height = min(M.m.geom_pos[k, 1] + M.m.geom_size[k, 1] for k in indices)
    for k, geom in zip(indices, geoms):
        M.m.geom_pos[k, 1] = height - M.m.geom_size[k, 1]
        geom.set('pos', vec(M.m.geom_pos[k]))
        _rebound(M.m, k)


def fit_pads(M, spec, J, ix):
    """drawn pads go where this input rests on them: top face at the pad's support depth below its joints, and wide
    enough to carry them (both recorded in M.moved_cm)."""
    pads = [o for o in spec['objects'] if o['kind'] == 'BENCH']
    M.pad_fit = []
    held = [g for g in M.supports if not g.get('name').startswith(('restraint', 'seat'))]
    if len(pads) != len(held):
        M.assumed.append(f'ASSUMED pads left as drawn: {len(M.supports)} geoms for {len(pads)} pad objects')
        return
    for o, g in zip(pads, [g for g in M.supports if not g.get('name').startswith(('restraint', 'seat'))]):
        js = [J[:, ix[j]] for j in o.get('supportJoints') or () if j in ix]
        if not js:
            continue
        c = np.fromstring(g.get('pos'), sep=' ')
        half = np.fromstring(g.get('size'), sep=' ')
        q = np.fromstring(g.get('quat'), sep=' ')
        R = Rot.from_quat(q[[1, 2, 3, 0]]).as_matrix()
        thin = int(np.argmin(half))
        n = R[:, thin] * (1 if R[1, thin] >= 0 else -1)
        # the top face goes where the drawn body's surface is under each carried joint
        # (a foot resting on its instep keeps the given depth). The joint needing the lowest top sets it: nothing is
        # pushed up into the others, they come down onto it
        depth = [o.get('supportDepthMeters', 0) if j.endswith(('ankle', 'foot')) else M.depth.get(j.split('_')[-1], o.get('supportDepthMeters', 0))
                 for j in o.get('supportJoints') or () if j in ix]
        lift = float(min(np.median((x - c) @ n) - d for x, d in zip(js, depth))) - half[thin]
        c = c + lift * n
        local = np.array([np.median((x - c) @ R, axis=0) for x in js])
        lo, hi = np.minimum(-half, local.min(0) - .06), np.maximum(half, local.max(0) + .06)  # grow only that side
        lo[thin], hi[thin] = -half[thin], half[thin]
        c = c + R @ ((lo + hi) / 2)
        wide = (hi - lo) / 2
        # a pad must not cut through a limb it does not carry: trim the edge nearest to that limb
        held = set(o.get('supportJoints') or ())
        free = [(a, b) for a, b in (('hip', 'knee'), ('knee', 'ankle')) ]
        for side in ('left', 'right'):
            for a, b in free:
                a, b = f'{side}_{a}', f'{side}_{b}'
                if a in held or b in held:
                    continue
                for f in (.5, .75, 1.):
                    local = (J[:, ix[a]] * (1 - f) + J[:, ix[b]] * f - c) @ R
                    inside = (np.abs(local) < wide + .07).all(1)
                    if inside.mean() < .2:
                        continue
                    p = np.median(local[inside], axis=0)
                    cut = {(k, s): wide[k] - (s * p[k] - .07) for k in range(3) if k != thin for s in (-1, 1)}
                    carried = np.array([np.median((x - c) @ R, axis=0) for x in js])
                    ok = {(k, s): v for (k, s), v in cut.items() if (s * carried[:, k] + .04 <= wide[k] - v).all()}
                    if not ok:
                        M.assumed.append(f'UNSUPPORTED pad {o.get("surfaceId")}: overlaps the free {a}-{b} and cannot be trimmed')
                        continue
                    (k, s), v = min(ok.items(), key=lambda kv: kv[1])
                    if v > 0:
                        wide[k] -= v / 2
                        c = c - s * R[:, k] * v / 2
        g.set('pos', vec(c))
        g.set('size', vec(wide))
        k = mujoco.mj_name2id(M.m, mujoco.mjtObj.mjOBJ_GEOM, g.get('name'))
        M.m.geom_pos[k], M.m.geom_size[k] = c, wide
        _rebound(M.m, k)
        M.pad_fit.append(dict(pad=o.get('surfaceId'), lifted_cm=round(100 * lift, 1), widened_cm=np.round(200 * (wide - half)).tolist()))
    align_flat_bench(M, pads)


SEAT_REACH_M = .10
BIKE_TUBE_M, PEDAL_CLEAR_M = .035, .015  # the thickest frame tube's radius; air between it and a shoe
SADDLE_M = (.018, .055, .012, .06)  # drawn saddle: half width, half length, half depth, and how far back it sits
CRANK_RESIST_NM = 20.  # about 125 W at 60 turns a minute (assumed: no planned resistance)


def crank(o, J, ix, at, half):
    """the crank that fits the circles the two soles went round: axle, radius, pedal angles and turns per loop."""
    soles = {limb: at(limb) for limb in o['contacts']}
    centre = np.mean(list(soles.values()), axis=(0, 1))
    across = np.median(J[:, ix['left_hip']] - J[:, ix['right_hip']], axis=0) * [1, 0, 1]
    across /= np.linalg.norm(across)
    ahead, up = np.cross(across, [0, 1, 0]), np.array([0, 1., 0])
    # a bike is built about its rider: the pedals stand equally far either side of the hips, wherever the
    # reconstruction put the feet sideways
    middle = np.median(J[:, ix['pelvis']], axis=0)
    centre = centre + across * float((middle - centre) @ across)
    # each foot's own circle: a reconstruction can float one leg above the other, which must not shrink the radius
    spans = {limb: np.array([(x @ d).min() for d in (ahead, up)] + [(x @ d).max() for d in (ahead, up)])
             for limb, x in soles.items()}
    radius = float(np.mean([(v[2:] - v[:2]) / 2 for v in spans.values()]))
    # one axle for both: as low as the foot that goes lower, so the leg seen reaching furthest can still reach it
    centre = centre + up * (min((v[1] + v[3]) / 2 for v in spans.values()) - centre @ up)
    plane = {limb: np.stack(((x - (v[0] + v[2]) / 2 * ahead) @ ahead, (x - (v[1] + v[3]) / 2 * up) @ up), 1)
             for (limb, x), v in zip(soles.items(), spans.values())}
    angle = np.unwrap(np.arctan2(plane['left_foot'][:, 1], plane['left_foot'][:, 0]))
    turns = (angle[-1] - angle[0]) * len(angle) / max(len(angle) - 1, 1) / (2 * np.pi)
    if round(abs(turns)) < 1:
        raise ValueError(f'the feet do not go round a crank in this loop ({turns:.2f} turns)')
    way, turns = np.sign(turns), int(round(abs(turns)))
    drift = angle - way * 2 * np.pi * turns * np.arange(len(angle)) / len(angle)
    start = float(np.angle(np.mean(np.exp(1j * drift))))
    o.update(center=centre.tolist(), radius=radius, turns=turns, resist_Nm=CRANK_RESIST_NM,
             axle=(-way * across).tolist(), across=across.tolist(), pedals={})
    for limb, x in soles.items():
        a = start if limb == 'left_foot' else start + np.pi
        o['pedals'][limb] = (radius * (np.cos(a) * ahead + np.sin(a) * up)
                             + across * (half if limb == 'left_foot' else -half)).tolist()


def centre_rider(spec, J, ix, world):
    """a cyclist sits square on one upright plane, the bike's: left and right mirror each other across it. A
    camera beside the bike cannot see the sideways offsets a reconstruction puts in. The plane runs along the nearest
    axis of the pipeline's frame (``world`` turns that frame into J's), so the front view looks straight down it."""
    if any(o['kind'] == 'CRANK' for o in spec['objects']):
        facing = world.T @ heading(J, ix)
        yaw = np.arctan2(facing[0], facing[2])
        turn = world @ Rot.from_euler('y', np.round(yaw / (np.pi / 2)) * np.pi / 2 - yaw).as_matrix() @ world.T
        hips = np.median(J[:, ix['pelvis']], axis=0) * [1, 0, 1]
        J[:] = (J - hips) @ turn.T + hips
        across = np.cross([0, 1, 0], heading(J, ix))
        side = J @ across
        out = side - np.median(side[:, ix['pelvis']])
        want = np.zeros_like(side)
        for name, i in ix.items():
            if name.startswith(('left_', 'right_')):
                other = ix[('right_' + name[5:]) if name.startswith('left_') else ('left_' + name[6:])]
                want[:, i] = (side[:, i] - side[:, other]) / 2
        J += (want - out)[..., None] * across


def pedal_half_spacing(M, J, ix):
    """half the distance between the two feet: no narrower than the hips, and clear of the frame by the drawn
    shoe's own width."""
    hips = J[:, ix['left_hip']] - J[:, ix['right_hip']]
    shoe = max(float(np.abs(p[:, 0] - p[:, 0].mean()).max())  # body frame at rest: x to the side
               for name, frames in drawn_samples(M, M.m.qpos0[None]).items() if name.endswith('_foot') for p in frames)
    return max(float(np.median(np.linalg.norm(hips[:, [0, 2]], axis=1))) / 2, BIKE_TUBE_M + shoe + PEDAL_CLEAR_M)


def level_pedalling_feet(spec, J, ix):
    """a foot that pedals rides a level platform. The fit leaves the ankle of a foot that stands on nothing at rest,
    which tips the sole with the shank all the way round the circle."""
    if any(o['kind'] == 'CRANK' for o in spec['objects']):
        ahead = heading(J, ix)
        for side in ('left', 'right'):
            a, f = ix[side + '_ankle'], ix[side + '_foot']
            length = float(np.median(np.linalg.norm(J[:, f] - J[:, a], axis=1)))
            J[:, f] = J[:, a] + length * (np.cos(FOOT_PITCH) * ahead - np.sin(FOOT_PITCH) * np.array([0, 1., 0]))


def heading(J, ix):
    """the level direction the hips face."""
    across = np.median(J[:, ix['left_hip']] - J[:, ix['right_hip']], axis=0) * [1, 0, 1]
    return np.cross(across / np.linalg.norm(across), [0, 1, 0])


def refit_crank(M, spec, J, ix):
    """fit the crank again to where the model's own soles are, now that the model says where a sole is."""
    for o in spec['objects']:
        if o['kind'] == 'CRANK':
            ahead = heading(J, ix)

            def sole(limb):
                _, up, forward = M.pedal_point(limb)  # body frame: x to the side, y up, z forward
                return J[:, ix[limb.split('_')[0] + '_ankle']] + forward * ahead + up * np.array([0, 1., 0])
            crank(o, J, ix, sole, pedal_half_spacing(M, J, ix))
            # from here the feet are where the pedals go: the flywheel keeps the cadence even, and the sole stays level
            centre, axle = np.array(o['center']), np.array(o['axle'])
            turned = Rot.from_rotvec(np.outer(2 * np.pi * o['turns'] * np.arange(len(J)) / len(J), axle))
            for limb, pedal in o['pedals'].items():
                side = limb.split('_')[0]
                _, up, forward = M.pedal_point(limb)
                a, f = ix[side + '_ankle'], ix[side + '_foot']
                foot = J[:, f] - J[:, a]
                # the model's own leg, not the reconstruction's: its two legs need not be the same length
                leg = [float(np.linalg.norm(M.sk.p[f'{side}_{y}'] - M.sk.p[f'{side}_{x}']))
                       for x, y in (('hip', 'knee'), ('knee', 'ankle'))]
                J[:, a] = centre + turned.apply(pedal) - forward * ahead - up * np.array([0, 1., 0])
                J[:, f] = J[:, a] + foot
                bend_to(J, ix, side, ahead, *leg)


def bend_to(J, ix, side, ahead, thigh, shank):
    """put the knee where this leg's own thigh and shank join hip and ankle, pointing the way the rider faces: a
    pedalling knee tracks over its pedal."""
    h, k, a = (ix[f'{side}_{x}'] for x in ('hip', 'knee', 'ankle'))
    line = J[:, a] - J[:, h]
    far = np.linalg.norm(line, axis=1, keepdims=True)
    far_ = np.clip(far, abs(thigh - shank) + 1e-3, thigh + shank - 1e-3)
    line /= far
    pole = ahead - line * (line @ ahead)[:, None]
    pole /= np.linalg.norm(pole, axis=1, keepdims=True)
    along = (thigh ** 2 - shank ** 2 + far_ ** 2) / (2 * far_)
    J[:, k] = J[:, h] + line * along + pole * np.sqrt(np.maximum(thigh ** 2 - along ** 2, 0))


def fixtures(spec, J, ix):
    """geometry of equipment fixed to the room, from where the body that uses it is."""
    at = lambda limb: J[:, ix[limb.split('_')[0] + '_wrist']] * .4 + J[:, ix[limb.split('_')[0] + '_hand']] * .6 \
        if limb.endswith('hand') else (J[:, ix[limb.split('_')[0] + '_ankle']] + J[:, ix[limb]]) / 2 - [0, .05, 0]
    for o in spec['objects']:
        if o['kind'] == 'BAR':  # straight and level: one height and one depth for every hand on it
            p = {limb: np.median(at(limb), axis=0) for limb in o['contacts']}
            mid = np.mean(list(p.values()), axis=0)
            axis = list(p.values())[0] - list(p.values())[-1]
            axis = axis * [1, 0, 1] / np.linalg.norm(axis[[0, 2]])
            axis = square_to_axis(axis) @ axis
            o['points'] = {limb: (mid + axis * ((x - mid) @ axis)).tolist() for limb, x in p.items()}
        elif o['kind'] == 'GUIDE':  # a straight rail along the way the limbs move
            path = np.mean([at(limb) for limb in o['contacts']], axis=0)
            axis = np.linalg.svd(path - path.mean(0))[2][0]
            away = path.mean(0) - J[:, ix['pelvis']].mean(0)
            o['axis'] = (axis * np.sign(axis @ away)).tolist()  # positive = pushing away from the trunk
            p = {limb: np.median(at(limb), axis=0) for limb in o['contacts']}
            mid = np.mean(list(p.values()), axis=0)
            # one flat carriage: every limb on the same face (no offset along the rail) and the face not rolled
            a = np.array(o['axis'])
            across = (list(p.values())[0] - list(p.values())[-1]) * [1, 0, 1]
            across -= a * (across @ a)
            if np.linalg.norm(across) > 1e-3:
                across /= np.linalg.norm(across)
                p = {limb: mid + across * ((x - mid) @ across) for limb, x in p.items()}
            o['points'] = {limb: x.tolist() for limb, x in p.items()}
            if abs(o['axis'][1]) < .34:  # a flat rail has no gravity to resist with: a weight stack pulls back
                o['resist_N'] = 9.81 * o.get('load_kg', 40.)
        elif o['kind'] == 'CRANK':
            # the hips' own width until the model can say how wide its shoes are (refit_crank)
            crank(o, J, ix, at, float(np.median(np.linalg.norm(J[:, ix['left_hip']] - J[:, ix['right_hip']], axis=1))) / 2)
        elif o['kind'] == 'SEAT':  # under the middle of where the pelvis was
            p = np.median(J[:, ix['pelvis']], axis=0)
            o['pos'], o['half'] = [float(p[0]), float(p[1]) - .135, float(p[2])], [.09, .02, .045]
        elif o['kind'] == 'RESTRAINT':  # a padded bar lying across the listed joints, on top
            p = np.array([np.median(J[:, ix[j]], axis=0) for j in o['joints']])
            mid = p.mean(0)
            span = np.abs(p - mid).max(0) + .08
            top = float(max(x[1] for x in p)) + ANCHOR_UP + ANCHOR_RADIUS + .03 + .012  # the retargeted knees sit a little higher
            o['pos'] = [mid[0], top, mid[2]]
            o['half'] = [max(span[0], .06), .03, max(span[2], .06)]
def drawn_samples(M, Q):
    """{part: points of the DRAWN mesh} of the body in poses spread over the reference."""
    J = np.array([joints(M, q)[0] for q in Q[::max(len(Q) // 8, 1)]])
    body = drawn_body(J, NAMES, loop=False)
    out = {}
    for t in range(len(J)):
        for name, (v, faces) in body.frame(t).items():
            out.setdefault(name, []).append(_surface_samples(v[faces]))
    return out


def _rebound(m, geom):
    """Tell collision detection where a pad moved or grown after compiling now is. Its bounds, and the tree built over
    them, date from compiling: contacts beyond them were only found once a limb was centimetres deep, and threw it."""
    half = m.geom_size[geom]
    m.geom_rbound[geom] = np.linalg.norm(half)
    m.geom_aabb[geom] = [0, 0, 0, *half]
    m.opt.disableflags |= mujoco.mjtDisableBit.mjDSBL_MIDPHASE


PAD_SETTLED_M = .01  # the most a pad may still be out for a solved body
SETTLE_ROUNDS = 6


def _lies_along(parts, axis):
    """whether the trunk runs along this pad axis."""
    head, hips = (np.concatenate(parts[name]).mean(0) for name in ('head', 'hips'))
    return abs(np.dot(head - hips, axis)) > .5 * np.linalg.norm(head - hips)


def settle_pads(M, spec, Q, limit=None):
    """body and supports are decided together: each pad is laid against the drawn surface of what it carries, so it
    touches and does not cut in. A pad that carries the back also takes the back's angle: trunk and head both rest."""
    parts = drawn_samples(M, Q)
    pads = [o for o in spec['objects'] if o['kind'] == 'BENCH']
    M.pad_settle, M.pad_across = [], False
    for o, g in zip(pads, [g for g in M.supports if not g.get('name').startswith(('restraint', 'seat'))]):
        held = o.get('supportJoints') or ()
        c, half, quat = (np.fromstring(g.get(k), sep=' ') for k in ('pos', 'size', 'quat'))
        R = Rot.from_quat(quat[[1, 2, 3, 0]]).as_matrix()
        thin = int(np.argmin(half))
        n = R[:, thin] * (1 if R[1, thin] >= 0 else -1)
        long, lat = sorted((k for k in range(3) if k != thin), key=lambda k: -half[k])
        top = c + n * half[thin]
        side = lambda j: j.split('_')[0] + '_' if j.split('_')[0] in ('left', 'right') else ''
        names = []
        for j in held:  # what rests: trunk, pelvis and thighs, or knee and shin, or the foot; a hand only if nothing else
            part = j.split('_')[-1]
            names += dict(spine3=['torso'], hip=['hips', side(j) + 'thigh'], knee=[side(j) + 'knee', side(j) + 'shin'],
                          ankle=[side(j) + 'foot'], wrist=[side(j) + 'wrist', side(j) + 'hand']).get(part, [])
        if any(j.endswith(('knee', 'ankle', 'hip', 'spine3')) for j in held):
            names = [x for x in names if not x.endswith(('wrist', 'hand'))]
        groups = [np.concatenate([x for name in names for x in parts.get(name, ())] or [np.zeros((0, 3))])]
        across = tuple(held) == ('spine3',) and not _lies_along(parts, R[:, long])  # a flat bench across the body
        M.pad_across |= across
        if 'spine3' in held and not across:  # its two ends, low and high on the trunk, both rest
            trunk = np.concatenate([x for name in ('torso', 'hips', 'head') for x in parts.get(name, ())])
            d = trunk - top
            trunk = trunk[(np.abs(d @ R[:, lat]) < half[lat] + .02) & (np.abs(d @ n) < .2) & (np.abs(d @ R[:, long]) < half[long] + .02)]
            at = (trunk - top) @ R[:, long]
            lo, hi = np.quantile(at, [.02, .98])
            groups = [trunk[at < lo + (hi - lo) / 3], trunk[at > hi - (hi - lo) / 3]]

        def lowest(angle):
            turn = Rot.from_rotvec(R[:, lat] * angle).as_matrix()
            m, u, v = turn @ n, turn @ R[:, long], R[:, lat]
            out = []
            for pts in groups:
                d = pts - top
                over = (np.abs(d @ u) < half[long] + .02) & (np.abs(d @ v) < half[lat] + .02) & (np.abs(d @ m) < .2)
                out.append(float((d[over] @ m).min()) if over.any() else None)
            return out, turn
        angle = 0.
        if len(groups) == 2 and all(x is not None for x in lowest(0.)[0]) and not is_level(n):  # a flat bench stays flat
            tries = np.radians(np.arange(-25, 25.01, .25))
            miss = [abs(a[0] - a[1]) if None not in a else np.inf for a in (lowest(t)[0] for t in tries)]
            angle = float(tries[int(np.argmin(miss))])
        low, turn = lowest(angle)
        low = [x for x in low if x is not None]
        if not low:
            continue
        m = turn @ n
        if limit is not None and abs(min(low)) > limit:  # the solved body would be left hanging or buried: keep the pad
            M.pad_settle.append(dict(pad=o.get('surfaceId'), kept=True, off_cm=round(float(min(low)) * 100, 1)))
            continue
        c2 = top + m * (min(low) - half[thin])
        q = Rot.from_matrix(turn @ R).as_quat()[[3, 0, 1, 2]]
        g.set('pos', vec(c2))
        g.set('quat', vec(q))
        k = mujoco.mj_name2id(M.m, mujoco.mjtObj.mjOBJ_GEOM, g.get('name'))
        M.m.geom_pos[k], M.m.geom_quat[k] = c2, q
        _rebound(M.m, k)
        M.pad_settle.append(dict(pad=o.get('surfaceId'), turned_deg=round(float(np.degrees(angle)), 1), moved_cm=round(float(min(low)) * 100, 1)))
    align_flat_bench(M, pads)


# the drawn parts that can rest at each arm contact point, by the end of the point's name (the knee sphere already
# covers the drawn knee, and the feet and trunk are placed on the drawn surface where they are defined)
LIMB_SURFACE = dict(palm_heel=('hand', 'wrist'), palm_i=('hand',), palm_o=('hand',),
                    elbow=('elbow', 'forearm', 'upper_arm'))
NEAR = .05  # m: how far to the side of a contact point the drawn surface still rests with it


def drawn_radii(M, ref):
    """radius of the resting arm points the DRAWN part reaches further under than their sphere, in the pose it rests in. The
    drawn cross-sections are flat and do not turn with the forearm, so one number per part cannot be right."""
    step = max(len(ref['Q']) // 8, 1)
    parts = drawn_samples(M, ref['Q'])
    normals = M.surface(ref['P'], M.pt_r)[1]
    out = {}
    for i, (name, *_) in enumerate(M.points):
        side, _, kind = name.partition('_')
        if kind not in LIMB_SURFACE:
            continue
        depth = []
        for k, t in enumerate(range(0, len(ref['Q']), step)):
            if not ref['on'][t, i]:
                continue
            n = normals[t, i]
            d = np.concatenate([parts[f'{side}_{x}'][k] for x in LIMB_SURFACE[kind]]) - ref['P'][t, i]
            under = np.linalg.norm(d - (d @ n)[:, None] * n, axis=1) < NEAR
            if under.any():
                depth.append(float(-(d[under] @ n).min()))
        if depth:
            # only ever thicker: nothing sinks where the drawn part is thinner than the sphere already is
            if np.median(depth) > M.pt_r[i]:
                out[name] = float(np.median(depth))
    return out


def implement_axes(M, spec, R):
    """Source axes for dumbbells and fixed transverse alignment for symmetric two-handed lifts."""
    M.axes = {}
    held = [o for o in spec['objects'] if o['kind'] not in ('BENCH', 'RACK') + FIXTURES]
    for o, (name, *_), kind in zip(held, M.implement_draw, M.implement_kind):
        if kind in ('DUMBBELL', 'BARBELL', 'CABLE') and len(o['contacts']) == 2 and 'bar_axis' in spec:
            body = M.m.body(name).id
            M.bar_constraints = [(body, 1), (body, np.cross(spec['bar_axis'], [0., 1., 0.]))]
        if kind == 'DUMBBELL' and len(o['contacts']) == 1:
            q = np.array([p[3:] for p in o['poses']])
            M.axes[name] = Rot.from_quat(q).apply([1, 0, 0]) @ R.T


ANCHOR_ASIDE_M = .10  # an anchor nearer than this to straight above or below the hands has no heading


def square_room(spec, fit, ix, R):
    """Square supports about the resting body and pulleys about the hands, leaving held weights alone.
    The scene is in the fit frame. ``fit`` and the anchor shifts have already been turned into the simulation by R."""
    pads = [o for o in spec['objects'] if o['kind'] == 'BENCH']
    rests = [ix[j] for o in pads for j in o.get('supportJoints') or () if j in ix]
    if rests:  # the pad's own z axis is level: across the bench
        turn = square_to_axis(R @ Rot.from_quat(pads[0]['poses'][0][3:]).apply([0., 0., 1.]))
        pivot = fit[:, rests].mean((0, 1)) @ R
        for o in pads:
            o['poses'] = [list(pivot + turn @ (np.array(p[:3]) - pivot))
                          + list((Rot.from_matrix(turn) * Rot.from_quat(p[3:])).as_quat()) for p in o['poses']]
    held = [o for o in spec['objects'] if o['kind'] not in ('BENCH', 'RACK') + FIXTURES]
    # Square the line between paired suspension points after carrying each to its own hand.
    rings = [i for i, o in enumerate(held) if o['kind'] == 'RINGS']
    if len(rings) == 2:
        anchors = np.array([R @ held[i]['tetherAnchor'] + spec['anchor_shift'][i] for i in rings])
        turn = square_to_axis(anchors[1] - anchors[0])
        for i, offset in zip(rings, anchors - anchors.mean(0)):
            spec['anchor_shift'][i] = (spec['anchor_shift'][i] + (turn @ offset - offset)).tolist()
    tethered = [o for o in held if o.get('tetherAnchor') is not None and o['kind'] != 'RINGS']
    if tethered:
        pivot = np.mean([p[:3] for o in tethered for p in o['poses']], axis=0)
        out = R @ (np.mean([o['tetherAnchor'] for o in tethered], axis=0) - pivot)
        if np.hypot(out[0], out[2]) > ANCHOR_ASIDE_M:
            for o in tethered:
                o['tetherAnchor'] = list(pivot + square_to_axis(out) @ (np.array(o['tetherAnchor']) - pivot))


def build(target, fit, names, times, spec, contacts, world_rotation, floor_y, bearing):
    """(model, targets, fps, declared contacts) for one smooth motion.

    ``target``: the smooth motion (T,24,3); ``fit``: the kinematic fit the supports and anchors were placed from;
    both with ``names``. ``world_rotation`` is the yaw that turned the pipeline frame into ``target``'s frame.
    ``spec``: ``scene.spec_from_payload``. ``contacts``: the pipeline's (joint, surface, start, end) rows."""
    J, R, names = np.array(target, float), np.asarray(world_rotation), list(names)  # a copy: it is adjusted below
    assert len(J) == len(times), (len(J), len(times))
    fps = (len(J) - 1) / float(times[-1] - times[0])
    spec = dict(spec)
    # supports and pulley anchors were placed from the kinematic fit: carry them over to where this input has the body
    fit = np.asarray(fit) @ R.T
    ix = {n: i for i, n in enumerate(names)}
    def moved(js):
        k = [ix[j] for j in js if j in ix]
        return (J[:, k].mean((0, 1)) - fit[:, k].mean((0, 1))) if k else np.zeros(3)
    bench = [j for o in spec['objects'] for j in o.get('supportJoints') or ()]
    spec['bench_shift'] = moved(bench).tolist()
    spec['anchor_shift'] = [moved([k.split('_')[0] + '_wrist' for k in o['contacts']]).tolist() if o.get('tetherAnchor') else None
                            for o in spec['objects'] if o['kind'] not in ('BENCH', 'RACK') + FIXTURES]
    square_room(spec, fit, ix, R)
    centre_rider(spec, J, ix, R)
    level_pedalling_feet(spec, J, ix)
    fixtures(spec, J, ix)
    sk = Skeleton(J, names)
    targets = {n: J[:, i] for i, n in enumerate(names) if n in sk.p}
    declared = [tuple(row) for row in contacts]
    for o in spec['objects']:  # what each drawn pad carries
        declared += [(j, o.get('surfaceId', 'pad'), 0, len(J) - 1) for j in o.get('supportJoints') or ()]

    flat = ()

    def model(radii=None):
        M = Model(sk, floor_y, spec, R, dt=DT, radii=radii, flat_hands=flat)
        fit_pads(M, spec, J, ix)
        implement_axes(M, spec, R)
        M.bearing = bearing
        M.step_depth_axis = spec.get("step_depth_axis")
        M.stepping = {GROUP_OF_JOINT[joint] for joint in spec.get('stepping', ())}
        M.step_return_m = spec.get('step_return_m')
        M.step_hold_heading = spec.get('step_hold_heading', False)
        M.weighted = {GROUP_OF_JOINT[limb] for o in spec['objects'] if o['kind'] in ('DUMBBELL', 'BARBELL')
                      for limb in o['contacts']}
        return M
    M = model()
    reach_deg = None
    flat = hands.resting_hands(M, spec, bearing, targets)
    if flat:  # before anything is solved: these are part of what the body is asked to do
        targets, reach_deg = hands.lay_flat(M, targets, flat)
        M = model()
    # the body is as thick where it rests as it is drawn
    radii = drawn_radii(M, build_reference(M, targets, fps, declared, axes=M.axes))
    if radii:
        M = model(radii)
    if M.anchored.any():
        settle_anchor(M, spec, build_reference(M, targets, fps, declared, axes=M.axes)['P'])
        M = model(radii)
    if any(o['kind'] == 'CRANK' for o in spec['objects']):
        refit_crank(M, spec, J, ix)
        M = model(radii)
    if any(o['kind'] == 'SEAT' for o in spec['objects']):
        settle_seat(M, spec, build_reference(M, targets, fps, declared, axes=M.axes), J, ix)
        M = model(radii)
    M.world_rotation = R
    M.moved_cm = dict(bench=np.round(100 * np.array(spec['bench_shift'])).tolist(),
                      anchors=[None if a is None else np.round(100 * np.array(a)).tolist() for a in spec['anchor_shift']], pads=M.pad_fit)
    if M.padded:  # body first, then the pads against it, and once more for what the new pads ask of the body
        for turn in range(SETTLE_ROUNDS):
            settle_pads(M, spec, build_reference(M, targets, fps, declared, axes=M.axes)['Q'])
            # a body on one pad across it follows the pad down: go on until the last word below can still be taken
            if turn and (not M.pad_across
                         or all(abs(p.get('moved_cm', 0)) <= 100 * PAD_SETTLED_M for p in M.pad_settle)):
                break
    M.spec = spec
    if flat:
        M.assumed.append(f"ASSUMED {' and '.join(flat)} hand: flat on its support; body turned {reach_deg:.0f} deg to reach it")
    return M, targets, fps, declared


ANCHOR_PRESS_M = .003  # a strapped-down ankle sits against its pad, not just short of it


def settle_seat(M, spec, ref, J, ix):
    """lay the saddle's top under the lowest points of the pelvis, as they are in the solved pose. The saddle that is
    drawn is the narrow one a rider has, behind the thighs, up against the drawn body's underside."""
    seat = [i for i, (_, group, *_) in enumerate(M.points) if group == 'pelvis']
    saddle = next(o for o in spec['objects'] if o['kind'] == 'SEAT')
    # only what is over the saddle can sit on it: the drawn buttocks hang either side of a narrow one
    over = np.abs(np.median(ref['P'][:, seat], axis=0) - saddle['pos'])[:, [0, 2]] <= np.array(saddle['half'])[[0, 2]]
    seat = [i for i, inside in zip(seat, over.all(1)) if inside] or seat
    top = float(np.median((ref['P'][:, seat, 1] - M.pt_r[seat]).min(1)))
    parts = drawn_samples(M, ref['Q'])
    ahead = np.mean([J[:, ix[s + '_wrist']] - J[:, ix[s + '_hip']] for s in ('left', 'right')], axis=(0, 1)) * [1, 0, 1]
    axis = int(np.argmax(np.abs(ahead)))
    for o in spec['objects']:
        if o['kind'] != 'SEAT':
            continue
        o['pos'] = [o['pos'][0], top - o['half'][1] + ANCHOR_PRESS_M, o['pos'][2]]
        half, centre = np.full(3, SADDLE_M[0]), np.array(o['pos'])
        half[axis], half[1] = SADDLE_M[1], SADDLE_M[2]
        centre[axis] -= np.sign(ahead[axis]) * SADDLE_M[3]
        inside = lambda p: p[(np.abs(p - centre)[:, [0, 2]] < half[[0, 2]]).all(1) & (p[:, 1] > top - SEAT_REACH_M), 1]
        low = [float(y.min()) for frames in parts.values() for p in frames if len(y := inside(p))]
        o['drawn'] = dict(centre=[centre[0], min(low + [top]) - .004 - half[1], centre[2]], half=half.tolist())


def settle_anchor(M, spec, P):
    """lay the anchor pad on the backs of the ankles, as they are in the solved pose. The model is rebuilt from the
    spec afterwards: a static geom moved in place would keep its old collision bounds."""
    top = float(np.median(P[:, M.anchored, 1] + M.pt_r[M.anchored]))
    for o in spec['objects']:
        if o['kind'] == 'RESTRAINT':
            o['pos'] = [o['pos'][0], top + o['half'][1] - ANCHOR_PRESS_M, o['pos'][2]]


def jerk(x, fps):
    j = np.diff(x, 3, axis=0) * fps ** 3
    return float(np.sqrt((j ** 2).sum(-1).mean()))


def spine_deg(J):
    """sagittal bend between pelvis-spine2 and spine2-neck, + = flexion (mean, worst 95 %)."""
    u, v = J['spine2'] - J['pelvis'], J['neck'] - J['spine2']
    lr = J['right_hip'] - J['left_hip']
    lr = lr / np.linalg.norm(lr, axis=1)[:, None]
    a = np.degrees(np.arctan2((np.cross(u, v) * lr).sum(1), (u * v).sum(1)))
    return [round(float(np.median(a)), 1), round(float(np.percentile(np.abs(a), 95)), 1)]


def implement_axis_error(M, Q, phase, T):
    out = {}
    for name, local, *_ in M.implement_draw:
        if name not in getattr(M, 'axes', {}):
            continue
        k = mujoco.mj_name2id(M.m, mujoco.mjtObj.mjOBJ_BODY, name)
        err = []
        for q, p in zip(Q, phase):
            M.d.qpos[:] = q
            mujoco.mj_kinematics(M.m, M.d)
            c = abs(M.d.xmat[k].reshape(3, 3) @ local @ M.axes[name][int(p) % T])
            err.append(np.degrees(np.arccos(min(c, 1))))
        out[name] = round(float(np.mean(err)), 1)
    return out


def metrics(M, ref, sim, targets, fps):
    F = sim['frames']
    Q = np.array(F['q'])
    t = np.array(F['t'])
    period = sim['period']
    # score the last simulated cycle
    start = max(t[-1] - period, 0)
    sel = t >= start - 1e-6
    P, J, com = fk(M, Q[sel])
    T = len(ref['Q'])
    phase = (t[sel] % period) * fps
    at = lambda x: np.stack([np.interp(phase, np.arange(T), x[:, k], period=T) for k in range(3)], 1)
    err_ref = {j: np.linalg.norm(J[j] - at(ref['J'][j]), axis=1) for j in TRACK}
    err_src = {j: np.linalg.norm(J[j] - at(targets[j]), axis=1) for j in TRACK}
    util = sim['util'][-int(len(sim['util']) * min(1, period / max(sim['sim_s'], 1e-6))):]
    names = [d[0] for d in M.dofs] + ['left_shoulder', 'right_shoulder']
    peak = util.max(0)
    sat = (util > .98).mean(0)
    on = ref['on']
    stance = np.flatnonzero(on.mean(0) > .95)
    drift = {M.points[i][0]: float(np.linalg.norm(np.ptp(P[:, i][:, [0, 2]], axis=0))) for i in stance}
    gaps = M.surface(P, M.pt_r)[0]
    lift = {M.points[i][0]: float(np.percentile(gaps[:, i], 95)) for i in stance}
    margin = np.array(F['margin'])[sel]
    margin = margin[np.isfinite(margin)]
    hv = M.hv
    q = Q[sel][:, M.hq]
    viol = float(np.degrees(np.maximum(M.lo - q, q - M.hi).max()))
    keys = ('left_wrist', 'right_wrist', 'left_ankle', 'right_ankle', 'pelvis')
    stack = lambda d: np.stack([d[j] for j in keys], 1)
    res = dict(
        spine_deg_input=spine_deg(targets), spine_deg_balanced_ref=spine_deg(ref['J']), spine_deg_sim=spine_deg(J),
        implement_axis_error_deg=implement_axis_error(M, Q[sel], phase, T),
        fell=sim['fell'], simulated_s=round(sim['sim_s'], 2), period_s=round(period, 2),
        scored='last cycle' if not sim['fell'] else 'up to the fall',
        err_to_balanced_ref_cm=round(float(np.mean([e.mean() for e in err_ref.values()])) * 100, 2),
        err_to_balanced_ref_p95_cm=round(float(np.percentile(np.stack(list(err_ref.values())), 95)) * 100, 2),
        err_to_source_cm=round(float(np.mean([e.mean() for e in err_src.values()])) * 100, 2),
        err_per_joint_to_ref_cm={j: round(float(e.mean()) * 100, 1) for j, e in err_ref.items()},
        jerk_sim=round(jerk(stack(J), 30), 1), jerk_ref=round(jerk(np.stack([at(ref['J'][j]) for j in keys], 1), 30), 1),
        friction_slip_per_cycle_mm_max=max((v['net_mm'] for v in sim['slip'].values()), default=0),
        friction_slip_speed_mm_s_max=max((v['mean_mm_s'] for v in sim['slip'].values()), default=0),
        friction_slip_points=sim['slip'],
        planted_point_drift_cm=round(max(drift.values(), default=0) * 100, 1),
        planted_point_lift_cm_p95=round(max(lift.values(), default=0) * 100, 1),
        worst_penetration_cm=round(float(-gaps.min()) * 100, 1),
        cop_margin_cm=dict(min=round(float(margin.min()) * 100, 1), median=round(float(np.median(margin)) * 100, 1)) if len(margin) else None,
        torque_peak_fraction_max=round(float(peak.max()), 2),
        torque_peak_fraction={n: round(float(p), 2) for n, p in zip(names, peak) if p > .5},
        torque_saturated_time_fraction={n: round(float(s), 3) for n, s in zip(names, sat) if s > .005},
        joint_range_violation_deg=round(max(viol, 0), 1),
        root_external_force='zero (asserted every control step)',
        qp_infeasible_steps=sim['qp_fail'],
        loop_seam_cm=None, runtime_s=round(sim['seconds'], 1), realtime_factor=round(sim['seconds'] / max(sim['sim_s'], 1e-6), 1))
    if not sim['fell'] and t[-1] > period * 1.9:
        # frames are not a whole number per cycle: read the previous cycle at the same moment, not the same frame count
        earlier = t[sel] - sim['lap_s']
        first = (t >= earlier[0] - .1) & (t <= earlier[-1] + .1)  # a few recorded frames either side
        _, J0, _ = fk(M, Q[first])
        res['loop_seam_cm'] = round(float(max(np.linalg.norm(np.stack(
            [np.interp(earlier, t[first], J0[j][:, k]) for k in range(3)], 1) - J[j], axis=1).max() for j in keys)) * 100, 1)
    return res


def effort(M, sim):
    """trunk counter-torque (side bend + twist) and total effort over the scored period; per-joint peak in Nm."""
    u = sim['util'][-int(len(sim['util']) * min(1, sim['period'] / max(sim['sim_s'], 1e-6))):]
    nm = np.abs(sim['taus'][-len(u):])
    trunk = [k for k, (n, *_) in enumerate(M.dofs) if ('lumbar' in n or 'thoracic' in n) and n.split('_')[-1] in ('side', 'rot')]
    peak = {n: round(float(nm[:, k].max())) for k, (n, *_) in enumerate(M.dofs)}
    return dict(trunk_side_twist_torque_rms_Nm=round(float(np.sqrt((nm[:, trunk] ** 2).mean(0)).sum()), 2),
                effort_sum_sq_fraction=round(float((u ** 2).sum(1).mean()), 3), torque_peak_Nm=peak,
                warning_at_strength_limit=sorted(n for n, f in zip([d[0] for d in M.dofs] + ['left_shoulder', 'right_shoulder'], (u > .98).mean(0)) if f > .005))


def simulated_shaft(kind, cable_bar):
    """Only a shared, aligned cable attachment is delivered as a rigid shaft."""
    return kind in ('DUMBBELL', 'BARBELL') or (kind == 'CABLE' and cable_bar)


def joints(M, q):
    d = M.d; d.qpos[:] = q; mujoco.mj_kinematics(M.m, d)
    def point(n):
        if n.endswith('_collar'):  # read where its girdle turns, so the collar bone keeps its length exactly
            return d.xpos[M.bid[n.split('_')[0] + '_girdle']]
        return M.joint_world(d, n)
    J = np.array([point(n) for n in NAMES])
    imps = []
    for (name, axis, half, rad), kind in zip(M.implement_draw, M.implement_kind):
        if not simulated_shaft(kind, M.bar_constraints):
            continue
        k = mujoco.mj_name2id(M.m, mujoco.mjtObj.mjOBJ_BODY, name)
        imps.append(np.r_[d.xpos[k], d.xmat[k].reshape(3, 3) @ axis])
    return J, np.array(imps).reshape(-1, 6)
def implement_depth(held, sizes, pads):
    """how far (m) the ends of a drawn dumbbell or bar reach into a drawn pad, at their worst. ``held`` (T,n,6) centres
    and axes, ``sizes`` their (half length, end radius), ``pads`` rows of top-face centre, quaternion, half sizes."""
    worst, turn = 0., np.linspace(0, 2 * np.pi, 24, endpoint=False)
    for pad in pads:
        R, half = Rot.from_quat(pad[3:7]).as_matrix(), pad[7:10]     # xyzw, as ``pads_of`` gives it
        centre = pad[:3] - R[:, 1] * half[1]
        for k, (length, radius) in enumerate(sizes):
            x, axis = held[:, k, :3], held[:, k, 3:] / np.linalg.norm(held[:, k, 3:], axis=1)[:, None]
            u = np.cross(axis, [.3, .9, .3])
            u /= np.linalg.norm(u, axis=1)[:, None]
            ring = radius * (np.cos(turn)[None, :, None] * u[:, None] + np.sin(turn)[None, :, None] * np.cross(axis, u)[:, None])
            for end in (-1., -.6, .6, 1.):     # the outer and inner face of each end
                local = (x[:, None] + end * length * axis[:, None] + ring - centre) @ R
                worst = max(worst, float((half - np.abs(local)).min(-1).max()))
    return worst


def foot_sides(M, Q):
    """(T,2,3) left/right drawn shoe side axis (toward the body's right) from the simulated foot bodies."""
    out = []
    for q in Q:
        M.d.qpos[:] = q
        mujoco.mj_kinematics(M.m, M.d)
        out.append([-M.d.xmat[M.bid[s + '_foot']].reshape(3, 3)[:, 0] for s in ('left', 'right')])
    return np.array(out)
def resample(M, sim, T, fps):
    """the last simulated period (or all of it for stand), T samples, pose-interpolated so bones stay rigid."""
    F = sim['frames']; t = np.array(F['t']); Q = np.array(F['q'])
    at = np.maximum(t[-1] - sim['period'], t[0]) + np.arange(T) / fps
    out = np.zeros((len(at), M.m.nq))
    for n, a_t in enumerate(at):
        k = int(np.clip(np.searchsorted(t, a_t) - 1, 0, max(len(t) - 2, 0)))
        k1 = min(k + 1, len(t) - 1)
        x = float(np.clip((a_t - t[k]) / max(t[k1] - t[k], 1e-9), 0, 1))
        dq = np.zeros(M.m.nv); mujoco.mj_differentiatePos(M.m, dq, 1.0, Q[k], Q[k1])
        q = Q[k].copy(); mujoco.mj_integratePos(M.m, q, dq, x); out[n] = q
    return np.array([joints(M, q)[0] for q in out]), out, at - at[0]


def drawn_crank(M, f, Q, rod, still):
    """the flywheel and its stand, the two crank arms with their spindles, and a platform on each that lies the way
    the foot on it does."""
    g = next(g for g in M.guides if g['name'] == f['name'])
    centre, axle = f['center'], f['axle']
    stand = [rod(-axle * .08, axle * .08, .02)]
    out = [dict(kind='RACK', contacts={}, parts=stand, poses=still(centre))]
    turned = Rot.from_rotvec(np.outer(Q[:, g['qadr']], axle))
    foot_turns = []
    for q in Q:
        M.d.qpos[:] = q
        mujoco.mj_kinematics(M.m, M.d)
        foot_turns.append({limb: M.d.xmat[M.bid[limb.split('_')[0] + '_foot']].reshape(3, 3).copy() for limb in f['pedals']})
    for limb, pedal in f['pedals'].items():
        side = axle * (pedal @ axle)
        arm = pedal - side
        half = side / np.linalg.norm(side) * PLATFORM_HALF_M[0]
        parts = [rod(side - half, side - half + arm, .014), rod(arm + side - half, arm + side + half, .012)]
        out.append(dict(kind='RACK', contacts={}, parts=parts,
                        poses=[dict(translation=centre.tolist(), quaternionXYZW=q.tolist()) for q in turned.as_quat()]))
        quats = Rot.from_matrix([t[limb] for t in foot_turns]).as_quat()
        out.append(dict(kind='RACK', contacts={}, parts=platform_parts(), restingFoot=limb.split('_')[0],
                        axle=axle.tolist(), poses=[dict(translation=(centre + x).tolist(), quaternionXYZW=q.tolist())
                                                   for x, q in zip(turned.apply(pedal), quats)]))
    return out


def drawn_bike(M, f, rod, still):
    """a stationary bike around the three places the rider touches it: saddle, handlebar and crank. Everything is
    drawn with rods, which carry nothing; only the saddle's pad is a box."""
    centre = f['center']
    floor = centre[1] - .4 if M.floor_y is None else M.floor_y
    saddle = next(o['drawn'] for o in M.spec['objects'] if o['kind'] == 'SEAT')
    seat = np.array(saddle['centre']) - [0, saddle['half'][1], 0]
    hands = np.array(list(next(g for g in M.guide_draw if g['kind'] == 'BAR')['points'].values()))
    bar = hands.mean(0)
    across = (hands[0] - hands[-1]) / np.linalg.norm(hands[0] - hands[-1])
    up = np.array([0, 1., 0])
    ahead = np.cross(across, up)
    ahead *= np.sign(ahead @ (bar - seat))
    reach = float(np.linalg.norm(f['pedals']['left_foot'] - across * (f['pedals']['left_foot'] @ across)))
    wheel = .24  # flywheel radius, clear of the floor and of the toes
    hub = centre + ahead * (reach + wheel + .10)
    hub[1] = floor + wheel + .08
    low = np.array([centre[0], floor + .03, centre[2]])
    rear = low + ahead * float((seat - centre) @ ahead - .15)
    front = low + ahead * float(max((hub - centre) @ ahead, (bar - centre) @ ahead) + .12)
    stem = bar - ahead * .02 - up * .04
    tube = lambda a, b, r=.028: rod(a, b, r)
    parts = [rod(hub - across * .025, hub + across * .025, wheel, 'weight'), rod(hub - across * .05, hub + across * .05, .035),
             rod(centre - across * .02, centre + across * .02, .09, 'weight'),
             tube(centre, seat - ahead * .02), tube(centre, hub, BIKE_TUBE_M), tube(hub, stem), tube(stem, bar),
             tube(rear, front), tube(rear, centre), tube(front, hub)]
    parts += [tube(x - across * .25, x + across * .25, .03) for x in (rear, front)]  # the feet it stands on
    half = float(np.linalg.norm(hands[0] - hands[-1])) / 2 + .03
    ends = [bar - across * half, bar + across * half]
    parts.append(rod(ends[0], ends[1], .016, 'grip'))
    parts += [rod(e, e + ahead * .14 + up * .02, .016, 'grip') for e in ends]
    # the saddle around the pad that carries: broad and deep behind the hips, tapering forward between the thighs
    pad = np.array(saddle['centre'])
    nose = pad + ahead * .07
    parts += [rod(pad - ahead * .085 + across * .047 * s, pad + ahead * .04 + across * .008 * s, .012, 'grip')
              for s in (-1, 1)]
    parts += [rod(pad - ahead * .085 - across * .06, pad - ahead * .085 + across * .06, .014, 'grip'),
              rod(pad - ahead * .07 - up * .022, pad + ahead * .03 - up * .022, .016, 'grip'),
              rod(pad, nose - up * .004, .008, 'grip')]
    return dict(kind='RACK', contacts={}, parts=[dict(p, start=list(map(float, np.array(p['start']) - centre)),
                                                      end=list(map(float, np.array(p['end']) - centre))) for p in parts],
                poses=still(centre))


def drawn_ab_wheel(M, Q, rod):
    """an ab wheel centred horizontally between the hands and resting on the floor each frame."""
    radius, half_w, handle_half = .09, .025, .16
    parts = [rod([-handle_half, 0, 0], [handle_half, 0, 0], .016, 'grip'),
             rod([-half_w, 0, 0], [half_w, 0, 0], radius, 'weight')]
    poses, up, last_across = [], np.array([0., 1., 0.]), np.array([1., 0., 0.])
    for q in Q:
        M.d.qpos[:] = q
        mujoco.mj_kinematics(M.m, M.d)
        lh = M.joint_world(M.d, 'left_hand')
        rh = M.joint_world(M.d, 'right_hand')
        mid = (lh + rh) / 2
        across = np.array([rh[0] - lh[0], 0., rh[2] - lh[2]])
        norm = float(np.linalg.norm(across))
        across = across / norm if norm > 1e-4 else last_across
        last_across = across
        ahead = np.cross(across, up)
        quat = Rot.from_matrix(np.column_stack([across, up, ahead])).as_quat()
        y = (M.floor_y if M.floor_y is not None else float(mid[1]) - radius) + radius
        poses.append(dict(translation=[float(mid[0]), float(y), float(mid[2])],
                          quaternionXYZW=quat.tolist()))
    return dict(kind='RACK', contacts={}, parts=parts, poses=poses)


def drawn_equipment(M, Q):
    """what the renderer must draw so that it matches the physics, in the simulation's world frame: strap and
    pulley anchors by side, pads, fixed bars, and each carriage where the simulation had it."""
    from scipy.spatial.transform import Rotation
    anchors = {}
    for host, _, anchor, _ in M.cables:
        anchors[host.split('_')[0]] = np.asarray(anchor).tolist()
    for s in M.straps:
        anchors[s['body'].split('_')[0]] = np.asarray(s['anchor']).tolist()
    still = lambda pos, quat=(0, 0, 0, 1): [dict(translation=list(map(float, pos)), quaternionXYZW=list(map(float, quat)))]
    box = lambda h, role: dict(shape='box', role=role, start=[-float(v) for v in h], end=[float(v) for v in h], radius=0)
    rod = lambda a, b, r, role='frame': dict(shape='cylinder', role=role, start=list(map(float, a)), end=list(map(float, b)), radius=r)
    pads, fixed, anchored = [], [], []
    for g in M.supports:
        c, h, q = (np.fromstring(g.get(k), sep=' ') for k in ('pos', 'size', 'quat'))
        if g.get('name').startswith('seat'):  # saddle and its post
            saddle = next(o['drawn'] for o in M.spec['objects'] if o['kind'] == 'SEAT')
            c, h = np.array(saddle['centre']), np.array(saddle['half'])
            anchored.append(dict(kind='RACK', contacts={}, parts=[box(h, 'pad')], poses=still(c)))
            continue
        quat = q[[1, 2, 3, 0]]
        if g.get('name').startswith('restraint'):  # drawn as the roller it is
            axis = int(np.argmax(h))
            e = np.eye(3)[axis] * h[axis]
            parts = [rod(-e, e, float(h[1]), 'pad')]  # no thicker than it was simulated
            if M.floor_y is not None:  # uprights beside the body, from the floor to the roller
                parts += [rod(s * e, s * e + [0, M.floor_y - c[1], 0], .02) for s in (-1, 1)]
            anchored.append(dict(kind='RACK', contacts={}, parts=parts, poses=still(c)))
            if M.floor_y is not None:  # a mat under the knees: drawn only, the floor is what holds them
                d = mujoco.MjData(M.m)
                d.qpos[:] = Q[0]
                mujoco.mj_kinematics(M.m, d)
                knees = np.mean([M.joint_world(d, s + '_knee') for s in ('left', 'right')], axis=0)
                mat = np.where(np.arange(3) == axis, h[axis], .11)
                top = max(knees[1] - M.depth['knee'], M.floor_y)  # the mat meets the drawn knee
                mat[1] = (top - M.floor_y + .02) / 2
                anchored.append(dict(kind='RACK', contacts={}, parts=[box(mat, 'pad')],
                                     poses=still(np.array([knees[0], top - mat[1], knees[2]]))))
        else:
            pads.append(dict(kind='BENCH', contacts={}, parts=[box(h, 'pad')], poses=still(c, quat)))
    for f in M.guide_draw:
        if f['kind'] == 'CRANK':
            fixed += drawn_crank(M, f, Q, rod, still) + [drawn_bike(M, f, rod, still)]
            continue
        if f['kind'] == 'BAR' and any(o['kind'] == 'CRANK' for o in M.guide_draw):
            continue  # the bike's own handlebar
        pts = np.array(list(f['points'].values()))
        mid = pts.mean(0)
        if f['kind'] == 'BAR':
            u = pts[0] - pts[-1]
            u = u / np.linalg.norm(u)
            half = np.linalg.norm(pts[0] - pts[-1]) / 2 + .2
            parts = [rod(-u * half, u * half, .016, 'grip')]
            post = [0, M.floor_y - mid[1], 0] if M.floor_y is not None else [0, .25, 0]  # a station stands on the floor
            parts += [rod(u * half * s, u * half * s + post, .025) for s in (-1, 1)]
            fixed.append(dict(kind='RACK', contacts={}, parts=parts, poses=still(mid)))
            continue
        axis = f['axis']
        across = pts[0] - pts[-1]
        across = across - axis * (across @ axis)
        across /= np.linalg.norm(across)
        R = np.column_stack([across, axis, np.cross(across, axis)])
        quat = Rotation.from_matrix(R).as_quat()
        g = next(g for g in M.guides if g['name'] == f['name'])
        travel = Q[:, g['qadr']]
        half = [np.linalg.norm(pts[0] - pts[-1]) / 2 + .15, .02, .18]
        face = mid + axis * .025
        fixed.append(dict(kind='RACK', contacts={}, parts=[box(half, 'weight')],
                          poses=[still(face + axis * t, quat)[0] for t in travel]))
        under = np.cross(axis, across)
        under = under * -np.sign(under[1] + 1e-9)
        rails = [rod(mid + across * s * half[0] + under * .2 - axis * .5, mid + across * s * half[0] + under * .2 + axis * .6, .025)
                 for s in (-1, 1)]
        fixed.append(dict(kind='RACK', contacts={}, parts=rails, poses=still((0, 0, 0))))
    if any(o.get('kind') == 'WHEEL' for o in M.spec.get('objects', ())):
        fixed.append(drawn_ab_wheel(M, Q, rod))
    return dict(anchors=anchors, pads=pads, fixed=fixed + anchored)
def pads_of(M):
    """the supports the body really rested on: (centre of the top face, quaternion xyzw, half sizes) each."""
    out = []
    for g in M.supports:
        c, half, q = (np.fromstring(g.get(k), sep=' ') for k in ('pos', 'size', 'quat'))
        R = Rot.from_quat(q[[1, 2, 3, 0]]).as_matrix()
        out.append(np.r_[c + R[:, 1] * half[1], q[[1, 2, 3, 0]], half])
    return np.array(out).reshape(-1, 10)




BAR_END_TOLERANCE_M = .005  # maximum solver residual at either end of a constrained shaft


def level_back_bar(bar, half_length):
    """Measure the worst end-height error before removing only sub-tolerance roll. Keep the centre and yaw."""
    axis = bar[:, 3:]
    error = float(np.max(np.abs(axis[:, 1])) * half_length)
    if error <= BAR_END_TOLERANCE_M:
        axis[:, 1] = 0.
        axis /= np.linalg.norm(axis, axis=1, keepdims=True)
    return error


def align_held_bar(bar, half_length, target):
    """Measure endpoint displacement before removing small residual yaw and roll."""
    axis = bar[:, 3:]
    aligned = np.where((axis @ target)[:, None] < 0, -target, target)
    error = float(np.linalg.norm(axis - aligned, axis=1).max() * half_length)
    if error <= BAR_END_TOLERANCE_M:
        axis[:] = aligned
    return error


BAR_CONSTRAINTS = ("arm_plane", "bar_axis")  # arms mirrored in the simulation, bar held level and square


def retargeted(target, fit, names, times, spec, contacts, world_rotation, floor_y, bearing):
    """``build`` and ``build_reference`` under as many of the bar constraints as leave the arms and trunk doing
    what the input does (``motion_change``). The solver can settle far from it with them: straight arms for a press.

    ``spec`` is left as the chosen attempt wrote it, without the constraints dropped. Returns also the record.
    """
    imposed = [name for name in BAR_CONSTRAINTS if name in spec]
    drops = [()] + [(name,) for name in imposed] + ([tuple(imposed)] if len(imposed) > 1 else [])
    tried = []
    for dropped in drops:
        scene = copy.deepcopy({k: v for k, v in spec.items() if k not in dropped})  # ``build`` writes into it
        M, targets, fps, declared = build(target, fit, names, times, scene, contacts, world_rotation, floor_y, bearing)
        ref = build_reference(M, targets, fps, declared, axes=M.axes)
        excess, what = 0., ""
        if imposed:
            changes = motion_change(targets.__getitem__, ref['J'].__getitem__)
            excess, what = max(changes["arms"], changes["torso"])  # nothing here holds the legs
        tried.append((excess, dropped, what, (scene, M, targets, fps, declared, ref)))
        if excess <= 1:
            break
    # A constraint is dropped only when doing so brings the movement back within the limits. When no attempt does,
    # the constraints are not the cause: everything stays as approved and the checks of the result judge it.
    excess, dropped, _, (scene, *chosen) = tried[-1] if tried[-1][0] <= 1 else tried[0]
    for name in dropped:
        del spec[name]
    spec['objects'] = scene['objects']
    record = dict(dropped=list(dropped), excess=round(float(excess), 2),
                  rejected=[dict(dropped=list(d), moved=w) for e, d, w, _ in tried if e > 1])
    return (*chosen, record)


def run_balance(target, fit, names, times, spec, contacts, world_rotation, floor_y, bearing, cycles=MAX_CYCLES) -> dict:
    """Simulate the whole body under the controller. Everything returned is in ``target``'s frame.

    A movement with steps is planned as close to the input as the body stays up with: each stronger demand on the
    weight transfer (``steps.RETURN_LIMITS_M``) is made only if the run before it fell or did not settle. If the chest
    then turns further than the input turns it, the same is tried with its facing held, and that run is kept only if
    it stands, turns less and keeps the joints as close to the input as the checks ask."""
    def run(scene):
        return _run(target, fit, names, times, scene, contacts, world_rotation, floor_y, bearing, cycles)

    if not spec.get('stepping'):
        return run(spec)
    from . import BEND_DEPARTURE_DEG, bend_departure  # the package imports this module

    def plan(hold_heading):
        for limit in steps.RETURN_LIMITS_M:
            scene = dict(copy.deepcopy(spec), step_return_m=limit, step_hold_heading=hold_heading)
            out = run(scene)
            out['metrics'].update(step_return_m=limit, step_hold_heading=hold_heading)
            changes = out['metrics']['cycle_change_cm']
            if not out['metrics']['fell'] and changes and changes[-1] < 100 * STEADY_M:
                return out, scene, True
        return out, scene, False

    twist = lambda out: steps.twist_deg(out['joints'], target, list(names))
    out, scene, stands = plan(False)
    if stands and twist(out) > steps.TWIST_DEG:
        held, held_scene, held_stands = plan(True)
        departure = bend_departure(SimpleNamespace(joints=held['joints'], smooth=target))
        if held_stands and twist(held) < twist(out) and departure <= BEND_DEPARTURE_DEG:
            out, scene = held, held_scene
    spec.clear()  # the caller reads what the run made of its scene
    spec.update(scene)
    return out


def _run(target, fit, names, times, spec, contacts, world_rotation, floor_y, bearing, cycles) -> dict:
    started = time.time()
    M, targets, fps, declared, ref, constraints = retargeted(
        target, fit, names, times, spec, contacts, world_rotation, floor_y, bearing)
    if M.padded:  # last word: the pads lie against the body that is actually simulated
        settle_pads(M, M.spec, ref['Q'], limit=PAD_SETTLED_M)
    sim = simulate(M, ref, fps, cycles=cycles, until=(CYCLES, STEADY_M))
    if not len(sim['frames']['q']):
        raise ValueError('the simulation ended before its first frame')
    res = metrics(M, ref, sim, targets, fps)
    res.update(effort(M, sim))
    res.update(cycles=len(sim['cycle_change_m']) + 1,
               cycle_change_cm=[round(100 * c, 2) for c in sim['cycle_change_m']], reference=ref['info'], retarget_to_source_cm=round(ref['source_fit_cm'], 2),
               contacts=ref['contacts'], loads=M.loads, assumed=M.assumed, cables_N=[round(c[3]) for c in M.cables],
               strap_length_m=[round(s['length'], 3) for s in M.straps], two_hand_links=[link[4] for link in M.loops],
               unsupported_equipment=M.unsupported, runtime_total_s=round(time.time() - started, 1),
               constraints=constraints)
    _, Q, at = resample(M, sim, len(ref['Q']), fps)
    frames = [joints(M, q) for q in Q]
    held = np.array([f[1] for f in frames])
    if not held.size:
        held = np.zeros((len(at), 0, 6))
    sizes = [(half, rad) for (_, _, half, rad), kind in zip(M.implement_draw, M.implement_kind)
             if simulated_shaft(kind, M.bar_constraints)]
    body = np.array([f[0] for f in frames])
    if M.on_back:
        res['back_bar_end_error_m'] = level_back_bar(held[:, 0], sizes[0][0])
        correction = upper_back_correction(body, NAMES, held[:, 0], M.shaft_radius)
        res['back_bar_contact_error_m'] = float(np.linalg.norm(correction, axis=1).max())
        if res['back_bar_contact_error_m'] <= PAD_GAP_M:
            held[:, 0, :3] += correction
    elif M.bar_constraints:
        res['held_bar_end_error_m'] = align_held_bar(held[:, 0], sizes[0][0], np.asarray(spec['bar_axis']))
    res['implement_in_pad_cm'] = round(100 * implement_depth(held, sizes, pads_of(M)), 1)
    return dict(joints=body, implements=held, foot_sides=foot_sides(M, Q), bench_loads=sim["bench_loads"],
                pads=pads_of(M), equipment=drawn_equipment(M, Q), metrics=res)
