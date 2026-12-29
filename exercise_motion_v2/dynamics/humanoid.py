"""Generic anatomical humanoid + supports + implements. Nothing here knows an exercise name.

World: the pipeline fit frame, metres, +y up. Body frames: x = left, y = up, z = forward.
"""
import functools
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation as Rot

from ..physics.drawn_body import DrawnBody, _surface_samples
from ..mannequin import BODY_KG, MASS_PERCENT, PROFILES, SHOULDER_WIDENING
from ..physics.native_foot import load_native_feet, native_foot_payload
from ..physics.pedals import BALL_STATION, PEDAL_TOP_M, SPINDLE_GRIP_M
from ..physics.torso import upper_back_mount
from .hands import EXTENSION_DEG
from .rig import frame_of
from .scene import build_scene, mquat  # supports and implement shapes

GRIP_INSET = .02  # m: the grip point lies this far inward of the wrist-hand line
# Contact time constant of the body points, in time steps. MuJoCo's floor is two; at it the contacts of a lying body
# ring and throw it off the bench (the skull crusher fell or stood by a centimetre of pad or five frames of source).
CONTACT_STEPS = 4
FIXTURES = ('BAR', 'GUIDE', 'RESTRAINT', 'CRANK', 'SEAT', 'WHEEL')
CRANK_KG, CRANK_INERTIA = 3.0, .8  # cranks with the flywheel's inertia as it is felt through the gearing (assumed)
ANCHORED, ANCHOR_UP, ANCHOR_RADIUS = '_anchor', .04, .035  # an anchor pad bears this far above the ankle joint
VEST_KG = 10.0  # weight vest without a planned load: half the plan's 0-20 kg range
# the drawn foot (heel and toe markers in the ankle->foot bone frame: forward, lateral, up). Physics uses the same one.
_NATIVE = load_native_feet()
FOOT = {side: dict(heelFromAnkleLocalMeters=f.heel_local_m, toeFromAnkleLocalMeters=f.toe_local_m,
                   ankleToFootJointLengthMeters=f.reference_length_m) for side, f in _NATIVE.items()}
_h, _t = (np.array(FOOT['left'][k + 'FromAnkleLocalMeters']) for k in ('heel', 'toe'))
FOOT_PITCH = float(np.arctan2(_t[2] - _h[2], _t[0] - _h[0]))  # bone pitches this much below horizontal on a flat sole

# Peak isometric torques (Nm) of a strong, trained adult = untrained young-male value x trained factor.
# Trained factor 1.6 for the knee extensors (long-term strength-trained vs untrained men +60..66%: Balshaw /
# Maden-Wilkinson, shura.shu.ac.uk/29622 and /25683); 1.5 everywhere else is an ASSUMPTION (not measured per joint).
# The bases are not rescaled to 75 kg (the papers do not give a per-joint mass rule): treated as ~75-80 kg men.
# Base per limb: H = Harbo 2012 young men (isometric Hi, isokinetic Hk); C = Cholewicki 2011 trunk; V = Vasavada 2001
# neck; A = PMC5963550 hip abduction; a = assumed.
# name, axis(left), axis(right), lo deg, hi deg, max torque toward negative, toward positive
HINGES = {
    'lumbar': [('flex', (1, 0, 0), -30, 60, 500, 273), ('side', (0, 0, 1), -30, 30, 290, 290), ('rot', (0, 1, 0), -15, 15, 150, 150)],  # C, C, a
    'thoracic': [('flex', (1, 0, 0), -25, 40, 500, 273), ('side', (0, 0, 1), -30, 30, 290, 290), ('rot', (0, 1, 0), -35, 35, 150, 150)],
    'neck': [('flex', (1, 0, 0), -60, 50, 78, 45), ('side', (0, 0, 1), -40, 40, 54, 54), ('rot', (0, 1, 0), -70, 70, 23, 23)],  # V
    'hip': [('flex', (-1, 0, 0), -18, 130, 296, 250), ('abd', (0, 0, 1), -25, 45, 210, 210), ('rot', (0, -1, 0), -45, 40, 120, 120)],  # ext Hk, flex Hi, A, add a, rot a
    'knee': [('flex', (1, 0, 0), -3, 140, 424, 159)],  # ext Hi 265 x1.6, flex Hk 106 x1.5
    # dorsiflexion to 40 deg: the weight-bearing (lunge) range, larger than the unloaded one (assumed)
    'ankle': [('dorsi', (-1, 0, 0), -55, 40, 192, 66), ('inv', (0, 0, 1), -30, 30, 60, 60)],  # plantar Hk, dorsi Hi, inv a
    'elbow': [('flex', (-1, 0, 0), -3, 146, 70, 80)],  # ext Hk, flex Hi
    'forearm': [('pron', (0, -1, 0), -85, 80, 15, 15)],  # a
    'wrist': [('flex', (0, 0, -1), -70, 75, 17, 38), ('dev', (1, 0, 0), -30, 30, 30, 30)],  # ext Hk, flex Hi, dev a
    # collar bone and shoulder blade as one girdle turning about the upper chest: shrug / depress and protract (forward)
    # / retract. Ranges are textbook clavicle motion, torques assumed (about 1 kN of shrug at 15 cm)
    'girdle': [('elev', (0, 0, 1), -10, 40, 150, 150), ('prot', (0, -1, 0), -25, 25, 120, 120)],
}
GIRDLE_PERCENT = 1.3  # of body mass, per side, taken out of the trunk's share (assumed)
# A bent knee also turns the shank under the thigh, so the toes need not follow the knee. Only legs that take no part
# get it (``spec['idle_legs']``): a working leg is held by ligaments far stiffer than any muscle (range, torque assumed)
TURN = ('turn', (0, 1, 0), -30, 40, 40, 40)
MIRROR = {'abd', 'inv', 'pron', 'turn', 'elev', 'prot'}  # sign flips on the right side (and hip rot, wrist flex)
# shoulder ball: abd Hi 60, add Hk 77 (x1.5); flexion, extension and twist bases 77, 87, 45 are assumed (x1.5)
SHOULDER = dict(flex=115, ext=130, abd=90, add=116, rot=68)
TWIST_LIMIT = np.radians(100)  # (a)
EXT_LIMIT = np.radians(60)  # humerus behind the trunk

