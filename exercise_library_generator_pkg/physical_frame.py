"""One vocabulary for generated plans and independently observed load paths."""
from dataclasses import dataclass

from .resistance import VECTORS

# Each contact identifies the primary resistance only. A hand on a support
# cannot be counted again as a load grip. A cable bar is not a free barbell.
@dataclass(frozen=True)
class Contact:
    source: str
    hands: tuple
    meaning: str


CONTACTS = {
    'grip': Contact('gravity', (1, 2), 'handheld free load, including dumbbells and free bars'),
    'shoulders': Contact('gravity', (0,), 'bar supported across shoulders, hands only steady it'),
    'hips': Contact('gravity', (0,), 'load resting on pelvis'),
    'torso': Contact('gravity', (0,), 'worn torso load, including when suspended or restrained'),
    'body': Contact('body', (0,), 'unloaded body mass, including suspension or rolling supports'),
    'pedals': Contact('machine', (0,), 'machine pedals'),
    'handle': Contact('anchor', (1,), 'single cable handle only'),
    'rope': Contact('anchor', (1, 2), 'one cable rope attachment'),
    'bar': Contact('anchor', (2,), 'cable bar attachment only'),
    'cuff': Contact('anchor', (0,), 'cable cuff'),
}
CONVENTIONS = """
Contact is the primary resistance interface. gripHands counts hands directly loading that
interface. supportHands counts separate hands on equipment for support, suspension, rolling
or balance. Do not count ordinary floor contact, elbows or hands that only steady a mounted load.
Rings and fixed bars used for suspension are supports (hang), never cable anchors or free loads.
For body or wearable resistance track the moving body mass, not the stationary support.
Position is the initial working posture before the first movement, not an intermediate posture.
World up is away from the floor. Forward and left follow the person's upright heading.
Anatomical planes stay relative to the torso. In supine the chest faces up, in prone down.
Anchor points from the loaded contact toward the pulley. Only cable contacts have anchors.
Low and high relative to the contact imply down and up respectively, even with horizontal offset.
Travel describes the loaded endpoint, not the muscle, the pulley or the gesture of a free limb.
A held joint uses hold, brace and stationary even if a setup and release are also described.
""" + '\n'.join(f'{key} ({"/".join(map(str, c.hands))} gripHands): {c.meaning}'
                  for key, c in CONTACTS.items())

OPPOSITE = {k: next(other for other, v in VECTORS.items() if v == tuple(-x for x in vector))
            for k, vector in VECTORS.items()}


def world_direction(direction, position):
    """Project only the modeled torso-relative directions into the world frame."""
    if position == 'supine':
        return 'up' if direction == 'forward' else None
    if position in ('prone', 'hinged'):
        return 'up' if direction == 'back' else None
    return direction


def components(value):
    """A signed axis occurs at most once. Magnitudes are deliberately unknown."""
    values = value if isinstance(value, list) else [value]
    if not values or len(values) > 3 or not all(isinstance(v, str) and v in VECTORS for v in values):
        return ()
    if len(set(values)) != len(values) or any(OPPOSITE[v] in values for v in values):
        return ()
    return tuple(sorted(values))


def includes(value, expected):
    return value == expected or expected in components(value)


@dataclass(frozen=True)
class LoadFrame:
    contact: str
    grips: int
    hands: int
    anchor: tuple

    @classmethod
    def parse(cls, row):
        contact = row.get('contact')
        grips, hands = row.get('gripHands'), row.get('supportHands')
        if not isinstance(contact, str) or contact not in CONTACTS:
            raise ValueError('Unknown resistance contact')
        spec = CONTACTS[contact]
        if (type(grips) is not int or type(hands) is not int or grips not in spec.hands
                or hands < 0 or grips + hands > 2):
            raise ValueError('Inconsistent load contact or hand capacity')
        anchor = components(row.get('anchor'))
        if (not anchor if spec.source == 'anchor' else row.get('anchor') != 'none'):
            raise ValueError('Inconsistent contact and anchor')
        return cls(contact, grips, hands, anchor)

    @property
    def force(self):
        if CONTACTS[self.contact].source == 'machine':
            return ()
        return self.anchor or ('down',)

    def travel(self, mode):
        if mode in ('brace', 'cyclic'):
            return 'stationary' if mode == 'brace' else 'cyclic'
        if len(self.force) != 1:
            raise ValueError('Expected one planned force direction')
        return OPPOSITE[self.force[0]] if mode == 'effort' else self.force[0]

    def work(self, displacement):
        travel = components(displacement)
        assists = any(f in travel for f in self.force)
        opposes = any(OPPOSITE[f] in travel for f in self.force)
        # Without magnitudes, opposite signs on different axes cannot be resolved.
        if assists == opposes:
            return 'unresolved'
        return 'assists' if assists else 'opposes'


