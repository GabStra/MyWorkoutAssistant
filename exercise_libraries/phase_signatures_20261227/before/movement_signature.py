"""Comparable physical features from execution, independent of title and audit verdict."""
from dataclasses import dataclass
import re

from .movement_keys import load_key
from .motion_evidence import Motion, cue_relations


# A missing modifier supplies no counterevidence. Only compare the same property.
_AXES = (
    {'seated', 'standing', 'kneeling'}, {'flat', 'incline', 'decline'},
    {'wide', 'narrow'}, {'partial', 'full'}, {'pause', 'continuous'},
    {'elevated', 'grounded'}, {'one_arm', 'both_arms'}, {'one_leg', 'both_legs'},
    {'alternating', 'simultaneous'},
)


@dataclass(frozen=True)
class Signature:
    load: tuple
    limbs: str | None
    contacts: frozenset
    actions: tuple
    position: str
    path: str | None
    grip: str | None
    modifiers: frozenset
    pattern: frozenset
    relations: frozenset

    def incompatible(self, other, *, compare_load=True):
        # Alternation describes timing. Both limbs can participate without moving together.
        for axis in _AXES:
            left, right = self.modifiers & axis, other.modifiers & axis
            if len(left) == len(right) == 1 and left != right:
                return True
        return ((compare_load and self.load != other.load) or self.load[-1] != other.load[-1]
                or {self.limbs, other.limbs} in ({'unilateral', 'alternating'}, {'unilateral', 'bilateral'})
                or any(site == other_site and a != b for site, a in self.relations
                       for other_site, b in other.relations)
                or any(a and b and a != b for a, b in ((self.path, other.path), (self.grip, other.grip)))
                or bool(self.contacts and other.contacts and self.contacts.isdisjoint(other.contacts)))

    def can_link(self, other):
        """Compatible descriptions still need evidence for material differences."""
        if self.path == other.path == 'vertical' and not (self.grip and other.grip):
            return False
        if {self.limbs, other.limbs} == {'alternating', 'bilateral'}:
            return self.identifiable() and other.identifiable()
        return True

    def identifiable(self):
        # Sparse traces may veto a match, but cannot independently establish one.
        return (all((self.limbs, self.actions, self.contacts, self.path, self.pattern))
                and (self.path != 'vertical' or self.grip) and self.pattern != {'isolation'}
                and self.position not in ('other', 'unknown') and 'unknown' not in self.actions
                and 'other' not in self.actions)


def signature(row, items, trace):
    facts = (row.get('planningProfile') or {}).get('inferred') or {}
    text = ' '.join(facts.get(k) or '' for k in ('setupCue', 'executionCue')).lower().replace('-', ' ')
    motion = trace if isinstance(trace, Motion) else Motion.read(trace, {})
    surfaces = motion.contacts
    position = motion.positions[0]
    actions = motion.actions
    load = row.get('equipmentId')
    gear = items.get(load, {})
    worn = gear.get('type') == 'WEIGHTVEST' or any(
        items.get(k, {}).get('type') == 'WEIGHTVEST' for k in row.get('requiredAccessoryEquipmentIds') or [])
    contacts = set(surfaces) & {'rings', 'fixed_hang_bar', 'roller', 'rope', 'ankle_cuff', 'pedals',
                           'parallel_support', 'knee_anchor', 'platform', 'cable_bar'}
    if gear.get('type') in ('BARBELL', 'DUMBBELL', 'DUMBBELLS'):
        contacts.add('held')
    grip = next((role for role, pattern in (
        ('supinated', r'underhand|supinated|palms (?:up|facing (?:you\b|inward toward))'),
        ('pronated', r'overhand|pronated|palms (?:down|facing away)'),
        ('neutral', r'neutral grip|palms facing (?:each other|inward)')) if re.search(pattern, text)), None)
    modifiers = frozenset(k for k, pattern in (
        ('elevated', r'(?:feet|heels|foot) (?:elevated|on (?:a |the |an )?(?:adjustable )?(?:bench|box))'),
        ('grounded', r'\b(?:feet|heels) (?:flat |planted )?on (?:the )?(?:floor|ground)\b'),
        ('pause', r'\b(?:pause|hold) for \d'), ('partial', r'\b(?:partial|halfway|half range)\b'),
        ('full', r'\bfull range\b'), ('continuous', r'\bwithout (?:a pause|pausing)\b'),
        ('simultaneous', r'\b(?:simultaneously|in unison|at the same time)\b'),
        ('both_arms', r'\bboth arms\b'), ('both_legs', r'\bboth legs\b'),
        ('wide', r'\bwide grip\b|grip wide'), ('narrow', r'\b(?:close|narrow) grip\b'),
        ('one_leg', r'\b(?:one|single) (?:foot|leg)\b'),
        ('one_arm', r'\b(?:one|single) (?:arm|hand)\b')) if re.search(pattern, text))
    setup = (facts.get('setupCue') or '').lower()
    modifiers |= {state for state, cue in (('seated', 'sit|seated'), ('standing', 'stand|standing'),
                                          ('kneeling', 'kneel|kneeling'))
                  if re.search(rf'\b(?:{cue})\b', setup)}
    if facts.get('laterality') == 'alternating':
        modifiers |= {'alternating'}
    if motion.working_arm == 'one' and facts.get('laterality') == 'unilateral':
        modifiers |= {'one_arm'}
    if 'bench' in surfaces and facts.get('bench'):
        modifiers |= {facts['bench']}
    pattern = frozenset(facts.get('patterns') or ()) - {'other'}
    if re.search(r'\bhinge\b', text) and re.search(r'\b(?:squat|knees? and hips|hips and knees)\b', text):
        pattern = frozenset({'hip_knee_extension'})
    path = None
    if re.search(r'behind (?:the |your )?(?:legs|thighs|body)\b', text):
        path = 'posterior'
    elif re.search(r'(?:in front of|down) (?:the |your )?thighs', text):
        path = 'anterior'
    elif re.search(r'(?:beside (?:the |your )?thighs|at (?:your |the )?sides)', text):
        path = 'lateral'
    if 'pull' in actions and contacts & {'rings', 'fixed_hang_bar'}:
        if ('row' in pattern and
                re.search(r'feet|heels|beneath|underneath|lean back|chest height', text)):
            position, path = 'inclined', 'horizontal'
            if re.search(r'\b(?:towards?|to) (?:the |your )?face\b', text):
                path = 'face'
            if actions == ('pull', 'lower'):
                actions = ('pull',)
        elif 'vertical_pull' in pattern:
            path = 'vertical'
    if ('split' in motion.positions
            and re.search(r'\bstep(?:ping)? back(?:ward)?\b', text)):
        position, path = 'split', 'backward'
        contacts.add('foot_floor')
        if actions == ('lower', 'raise'):
            actions = ('lower', 'extend')
    return Signature((*load_key(row), worn), facts.get('laterality'), frozenset(contacts),
                     actions, position, path, grip, modifiers, pattern,
                     cue_relations(facts.get('setupCue') or '', facts.get('executionCue') or ''))