def unit(v):
    return v / np.linalg.norm(v)


def frame(x, y):
    x = unit(x)
    y = unit(y - x * (x @ y))
    return np.column_stack([x, y, np.cross(x, y)])


def vec(a):
    return ' '.join(f'{v:.6f}' for v in np.ravel(a))


class Skeleton:
    """Neutral anatomical rest pose with the segment lengths of the reconstruction."""

    def __init__(self, joints, names):
        I = {n: i for i, n in enumerate(names)}
        J = lambda n: joints[:, I[n]]
        L = lambda a, b: float(np.median(np.linalg.norm(J(a) - J(b), axis=1)))
        both = lambda a, b: (L('left_' + a, 'left_' + b) + L('right_' + a, 'right_' + b)) / 2

        def offset(origin, child, frames):
            return np.median([R.T @ (c - o) for R, c, o in zip(frames, J(child), J(origin))], axis=0)

        Fp = [frame(a - b, c - d) for a, b, c, d in zip(J('left_hip'), J('right_hip'), J('spine1'), J('pelvis'))]
        Ft = [frame(a - b, c - d) for a, b, c, d in zip(J('left_shoulder'), J('right_shoulder'), J('neck'), J('spine2'))]
        hip = offset('pelvis', 'left_hip', Fp), offset('pelvis', 'right_hip', Fp)
        hw, hy = (hip[0][0] - hip[1][0]) / 2, (hip[0][1] + hip[1][1]) / 2
        # The collar pivots with the upper chest. Average mirrored directions, not lengths:
        # the median of a turning bone's components need not have the length of the bone.
        chest = frame_of(J('left_collar') - J('right_collar'), J('neck') - J('spine3'))
        mirror = np.array([-1, 1, 1])
        collar = (offset('spine3', 'left_collar', chest) + mirror * offset('spine3', 'right_collar', chest)) / 2
        shoulder = unit(offset('left_collar', 'left_shoulder', chest)
                        + mirror * offset('right_collar', 'right_shoulder', chest)) * both('collar', 'shoulder')
        flen = both('ankle', 'foot')
        p = dict(pelvis=np.zeros(3), spine1=np.array([0, L('pelvis', 'spine1'), 0]))
        p['spine2'] = p['spine1'] + [0, L('spine1', 'spine2'), 0]
        p['spine3'] = p['spine2'] + [0, L('spine2', 'spine3'), 0]
        p['neck'] = p['spine3'] + [0, L('spine3', 'neck'), 0]
        p['head'] = p['neck'] + offset('neck', 'head', Ft) * [0, 1, 1]
        for side, s in (('left', 1), ('right', -1)):
            p[side + '_hip'] = np.array([s * hw, hy, 0])
            p[side + '_knee'] = p[side + '_hip'] - [0, both('hip', 'knee'), 0]
            p[side + '_ankle'] = p[side + '_knee'] - [0, both('knee', 'ankle'), 0]
            p[side + '_foot'] = p[side + '_ankle'] + flen * np.array([0, -np.sin(FOOT_PITCH), np.cos(FOOT_PITCH)])
            p[side + '_collar'] = p['spine3'] + collar * [s, 1, 1]
            p[side + '_shoulder'] = p[side + '_collar'] + shoulder * [s, 1, 1]
            p[side + '_elbow'] = p[side + '_shoulder'] - [0, both('shoulder', 'elbow'), 0]
            p[side + '_wrist'] = p[side + '_elbow'] - [0, both('elbow', 'wrist'), 0]
            p[side + '_hand'] = p[side + '_wrist'] - [0, both('wrist', 'hand'), 0]
        self.p, self.I, self.names = p, I, list(names)


# body name -> (parent, joint kind, origin joint)
def tree():
    t = [('pelvis', None, 'free', 'pelvis'), ('abdomen', 'pelvis', 'lumbar', 'spine1'),
         ('thorax', 'abdomen', 'thoracic', 'spine2'), ('head', 'thorax', 'neck', 'neck')]
    for s in ('left', 'right'):
        t += [(s + '_thigh', 'pelvis', 'hip', s + '_hip'), (s + '_shank', s + '_thigh', 'knee', s + '_knee'),
              (s + '_foot', s + '_shank', 'ankle', s + '_ankle'),
              (s + '_girdle', 'thorax', 'girdle', s + '_collar'),
              (s + '_upper_arm', s + '_girdle', 'shoulder', s + '_shoulder'), (s + '_forearm', s + '_upper_arm', 'elbow', s + '_elbow'),
              (s + '_hand', s + '_forearm', 'wrist', s + '_wrist')]
    return t


JOINT_BODY = dict(pelvis='pelvis', spine1='abdomen', spine2='thorax', spine3='thorax', neck='head', head='head')
for _s in ('left', 'right'):
    for _j, _b in (('hip', 'thigh'), ('knee', 'shank'), ('ankle', 'foot'), ('foot', 'foot'), ('shoulder', 'upper_arm'),
                   ('elbow', 'forearm'), ('wrist', 'hand'), ('hand', 'hand')):
        JOINT_BODY[f'{_s}_{_j}'] = f'{_s}_{_b}'
    JOINT_BODY[f'{_s}_collar'] = 'thorax'  # where the girdle turns: it moves with the upper chest only


