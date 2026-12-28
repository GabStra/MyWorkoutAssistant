"""Reconcile reviewed definitions without rewriting historical identities."""
from copy import deepcopy
import re

from workout_generator_pkg.library_profiles import binding, validate_profile

from . import generator as g
from .discovery import configuration, selection_key
from .physical_requirements import issues


def _index(library):
    if (library.get('schemaVersion') != 2 or not library.get('exerciseDefinitions')
            or library.get('reviewStatus', 'COMPLETE') != 'COMPLETE'):
        raise ValueError('Expected a reviewed, nonempty schema-v2 exercise library')
    rows = library['exerciseDefinitions']
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError('Expected an array of exercise definitions')
    ids = {row.get('id') for row in rows}
    if len(ids) != len(rows) or not all(isinstance(key, str) and key for key in ids):
        raise ValueError('Missing or duplicate exercise IDs in reviewed input')
    gear = g._all_equipment_items(library)
    if len(gear) != sum(len(library.get(k, [])) for k in ('equipments', 'accessoryEquipments')):
        raise ValueError('Missing or duplicate equipment IDs')
    return gear


def _differences(old, new):
    changes = {}
    for key in ('exerciseType', 'requiredAccessoryEquipmentIds', 'bodyWeightPercentage',
                'exerciseCategory', 'muscleGroups', 'secondaryMuscleGroups'):
        if key not in new:
            continue
        a, b = old.get(key), new[key]
        if isinstance(a, list) and isinstance(b, list):
            a, b = sorted(a), sorted(b)
        if a != b:
            changes[key] = dict(retained=a, proposed=b)
    return changes


