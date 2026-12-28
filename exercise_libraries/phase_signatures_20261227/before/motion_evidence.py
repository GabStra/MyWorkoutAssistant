"""One physical reading for validation and comparison. Keep inventory separate from use."""
from dataclasses import dataclass
import re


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


def cue_relations(setup, execution):
    """Compare explicit values for the same role and phase. Omit ambiguous values."""
    values = {}

    def add(role, value):
        values.setdefault(role, set()).add(value)

    for phase, text in (('start', setup), ('move', execution)):
        for clause in re.split(r'[.;,]|\b(?:then|before|after)\b', text.casefold().replace('-', ' ')):
            clause = re.split(r'\b(?:avoid|without|never|not|instead of|rather than)\b', clause)[0]
            for site, relation in spatial_relations(clause):
                axis = 'depth' if relation in ('behind', 'in front of') else 'width'
                add((phase, site.rstrip('s'), axis), relation)
            if phase == 'start':
                for part, state in re.findall(
                        r'\b(arm|elbow|leg|knee)s? (?:are |kept |fully )?(straight|extended|bent|flexed)\b', clause):
                    add((phase, 'elbow' if part in ('arm', 'elbow') else 'knee'),
                        'straight' if state in ('straight', 'extended') else 'bent')
                for part, surface in re.findall(
                        r'\b(hands?|palms?|forearms?|feet|heels?|(?:upper )?back) '
                        r'(?:(?:resting|flat|planted|supported) )?(?:on|against) (?:a |the )?(bench|floor|ground|box)\b', clause):
                    part = re.sub(r'^palm', 'hand', part.rstrip('s'))
                    add((phase, part, 'support'), 'floor' if surface == 'ground' else surface)
            else:
                travel = re.search(
                    r'\b(?:lift|raise|sweep|bring|move)\w* (?:both |the |your |a )*'
                    r'(?:arms?|hands?|dumbbells?|weights?|handles?)\b(.*)', clause)
                if not travel:
                    continue
                path = re.split(r'\b(?:while|with|keeping|as)\b', travel[1])[0]
                if re.search(r'\b(?:forward(?:s)?|in front of (?:you|the body|your body)|straight ahead)\b', path):
                    add(('move', 'arm', 'plane'), 'forward')
                if re.search(r'\b(?:laterally|sideways|out (?:to|toward) (?:the |your )?(?:sides?|shoulder height))\b', path):
                    add(('move', 'arm', 'plane'), 'lateral')
    return frozenset((role, next(iter(v))) for role, v in values.items() if len(v) == 1)
