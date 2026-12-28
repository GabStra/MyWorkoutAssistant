"""Reconcile reviewed definitions without rewriting historical identities."""
from copy import deepcopy
import re

from workout_generator_pkg.library_profiles import compatible, validate_profile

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
        self.inactive = []
        previous = base.get('inactiveDefinitions', [])
        combined = base['exerciseDefinitions'] + previous
        if len({r['id'] for r in combined}) != len(combined):
            raise ValueError('Duplicate active or inactive exercise identity')
        for index, row in enumerate(combined):
            archived = index >= len(base['exerciseDefinitions'])
            if archived and not (row.get('planningProfile') or {}).get('revision'):
                raise ValueError('Inactive definition requires a reviewed revision')
            if archived and not compatible(row, self.items):
                reasons = ['Linked equipment remains unavailable']
            else:
                reasons = self._problems(row, self.items if archived else old_items)
            if reasons:
                self.report['unavailable'].append(dict(id=row['id'], name=row['name'], reasons=reasons))
                if (row.get('planningProfile') or {}).get('revision'):
                    self.inactive.append(row)
                continue
            self._remember(row)
            self.retained.append(row)
            self.report['retained'].append(row['id'])
        g._validate_final_definition_semantics(self.retained, equipment)
        if not isinstance(base.get('reviewedAliases', {}), dict) or (aliases is not None and not isinstance(aliases, dict)):
            raise ValueError('Expected one-to-one aliases from base names to reviewed names')
        self.aliases = {**base.get('reviewedAliases', {}), **(aliases or {})}
        if self.aliases:
            aliases = self.aliases
            if (not all(isinstance(v, str) for v in aliases.values())
                    or len(set(aliases.values())) != len(aliases)):
                raise ValueError('Expected one-to-one aliases from base names to reviewed names')
            names = {r['name']: r for r in combined}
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

    def _problems(self, row, source_items):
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
        if 'planningProfile' in row:
            validate_profile(row['planningProfile'], row, source_items)
        if not compatible(row, self.items, source_items):
            return ['Linked equipment changed or lacks a required capability']
        g._validate_primary_equipment_compatibility(row, self.equipment)
        return issues(row, self.equipment)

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
                validate_profile(profile, row, self.items)
        active = {r['id'] for r in rows}
        inactive = [r for r in self.inactive if r['id'] not in active]
        result.pop('inactiveDefinitions', None)
        if inactive:
            result['inactiveDefinitions'] = deepcopy(inactive)
        if self.aliases:
            result['reviewedAliases'] = {r['name']: self.aliases[r['name']] for r in rows + inactive
                                         if r['name'] in self.aliases}
        result['exerciseDefinitions'] = rows
        if 'planningReview' in result:
            from .planning_profiles import _check_catalog
            result['planningReview']['conflicts'] = _check_catalog(
                rows, self.items, {row['id'] for row in rows} - set(self.report['retained']))
        self.report['added'].extend(row['name'] for row in additions)
        return result


def reviewed_seeds(inventory, equipment, catalogue, report):
    """Reuse approved movement intent only. Definitions and cues must pass a fresh review."""
    source = Update(inventory, equipment)
    original_items = g._all_equipment_items(inventory)
    report['movementInventory'] = receipt = dict(unavailable=source.report['unavailable'],
                                                needsReview=source.report['needsReview'], targets=[])
    blocked = {r['retainedId'] for r in receipt['needsReview']}
    seeds, origins = [], {}
    for row in source.retained:
        if row['id'] in blocked:
            continue
        profile = row.get('planningProfile')
        if not profile or not all(profile.get('inferred', {}).get(k) for k in ('setupCue', 'executionCue')):
            raise ValueError(f"{row['name']}: approved movement requires reviewed instructions")
        validate_profile(profile, row, original_items)
        candidate = {k: row[k] for k in ('name', 'equipmentId', 'requiredAccessoryEquipmentIds',
                                         'exerciseType', 'exerciseCategory', 'bodyWeightPercentage')}
        if row['exerciseType'] == 'BODY_WEIGHT' and row['equipmentId']:
            candidate['resistanceMode'] = 'BODY_WEIGHT_PLUS_LOAD'
        if source.items.get(row['equipmentId'], {}).get('type') == 'PLATELOADEDCABLE':
            from .movement_contract import cable_requirements
            required = cable_requirements(row)
            template = next((x for x in catalogue if g._candidate_key(x) == g._candidate_key(row)), None)
            if template:
                for group in (g.PULLEY_POSITION_CAPABILITIES, g.CABLE_ATTACHMENT_CAPABILITIES):
                    if not required & group:
                        required.update(group.intersection(template['requiredCapabilities']))
            candidate['requiredCapabilities'] = sorted(required)
        try:
            seeds.append(g._validate_candidate(candidate, equipment))
        except g.InventoryCandidateError as error:
            receipt['needsReview'].append(dict(name=row['name'], retainedId=row['id'], reasons=[str(error)]))
            continue
        origins[g._candidate_key(candidate)] = profile['inferred']
        receipt['targets'].append(row['name'])
    seeds.extend(row for row in catalogue if source.novel(row))
    return seeds, origins