class RestMesh:
    """The drawn mannequin standing in the rest pose: what collision spheres and segment inertia are measured on."""

    def __init__(self, sk):
        p, names = sk.p, tuple(sk.p)
        body = DrawnBody(np.array([[p[n] for n in names]]), names, native_foot_payload()['sides'], loop=False)
        self.parts = body.frame(0)
        self.samples = {name: _surface_samples(v[f]) for name, (v, f) in self.parts.items()}
        # the mannequin draws its arms this far outward of their joints
        span = p['left_shoulder'] - p['right_shoulder']
        self.widening = {side: k * span * SHOULDER_WIDENING for side, k in (('left', 1), ('right', -1))}

    def reach(self, parts, anchor, direction, near=.02):
        """How far the drawn surface of ``parts`` extends from ``anchor`` along ``direction``."""
        direction = np.asarray(direction, float)
        d = np.concatenate([self.samples[n] for n in parts]) - anchor
        along = d @ direction
        hit = np.linalg.norm(d - along[:, None] * direction, axis=1) < near
        if not hit.any():
            raise ValueError(f'the drawn {"+".join(parts)} has no surface along {direction} from {anchor}')
        return float(along[hit].max())

    def half_thickness(self, side, sk):
        """mean distance of the drawn hand's surface from its own axis."""
        mid = (sk.p[side + '_wrist'] + sk.p[side + '_hand']) / 2 + self.widening[side]
        return float(np.mean([self.reach([side + '_hand'], mid, d) for d in ((1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1))]))


def drawn_depths(sk, mesh):
    """depth of the drawn body under a joint of the rest pose: trunk and head toward their back, knee and shin toward
    their front, elbow behind, the hand on either side of its own axis."""
    p, back, front = sk.p, (0, 0, -1), (0, 0, 1)
    out = dict(hip=mesh.reach(['hips'], p['left_hip'] * [0, 1, 1], back), head=mesh.reach(['head'], p['head'], back),
               neck=mesh.reach(['torso', 'neck', 'head'], p['neck'], back))
    for j in ('spine1', 'spine2', 'spine3'):
        out[j] = mesh.reach(['hips', 'torso'], p[j], back)
    out['knee'] = mesh.reach(['left_thigh', 'left_shin', 'left_knee'], p['left_knee'], front)
    out['ankle'] = mesh.reach(['left_shin', 'left_ankle'], p['left_ankle'], front)
    out['elbow'] = mesh.reach(['left_upper_arm', 'left_forearm', 'left_elbow'],
                              p['left_elbow'] + mesh.widening['left'], back)
    out['wrist'] = out['hand'] = mesh.half_thickness('left', sk)
    return out