class Update:
    """A base is authoritative for history. Suggestions may only add new setups."""

    def __init__(self, base, equipment, aliases=None):
        self.base = base
        self.equipment = equipment
        self.items = g._all_equipment_items(equipment)
        if len(self.items) != sum(len(equipment.get(k, [])) for k in ('equipments', 'accessoryEquipments')):
            raise ValueError('Missing or duplicate current equipment IDs')
        self.retained = []
        self.by_label = {}
        self.by_setup = {}
        self.by_id = {}
        self.proposed = set()
        self.report = dict(retained=[], unavailable=[], needsReview=[], matched=[], added=[])
        old_items = _index(base)
        for row in base['exerciseDefinitions']:
            reasons = self._problems(row, old_items, retained=True)
            if reasons:
                self.report['unavailable'].append(dict(id=row['id'], name=row['name'], reasons=reasons))
                continue
            self._remember(row)
            self.retained.append(row)
            self.report['retained'].append(row['id'])
        g._validate_final_definition_semantics(self.retained, equipment)
        if aliases is not None:
            if (not isinstance(aliases, dict) or not all(isinstance(v, str) for v in aliases.values())
                    or len(set(aliases.values())) != len(aliases)):
                raise ValueError('Expected one-to-one aliases from base names to reviewed names')
            names = {r['name']: r for r in base['exerciseDefinitions']}
            for name, alias in aliases.items():
                if name not in names or not isinstance(alias, str) or not alias.strip():
                    raise ValueError(f'Invalid movement alias for {name}')
                row = names[name]
                if row['id'] in self.by_id:
                    self._bind(self._key(dict(row, name=alias)), row)

    def _key(self, row):
        label, primary, _ = configuration(row, self.items)
        label = re.sub(r'\bone (arm|leg)\b', r'single \1', label)
        # The primary ID already fixes the implement. Its position in the
        # label varies (e.g. Seated Dumbbell Press vs Dumbbell Seated Press).
        implement = {'DUMBBELL': 'dumbbell', 'DUMBBELLS': 'dumbbell',
                     'BARBELL': 'barbell', 'PLATELOADEDCABLE': 'cable'}.get(
                         self.items.get(primary, {}).get('type'))
        words = label.split()
        if implement in words and len(words) > 1:
            words.remove(implement)
        return ' '.join(words), primary

    def _bind(self, key, row):
        previous = self.by_label.setdefault(key, row)
        if previous['id'] != row['id']:
            raise ValueError(f"Ambiguous movement identity for {row['name']}")

    def _remember(self, row):
        if row['id'] in self.by_id:
            raise ValueError(f"Conflicting exercise ID for {row['name']}")
        self._bind(self._key(row), row)
        self.by_id[row['id']] = row
        self.by_setup.setdefault(selection_key(row, self.items), row)

    def _problems(self, row, source_items, *, retained=False):
        errors = g._structured_definition_errors(row, self.equipment)
        for error in errors:
            if error['code'] not in {'UNKNOWN_PRIMARY_EQUIPMENT', 'UNKNOWN_ACCESSORY_EQUIPMENT'}:
                raise ValueError(f"{row.get('name')}: {error['message']}")
        reasons = [error['message'] for error in errors]
        if reasons:
            return reasons
        supports = row['requiredAccessoryEquipmentIds']
        if len(set(supports)) != len(supports) or row.get('equipmentId') in supports:
            raise ValueError(f"{row['name']}: conflicting equipment references")
        for key in g._linked_equipment_ids(row):
            if key not in source_items:
                raise ValueError(f"{row['name']}: unknown source equipment {key}")
            prior, current = source_items[key], self.items[key]
            if prior.get('type') != current.get('type'):
                reasons.append(f'Equipment type changed for {key}')
            lost = set(prior.get('capabilities', [])) - g._capabilities_for_equipment_ids(self.equipment, {key})
            if lost:
                message = f'Previously declared capabilities missing on {key}: {sorted(lost)}'
                if retained:
                    self.report['needsReview'].append(dict(name=row['name'], retainedId=row['id'],
                        reasons=[message]))
                else:
                    reasons.append(message)
        if not reasons:
            g._validate_primary_equipment_compatibility(row, self.equipment)
        return reasons + issues(row, self.equipment)

    def novel(self, row):
        prior = self.by_label.get(self._key(row)) or self.by_setup.get(selection_key(row, self.items))
        if prior:
            changes = _differences(prior, row)
            receipt = dict(name=row['name'], retainedId=prior['id'], retainedName=prior['name'], changes=changes)
            if row.get('id'):
                receipt['proposedId'] = row['id']
            if 'exerciseType' in changes or 'requiredAccessoryEquipmentIds' in changes:
                receipt['reasons'] = ['Different tracking mode or support. Original retained.']
                self.report['needsReview'].append(receipt)
            else:
                self.report['matched'].append(receipt)
            return False
        if any(old['name'].casefold() == row['name'].casefold() for old in self.by_id.values()):
            self.report['needsReview'].append(dict(name=row['name'], equipmentId=row.get('equipmentId'),
                reasons=['Same label on different equipment. Choose a distinct name.']))
            return False
        return True

    def select(self, row):
        if not self.novel(row):
            return False
        key = self._key(row)
        if key in self.proposed:
            self.report['needsReview'].append(dict(name=row['name'], equipmentId=row.get('equipmentId'),
                reasons=['Another proposed setup has the same normalized name and implement.']))
            return False
        self.proposed.add(key)
        return True

    def merge(self, reviewed):
        source_items = _index(reviewed)
        for row in reviewed['exerciseDefinitions']:
            prior = self.by_id.get(row['id'])
            if prior is not None and self._key(prior) != self._key(row):
                raise ValueError(f"Conflicting content for exercise ID {row['id']}")
            reasons = self._problems(row, source_items)
            if reasons:
                self.report['needsReview'].append(dict(name=row['name'], id=row['id'], reasons=reasons))
            elif self.novel(row):
                self._remember(row)
                self.report['added'].append(row['name'])
        return self.publish([])

    def publish(self, additions):
        from .physical_requirements import require_supported
        require_supported(additions, self.equipment)
        result = deepcopy(self.base)
        for key in ('sourceExerciseDefinitions', 'generationFailures', 'semanticDiscards',
                    'reviewStatus', 'contentAuthorityVersion', 'deterministicValidationProgress'):
            result.pop(key, None)
        result.update(equipments=deepcopy(self.equipment['equipments']),
                      accessoryEquipments=deepcopy(self.equipment.get('accessoryEquipments', [])))
        rows = deepcopy(list(self.by_id.values())) + deepcopy(additions)
        if not rows or len({row['id'] for row in rows}) != len(rows):
            raise ValueError('Update would produce an empty library or duplicate IDs')
        g._validate_final_definition_semantics(rows, self.equipment)
        for row in rows:
            profile = row.get('planningProfile')
            if profile is not None:
                if profile.get('binding') != binding(row, self.items):
                    row.pop('planningProfile')
                    self.report.setdefault('staleProfiles', []).append(row['id'])
                else:
                    validate_profile(profile, row, self.items)
        result['exerciseDefinitions'] = rows
        if 'planningReview' in result:
            from .planning_profiles import _check_catalog
            result['planningReview']['conflicts'] = _check_catalog(
                rows, self.items, {row['id'] for row in rows} - set(self.report['retained']))
        self.report['added'].extend(row['name'] for row in additions)
        return result
