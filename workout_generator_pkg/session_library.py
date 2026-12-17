"""MCP-local, reviewed additions. The user's input catalog is never rewritten."""
import json
import re

from .prescribed_plan import _hash, _write_json
from .exercise_naming import alias_matches, name_key
from .recipe_contracts import apply_reviewed_exercise_annotations
from .equipment_choices import Inventory, EquipmentReview


class SessionLibrary:
    def __init__(self, folder):
        self.folder = folder
        self.path = folder / 'reviewed-library.json'
        self.additions = []
        self.failures = {}
        self.pending = None
        self.inventory = None

    def bind(self, equipment, history=None):
        from .planning_tools import library_fingerprint
        path = self.folder / 'unavailable.json'
        unavailable = json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        self.inventory = Inventory(equipment, unavailable, history)
        self.equipment = equipment
        self.base = library_fingerprint(equipment)
        if self.path.is_file():
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            receipt = saved['completion']
            if receipt['base'] != self.base:
                raise ValueError('The source library or equipment changed. Start a new session.')
            additions = saved['exerciseDefinitions'][len(equipment['exerciseDefinitions']):]
            if _hash(additions) != receipt['digest']:
                raise ValueError('Reviewed library additions changed. Start a new session.')
            if any(self.inventory.missing(d) for d in additions):
                raise ValueError('Reviewed additions require unavailable equipment.')
            self.additions = additions
            equipment['exerciseDefinitions'].extend(additions)

    def complete(self, requests, client=None):
        existing = self.equipment['exerciseDefinitions']
        missing = {}
        for row in requests:
            key = name_key(row['name'])
            if not key or alias_matches(row['name'], existing, self.equipment.get('equipments', []),
                                        source=row.get('source')):
                continue
            if key in missing:
                if row.get('timed') != missing[key].get('timed'):
                    raise ValueError(f"Conflicting source definitions for {row['name']}")
                continue
            missing[key] = row
        if not missing:
            return False
        from exercise_library_generator_pkg.targeted import generate_missing_definitions
        from .llm_config import build_llm_client
        signature = _hash(missing)
        if signature in self.failures:
            raise ValueError(self.failures[signature])
        checkpoint = self.folder / 'library-review.json'
        try:
            generated = generate_missing_definitions(
                client or build_llm_client(max_retries=0), self.equipment, list(missing.values()),
                checkpoint=lambda payload: _write_json(checkpoint, payload))
        except ValueError as error:
            self.failures[signature] = str(error)
            raise
        if (len(generated) != len(missing)
                or {name_key(x['name']) for x in generated} != missing.keys()):
            raise ValueError('Reviewed definitions do not cover the exact missing exercise list')
        ids = {x['id'] for x in generated}
        if len(ids) != len(generated) or ids.intersection(x['id'] for x in existing):
            raise ValueError('Generated exercise identity collision')
        annotated = apply_reviewed_exercise_annotations({
            **self.equipment, 'exerciseDefinitions': generated})['exerciseDefinitions']
        for definition in annotated:
            missing = self.inventory.missing(definition)
            if missing:
                raise ValueError('Generated exercise requires unavailable equipment: ' + ', '.join(sorted(missing)))
        additions = self.additions + annotated
        _write_json(self.path, {'format': 'myworkoutassistant.exercise-library', 'schemaVersion': 2,
            **self.equipment, 'exerciseDefinitions': existing + annotated,
            'completion': {'base': self.base, 'digest': _hash(additions)}})
        self.additions = additions
        existing.extend(annotated)
        return True

    def complete_required(self, arguments, messages, client):
        """Only explicit names in user input can trigger new interactive definitions."""
        selection = arguments.get('updates', arguments).get('exerciseSelection') or {}
        names = selection.get('requiredNames') or []
        requests = []
        for name in names:
            pattern = re.compile(r'(?<!\w)' + re.escape(name) + r'(?!\w)', re.I)
            for message in reversed(messages):
                if message.get('role') != 'user':
                    continue
                content = message.get('content') or ''
                match = pattern.search(content)
                if match:
                    self.inventory.check(name)
                    requests.append({'name': name, 'evidence': content[max(0, match.start()-80):match.end()+80]})
                    break
        return self.complete(requests, client)

    def check_prescribed(self, extracted, options, source_hash):
        self.pending = None
        facts = extracted['facts']
        tables = facts.get('weeklyTables', {}).get('sessions', {})
        rows = [(m['name'], m['doses'][0]['timed'], m['cue'])
                for blocks in tables.values() for block in blocks for m in block['members']]
        if not tables:
            spans = extracted['source'].get('spans', {})
            rows = [(m['rawName'], False, spans.get(m.get('sourceKey'), ''))
                    for m in facts.get('exercises', []) if m.get('rawName')]
        scope = _hash([source_hash, self.base, facts, options.get('units', {}),
                       self.inventory.resources, sorted(self.inventory.blocked), sorted(self.inventory.exclusions)])
        approved = options.get('approved', {})
        if approved and options.get('approvalScope') != scope:
            raise ValueError('Source, inventory or prescription changed. Request a fresh equipment review.')
        for name, timed, cue in rows:
            if options.get('units', {}).get(name) == 'kg':
                cue = re.sub(r'(?<=\d)\s*g\b', ' kg', cue)
            try:
                self.inventory.check(name, options.get('mappings', {}).get(name), timed=timed,
                                     cue=cue, approved=approved.get(name))
            except EquipmentReview as error:
                affected = [dict(session=key, doses=m['doses'], restSeconds=b['rest'])
                            for key, blocks in tables.items() for b in blocks
                            for m in b['members'] if m['name'] == name]
                self.pending = dict(error.issue, scope=scope, affected=affected)
                raise

    def complete_prescribed(self, extracted, options, unresolved):
        if not unresolved or any(x.get('reason') != 'library_definition_missing' for x in unresolved):
            return False
        sessions = extracted['facts'].get('weeklyTables', {}).get('sessions', {})
        members = {m['name']: m for blocks in sessions.values() for block in blocks for m in block['members']}
        requests = []
        for problem in unresolved:
            name = problem['sourceRawName']
            member = members.get(name)
            requests.append({'name': problem.get('requiredDefinitionName') or options.get('mappings', {}).get(name, name),
                             'source': name, 'timed': member['doses'][0]['timed'] if member else None,
                             'evidence': member['cue'] if member else
                                 extracted['source']['spans'][problem['sourceKey']]})
        return self.complete(requests)

    def receipt(self):
        if not self.additions:
            return {}
        return {'library_file': str(self.path),
                'generated_exercises': [item['name'] for item in self.additions]}
