"""Comparable physical features from execution, independent of title and audit verdict."""
from dataclasses import dataclass
import re

from .movement_keys import load_key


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

    def incompatible(self, other):
        return (self.load != other.load or self.modifiers != other.modifiers
                or any(a and b and a != b for a, b in ((self.limbs, other.limbs),
                        (self.path, other.path), (self.grip, other.grip)))
                or (self.path == other.path == 'vertical' and not (self.grip and other.grip))
                or bool(self.contacts and other.contacts and self.contacts.isdisjoint(other.contacts)))

    def identifiable(self):
        # Sparse traces may veto a match, but cannot independently establish one.
        return (all((self.limbs, self.actions, self.contacts, self.path, self.pattern))
                and (self.path != 'vertical' or self.grip) and self.pattern != {'isolation'}
                and self.position not in ('other', 'unknown') and 'unknown' not in self.actions
                and 'other' not in self.actions)


def signature(row, items, trace):
    facts = (row.get('planningProfile') or {}).get('inferred') or {}
    text = ' '.join(facts.get(k) or '' for k in ('setupCue', 'executionCue')).lower().replace('-', ' ')
    surfaces = set(trace.get('contacts', []))
    steps = trace.get('phases', [])
    position = trace.get('position', 'unknown')
    actions = tuple(s['action'] for s in steps)
    load = row.get('equipmentId')
    gear = items.get(load, {})
    worn = gear.get('type') == 'WEIGHTVEST' or any(
        items.get(k, {}).get('type') == 'WEIGHTVEST' for k in row.get('requiredAccessoryEquipmentIds') or [])
    contacts = surfaces & {'rings', 'fixed_hang_bar', 'roller', 'rope', 'ankle_cuff', 'pedals',
                           'parallel_support', 'knee_anchor', 'platform', 'cable_bar'}
    if gear.get('type') in ('BARBELL', 'DUMBBELL', 'DUMBBELLS'):
        contacts.add('held')
    grip = next((role for role, pattern in (
        ('supinated', r'underhand|supinated|palms (?:up|facing (?:you\b|inward toward))'),
        ('pronated', r'overhand|pronated|palms (?:down|facing away)'),
        ('neutral', r'neutral grip|palms facing (?:each other|inward)')) if re.search(pattern, text)), None)
    modifiers = frozenset(k for k, pattern in (
        ('elevated', r'(?:feet|heels|foot) (?:elevated|on (?:a |the |an )?(?:adjustable )?(?:bench|box))'),
        ('seated', r'\bseated\b|\bsit on\b'),
        ('pause', r'\b(?:pause|hold) for \d'), ('partial', r'\b(?:partial|halfway|half range)\b'),
        ('wide', r'\bwide grip\b|grip wide'), ('narrow', r'\b(?:close|narrow) grip\b'),
        ('single', r'\b(?:one|single) (?:foot|leg|arm|hand)\b')) if re.search(pattern, text))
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
    if (any(s.get('position') == 'split' for s in (trace, *steps))
            and re.search(r'\bstep(?:ping)? back(?:ward)?\b', text)):
        position, path = 'split', 'backward'
        contacts.add('foot_floor')
        if actions == ('lower', 'raise'):
            actions = ('lower', 'extend')
    return Signature((*load_key(row), worn), facts.get('laterality'), frozenset(contacts),
                     actions, position, path, grip, modifiers, pattern)