def contact_points(sk, mesh, kneels=(), anchored=(), seated=False, supported_hips=()):
    """Body-surface spheres (name, limb group, body, position in rest frame, radius) lying on the drawn mesh.

    Each is placed along its outward direction so that its surface there IS the drawn one. A side that kneels on a
    pad gets shin spheres too (elsewhere those points would only snag the pad's edges).
    An ``anchored`` ankle gets a sphere on the drawn back of the leg: an anchor pad bears there, not on the sole.
    A ``seated`` rider gets one on the drawn underside of the pelvis, what a saddle meets between the thighs."""
    p = sk.p
    depth = drawn_depths(sk, mesh)
    out = []

    def add(n, g, b, anchor, parts, direction, r, shift=(0, 0, 0)):
        """``shift`` moves the sphere along the surface; its depth is still the one measured at ``anchor``."""
        direction = np.asarray(direction, float)
        pos = anchor + direction * (mesh.reach(parts, anchor, direction) - r)
        out.append((n, g, b, pos + shift, r))

    at = lambda joint, *off: p[joint] + np.array(off, float)
    back, front = (0, 0, -1), (0, 0, 1)

    def ridge(part, joint):
        """``joint`` moved to the height where the drawn back of ``part`` stands out furthest: what a pad or the floor meets first."""
        v = mesh.parts[part][0]
        return np.array([p[joint][0], v[v[:, 2].argmin(), 1], p[joint][2]])

    for s, k in (('l', 1), ('r', -1)):
        # the trunk's back and front are deepest on the midline: that is what a pad or the floor meets
        add('pelvis_b' + s, 'pelvis', 'pelvis', at('pelvis', 0, -.07, 0), ['hips'], back, .035, (k * .08, 0, 0))
        add('pelvis_u' + s, 'pelvis', 'pelvis', at('pelvis', 0, .07, 0), ['hips', 'torso'], back, .035, (k * .08, 0, 0))
        add('pelvis_m' + s, 'pelvis', 'pelvis', ridge('hips', 'pelvis'), ['hips', 'torso'], back, .035, (k * .08, 0, 0))
        add('pelvis_' + s, 'pelvis', 'pelvis', at('pelvis', 0, -.04, 0),
            ['hips', ('left' if k > 0 else 'right') + '_thigh'], (k, 0, 0), .05)
        add('back_' + s, 'back', 'thorax', at('spine3', 0, .03, 0), ['torso'], back, .045, (k * .09, 0, 0))
        add('ridge_' + s, 'back', 'thorax', ridge('torso', 'spine3'), ['torso'], back, .045, (k * .09, 0, 0))
        add('midback_' + s, 'back', 'thorax', at('spine2', 0, 0, 0), ['torso'], back, .045, (k * .08, 0, 0))
        add('flank_' + s, 'back', 'thorax', at('spine2', 0, .05, 0), ['torso'], (k, 0, 0), .045)
        add('chest_' + s, 'chest', 'thorax', at('spine3', 0, .02, 0), ['torso'], front, .045, (k * .08, 0, 0))
        add('head_' + s, 'head', 'head', at('head', 0, .02, 0), ['head'], (k, 0, 0), .045)
    add('pelvis_f', 'pelvis', 'pelvis', at('pelvis', 0, -.03, 0), ['hips'], front, .045)
    add('head_b', 'head', 'head', at('head', 0, .03, 0), ['head'], back, .045)
    for side, k in (('left', 1), ('right', -1)):
        a, f = p[side + '_ankle'], p[side + '_foot']
        fw = (f - a) / np.linalg.norm(f - a)
        up = np.array([0, fw[2], -fw[1]])
        size = np.linalg.norm(f - a) / FOOT[side]['ankleToFootJointLengthMeters']
        foot = [side + '_foot']
        half = _NATIVE[side].width_m * size / 2 - .02  # the spheres' sides are flush with the drawn shoe's
        for n, end, x in (('heel_i', 'heel', -half), ('heel_o', 'heel', half), ('toe_i', 'toe', -half), ('toe_o', 'toe', half)):
            m = np.array(FOOT[side][end + 'FromAnkleLocalMeters']) * size
            # the rest sole is level; measured a centimetre in from the marker, the very tip of the drawn shoe
            inward = np.array([0, 0, .01 if end == 'heel' else -.01])
            add(f'{side}_{n}', side + '_foot', side + '_foot', a + fw * m[0] + up * m[2] + inward, foot, (0, -1, 0), .02,
                [k * x, 0, 0] - inward)
        # on top of the foot, its underside clear of the sole: a point within 1.5 cm of the sole would count as standing on it
        mid = (a + f) / 2
        thick = mesh.reach(foot, mid, (0, 1, 0)) + mesh.reach(foot, mid, (0, -1, 0))
        add(f'{side}_instep', side + '_foot', side + '_foot', mid, foot, (0, 1, 0), min(.035, thick / 2 - .01))
        add(side + '_malleolus', side + '_foot', side + '_shank', at(side + '_ankle', 0, .03, 0),
            [side + '_ankle', side + '_shin', side + '_foot'], (k, 0, 0), .03)
        out.append((side + '_knee', side + '_knee', side + '_shank', p[side + '_knee'].copy(), depth['knee']))
        out.append((side + '_elbow', side + '_elbow', side + '_forearm', p[side + '_elbow'].copy(), depth['elbow']))
        add(side + '_shoulder', side + '_shoulder', side + '_upper_arm', at(side + '_shoulder', 0, -.02, -.01),
            [side + '_upper_arm', 'torso'], (k, 0, 0), .05)
        w, h = p[side + '_wrist'], p[side + '_hand']
        for n, frac, z in (('palm_heel', .15, 0), ('palm_i', 1.0, .03), ('palm_o', 1.0, -.03)):
            out.append((f'{side}_{n}', side + '_hand', side + '_hand', w + (h - w) * frac + [0, 0, z], depth['wrist']))
    for side in kneels:
        k, a = p[side + '_knee'], p[side + '_ankle']
        for f in (.35, .7):
            centre = k + (a - k) * f
            out.append((f'{side}_shin{int(f * 100)}', side + '_knee', side + '_shank', centre,
                        mesh.reach([side + '_shin'], centre, front)))
    if seated:
        add('pelvis_s', 'pelvis', 'pelvis', p['pelvis'], ['hips'], (0, -1, 0), .045)
    # A bench seat under the hips also meets the backs of the thighs. Pelvis contacts
    # alone leave the legs free to sink through its front edge as the body settles.
    for side in supported_hips:
        hip, knee = p[side + '_hip'], p[side + '_knee']
        centre = hip + (knee - hip) * PROFILES['hip'][-1]
        thigh = side + '_thigh'
        out.append((side + '_seat', 'pelvis', thigh, centre, mesh.reach([thigh], centre, back)))
    for j in anchored:
        side = j.split('_')[0]
        add(j + ANCHORED, side + '_foot', side + '_shank', p[j] + [0, ANCHOR_UP, 0],
            [side + '_ankle', side + '_shin'], back, ANCHOR_RADIUS)
    return out


def solid_moments(vertices):
    """(centroid, second-moment matrix about it per unit volume) of the convex solid round ``vertices``."""
    hull = ConvexHull(vertices)
    origin = vertices.mean(0)
    t = vertices[hull.simplices] - origin
    volume = np.abs(np.linalg.det(t)) / 6
    total = t.sum(1)
    centroid = volume @ total / 4 / volume.sum()
    second = np.einsum('f,fij->ij', volume / 20, np.einsum('fvi,fvj->fij', t, t) + total[:, :, None] * total[:, None])
    return origin + centroid, second / volume.sum() - np.outer(centroid, centroid)


def segment_solids(sk, mesh):
    """{body: vertices} of the drawn solid that carries each body's mass, in the rest frame."""
    v = {name: vertices for name, (vertices, _) in mesh.parts.items()}
    rings = v['torso'].reshape(-1, 8, 3)  # cut the trunk at the thorax joint
    cut = np.array([[np.interp(sk.p['spine2'][1], rings[:, c, 1], rings[:, c, a]) for a in range(3)] for c in range(8)])
    flat = rings.reshape(-1, 3)
    out = dict(pelvis=v['hips'], abdomen=np.vstack([flat[flat[:, 1] < sk.p['spine2'][1]], cut]),
               thorax=np.vstack([flat[flat[:, 1] > sk.p['spine2'][1]], cut]),
               head=np.vstack([v['neck'], v['head']]))
    for side in ('left', 'right'):
        for body, part in (('thigh', 'thigh'), ('shank', 'shin'), ('foot', 'foot'), ('upper_arm', 'upper_arm'),
                           ('forearm', 'forearm'), ('hand', 'hand')):
            solid = v[f'{side}_{part}']
            out[f'{side}_{body}'] = solid - mesh.widening[side] if body in ('upper_arm', 'forearm', 'hand') else solid
    return out


GROUP_OF_JOINT = {}
for _s in ('left', 'right'):
    GROUP_OF_JOINT.update({f'{_s}_foot': f'{_s}_foot', f'{_s}_ankle': f'{_s}_foot', f'{_s}_wrist': f'{_s}_hand',
                           f'{_s}_hand': f'{_s}_hand', f'{_s}_elbow': f'{_s}_elbow', f'{_s}_knee': f'{_s}_knee',
                           f'{_s}_shoulder': f'{_s}_shoulder', f'{_s}_hip': 'pelvis'})
