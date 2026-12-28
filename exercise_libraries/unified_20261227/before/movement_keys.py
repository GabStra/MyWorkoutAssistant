"""Retrieve physical neighbors for review. A high score never establishes identity."""
from collections import defaultdict
from itertools import combinations
import re

from .mechanics import PHYSICS


_SKIP = set('the and with your from into then under control while keeping keep for through to at a an of in on as'.split())


def _words(text):
    if isinstance(text, list):
        text = ' '.join(text)
    words = re.findall('[a-z]+', (text or '').lower())
    return {word.removesuffix('s') for word in words if word not in _SKIP}


def _fingerprint(row, items):
    profile = row.get('planningProfile') or {}
    facts = profile.get('inferred') or {}
    reviewed = row.get('reviewedExecution') or (profile.get('sourced') or {}).get('reviewedExecution') or {}
    states = [setup['state'] for setup in reviewed.get('setupConfiguration', [])]
    bench = {state['backrestMode'] for state in states if 'backrestMode' in state}
    laterality = reviewed.get('limbMode') or facts.get('laterality')
    equipment = row.get('requiredAccessoryEquipmentIds') or []
    supports = {cap for key in equipment for cap in items.get(key, {}).get('capabilities', [])}
    # Keep evidence channels separate so longer cues don't swamp typed attributes.
    return (
        (4, _words(facts.get('jointAction'))),
        (3, _words(facts.get('executionCue') or row.get('instructions'))),
        (2, _words(facts.get('setupCue'))),
        (3, set(facts.get('patterns') or []) - {'other'}),
        (2, set(row.get('muscleGroups') or [])),
        (1, set(row.get('secondaryMuscleGroups') or [])),
        (1, set(facts.get('planes') or [])),
        (2, {laterality} - {None}),
        (2, {v.removesuffix('d') for v in bench} or {facts.get('bench')} - {None}),
        (1, {facts.get('support')} - {None}),
        (1, supports),
    )


def resistance_owner(row, items):
    """Recover a sole wearable load filed as a support without changing its binding."""
    if row.get('equipmentId') or row.get('exerciseType') != 'BODY_WEIGHT':
        return row.get('equipmentId')
    loads = [key for key in row.get('requiredAccessoryEquipmentIds') or ()
             if PHYSICS.get(items.get(key, {}).get('type'), (None, None))[1] == 'torso_mount']
    return loads[0] if len(loads) == 1 else None


def load_key(row, items):
    owner = resistance_owner(row, items)
    tracking = row['exerciseType']
    if owner and tracking in ('WEIGHT', 'BODY_WEIGHT'):
        tracking = 'resistance'
    return owner, tracking


def neighbors(rows, items, *, limit=4):
    """Rank within physical load and tracking type, allowing different supports."""
    groups = defaultdict(dict)
    scores = {}
    for row in rows:
        key = row['id']
        groups[load_key(row, items)][key] = _fingerprint(row, items)
        scores[key] = []
    for group in groups.values():
        for left, right in combinations(group, 2):
            # Weighted Dice overlap. Unknown fields contribute no evidence either way.
            score = sum(weight * 2 * len(a & b) / (len(a) + len(b))
                        for (weight, a), (_, b) in zip(group[left], group[right]) if a and b)
            if score:
                scores[left].append((-score, right))
                scores[right].append((-score, left))
    return {key: [peer for _, peer in sorted(matches)[:max(0, limit)]]
            for key, matches in scores.items()}


def physical_setup(row, items):
    owner, tracking = load_key(row, items)
    supports = tuple(sorted(k for k in row.get('requiredAccessoryEquipmentIds') or () if k != owner))
    return owner, tracking, supports


def physical_identity(row, items, motion):
    """Index the physical task independently of naming, storage slot and rep start."""
    owner, tracking, supports = physical_setup(row, items)
    # A cycle alone cannot identify a timed prescription (intensity and intervals matter).
    if tracking in ('COUNTUP', 'COUNTDOWN') or not motion or not motion.actions:
        return None
    if {'unknown', 'other'} & set(motion.positions + motion.actions):
        return None
    # Keep directed transitions. Only a closed cycle can start at another phase.
    path = tuple((start, action if start == end else 'transition', end)
                 for start, action, end in zip(motion.positions[:-1], motion.actions, motion.positions[1:], strict=True))
    if motion.positions[0] == motion.positions[-1]:
        path = min(path[i:] + path[:i] for i in range(len(path)))
    # Inferred interfaces are checked in confirmation, never added to the inventory.
    return owner, tracking, supports, path


def physical_pairs(rows, items, motions):
    """Identity collisions are proposals. Never merge from a coarse trace alone."""
    groups = defaultdict(list)
    for row in rows:
        key = row['id']
        identity = physical_identity(row, items, motions.get(key))
        if identity:
            for peer in groups[identity]:
                yield tuple(sorted((peer, key)))
            groups[identity].append(key)
