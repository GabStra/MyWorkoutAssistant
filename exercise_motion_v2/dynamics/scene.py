"""Generic support/equipment scene for MuJoCo. numpy + mujoco-free (emits MJCF text).

Input is a plain "spec" (see ``spec_from_payload``) holding exactly what the project's renderer draws.
Nothing here depends on an exercise name. World frame: the fit/target joint frame, metres, +y up.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation

G = 9.81
# Collision bits, same convention as the physics prototype: body 2 (arms 8, conaffinity 1),
# static supports 1/0, implements 4/3 (hit supports and the body, not the arms holding them).
STATIC, IMPLEMENT = ('1', '0'), ('4', '3')
# ASSUMED: nothing in the project's data gives these.
HANDLE_KG = 0.3          # cable handle / bar attachment
RING_KG = 0.25           # one ring
DEFAULT_CABLE_KG = 10.0  # used only when the plan's cable weight is 0/None
DEFAULT_LOAD_KG = 8.0    # dumbbell(s)/barbell when no load is given
DEFAULT_BAR_KG = 10.0    # empty bar (the plan's Barbell equipment says 10)
FRICTION = '1.0 0.02 0.001'


def _v(a):
    return ' '.join(f'{x:.6f}' for x in np.ravel(a))


def qmat(q):
    """xyzw -> rotation matrix."""
    x, y, z, w = np.asarray(q, float) / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def mquat(R):
    """rotation matrix -> mujoco wxyz."""
    K = np.array([[R[0, 0] - R[1, 1] - R[2, 2], 0, 0, 0],
                  [R[0, 1] + R[1, 0], R[1, 1] - R[0, 0] - R[2, 2], 0, 0],
                  [R[0, 2] + R[2, 0], R[1, 2] + R[2, 1], R[2, 2] - R[0, 0] - R[1, 1], 0],
                  [R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1], R[0, 0] + R[1, 1] + R[2, 2]]]) / 3
    w, v = np.linalg.eigh(K)
    q = v[[3, 0, 1, 2], np.argmax(w)]
    return q if q[0] >= 0 else -q


def _geom(tag, **kw):
    return ET.Element(tag, {k: str(v) for k, v in kw.items()})


FLAT_DEG = 10.  # a back pad no further than this from level is flat

class Scene:
    """``merge(xml)`` injects the scene into a humanoid MJCF; ``place(model, data)`` seats implements."""

    def __init__(self, spec, load_kg=None, bar_kg=DEFAULT_BAR_KG, cable_kg=None, body_frames=None,
                 collide_frames=False, carry_bar_on_trunk=True):
        self.spec = spec
        self.world, self.tendons, self.actuators, self.equality = [], [], [], []
        self.excludes: list[tuple[str, str]] = []  # (support body, humanoid body) pairs that never collide
        self.sites: dict[str, list] = {}           # humanoid body name -> <site> elements
        self.implements: list[dict] = []           # {name, grips:[(wrist site, implement site, weld?)]}
        self.report: list[str] = []
        self.floor_y = spec['floor_y']
        J = np.asarray(spec['joints0'], float)
        self.ix = {n: i for i, n in enumerate(spec['names'])}
        # body_frames: {body: (world position, 3x3 rotation)} of the humanoid AT spec['joints0'],
        # in the caller's own rest convention. Default: rest == frame 0, identity rotations.
        self.frames = body_frames or {n: (J[i], np.eye(3)) for n, i in self.ix.items()}
        kinds = [o['kind'] for o in spec['objects']]
        nbells = kinds.count('DUMBBELL')
        if nbells or 'BARBELL' in kinds:
            if not load_kg:
                load_kg = DEFAULT_LOAD_KG
                self.report.append(f'ASSUMED load {load_kg} kg: no plan load given')
        if 'CABLE' in kinds:
            if not cable_kg:
                cable_kg = load_kg if load_kg and not nbells else DEFAULT_CABLE_KG
                if not (spec.get('load_kg') or 0):
                    self.report.append(f'ASSUMED cable tension {cable_kg} kg-force: plan weight is 0/absent')
        counts: dict[str, int] = {}
        for obj in spec['objects']:
            kind = obj['kind']
            name = f"{kind.lower()}{counts.setdefault(kind, 0)}"
            counts[kind] += 1
            if kind == 'BENCH':
                self._static(name, obj, collide_frames)
                half = np.abs(np.subtract(obj['parts'][0]['end'], obj['parts'][0]['start'])) / 2
                self.report.append(
                    f"{name} ({obj.get('surfaceId')}): size {2*half[0]:.2f} x {2*half[2]:.2f} m, inferred from the "
                    f"body by physics.support (no bench measurement exists)")
            elif kind == 'RACK':
                self._static(name, obj, False, visual_only=True)
                self.report.append(f'{name}: scenery only (renderer convention), no collision')
            elif kind == 'DUMBBELL':
                each = load_kg / 2 if nbells == 2 else load_kg
                self._implement(name, obj, each, bar_kg, weld_first=True)
            elif kind == 'BARBELL':
                self._implement(name, obj, load_kg, min(bar_kg, load_kg), weld_first=False)
                if carry_bar_on_trunk and spec.get('bar_position') == 'upper_back':
                    self._hold('spine3', name, obj, np.zeros(3), weld=True)
                    self.report.append(f'{name}: barPosition=upper_back, welded to spine3 (resting contact idealised)')
            elif kind == 'CABLE':
                self._implement(name, obj, HANDLE_KG, 0, weld_first=len(obj['contacts']) == 1)
                self._cable(name, obj, cable_kg * G)
            elif kind == 'RINGS':
                self._implement(name, obj, RING_KG, 0, weld_first=True)
                self._strap(name, obj)
            else:
                raise ValueError(f'unsupported object kind {kind}')

    # ---- static supports
    def _static(self, name, obj, collide_frames, visual_only=False):
        pose = np.asarray(obj['poses'][0], float)
        t, R = pose[:3], qmat(pose[3:])
        body = ET.Element('body', name=name)        # own static body, so contacts can be excluded per support
        # A limb that starts at a trunk joint the pad carries lies on it by construction (physics.support
        # .limb_penetration): the thigh on a seat. The pelvis still collides.
        for joint in obj.get('supportJoints') or ():
            if joint.endswith('_hip'):
                self.excludes.append((name, joint))
        for k, p in enumerate(obj['parts']):
            a, b = np.asarray(p['start'], float), np.asarray(p['end'], float)
            pad = p['shape'] == 'box'
            collide = not visual_only and (pad or collide_frames)
            kw = dict(name=f'{name}_{k}', contype=STATIC[0] if collide else '0', conaffinity=STATIC[1],
                      group='0', friction=FRICTION, rgba='0.25 0.3 0.45 1' if pad else '0.4 0.4 0.4 1')
            if pad:
                kw.update(type='box', pos=_v(t + R @ ((a + b) / 2)), quat=_v(mquat(R)), size=_v(np.abs(b - a) / 2))
            else:
                if np.linalg.norm(b - a) < 1e-4:
                    continue
                kw.update(type='capsule', fromto=_v(np.r_[t + R @ a, t + R @ b]), size=f"{p['radius']:.4f}")
            body.append(_geom('geom', **kw))
        self.world.append(body)

    # ---- held implements
    def _implement(self, name, obj, kg, bar_kg, weld_first):
        pose = np.asarray(obj['poses'][0], float)
        t, R = pose[:3], qmat(pose[3:])
        body = ET.Element('body', name=name, pos=_v(t), quat=_v(mquat(R)))
        body.append(ET.Element('freejoint', name=name))
        parts = obj['parts']
        vol = np.array([np.pi * p['radius'] ** 2 * max(np.linalg.norm(np.subtract(p['end'], p['start'])), 1e-4)
                        for p in parts])
        mass = kg * vol / vol.sum()
        if obj['kind'] == 'BARBELL':   # bar weight on shaft/sleeves/collars, the rest on the plates
            plate = np.array([p['role'] == 'weight' for p in parts])
            mass = np.where(plate, (kg - bar_kg) * vol / vol[plate].sum(), bar_kg * vol / vol[~plate].sum())
        colour = '0.12 0.12 0.12 1'
        for p, m in zip(parts, mass):   # drawn shapes: carry the mass, never collide
            body.append(_geom('geom', type='cylinder', fromto=_v(np.r_[p['start'], p['end']]),
                              size=f"{p['radius']:.4f}", mass=f'{max(m, 1e-5):.6f}', contype=0, conaffinity=0,
                              group=0, rgba='0.7 0.7 0.72 1' if p['role'] != 'weight' else colour))
        solid = dict(mass=0, contype=IMPLEMENT[0], conaffinity=IMPLEMENT[1], group=3, friction=FRICTION)
        if obj['kind'] == 'RINGS':
            ends = [p['start'] for p in parts] + [parts[-1]['end']]
            for i in range(0, len(parts), 2):
                body.append(_geom('geom', type='capsule', fromto=_v(np.r_[ends[i], ends[i + 2]]),
                                  size=f"{parts[0]['radius']:.4f}", **solid))
        else:
            for p in parts:
                a, b = np.asarray(p['start'], float), np.asarray(p['end'], float)
                half = np.linalg.norm(b - a) / 2
                if p['role'] == 'weight' and obj['kind'] == 'DUMBBELL':   # flat faces at the drawn radius
                    body.append(_geom('geom', type='box', pos=_v((a + b) / 2),
                                      size=_v([half, p['radius'], p['radius']]), **solid))
                elif p['role'] == 'weight':                               # bar plate: roll-symmetric
                    body.append(_geom('geom', type='sphere', pos=_v((a + b) / 2), size=f"{p['radius']:.4f}", **solid))
                elif p['role'] == 'grip' or obj['kind'] == 'BARBELL':
                    body.append(_geom('geom', type='capsule', fromto=_v(np.r_[a, b]),
                                      size=f"{p['radius']:.4f}", **solid))
        self.world.append(body)
        self.implements.append(dict(name=name, kind=obj['kind'], mass=kg, grips=[], t0=t, R0=R))
        hands = sorted(obj['contacts'].items())
        for k, (hand, point) in enumerate(hands):
            self._hold(hand.replace('_hand', '_wrist'), name, obj, np.asarray(point, float),
                       weld=weld_first and k == 0)

    def _hold(self, body, name, obj, point, weld):
        """Site pair + equality: the implement frame at ``point`` follows the humanoid body."""
        imp = self.implements[-1]
        t, R = imp['t0'], imp['R0']
        pos, Rb = self.frames[body]
        a, b = f'{name}_on_{body}', f'{name}_at_{body}'
        self.sites.setdefault(body, []).append(
            _geom('site', name=a, pos=_v(Rb.T @ (t + R @ point - pos)), quat=_v(mquat(Rb.T @ R)), size=0.008, group=4))
        next(e for e in self.world if e.get('name') == name).append(
            _geom('site', name=b, pos=_v(point), size=0.008, group=4))
        self.equality.append(_geom('weld' if weld else 'connect', name=f'{a}_eq', site1=a, site2=b,
                                   solref='0.01 1'))
        imp['grips'].append((a, b, weld, point))

    def _tether(self, name, obj):
        anchor = np.asarray(obj['tetherAnchor'], float)
        imp = self.implements[-1]
        a, b, tendon = f'{name}_anchor', f'{name}_eye', f'{name}_line'
        self.world.append(_geom('site', name=a, pos=_v(anchor), size=0.03, rgba='0.8 0.5 0.1 1', group=0))
        next(e for e in self.world if e.get('name') == name).append(
            _geom('site', name=b, pos='0 0 0', size=0.006, group=4))
        length = np.linalg.norm(np.asarray(obj['poses'], float)[:, :3] - anchor, axis=1)
        spatial = ET.Element('spatial', name=tendon, width='0.006', rgba='0.8 0.5 0.1 1')
        spatial.append(_geom('site', site=a))
        spatial.append(_geom('site', site=b))
        self.tendons.append(spatial)
        return tendon, spatial, anchor, length, imp

    def _cable(self, name, obj, newtons):
        tendon, _, anchor, length, _ = self._tether(name, obj)
        # constant force = affine bias with no control input: pulls handle toward the pulley
        self.actuators.append(_geom('general', name=f'{name}_tension', tendon=tendon, gainprm='0',
                                    biastype='affine', biasprm=f'{-newtons:.4f} 0 0'))
        self.report.append(f'{name}: pulley at {np.round(anchor, 2).tolist()} (inferred by physics.grip_held), '
                           f'tension {newtons:.0f} N per handle; line length {length.min():.2f}-{length.max():.2f} m')

    def _strap(self, name, obj):
        _, spatial, anchor, length, _ = self._tether(name, obj)
        spatial.set('limited', 'true')
        spatial.set('range', f'0 {length.max():.5f}')     # unilateral: a strap pulls, never pushes
        spatial.set('solreflimit', '0.01 1')
        self.report.append(f'{name}: initial anchor uses RING_ANCHOR_RISE_M before rig fitting, initial strap length '
                           f'{length.max():.3f} m = longest in the source; source distance varies '
                           f'{np.ptp(length)*100:.1f} cm (shorter frames are slack)')

    # ---- assembly
    def merge(self, xml: str) -> str:
        """Inject into a humanoid MJCF whose bodies are named pelvis..left_wrist..; replaces its floor height."""
        root = ET.fromstring(xml)
        world = root.find('worldbody')
        floor = next((g for g in world.findall('geom') if g.get('name') == 'floor'), None)
        if self.floor_y is None:
            if floor is not None:
                world.remove(floor)
        elif floor is not None:
            floor.set('pos', f'0 {self.floor_y:.6f} 0')
        else:
            world.insert(0, _geom('geom', name='floor', type='plane', size='3 3 0.1', pos=f'0 {self.floor_y:.6f} 0',
                                  zaxis='0 1 0', contype=1, conaffinity=0, friction=FRICTION,
                                  rgba='0.75 0.75 0.75 1'))
        bodies = {b.get('name'): b for b in root.iter('body')}
        for body, sites in self.sites.items():
            if body not in bodies:
                raise ValueError(f'humanoid has no body {body!r}')
            bodies[body].extend(sites)
        world.extend(self.world)
        excludes = [_geom('exclude', body1=a, body2=b) for a, b in self.excludes if b in bodies]
        if excludes:
            node = root.find('contact')
            (node if node is not None else ET.SubElement(root, 'contact')).extend(excludes)
        for tag, items in (('tendon', self.tendons), ('actuator', self.actuators), ('equality', self.equality)):
            if items:
                node = root.find(tag)
                (node if node is not None else ET.SubElement(root, tag)).extend(items)
        return ET.tostring(root, encoding='unicode')

    def place(self, model, data) -> None:
        """Seat every implement on its (first) hand for the humanoid pose already in ``data.qpos``."""
        import mujoco
        mujoco.mj_kinematics(model, data)
        for imp in self.implements:
            a, _, _, point = imp['grips'][0]
            s = model.site(a).id
            R = data.site_xmat[s].reshape(3, 3).copy()
            p = data.site_xpos[s].copy()
            if len(imp['grips']) > 1:   # two hands: aim the implement along the hand-to-hand line
                a2, _, _, point2 = imp['grips'][1]
                if a2.endswith('wrist') and np.linalg.norm(point2 - point) > 1e-3:
                    want = data.site_xpos[model.site(a2).id] - p
                    axis = R @ (point2 - point)
                    u, v = axis / np.linalg.norm(axis), want / np.linalg.norm(want)
                    c = np.cross(u, v)
                    K = np.array([[0, -c[2], c[1]], [c[2], 0, -c[0]], [-c[1], c[0], 0]])
                    R = (np.eye(3) + K + K @ K / max(1 + u @ v, 1e-6)) @ R
                    mid = (data.site_xpos[model.site(a2).id] + p) / 2
                    p, point = mid, (point + point2) / 2
            q = int(model.joint(imp['name']).qposadr[0])
            data.qpos[q:q + 3] = p - R @ point
            data.qpos[q + 3:q + 7] = mquat(R)


def build_scene(spec, **kw) -> Scene:
    kw.setdefault('load_kg', spec.get('load_kg'))
    kw.setdefault('bar_kg', spec.get('bar_kg') or DEFAULT_BAR_KG)
    return Scene(spec, **kw)


HANG_CLEARANCE_M = .20  # between the floor and the feet of this body hanging straight-armed with straight legs
ANKLE_HEIGHT_M = .09
BIKE_CLEARANCE_M = .20  # and under a rider: clear of the pedals at the bottom of their circle


def hanging_floor(joints, names) -> float:
    """The floor of a bar this body can hang from at full reach: its own segment lengths below the grips, so the
    station never depends on how the legs happened to be held in the source."""
    at = lambda name: joints[:, names.index(name)]
    length = lambda a, b: float(np.median(np.linalg.norm(at(a) - at(b), axis=1)))
    side = lambda a, b: (length('left_' + a, 'left_' + b) + length('right_' + a, 'right_' + b)) / 2
    reach = (ANKLE_HEIGHT_M + side('ankle', 'knee') + side('knee', 'hip') + side('hip', 'shoulder')
             + side('shoulder', 'elbow') + side('elbow', 'wrist') + .6 * side('wrist', 'hand'))
    grip = np.median([.4 * at(s + '_wrist')[:, 1] + .6 * at(s + '_hand')[:, 1] for s in ('left', 'right')])
    return float(grip) - reach - HANG_CLEARANCE_M


def room_fixtures(equipment, joints, names, floor):
    """Supports the room provides for this equipment, placed later from the body that uses them (``simulate.fixtures``).
    A body hanging from a bar stands on nothing: its floor lies under everything it reaches."""
    fixed = []
    if 'PULLUP_BAR' in equipment:
        fixed.append(dict(kind='BAR', contacts=dict(left_hand=[], right_hand=[]), parts=[], poses=[]))
        floor = hanging_floor(joints, names)
    if 'ANKLE_ANCHOR' in equipment:
        fixed.append(dict(kind='RESTRAINT', joints=['left_ankle', 'right_ankle'], contacts={}, parts=[], poses=[]))
    if 'AB_WHEEL' in equipment:
        fixed.append(dict(kind='WHEEL', contacts={}, parts=[], poses=[]))
    if 'BIKE' in equipment:  # a saddle under the pelvis, a handlebar in the hands, a crank under the feet
        fixed.append(dict(kind='SEAT', contacts={}, parts=[], poses=[]))
        fixed.append(dict(kind='BAR', contacts=dict(left_hand=[], right_hand=[]), parts=[], poses=[]))
        fixed.append(dict(kind='CRANK', contacts=dict(left_foot=[], right_foot=[]), parts=[], poses=[]))
        floor = float(joints[..., 1].min()) - BIKE_CLEARANCE_M
    return fixed, floor


def is_level(normal) -> bool:
    return float(normal[1]) >= np.cos(np.radians(.5))


def _levelled(quaternion) -> np.ndarray:
    """A back pad within ``FLAT_DEG`` of level is a flat bench: the tilt is the camera's gravity error, no inclined
    bench starts that low. Turned about its own top centre."""
    turn = Rotation.from_quat(quaternion)
    normal = turn.apply([0., 1., 0.])
    tilt = np.arccos(np.clip(normal[1], -1., 1.))
    axis = np.cross(normal, [0., 1., 0.])
    if not 0 < tilt <= np.radians(FLAT_DEG):
        return np.asarray(quaternion, float)
    return (Rotation.from_rotvec(axis / np.linalg.norm(axis) * tilt) * turn).as_quat()


def spec_from_payload(payload: dict, names, joints, *, equipment, bar_position, ground_contact, stands: bool,
                      load_kg: float | None = None, bar_kg: float | None = None) -> dict:
    """The plain spec of a candidate, from its render payload: geometry is exactly what the player draws, moved back
    from the payload's centred frame into the frame of ``joints``. ``stands``: some contact is declared on the floor."""
    joints = np.asarray(joints, float)
    shift = np.asarray(payload['frames'][0]['joints'][names[0]]) - joints[0, 0]
    shift[1] = 0.0
    scene = (payload.get('equipmentConstraints') or {}).get('scene') or {}
    objects = []
    for o in scene.get('objects', ()):
        o = dict(o)
        o['poses'] = [list(np.asarray(p['translation']) - shift) + list(p['quaternionXYZW']) for p in o['poses']]
        if o['kind'] == 'BENCH' and 'spine3' in (o.get('supportJoints') or ()):
            o['poses'] = [p[:3] + list(_levelled(p[3:])) for p in o['poses']]
        if o.get('tetherAnchor') is not None:
            o['tetherAnchor'] = list(np.asarray(o['tetherAnchor']) - shift)
        objects.append(o)
    floor = float(payload['renderFloorY']) if stands or (ground_contact or payload.get('groundContactMode')) != 'none' else None
    fixed, floor = room_fixtures(equipment, joints, list(names), floor)
    objects += fixed
    # groundContactMode 'none' only tells the apps not to DRAW a floor; feet declared on it still need one.
    return dict(floor_y=floor, names=list(names),
                joints0=joints[0].tolist(), equipment=list(equipment), bar_position=bar_position, objects=objects,
                load_kg=load_kg, bar_kg=bar_kg)