GROUP_OF_JOINT.update(pelvis='pelvis', spine3='back', spine2='back', spine1='back', head='head', neck='head')


@functools.lru_cache(maxsize=None)
def pad_box(pos, size, quat, down=False):
    """a support's text attributes, parsed once: centre, half sizes, axes, thin axis, loaded normal."""
    c, half, q = (np.fromstring(x, sep=' ') for x in (pos, size, quat))
    R = Rot.from_quat(q[[1, 2, 3, 0]]).as_matrix()
    thin = int(np.argmin(half))  # a pad is loaded on its upward face only
    return c, half, R, thin, R[:, thin] * (1 if (R[1, thin] >= 0) != down else -1)


class Model:
    def __init__(self, sk, floor_y, spec=None, R=None, dt=0.002, radii=None, flat_hands=()):
        """src: (source joints0 per name) frame the spec was built from, to mount trunk-carried loads.
        radii: {contact point: radius} replacing the defaults (``simulate.drawn_radii``).
        flat_hands: sides whose hand rests palm down and bears weight (``hands``)."""
        self.sk, self.floor_y, p = sk, floor_y, sk.p
        self.flat_hands = tuple(flat_hands)
        self.padded = spec is not None and any(o['kind'] == 'BENCH' for o in spec['objects'])  # something to lie or lean on
        carried = {j for o in (spec['objects'] if self.padded else ()) for j in o.get('supportJoints') or ()}
        mesh = RestMesh(sk)
        self.depth, solids = drawn_depths(sk, mesh), segment_solids(sk, mesh)
        anchored = [j for o in (spec['objects'] if spec else ()) if o['kind'] == 'RESTRAINT' for j in o['joints']]
        seated = any(o['kind'] == 'SEAT' for o in (spec['objects'] if spec else ()))
        supported_hips = [s for s in ('left', 'right') if s + '_hip' in carried]
        self.points = contact_points(sk, mesh, [s for s in ('left', 'right') if s + '_knee' in carried],
                                     anchored, seated, supported_hips)
        self.anchored = np.array([point[0].endswith(ANCHORED) for point in self.points])
        self.points = [(n, group, b, pos, (radii or {}).get(n, r)) for n, group, b, pos, r in self.points]
        bodies = {}
        world = ET.Element('worldbody')
        ET.SubElement(world, 'geom', name='floor', type='plane', size='5 5 .1', pos=vec([0, floor_y, 0]), zaxis='0 1 0',
                      contype='1', conaffinity='0')
        vest_kg = (spec.get('load_kg') or VEST_KG) if spec and 'WEIGHTVEST' in spec.get('equipment', ()) else 0.
        self.dofs = []  # (body, name, lo, hi, tau_neg, tau_pos) for hinges; ball handled separately
        for body, parent, kind, origin in tree():
            side = body.split('_')[0] if body.split('_')[0] in ('left', 'right') else None
            base = body.split('_', 1)[1] if side else body
            o = p[origin]
            elem = ET.Element('body', name=body, pos=vec(o - (p[bodies[parent][1]] if parent else 0)))
            if kind == 'free':
                ET.SubElement(elem, 'freejoint', name='root')
            elif kind == 'shoulder':
                ET.SubElement(elem, 'joint', name=body, type='ball', armature='.02')
            else:
                groups = [('forearm', HINGES['forearm']), ('wrist', HINGES['wrist'])] if kind == 'wrist' else [(kind, HINGES[kind])]
                if kind == 'ankle' and spec is not None and spec.get('idle_legs'):
                    groups = [(kind, [TURN, *HINGES[kind]])]  # the shank turns first, the ankle moves under it
                for gname, dofs in groups:
                    for name, axis, lo, hi, tn, tp in dofs:
                        axis = np.array(axis, float)
                        if side == 'right' and (name in MIRROR or (gname == 'hip' and name == 'rot') or (gname == 'wrist' and name == 'flex')):
                            axis = -axis
                        if gname == 'wrist' and name == 'flex' and side in self.flat_hands:
                            lo = -EXTENSION_DEG
                        jn = f'{body}_{gname}_{name}'
                        # At foot strike, resolve inversion limits within one controller interval.
                        landing = gname == 'ankle' and name == 'inv' and spec and spec.get('stepping')
                        ET.SubElement(elem, 'joint', name=jn, type='hinge', axis=vec(axis), range=f'{lo} {hi}',
                                      limited='true', armature='.02', solreflimit='.004 1' if landing else '.01 1')
                        self.dofs.append((jn, lo, hi, tn, tp))
            if base == 'girdle':  # nothing drawn of its own: a small ball halfway out to the shoulder
                a, b = p[side + '_collar'], p[side + '_shoulder']
                com, second = (a + b) / 2, np.eye(3) * (.3 * np.linalg.norm(b - a)) ** 2 / 2
                m = BODY_KG * GIRDLE_PERCENT / 100
            else:
                com, second = solid_moments(solids[body])
                m = BODY_KG * (MASS_PERCENT[base] - (2 * GIRDLE_PERCENT if base == 'thorax' else 0)) / 100
            if base == 'thorax':  # worn mass moves with the chest and counts in every support force
                m += vest_kg
            I = m * (np.trace(second) * np.eye(3) - second)
            ET.SubElement(elem, 'inertial', pos=vec(com - o), mass=f'{m:.5f}',
                          fullinertia=' '.join(f'{x:.8f}' for x in I[(0, 1, 2, 0, 0, 1), (0, 1, 2, 1, 2, 2)]))
            for n, group, b, pos, r in self.points:
                if b == body:
                    ET.SubElement(elem, 'geom', name='c_' + n, type='sphere', size=f'{r}', pos=vec(pos - o), mass='0',
                                  contype='0', conaffinity='3' if n.endswith(ANCHORED) else '1', condim='3', friction='1.0 .005 .0001',
                                  solref=f'{CONTACT_STEPS * dt} 1', solimp='.95 .99 .001', priority='1')
            bodies[body] = (elem, origin)
            (bodies[parent][0] if parent else world).append(elem)
        self.loads, self.loops, self.supports, self.implement_draw, self.unsupported = [], [], [], [], []
        self.on_back = False  # a bar carried on the trunk
        self.cables, self.straps, self.assumed, self.implement_kind = [], [], [], []
        self.grips, self.guides, self.guide_draw = [], [], []
        self.free_joints, self.free_legs, self.flat_legs = set(), set(), set()
        eq, tendons = [], []
        if spec is not None:
            self._scene(spec, np.eye(3) if R is None else R, bodies, world, eq, tendons)
        root = ET.Element('mujoco')
        ET.SubElement(root, 'compiler', angle='degree', inertiafromgeom='false')
        ET.SubElement(root, 'option', timestep=str(dt), gravity='0 -9.81 0', integrator='implicitfast', cone='elliptic',
                      impratio='20', iterations='50',
                      noslip_iterations='0')
        root.append(world)
        if eq:
            node = ET.SubElement(root, 'equality')
            node.extend(eq)
        if tendons:
            ET.SubElement(root, 'tendon').extend(tendons)
        self.xml = ET.tostring(root, encoding='unicode')
        self.m = m = mujoco.MjModel.from_xml_string(self.xml)
        self.d = mujoco.MjData(m)
        bid = lambda n: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, n)
        self.bid = {b: bid(b) for b in bodies}
        self.arm_plane = (spec or {}).get("arm_plane")
        self.bar_constraints = [(self.bid['thorax'], 1)] if self.on_back else []
        for host, other, anchor, anchor2, name in self.loops:  # both real grip points, not rest-pose geometry
            k = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_EQUALITY, name)
            m.eq_data[k, 0:3], m.eq_data[k, 3:6] = anchor, anchor2
        self.bid['world'] = 0
        self.pt_body = np.array([self.bid[b] for _, _, b, _, _ in self.points])
        self.pt_local = np.array([pos - p[bodies[b][1]] for _, _, b, pos, _ in self.points])
        self.pt_r = np.array([r for *_, r in self.points])
        self.pt_geom = {mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, 'c_' + n): i for i, (n, *_) in enumerate(self.points)}
        self.joint_site = {j: (self.bid[JOINT_BODY[j]], p[j] - p[bodies[JOINT_BODY[j]][1]]) for j in p}
        adr = lambda n: (int(m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n)]),
                         int(m.jnt_dofadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n)]))
        self.hq = np.array([adr(d[0])[0] for d in self.dofs])
        self.hv = np.array([adr(d[0])[1] for d in self.dofs])
        self.lo = np.radians([d[1] for d in self.dofs])
        self.hi = np.radians([d[2] for d in self.dofs])
        self.taun = np.array([d[3] for d in self.dofs], float)
        self.taup = np.array([d[4] for d in self.dofs], float)
        self.ball = {s: adr(s + '_upper_arm') for s in ('left', 'right')}
        for g in self.guides:
            g['qadr'], g['dof'] = adr(g['name'])
            self.bid[g['name']] = bid(g['name'])

    def grip_local(self, side):
        """grip point of a hand, in the hand body frame."""
        p = self.sk.p
        return (p[side + '_hand'] - p[side + '_wrist']) * .6 + [(-1 if side == 'left' else 1) * GRIP_INSET, 0, 0]

    def _loop(self, eq, name, host, other, anchor, anchor2):
        eq.append(ET.Element('connect', name=name, body1=host, body2=other, anchor=vec(anchor), solref='.01 1'))
        self.loops.append((host, other, np.array(anchor, float), np.array(anchor2, float), name))

    def _scene(self, spec, R, bodies, world, eq, tendons):
        p = self.sk.p
        scene = build_scene(dict(spec, objects=[o for o in spec['objects'] if o['kind'] not in FIXTURES]), load_kg=spec.get('load_kg'))
        self.assumed += [r for r in scene.report if 'ASSUMED' in r]
        if 'WEIGHTVEST' in spec.get('equipment', ()):
            self.assumed.append(f"ASSUMED vest {spec.get('load_kg') or VEST_KG} kg on the chest" + ('' if spec.get('load_kg') else ': no plan load given'))
        for e in scene.world:
            if e.get('name', '').startswith('bench'):
                for g in e:
                    if g.get('contype') != '1' or g.get('type') != 'box':
                        continue
                    g.set('conaffinity', '0')
                    for k in ('rgba', 'group', 'friction'):
                        g.attrib.pop(k, None)
                    g.set('pos', vec(R @ np.fromstring(g.get('pos'), sep=' ') + spec.get('bench_shift', 0)))
                    q = np.fromstring(g.get('quat'), sep=' ')
                    g.set('quat', vec(mquat(R @ Rot.from_quat(q[[1, 2, 3, 0]]).as_matrix())))
                    self.supports.append(g)
                    world.append(g)
        J0 = np.asarray(spec['joints0']) @ R.T
        ix = {n: i for i, n in enumerate(spec['names'])}
        objs = [o for o in spec['objects'] if o['kind'] not in ('BENCH', 'RACK') + FIXTURES]
        self._fixtures([o for o in spec['objects'] if o['kind'] in FIXTURES], bodies, world, eq)
        for k_obj, (imp, obj) in enumerate(zip(scene.implements, objs)):
            shift = (spec.get('anchor_shift') or [None] * len(objs))[k_obj]
            kind, mass, name = imp['kind'], imp['mass'], imp['name']
            hands = [(h.split('_')[0], np.array(v, float)) for h, v in sorted(obj['contacts'].items())]
            ends = np.array([[pt['start'], pt['end']] for pt in obj['parts']]).reshape(-1, 3)
            half = float(np.abs(ends[:, 0]).max())
            rad = max(pt['radius'] for pt in obj['parts'])
            carried = kind == 'BARBELL' and spec.get('bar_position') == 'upper_back'
            if carried:
                self.on_back = True
                host = 'thorax'
                # Seat the shaft on the drawn upper back before computing the loaded inertia.
                radius = next(pt['radius'] for pt in obj['parts'] if pt['role'] == 'grip')
                pos = upper_back_mount(np.array([list(p.values())]), tuple(p), radius)[0]
                self.shaft_radius = radius
                axis = np.array([1., 0, 0])
                # the bar rests on the trunk, so the hands carry none of it, but they hold it and cannot leave it
                for hand, drawn in hands:
                    half = max(spec['bar_grip_m'] / 2 - GRIP_INSET, GRIP_INSET) if spec.get('bar_grip_m') else abs(drawn[0])
                    at = pos + axis * (half if hand == 'left' else -half)
                    self._loop(eq, f'{name}_{hand}_grip', host, hand + '_hand', at - p[bodies[host][1]],
                               self.grip_local(hand))
                self.assumed.append(f'ASSUMED {name}: rests on the upper back, rigid to the thorax')
            else:
                side = hands[0][0]
                host = side + '_hand'
                pos = p[side + '_wrist'] + self.grip_local(side)
                axis = np.array([0, 0, 1.])
                if len(hands) > 1:  # two-handed: the axis joins the hands, centre between them
                    d = float(np.linalg.norm(hands[0][1] - hands[1][1]))
                    if kind == 'DUMBBELL' and spec.get('hands_apart'):  # cupped under one head: as far apart as seen
                        d = max(spec['hands_apart'] - 2 * GRIP_INSET, 2 * GRIP_INSET)
                    elif kind == 'CABLE':
                        # the scene's grip points are the drawn shaft ends, which overhang the palms: the hands are as far
                        # apart on the handle as the input has them
                        palm = [J0[ix[s + '_wrist']] * .4 + J0[ix[s + '_hand']] * .6 for s in ('left', 'right')]
                        d = min(d, max(float(np.linalg.norm(palm[0] - palm[1])) - 2 * GRIP_INSET, 2 * GRIP_INSET))
                    elif kind == 'BARBELL' and spec.get('bar_grip_m'):
                        # likewise on a bar: the drawn grips are the kinematic seed's, and hands set closer on the bar
                        # than the fitted motion has them leave the elbows bent where the arms should be straight
                        d = max(spec['bar_grip_m'] - 2 * GRIP_INSET, 2 * GRIP_INSET)
                    axis = np.array([-1. if side == 'left' else 1., 0, 0])
                    grip = pos.copy()
                    pos = grip + axis * d / 2
                    other = hands[1][0]
                    self._loop(eq, name + '_loop', host, other + '_hand', grip + axis * d - p[bodies[host][1]], self.grip_local(other))
            two = len(hands) > 1 and not carried
            if two:  # both hands bear it: half the mass is the other hand's (and half of any cable pull, below)
                mass /= 2
                o_side = hands[1][0]
                o_local = self.grip_local(o_side)
                b2 = ET.SubElement(bodies[o_side + '_hand'][0], 'body', name=name + '_share', pos=vec(o_local))
                ET.SubElement(b2, 'inertial', pos='0 0 0', mass=f'{mass}', diaginertia='0.001 0.001 0.001')
            b = ET.SubElement(bodies[host][0], 'body', name=name, pos=vec(pos - p[bodies[host][1]]))
            I = mass * np.array([(3 * .06 ** 2 + (2 * half) ** 2) / 12] * 3)
            I[int(np.argmax(np.abs(axis)))] = mass * .06 ** 2 / 2
            ET.SubElement(b, 'inertial', pos='0 0 0', mass=f'{mass}', diaginertia=vec(np.maximum(I, 1e-4)))
            self.loads.append((name, mass * (2 if two else 1)))
            self.implement_draw.append((name, axis, half, rad))
            self.implement_kind.append(kind)
            if kind == 'CABLE':  # constant tension toward the pulley, applied at the handle's host hand
                bias = next(a for a in scene.actuators if a.get('name') == name + '_tension').get('biasprm')
                force = -float(bias.split()[0])
                anchor = R @ np.asarray(obj['tetherAnchor'], float) + shift
                for hand, _ in (hands if two else hands[:1]):
                    self.cables.append((hand + '_hand', self.grip_local(hand), anchor, force / (2 if two else 1)))
            if kind == 'RINGS':  # a strap only pulls; its length is set from the reference
                anchor = R @ np.asarray(obj['tetherAnchor'], float) + shift
                ET.SubElement(world, 'site', name=name + '_anchor', pos=vec(anchor))
                ET.SubElement(bodies[host][0], 'site', name=name + '_eye', pos=vec(pos - p[bodies[host][1]]))
                t = ET.Element('spatial', name=name + '_strap', limited='true', range='0 20', solreflimit='.01 1')
                ET.SubElement(t, 'site', site=name + '_anchor')
                ET.SubElement(t, 'site', site=name + '_eye')
                tendons.append(t)
                self.straps.append(dict(name=name + '_strap', body=host, local=pos - p[bodies[host][1]], anchor=anchor, length=None))

    def limb_point(self, limb):
        """where a limb holds or presses something, in its body frame: the grip of a hand, the middle of a sole."""
        side, part = limb.split('_')
        if part == 'hand':
            return self.grip_local(side)
        body = f'{side}_foot'
        sole = [pos - r * np.array([0, 1., 0]) for n, _, b, pos, r in self.points if b == body and ('heel' in n or 'toe' in n)]
        return np.mean(sole, axis=0) - self.sk.p[side + '_ankle']

    def pedal_point(self, limb):
        """the spindle of the pedal this foot rests on, in the foot's body frame: straight under the ball of the
        drawn sole. The resting foot is level, x to its left, z forward."""
        side = limb.split('_')[0]
        a, f = self.sk.p[side + '_ankle'], self.sk.p[side + '_foot']
        fw = (f - a) / np.linalg.norm(f - a)
        heel, toe = (FOOT[side][end + 'FromAnkleLocalMeters'] for end in ('heel', 'toe'))
        ahead, lateral, up = (heel + (toe - heel) * BALL_STATION) * np.linalg.norm(f - a) / FOOT[side]['ankleToFootJointLengthMeters']
        sole = fw * ahead + np.array([0, fw[2], -fw[1]]) * up - [lateral, 0, 0]
        return sole - [0, PEDAL_TOP_M, 0]

    def _fixtures(self, objects, bodies, world, eq):
        """equipment fixed to the room. Their geometry comes from where the body is (`points`, filled by the caller):
        BAR: the closed hands cannot move (a connect to the room, any force direction, no torque about the bar);
        GUIDE: the limbs are fixed to a carriage that only slides along `axis` and carries the load;
        RESTRAINT: a pad that holds from above (loaded on its downward face only)."""
        for k, o in enumerate(objects):
            name = f"{o['kind'].lower()}{k}"
            if o['kind'] == 'WHEEL':
                continue
            if o['kind'] in ('RESTRAINT', 'SEAT'):
                g = ET.Element('geom', name=name, type='box', pos=vec(o['pos']), size=vec(o['half']), quat='1 0 0 0',
                               contype='2' if o['kind'] == 'RESTRAINT' else '1', conaffinity='0')
                self.supports.append(g)
                world.append(g)
                continue
            if o['kind'] == 'CRANK':  # a wheel on a fixed axle: the feet turn it against friction
                centre, axle = np.array(o['center'], float), np.array(o['axle'], float)
                b = ET.SubElement(world, 'body', name=name, pos=vec(centre))
                ET.SubElement(b, 'joint', name=name, type='hinge', axis=vec(axle), damping='0.5')
                ET.SubElement(b, 'inertial', pos='0 0 0', mass=f'{CRANK_KG}', diaginertia=vec([CRANK_INERTIA] * 3))
                across = np.array(o['across'], float)  # the rider's left, as the foot's own x
                for limb, pedal in o['pedals'].items():
                    body = f"{limb.split('_')[0]}_foot"
                    for k_, x in enumerate((-SPINDLE_GRIP_M, SPINDLE_GRIP_M)):  # two points: level and straight
                        self._loop(eq, f'{name}_{limb}_{k_}', body, name, self.pedal_point(limb) + [x, 0, 0],
                                   np.array(pedal, float) + across * x)
                self.guides.append(dict(name=name, resist=float(o['resist_Nm']), turns=o['turns']))
                self.guide_draw.append(dict(kind='CRANK', name=name, center=centre, axle=axle, across=across,
                                            pedals={k: np.array(v, float) for k, v in o['pedals'].items()}))
                continue
            points = {limb: np.array(x, float) for limb, x in o['points'].items()}
            if o['kind'] == 'BAR':
                ends = list(points.values())
                along = unit(ends[0] - ends[-1])
                for limb, x in points.items():
                    body = f"{limb.split('_')[0]}_{'hand' if limb.endswith('hand') else 'foot'}"
                    self._loop(eq, f'{name}_{limb}', body, 'world', self.limb_point(limb), x)
                    self.grips.append(dict(name=name, body=body, local=self.limb_point(limb), point=x, axis=along))
                self.guide_draw.append(dict(kind='BAR', name=name, points=points))
                continue
            mid, axis = np.mean(list(points.values()), axis=0), unit(np.array(o['axis'], float))
            mass = float(o.get('load_kg') or 40.)
            b = ET.SubElement(world, 'body', name=name, pos=vec(mid))
            ET.SubElement(b, 'joint', name=name, type='slide', axis=vec(axis), damping=str(o.get('damping', 40)))
            ET.SubElement(b, 'inertial', pos='0 0 0', mass=f'{mass}', diaginertia='1 1 1')
            for limb, x in points.items():
                body = f"{limb.split('_')[0]}_{'hand' if limb.endswith('hand') else 'foot'}"
                self._loop(eq, f'{name}_{limb}', body, name, self.limb_point(limb), x - mid)
            self.guides.append(dict(name=name, resist=float(o.get('resist_N', 0.))))
            self.guide_draw.append(dict(kind='GUIDE', name=name, axis=axis, points=points))

    # ---- kinematics
    def points_world(self, d):
        R = d.xmat[self.pt_body].reshape(-1, 3, 3)
        return d.xpos[self.pt_body] + np.einsum('nij,nj->ni', R, self.pt_local)

    def joint_world(self, d, j):
        b, off = self.joint_site[j]
        return d.xpos[b] + d.xmat[b].reshape(3, 3) @ off

    def surface(self, pos, r, ids=None):
        """signed gap of spheres to the nearest support and that support's outward normal (floor or bench box)."""
        gap = pos[..., 1] - r - self.floor_y
        nrm = np.zeros(pos.shape)
        nrm[..., 1] = 1
        for g in self.supports:
            c, half, R, thin, n = pad_box(g.get('pos'), g.get('size'), g.get('quat'), g.get('name').startswith('restraint'))
            local = (pos - c) @ R
            height = (pos - c) @ n - half[thin]
            lateral = np.delete(np.abs(local) - half, thin, axis=-1).max(-1)
            sd = height - r
            if g.get('name').startswith('restraint'):  # only the anchored points are under it
                lateral = np.where(self.anchored if ids is None else self.anchored[ids], lateral, 1.)
            better = (lateral <= 0) & (height > -.2) & (np.abs(sd) < np.abs(gap))
            gap = np.where(better, sd, gap)
            nrm = np.where(better[..., None], n, nrm)
        return gap, nrm