def _plan_binding(row, record):
    from .inventory_cache import _digest
    return _digest([row['planningProfile'], record])


def retained_identity(row, previous):
    key = row['id']
    identity = (previous or {}).get('physicalIdentities', {}).get(key)
    if identity and row.get('planningProfile') and previous.get('identityBindings', {}).get(key) == _plan_binding(row, identity):
        return identity


def persist_plans(library, report, previous=None):
    """Bind the plan sidecar to the final reviewed profiles, including unchanged base rows."""
    if previous and 'revisitedSetups' not in report:
        from .history import prepare
        prepare([], [], g._all_equipment_items(library), report, previous)
        report.pop('revisitedSetups')
    rows = library['exerciseDefinitions'] + library.get('inactiveDefinitions', [])
    for row in rows:
        key = row['id']
        if retained := report.get('retainedMovementPlans', {}).get(key):
            report.setdefault('movementPlans', {}).setdefault(key, retained)
    legacy = {}
    if previous and 'planBindings' not in previous:
        metadata = {}
        restore_plans(library, library, library['exerciseDefinitions'], [('base', previous)], metadata)
        report['basePlanReuse'] = metadata['planReuse']
        legacy = metadata['planReuse']['restored']
    from .inventory_cache import _digest
    from .plan_metadata import movement_plan, physical_key
    registry = report.setdefault('movementRegistry', dict(version=1, offers={}))
    if previous:
        old = previous.get('movementRegistry', {})
        if old.get('version') == 1:
            for task, count in old.get('offers', {}).items():
                registry['offers'].setdefault(task, count)
    records = registry.setdefault('records', {})
    for row in rows:
        key = row['id']
        identity = report.get('physicalIdentities', {}).get(key) or retained_identity(row, previous)
        if identity and row.get('planningProfile'):
            report.setdefault('physicalIdentities', {})[key] = identity
            report.setdefault('identityBindings', {})[key] = _plan_binding(row, identity)
        source = report if key in report.get('movementPlans', {}) else previous
        if not source or not row.get('planningProfile'):
            continue
        physical = source.get('physicalPlans', {}).get(key)
        intent = source.get('movementPlans', {}).get(key)
        if not (physical or intent):
            continue
        proof = _plan_binding(row, physical or intent)
        if source is not report:
            if key not in legacy and source.get('planBindings', {}).get(key) != proof:
                continue
            if physical:
                report.setdefault('physicalPlans', {})[key] = physical
            if intent:
                report.setdefault('movementPlans', {})[key] = intent
        report.setdefault('planBindings', {})[key] = proof
        if physical:
            intent = movement_plan(row, solved=physical)
            report.setdefault('movementPlans', {})[key] = intent
        if intent and (physical_id := physical_key(intent)):
            records[key] = _digest(physical_id)


def _restore_intent(row, record, items):
    from .plan_metadata import choices, compile_intent
    gear, dose = record['equipment'], record['prescription']
    if (record['source'] != 'proposal' or gear['primary'] != row.get('equipmentId')
            or sorted(gear['accessories']) != sorted(row['requiredAccessoryEquipmentIds'])
            or dose['tracking'] != row['exerciseType']):
        raise ValueError('Different equipment, tracking or plan source')
    intent = dict(record['movement'], contact=gear['contact'], bearing=gear['bearing'],
                  prescription=dose['intent'], **{k: v for k, v in dose.items() if k not in ('tracking', 'intent')})
    profile = row['planningProfile']
    projection = compile_intent(intent, choices(row, items, profile['derived']['muscles']['primary']))
    if any(profile['inferred'].get(k, v) != v for k, v in projection.items()):
        raise ValueError('Plan contradicts reviewed fields')
    return intent


