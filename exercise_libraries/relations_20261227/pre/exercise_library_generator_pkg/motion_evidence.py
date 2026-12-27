"""One physical reading for validation and comparison. Keep inventory separate from use."""
from dataclasses import dataclass
import re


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
        phase = (decision.get('physicalModel') or {}).get('phase') or {}
        hands = decision.get('contactConstraints') or {}
        profile = decision.get('profile') or {}
        requirements = (decision.get('contract') or {}).get('requirements') or {}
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
        r'\b(inside|outside|behind|in front of) (?:the |your )?(knees|hips|thighs|legs)\b', text))
