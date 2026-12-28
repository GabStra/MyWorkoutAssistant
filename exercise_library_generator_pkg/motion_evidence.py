"""One physical reading for validation and comparison. Keep inventory separate from use."""
from dataclasses import dataclass
import re

from .structured_relations import Fact, functional_role


def phase_inputs(decision):
    """Keep observed contacts, inferred phase, profile and requirements distinct."""
    return ((decision.get('physicalModel') or {}).get('phase') or {},
            decision.get('contactConstraints') or {},
            decision.get('profile') or {},
            (decision.get('contract') or {}).get('requirements') or {})


def joint_directions(text):
    """Expand one predicate shared by two joints, without joining separate phases."""
    previous = set()
    for clause in re.split(r'[.;]|\b(?:then|followed by|before|after)\b', text.casefold()):
        joints = set(re.findall(r'\b(elbow|shoulder|knee|hip|wrist)s?\b', clause))
        directions = set(re.findall(r'\b(flex|extend|extens|abduct|adduct)\w*\b', clause))
        if not joints and re.search(r'\bboth(?: joints)?\b', clause):
            joints = previous
        previous = joints
        if (joints == {'shoulder', 'elbow'} and len(directions) == 1
                and not re.search(r'\b(?:resist\w*|without|avoid\w*|prevent\w*|held|fixed|no)\b', clause)
                and (re.search(r'\b(?:elbows?|shoulders?) and (?:the )?(?:elbows?|shoulders?)\b', clause)
                     or re.search(r'\bboth(?: joints)? (?:flex|extend)', clause))):
            direction = directions.pop().replace('extens', 'extend')
            yield direction, direction


@dataclass(frozen=True)
class Motion:
    positions: tuple[str, ...]
    actions: tuple[str, ...]
    contacts: frozenset[str]
    coupling: str | None
    travel: str | None
    support: str | None
    working_arm: str | None
    available: int | None
    used: int | None
    joint_pairs: tuple[tuple[str, str], ...]

    @classmethod
    def read(cls, trace, decision, joint=''):
        phases = trace.get('phases', ())
        phase, hands, profile, requirements = phase_inputs(decision)
        claim = (decision.get('reconciliation') or {}).get('evidence', {}).get('claim') or {}
        pairs = tuple((claim.get('elbow_' + k, 'unknown'), claim.get('shoulder_' + k, 'unknown'))
                      for k in ('first', 'return')) + tuple(joint_directions(joint))
        quantities = {'single': 1, 'pair': 2, 'one': 1, 'two': 2}
        counts = {quantities[v] for v in (requirements.get('hand_loads'), profile.get('quantities'))
                  if v in quantities}
        positions = tuple(s.get('position', 'unknown') for s in (trace, *phases))
        if (set(positions) == {'prone'} and 'foot_floor' in trace.get('contacts', ())
                and phase.get('handSupport') == 'floor' and hands.get('torso') == 'free'
                and profile.get('posture') == 'rigid' and profile.get('support') == 'limbs'):
            positions = ('plank',) * len(positions)
        return cls(positions,
                   tuple(s['action'] for s in phases), frozenset(trace.get('contacts', ())),
                   phase.get('coupling'), phase.get('objectMotion'), phase.get('handSupport'),
                   hands.get('workingArm'), phase.get('objectCount'),
                   next(iter(counts)) if len(counts) == 1 else None, pairs)

    def contradicts(self, other):
        # Compare simultaneous joint directions, independent of which phase was described first.
        def explicit(motion):
            return {pair for pair in motion.joint_pairs if not {'unknown', 'hold'}.intersection(pair)}
        left, right = explicit(self), explicit(other)
        return bool(left and right and left.isdisjoint(right)
                    and any(a == b for a, _ in left for b, _ in right))

    def comparable(self, other):
        """Require affirmative evidence before crossing an inventory or tracking boundary."""
        path = (self.positions, self.actions, self.coupling, self.travel, self.support)
        if path != (other.positions, other.actions, other.coupling, other.travel, other.support):
            return False
        if not self.actions or set(self.positions + self.actions) & {'unknown', 'other'}:
            return False
        if any(v in (None, 'unknown') for v in path[2:]) or self.used is None or self.used != other.used:
            return False
        if self.working_arm != other.working_arm:
            return False
        if self.available != other.available and (self.working_arm != 'one' or self.used != 1):
            return False
        return bool((self.contacts & other.contacts) - {'foot_floor', 'unknown'})


def spatial_relations(text):
    """Preserve which side of a landmark the implement or hands occupy."""
    return frozenset((site, relation) for relation, site in re.findall(
        r'\b(inside|outside|behind|in front of) (?:the |your )?(knees?|hips?|thighs?|legs?|torso)\b', text))