def restore_plans(inventory, equipment, seeds, archives, report, *, intents=None):
    """Reuse only unambiguous records with matching setup, review and current capabilities."""
    from .structured_discovery import missing_evidence
    items = g._all_equipment_items(equipment)
    original_items = g._all_equipment_items(inventory)
    approved = {g._candidate_key(r) for r in seeds}
    rows = {r['id']: r for r in inventory['exerciseDefinitions'] if g._candidate_key(r) in approved}
    restored, conflicts = {}, set()
    receipts = report.setdefault('planReuse', dict(restored={}, rejected=[]))
    for label, archive in [('inventory', inventory), *archives]:
        physical = archive.get('physicalPlans', {})
        plans = archive.get('movementPlans', {})
        originals = {r['id']: r for r in archive.get('exerciseDefinitions', [])} if archive is not inventory else {}
        if not isinstance(physical, dict) or not isinstance(plans, dict):
            raise ValueError(f'Invalid movement plan sidecar in {label}')
        for identifier in sorted(rows.keys() & (physical.keys() | plans.keys())):
            row = rows[identifier]
            key = g._candidate_key(row)
            try:
                validate_profile(row['planningProfile'], row, original_items)
                record = physical[identifier] if identifier in physical else plans[identifier]
                if 'planBindings' in archive:
                    if archive['planBindings'].get(identifier) != _plan_binding(row, record):
                        raise ValueError('Stale plan or planning profile')
                elif identifier not in physical and originals.get(identifier) != row:
                    raise ValueError('Unbound conventional proposal')
                if identifier in physical:
                    candidate = record['candidate']
                    if (g._candidate_key(candidate) != key or _differences(row, candidate)
                            or record['plan']['percentage'] != row['bodyWeightPercentage']):
                        raise ValueError('Different plan identity')
                    if missing := missing_evidence(row, record, equipment):
                        raise ValueError(', '.join(missing))
                    # Old receipts also stored optional metadata in the cue dictionary.
                    value = dict(record, cues={k: record['cues'][k] for k in ('setupCue', 'executionCue', 'jointAction')})
                else:
                    value = _restore_intent(row, record, items)
                if key in conflicts or (key in restored and restored[key] != value):
                    conflicts.add(key)
                    restored.pop(key, None)
                    receipts['restored'].pop(identifier, None)
                    raise ValueError('Conflicting approved plans')
                restored[key] = deepcopy(value)
                receipts['restored'][identifier] = dict(archive=label, source='solver' if identifier in physical else 'proposal')
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                receipts['rejected'].append(dict(id=identifier, archive=label, reason=str(error)))
    if intents is not None:
        intents.update({k: v for k, v in restored.items() if 'plan' not in v})
    return {k: v for k, v in restored.items() if 'plan' in v}


def retained_plans(rows, sources, *, physical_out=None):
    """Reuse only bound plans whose source definition and reviewed instructions still match."""
    from .movement_contract import _facts
    from .inventory_cache import _digest
    from .plan_metadata import movement_plan, physical_key
    found, solved = {}, {}
    conflicts = set()
    for source in filter(None, sources):
        originals = {r['id']: r for r in source.get('exerciseDefinitions', ())}
        for row in rows:
            key = row['id']
            old = originals.get(key, row)
            if (not _facts(row) or _facts(old) != _facts(row)
                    or any(old.get(k) != v for k, v in row.items() if k != 'planningProfile')):
                continue
            physical = source.get('physicalPlans', {}).get(key)
            intent = source.get('movementPlans', {}).get(key)
            record = physical or intent
            if not record or source.get('planBindings', {}).get(key) != _plan_binding(old, record):
                continue
            if physical:
                intent = movement_plan(row, solved=physical)
            registry = source.get('movementRegistry', {})
            if registry.get('version') == 1 and 'records' in registry:
                if registry['records'].get(key) != _digest(physical_key(intent)):
                    continue
            if physical and solved.setdefault(key, physical) != physical:
                conflicts.add(key)
            if found.setdefault(key, intent) != intent:
                conflicts.add(key)
    if physical_out is not None:
        physical_out.update({k: v for k, v in solved.items() if k not in conflicts})
    return {k: plan for k, plan in found.items() if k not in conflicts}
