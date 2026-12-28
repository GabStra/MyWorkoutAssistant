"""Comparable physical features from execution, independent of title and audit verdict."""
from dataclasses import dataclass
import re

from .movement_keys import load_key
from .motion_evidence import Motion, cue_relations
from .structured_relations import Fact, oppositions


@dataclass(frozen=True)
class Signature:
    load: tuple
    limbs: str | None
    contacts: frozenset
    actions: tuple
    position: str
    trace_path: str | None
    pattern: frozenset
    relations: frozenset[Fact]

    @property
    def path(self):
        # A single cited path can identify an exact match. Compare it only at its phase.
        paths = {f.value for f in self.relations if f.action == 'path'}
        return self.trace_path or (next(iter(paths)) if len(paths) == 1 else None)

    def incompatible(self, other, *, compare_load=True):
        return ((compare_load and self.load != other.load) or self.load[-1] != other.load[-1]
                or {self.limbs, other.limbs} in ({'unilateral', 'alternating'}, {'unilateral', 'bilateral'})
                or any(oppositions(self.relations, other.relations))
                or (self.trace_path and other.trace_path and self.trace_path != other.trace_path)
                or bool(self.contacts and other.contacts and self.contacts.isdisjoint(other.contacts)))

    @property
    def grips(self):
        return {f for f in self.relations if f.action == 'grip'}

    def same_trace(self, other):
        """Enough positive evidence for a second opinion, never a link on its own."""
        return (self.load == other.load and bool(self.contacts) and self.contacts == other.contacts
                and self.position == other.position and self.position not in ('unknown', 'other')
                and bool(self.actions) and self.actions == other.actions
                and not {'unknown', 'other'} & set(self.actions) and self.path == other.path
                and not self.incompatible(other))

    def can_link(self, other):
        """Compatible descriptions still need evidence for material differences."""
        if self.path == other.path == 'vertical' and not self.grips.intersection(other.grips):
            return False
        if {self.limbs, other.limbs} == {'alternating', 'bilateral'}:
            return self.identifiable() and other.identifiable()
        return True

    def identifiable(self):
        # Sparse traces may veto a match, but cannot independently establish one.
        return (all((self.limbs, self.actions, self.contacts, self.path, self.pattern))
                and (self.path != 'vertical' or bool(self.grips)) and self.pattern != {'isolation'}
                and self.position not in ('other', 'unknown') and 'unknown' not in self.actions
                and 'other' not in self.actions)


def signature(row, items, trace):
    facts = (row.get('planningProfile') or {}).get('inferred') or {}
    text = ' '.join(facts.get(k) or '' for k in ('setupCue', 'executionCue')).lower().replace('-', ' ')
    motion = trace if isinstance(trace, Motion) else Motion.read(trace, {})
    surfaces = motion.contacts
    position = motion.positions[0]
    actions = motion.actions
    key = load_key(row, items)
    load = key[0]
    gear = items.get(load, {})
    worn = gear.get('type') == 'WEIGHTVEST' or any(
        items.get(k, {}).get('type') == 'WEIGHTVEST' for k in row.get('requiredAccessoryEquipmentIds') or [])
    contacts = set(surfaces) & {'rings', 'fixed_hang_bar', 'roller', 'rope', 'ankle_cuff', 'pedals',
                           'parallel_support', 'knee_anchor', 'platform', 'cable_bar'}
    if gear.get('type') in ('BARBELL', 'DUMBBELL', 'DUMBBELLS'):
        contacts.add('held')
    relations = cue_relations(facts.get('setupCue') or '', facts.get('executionCue') or '')
    if facts.get('laterality') == 'alternating':
        relations |= {Fact('body', 'unknown', 'throughout', 'timing', 'alternating', 'none', 'perform')}
    if motion.working_arm == 'one' and facts.get('laterality') == 'unilateral':
        relations |= {Fact('arm', 'unknown', 'throughout', 'participation', 'single', 'none', 'perform')}
    if 'bench' in surfaces and facts.get('bench'):
        relations |= {Fact('bench', 'unknown', 'throughout', 'inclination', facts['bench'], 'none', 'perform')}
    pattern = frozenset(facts.get('patterns') or ()) - {'other'}
    if re.search(r'\bhinge\b', text) and re.search(r'\b(?:squat|knees? and hips|hips and knees)\b', text):
        pattern = frozenset({'hip_knee_extension'})
    path = None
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
    return Signature((*key, worn), facts.get('laterality'), frozenset(contacts),
                     actions, position, path, pattern, relations)