_CUES = (
    ('hand', 'grip', 'supinated', r'\b(?:underhand|supinated|palms (?:up|facing (?:you|inward toward)))\b'),
    ('hand', 'grip', 'pronated', r'\b(?:overhand|pronated|palms (?:down|facing away))\b'),
    ('hand', 'grip', 'neutral', r'neutral grip|palms facing (?:each other|inward(?! toward))'),
    ('hand', 'width', 'wide', r'\bwide grip\b|grip wide'),
    ('hand', 'width', 'narrow', r'\b(?:close|narrow) grip\b'),
    ('foot', 'height', 'elevated', r'(?:feet|heels|foot) (?:elevated|on (?:a |the |an )?(?:adjustable )?(?:bench|box))'),
    ('foot', 'height', 'grounded', r'\b(?:feet|heels) (?:flat |planted )?on (?:the )?(?:floor|ground)\b'),
    ('body', 'range', 'partial', r'\b(?:partial|halfway|half range)\b'),
    ('body', 'range', 'full', r'\bfull range\b'),
    ('body', 'timing', 'simultaneous', r'\b(?:simultaneously|in unison|at the same time)\b'),
    ('arm', 'participation', 'both', r'\bboth arms\b'),
    ('leg', 'participation', 'both', r'\bboth legs\b'),
    ('leg', 'participation', 'single', r'\b(?:one|single) (?:foot|leg)\b'),
    ('arm', 'participation', 'single', r'\b(?:one|single) (?:arm|hand)\b'),
    ('load', 'path', 'posterior', r'behind (?:the |your )?(?:legs|thighs|body)\b'),
    ('load', 'path', 'anterior', r'(?:in front of|down) (?:the |your )?thighs'),
    ('load', 'path', 'lateral', r'(?:beside (?:the |your )?thighs|at (?:your |the )?sides)'),
)


_PHASE_MARKERS = (
    ('throughout', r'throughout|the entire (?:motion|movement|rep)'),
    ('return', r'return(?:ing)?|on the way back'),
    ('start', r'start|begin|initially'),
    ('finish', r'finish|end position'),
    ('top', r'at the top'), ('bottom', r'at the bottom'),
    ('ascent', r'rising|on the way up'), ('descent', r'lowering|on the way down'),
)


def cue_relations(setup, execution):
    """Keep ambiguous values out of the hard veto. Event review can check the full text."""
    values = {}

    def add(actor, action, value, landmark='none'):
        values.setdefault((actor, phase, action, landmark), set()).add(value)

    for default, text in (('start', setup), ('move', execution)):
        for clause in re.split(r'[.;,]|\b(?:then|before|after)\b', text.casefold().replace('-', ' ')):
            phase = next((name for name, cue in _PHASE_MARKERS if re.search(rf'\b(?:{cue})\b', clause)), default)
            if re.search(r'\bwithout (?:a pause|pausing)\b', clause):
                add('body', 'pause', 'continuous')
            clause = re.split(r'\b(?:avoid|without|never|not|instead of|rather than)\b', clause)[0]
            if re.search(r'\b(?:pause|hold) for \d', clause):
                add('body', 'pause', 'pause')
            for actor, action, value, pattern in _CUES:
                if re.search(pattern, clause):
                    add(actor, action, value)
            for site, relation in spatial_relations(clause):
                add('load', 'placement', 'front' if relation == 'in front of' else relation, site.rstrip('s'))
            if phase == 'start':
                for state, cue in (('seated', 'sit|seated'), ('standing', 'stand|standing'), ('kneeling', 'kneel|kneeling')):
                    if re.search(rf'\b(?:{cue})\b', clause):
                        add('body', 'posture', state)
            for part, state in re.findall(
                    r'\b(arm|elbow|leg|knee)s? (?:are |kept |fully )?(straight|extended|bent|flexed)\b', clause):
                add('elbow' if part in ('arm', 'elbow') else 'knee', 'angle',
                    'straight' if state in ('straight', 'extended') else 'bent')
            for part, surface in re.findall(
                    r'\b(hands?|palms?|forearms?|feet|heels?|(?:upper )?back) '
                    r'(?:(?:resting|flat|planted|supported) )?(?:on|against) (?:a |the )?(bench|floor|ground|box)\b', clause):
                part = re.sub(r'^palm', 'hand', part.rstrip('s'))
                add('foot' if part in ('feet', 'heel') else part, 'support', 'floor' if surface == 'ground' else surface)
            travel = re.search(
                r'\b(?:lift|raise|sweep|bring|move)\w* (?:both |the |your |a )*'
                r'(?:arms?|hands?|dumbbells?|weights?|handles?)\b(.*)', clause)
            if not travel:
                continue
            path = re.split(r'\b(?:while|with|keeping|as)\b', travel[1])[0]
            if re.search(r'\b(?:forward(?:s)?|in front of (?:you|the body|your body)|straight ahead)\b', path):
                add('arm', 'travel', 'forward')
            if re.search(r'\b(?:laterally|sideways|out (?:to|toward) (?:the |your )?(?:sides?|shoulder height))\b', path):
                add('arm', 'travel', 'lateral')
    return frozenset(functional_role(Fact(actor, 'unknown', phase, action, next(iter(v)), landmark, 'perform'))
                     for (actor, phase, action, landmark), v in values.items() if len(v) == 1)