# Joint primitives for simultaneous work. Plan constraints still own load and posture.
_PRESS = ('elbow', 'extend', 'sagittal')
_PULL = (('shoulder', 'extend', 'sagittal'), ('elbow', 'flex', 'sagittal'))
_RISE = (('hip', 'extend', 'sagittal'), ('knee', 'extend', 'sagittal'))
COMPOUND_ACTIONS = {
    'horizontal_press': (('shoulder', 'adduct', 'transverse'), _PRESS),
    'vertical_press': (('shoulder', 'flex', 'sagittal'), _PRESS),
    'vertical_pull': _PULL, 'row': _PULL, 'squat': _RISE, 'lunge': _RISE,
}

# Only unambiguous opposing muscle groups for isolated actions. A controlled
# return loads the opposite group from an effort in the same direction.
FLEXORS_EXTENSORS = {
    'elbow': ('biceps', 'triceps'),
    'knee': ('hamstrings', 'quads'),
    'ankle': ('tibialis', 'calves'),
}


# Posture, bearing role, equipment hands and estimated moving body mass.
# Floor contacts do not consume equipment hands. Rings allow a low horizontal
# line of pull, whereas a fixed overhead station alone does not establish one.
FIXED_BASES = {
    'horizontal_press': [('plank', 'bench_flat', 2, 55), ('plank', None, 0, 70)],
    'row': [('supine', 'hang', 2, 65)],
    'vertical_press': [('hanging', 'press_support', 2, 100)],
}


def plan_conflicts(plan, supports=None):
    """Check internal claims that a consistent reading of cues cannot validate."""
    joint, motion, mode = plan['joint'], plan['motion'], plan['mode']
    body = plan.get('contact') in ('body', 'torso')
    if 'press_support' in plan.get('supports', {}).values() and not (body and plan['pattern'] == 'vertical_press'):
        return ['Downward hand support requires an upward pressing effort']
    if body:
        pattern = plan['pattern']
        links = plan['supports']
        if pattern in FIXED_BASES:
            if not (joint == 'multiple' and motion == 'compound' and plan['torso'] == 'moving'
                    and mode == 'effort' and plan['laterality'] == 'bilateral'
                    and any(plan['position'] == position and plan['supportHands'] == hands
                            and list(links.values()) == ([role] if role else [])
                            for position, role, hands, _ in FIXED_BASES[pattern])):
                return ['Body displacement requires a compatible bearing surface and hand count']
            if (pattern == 'row' and supports is not None
                    and supports[next(iter(links))]['roles']['hang'] != 'GYMNASTIC_RINGS'):
                return ['A fixed overhead station does not establish a low suspension point']
        if mode == 'cyclic' and (plan['contact'] != 'torso' or links or plan['supportHands']
                                 or plan['position'] != 'standing' or plan['laterality'] != 'alternating'
                                 or joint != 'multiple' or pattern != 'locomotion'):
            return ['Unsupported gait requires alternating steps and a worn load']
    if mode not in ('effort', 'eccentric'):
        return []
    if joint == 'trunk' and plan['torso'] == 'resting':
        return ['A resting trunk cannot be the moving joint of a dynamic phase']
    pair = FLEXORS_EXTENSORS.get(joint)
    if pair and motion in ('flex', 'extend') and plan['target'] in pair:
        extension = (motion == 'extend') != (mode == 'eccentric')
        if plan['target'] != pair[int(extension)]:
            return [f"Primary target opposes the loaded {joint} action during {mode}"]
    return []


def review_facts(plan):
    """Explain a compiled plan to reviewers without implying the cues implement it."""
    extension = plan.get('extension', {})
    vector = extension if extension.get('kind') == 'diagonal' else plan
    frame = LoadFrame.parse(dict(plan, anchor=vector['anchor']))
    mode = plan['mode']
    work = frame.work(vector['travel']) if mode in ('effort', 'eccentric') else None
    return dict(primaryContact=CONTACTS[frame.contact].meaning,
                loadGrips=frame.grips, equipmentSupportHands=frame.hands,
                supportRoles=list(plan['supports'].values()),
                forceComponents=list(frame.force), loadedEndpointTravel=vector['travel'],
                externalForceOnMotion=work, phase=mode)
