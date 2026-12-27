"""One physical reading for validation and comparison. Keep inventory separate from use."""
from dataclasses import dataclass
import re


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
    def read(cls, trace, decision):
        phases = trace.get('phases', ())
        phase = (decision.get('physicalModel') or {}).get('phase') or {}
        hands = decision.get('contactConstraints') or {}
        profile = decision.get('profile') or {}
        requirements = (decision.get('contract') or {}).get('requirements') or {}
        claim = (decision.get('reconciliation') or {}).get('evidence', {}).get('claim') or {}
        pairs = tuple((claim.get('elbow_' + k, 'unknown'), claim.get('shoulder_' + k, 'unknown'))
                      for k in ('first', 'return'))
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
        if self.available != other.available and self.working_arm != 'one':
            return False
        return bool((self.contacts & other.contacts) - {'foot_floor', 'unknown'})


def spatial_relations(text):
    """Preserve which side of a landmark the implement or hands occupy."""
    return frozenset((site, relation) for relation, site in re.findall(
        r'\b(inside|outside|behind|in front of) (?:the |your )?(knees|hips|thighs|legs)\b', text))
