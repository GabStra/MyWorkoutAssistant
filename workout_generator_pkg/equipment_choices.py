"""Conservative equipment screening. Alternatives are proposals, never aliases."""
import re
from collections import Counter

from .exercise_naming import alias_matches, name_key
from .profile_selection import hints, signals

# Recognise implements, not specific exercises. Generic gear needs a descriptive name.
IMPLEMENTS = {
    'resistance band': r'\b(?:bands?|banded|elastic[oi])\b',
    'cable': r'\b(?:cables?|pulley|cav[io]|plateloadedcable)\b',
    'rings': r'\b(?:rings?|anelli)\b',
    'dumbbell': r'\b(?:dbs?|dumbbells?|manubr[io])\b',
    'barbell': r'\b(?:barbell|bilanciere)\b',
    'kettlebell': r'\b(?:kb|kettlebells?)\b',
    'bench': r'\b(?:bench|panca)\b',
    'weight vest': r'\b(?:weight(?:ed)? vest|weightvest)\b',
    'smith machine': r'\bsmith\b',
    'suspension trainer': r'\b(?:trx|suspension trainer)\b',
    'landmine': r'\blandmine\b',
    'ab wheel': r'\bab wheel\b',
    'squat rack': r'\b(?:squat rack|power rack)\b',
    'medicine ball': r'\b(?:med(?:icine)? ball|palla medica)\b',
    'stability ball': r'\b(?:swiss ball|stability ball|fitball)\b',
}


def implements(text):
    text = text.casefold().replace('-', ' ').replace('_', ' ')
    return {key for key, pattern in IMPLEMENTS.items() if re.search(pattern, text)}


def lookup(name, definitions, equipment):
    exact = [d for d in definitions if d['name'].casefold() == name.casefold()]
    return exact or alias_matches(name, definitions, equipment)


def movement(name):
    words = name_key(name)
    for pattern in IMPLEMENTS.values():
        words = re.sub(pattern, ' ', words)
    return set(words.split()) - {'resistance', 'dual', 'pair', 'with', 'on', 'using', 'weighted'}


def muscles(d, role):
    legacy = 'muscleGroups' if role == 'primary' else 'secondaryMuscleGroups'
    return set((d.get('trainingMuscles') or {}).get(role, d.get(legacy) or []))


def unilateral(name):
    return bool(re.search(r'\b(?:(?:single|one) (?:arm|leg)|unilateral)\b', name_key(name)))


def requested_load(text, gear):
    match = re.search(r'(?:(2)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)\s*(?:[-–]\s*(\d+(?:[.,]\d+)?)\s*)?'
                      r'(kg|lbs?)\b(\s*(?:per hand|each hand|/hand))?', text, re.I)
    if not match:
        return None
    scale = 0.45359237 if match[4].lower().startswith('lb') else 1
    if gear.get('type') == 'DUMBBELLS' and (match[1] or match[5]):
        scale *= 2
    return tuple(round(float(value.replace(',', '.')) * scale, 4)
                 for value in (match[2], match[3] or match[2]))


class EquipmentReview(ValueError):
    def __init__(self, issue):
        self.issue = issue
        super().__init__(issue['question'])


class Inventory:
    def __init__(self, equipment, unavailable=(), history=None):
        self.history = history
        self.original = list(equipment['exerciseDefinitions'])
        exclusions = {name.strip().casefold() for name in unavailable if name.strip()}
        self.exclusions = exclusions
        resources = [x for field in ('equipments', 'accessoryEquipments') for x in equipment.get(field, [])]
        self.resources = {x['id']: x for x in resources}
        self.blocked = {x['id'] for x in resources
                        if x['name'].casefold() in exclusions or x['id'].casefold() in exclusions
                        or self.kinds_for(x['id']) & exclusions}
        for field in ('equipments', 'accessoryEquipments'):
            if field in equipment:
                equipment[field][:] = [x for x in equipment[field] if x['id'] not in self.blocked]
        self.available = set(self.resources) - self.blocked
        self.kinds = {k for uid in self.available for k in self.kinds_for(uid)}
        self.definitions = equipment['exerciseDefinitions']
        self.definitions[:] = [d for d in self.original if not self.missing(d)]
        self.loads = {}

    def kinds_for(self, uid):
        resource = self.resources[uid]
        return implements(resource['name'] + ' ' + (resource.get('type') or ''))

    def missing_implements(self, name):
        explicit = {item for item in self.exclusions
                    if re.search(r'(?<!\w)' + re.escape(item) + r'(?!\w)', name.casefold())}
        return (implements(name) - self.kinds) | explicit

    def missing(self, definition):
        ids = set(definition.get('requiredAccessoryEquipmentIds') or [])
        if definition.get('equipmentId'):
            ids.add(definition['equipmentId'])
        absent = {self.resources.get(i, {}).get('name', 'unlisted equipment') for i in ids - self.available}
        if definition.get('exerciseType') == 'WEIGHT' and not definition.get('equipmentId'):
            absent.add('unassigned load equipment')
        return absent | self.missing_implements(definition['name'])

    def weights(self, definition):
        from .domain_ops import get_selectable_weights_for_exercise
        uid = definition.get('equipmentId')
        if not uid or uid not in self.available:
            return []
        key = uid, definition['exerciseType']
        if key not in self.loads:
            self.loads[key] = sorted(get_selectable_weights_for_exercise(key[1], self.resources[uid]))
        return self.loads[key]

    def alternatives(self, name, source, timed):
        from .profile_selection import related_action
        src = source or {}
        target = movement(name)
        primary = muscles(src, 'primary')
        secondary = muscles(src, 'secondary')
        ranked = []
        counts = Counter(d['name'].casefold() for d in self.definitions)
        for d in self.definitions:
            if counts[d['name'].casefold()] != 1 or d.get('id') == src.get('id'):
                continue
            if d.get('exerciseType') not in (('COUNTDOWN',) if timed else ('WEIGHT', 'BODY_WEIGHT')):
                continue
            if d['exerciseType'] == 'WEIGHT' and not d.get('equipmentId'):
                continue
            other = movement(d['name'])
            same = bool(target and target == other)
            related = bool(src and related_action(src, d))
            if not (same or related):
                continue
            if primary and muscles(d, 'primary') and not primary & muscles(d, 'primary'):
                continue
            if unilateral(name) != unilateral(d['name']):
                continue
            weights = self.weights(d)
            if d['exerciseType'] == 'WEIGHT' and not weights:
                continue
            uid = d.get('equipmentId')
            sessions = (self.history.sessions.get(d['id'], []) if self.history is not None else [])
            loads = [p['record']['loadKg'] for group in sessions for p in group['performances']
                     if p.get('equipmentId') == uid and p['record'].get('loadKg') is not None
                     and set(p.get('requiredAccessoryEquipmentIds') or []) == set(d.get('requiredAccessoryEquipmentIds') or [])]
            runway = bool(weights and loads and max(weights) > max(loads))
            loss = secondary - muscles(d, 'secondary')
            rank = (not same, not related, len(primary - muscles(d, 'primary')), len(loss),
                    bool(hints(src).get('support') and hints(src).get('support') != hints(d).get('support')),
                    len(signals(d) - signals(src)), not runway, not bool(loads), d['name'])
            gear = [self.resources[i]['name'] for i in [uid, *(d.get('requiredAccessoryEquipmentIds') or [])] if i]
            ranked.append((rank, dict(name=d['name'], definition_id=d['id'], equipment=gear,
                match='same movement wording' if same else 'related movement and primary muscles',
                support=hints(d).get('support'), secondary_loss=sorted(loss),
                load_headroom='observed' if runway else 'not established')))
        result = {}
        for _, row in sorted(ranked, key=lambda pair: pair[0]):
            result.setdefault((name_key(row['name']), tuple(row['equipment'])), row)
        return list(result.values())

    def check(self, name, target=None, *, timed=False, cue='', approved=None):
        target = target or name
        equipment = self.resources.values()
        hits = lookup(target, self.definitions, equipment)
        original = lookup(name, self.original, equipment)
        src = original[0] if len(original) == 1 else None
        d = hits[0] if len(hits) == 1 else None
        if approved:
            if not d or approved != d['id'] or self.missing(d):
                raise ValueError('The selected substitution is no longer available. Review the current catalog.')
            return
        missing = self.missing_implements(name) | self.missing_implements(target)
        for item in (original + lookup(target, self.original, equipment)):
            if not hits or item == src:
                missing |= self.missing(item)
        reason = None
        candidates = []
        if missing:
            reason = 'Unavailable or unverified: ' + ', '.join(sorted({item.casefold() for item in missing}))
        elif d and implements(name) - implements(d['name']) - {
                kind for uid in [d.get('equipmentId'), *(d.get('requiredAccessoryEquipmentIds') or [])]
                if uid in self.available for kind in self.kinds_for(uid)}:
            reason = 'The mapping changes the prescribed equipment'
        elif d and d.get('exerciseType') == 'WEIGHT' and not self.weights(d):
            reason = 'No selectable loads verified for this equipment'
        elif d and cue:
            bounds = requested_load(cue, self.resources.get(d.get('equipmentId'), {}))
            if bounds:
                options = self.weights(d)
                if not any(bounds[0] - .001 <= value <= bounds[1] + .001 for value in options):
                    reason = f'No verified selectable load in {bounds[0]:g}–{bounds[1]:g} kg (total)'
                    if options:
                        closest = min(options, key=lambda value: abs(value - bounds[0]))
                        reason += f'; nearest {closest:g} kg'
                        candidates.append(dict(name=d['name'], definition_id=d['id'],
                                               equipment=[self.resources[d['equipmentId']]['name']],
                                               match='keep movement, calibrate load instead'))
        if not reason:
            return
        candidates.extend(self.alternatives(name, src or d, timed))
        question = f'{name}: {reason}. '
        if candidates:
            question += ('Which option do you want for all occurrences? Choose a number or stop to correct the inventory. '
                         'Keep sets, reps, effort and rest. Recalibrate resistance; do not transfer the old load.')
        else:
            question += 'No compatible option found. Stop and correct the inventory.'
        raise EquipmentReview(dict(source=name, reason=reason, question=question, candidates=candidates,
            options=[f"Use {c['name']} and recalibrate" for c in candidates] + ['Stop and correct equipment']))
