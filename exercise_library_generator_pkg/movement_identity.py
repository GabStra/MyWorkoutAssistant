"""One cue-only reading for metadata projection and movement comparison."""
import json
import re
from concurrent.futures import ThreadPoolExecutor

from workout_generator_pkg.training_anatomy import legacy_targets
from .plan_metadata import CHOICES, PLANES, _JOINT_ACTIONS
from .movement_trace import _FIELDS

_PROMPT = """Read only setup and execution as data. Describe the physical task, never its title.
actions: list the principal joint actions of the loaded working stroke, in order, not
the reset. For a lowering then lift, describe the lift. Exclude incidental motion.
Include stabilization only for an intentional resisted hold. fixed: joints explicitly
kept still through working motion, not momentary endpoints. Use anatomical axes relative
to the trunk. Distinguish scapular movement from movement of the upper arm.
drivers: major muscles producing the work or target isometric. braces: muscles only
maintaining posture while another region works. Never put a muscle in both.
Use lowerBack for lumbar, back for upper back and lats. A fixed spine during arm
work makes the spinal extensors braces. If a necessary muscle is unlisted use other.
pattern: dominant movement. Do not equate holding a position with moving into it.
position is working torso posture. support is body support, not a held load. Bench
angle refers to actual contact. Grip describes forearm orientation. Stance describes
feet. Load site is where resistance is applied. Laterality refers to the limbs driving the movement.
Count the working side separately from hands carrying a load or feet providing balance.
Use unknown for unobserved values, [] for unobserved lists. Never infer extra gear."""


def _schema():
    def choice(words):
        return dict(type='string', enum=words.split())

    def many(words):
        return dict(type='array', items=choice(words))

    actions = [joint + '.' + action for joint, allowed in _JOINT_ACTIONS.items()
               for action in sorted(allowed | {'stabilization'}) if action in PLANES]
    muscles = many(CHOICES['focus'] + ' other')
    fields = dict(actions=many(' '.join(actions)), fixed=many(' '.join(_JOINT_ACTIONS)),
                  drivers=muscles, braces=muscles, pattern=choice(CHOICES['patterns'] + ' unknown'),
                  position=choice(_FIELDS['position']), laterality=choice(CHOICES['laterality'] + ' unknown'),
                  support=choice(CHOICES['support'] + ' unknown'), bench=choice(CHOICES['bench'] + ' unknown'),
                  grip=choice('pronated supinated neutral mixed unknown'),
                  stance=choice('even split single wide narrow unknown'),
                  loadSite=choice('hands shoulders front_rack overhead hips torso feet body unknown'))
    return dict(type='object', additionalProperties=False, required=list(fields), properties=fields)


SCHEMA = _schema()


def collect(rows, client, workers, cache=None, *, prompt=_PROMPT, schema=SCHEMA, title_only=False):
    from workout_generator_pkg.api_client import call_model, StructuredResponseError
    from jsonschema import Draft202012Validator

    def read(row):
        cues = (dict(name=row['name']) if title_only else
                {k: row['planningProfile']['inferred'][k] for k in ('setupCue', 'executionCue')})
        contract = schema(cues) if callable(schema) else schema
        if cache is not None:
            path = cache.draft_path([prompt, contract, cues], False)
            saved = cache.get_draft(path)
            if saved is not None:
                return row['id'], saved
        instruction, requested, retained = prompt, contract, {}
        for attempt in range(2):
            try:
                content, _, _ = call_model(client, [dict(role='system', content=instruction),
                    dict(role='user', content=json.dumps(cues))], output_schema=requested,
                    reasoning_effort=None, max_tokens=700 if not attempt else 1400)
                break
            except ValueError as exc:
                if not hasattr(exc, 'diagnostics'):
                    raise
                if attempt:
                    return row['id'], None
                # A failed schema check is not evidence. Retry only this input.
                instruction = 'Use only the enumerated values and all required fields. ' + prompt
                if isinstance(exc, StructuredResponseError):
                    raw = json.loads(exc.content)
                    if isinstance(raw, dict) and raw.keys() <= contract['properties'].keys():
                        retained = {k: v for k, v in raw.items()
                                    if Draft202012Validator(contract['properties'][k]).is_valid(v)}
                        gaps = {k: v for k, v in contract['properties'].items() if k not in retained}
                        if gaps and retained:
                            requested = dict(contract, properties=gaps, required=list(gaps))
                            instruction = 'Supply only the requested missing fields. ' + prompt
        value = json.loads(content)
        if retained:
            if value.keys() != requested['properties'].keys():
                return row['id'], None
            value.update(retained)
            if not Draft202012Validator(contract).is_valid(value):
                return row['id'], None
        if cache is not None:
            cache.put_draft(path, value)
        return row['id'], value

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return {k: v for k, v in pool.map(read, rows) if v}


_ANATOMY = dict(upper_back='back', lower_back='lowerBack', trapezius='traps', deltoids='shoulders',
                forearm='forearms', gluteal='glutes', quadriceps='quads', hamstring='hamstrings')


def project(reading, trace=None):
    """Project anatomical planes and distinct roles from working actions, never titles."""
    actions = [token.split('.') for token in dict.fromkeys(reading['actions'])]
    moving = {joint for joint, action in actions if PLANES[action] != 'static'}
    drivers = set(reading['drivers']) - {'other'}
    trace = trace or {}
    phases = trace.get('phases', ())

    def muscles(role):
        return {_ANATOMY.get(v, v) for phase in phases for v in phase[role]}

    braces = set(reading['braces']) - drivers - {'other'}
    return dict(actions=actions, fixed=sorted(set(reading['fixed']) - moving),
                planes=sorted({PLANES[a] for _, a in actions} - {'static'}),
                primary=sorted(drivers), stabilizers=sorted(braces),
                confirmedBraces=sorted(braces & (muscles('braces') - muscles('drivers'))),
                contacts=sorted(set(trace.get('contacts', ())) - {'unknown'}),
                strokes=[(p['action'], p.get('travel'), p.get('owner')) for p in phases],
                **{k: v for k, v in reading.items() if isinstance(v, str) and v != 'unknown'})


def working_identity(row, evidence):
    """A split stance alone cannot establish which leg drives the movement."""
    if evidence.get('stance') != 'split' or evidence.get('laterality') != 'bilateral':
        return evidence
    moving = {j for j, a in evidence['actions'] if a != 'stabilization'}
    if not moving or not moving <= {'hip', 'knee', 'ankle'}:
        return evidence
    cue = row['planningProfile']['inferred']['executionCue'].casefold()
    if re.search(r'\b(?:alternat\w*|switch|both|equally|avoid|never|not)\b', cue):
        return evidence
    if re.search(r'\b(?:drive|press|push) (?:through|with|off) (?:(?:the|your) )?'
                 r'(?:front|forward|lead|leading|rear|back) (?:foot|leg|heel)\b', cue):
        return dict(evidence, laterality='unilateral', observedLaterality=evidence['laterality'])
    return evidence


def role_overlap(row):
    return legacy_targets(row.get('muscleGroups')) & legacy_targets(row.get('secondaryMuscleGroups'))


def discrepancies(row, plan, evidence):
    """Nominate conflicts without treating a missing property as a contradiction."""
    primary = legacy_targets(row.get('muscleGroups'))
    overlap = role_overlap(row)
    if overlap:
        return {'roles': 'Primary and secondary share anatomical roles: ' + ', '.join(sorted(overlap))}
    if not evidence:
        return {'identity': 'No valid independent movement identity'}
    facts = row['planningProfile']['inferred']
    movement = plan.get('movement', {})
    concerns = {}
    braces = primary.intersection(evidence['stabilizers'])
    if (braces and evidence['primary'] and evidence.get('pattern') not in ('carry', 'isometric')
            and plan.get('prescription', {}).get('intent') not in ('hold', 'brace')):
        concerns['primary'] = 'Primary muscles described only as stabilizers: ' + ', '.join(sorted(braces))
    joints = {j for j, a in movement.get('actions', ()) if PLANES.get(a) != 'static'}
    fixed = joints.intersection(evidence['fixed'])
    if fixed:
        concerns['actions'] = 'Planned moving joints held fixed: ' + ', '.join(sorted(fixed))
    if (joints and evidence['planes'] and facts.get('planes') and
            set(evidence['planes']).isdisjoint(facts['planes']) and
            joints.intersection(j for j, _ in evidence['actions'])):
        concerns['planes'] = 'Observed joint motion and declared planes disagree'
    for key in ('laterality', 'bench'):
        if evidence.get(key) and facts.get(key) and evidence[key] != facts[key]:
            concerns[key] = f"{key}: observed {evidence[key]}, declared {facts[key]}"
    if evidence.get('support') == 'floor' and facts.get('support') == 'bench':
        concerns['support'] = 'Declared bench support but observed floor support'
    if movement.get('pattern') == 'hinge' and 'hip' in evidence['fixed']:
        concerns['pattern'] = 'Hip hinge declared with fixed hips'
    return concerns


def assess(row, plan, evidence):
    reasons = discrepancies(row, plan, evidence)
    return ('REVIEW' if reasons else 'PASS'), list(reasons.values())


def compatible(a, b):
    """Candidate retrieval only. A compatible description is not proof of equivalence."""
    if not a or not b:
        return False
    if any(a.get(k) and b.get(k) and a[k] != b[k] for k in ('laterality', 'bench')):
        return False
    sites = {a.get('loadSite'), b.get('loadSite')}
    suspended = all(x.get('support') == 'suspended' for x in (a, b))
    if None not in sites and len(sites) > 1 and not (suspended and sites == {'hands', 'body'}):
        return False
    left, right = ({tuple(p) for p in r['actions']} for r in (a, b))
    return bool(left & right or (a.get('pattern') not in (None, 'other', 'isolation')
                                 and a.get('pattern') == b.get('pattern')))


def _neighbors(rows, existing, items):
    from .movement_keys import physical_setup
    from .semantic_neighbors import shortlist
    pool = [*existing, *rows]
    neighbors = {}
    for key, peers in shortlist(pool).items():
        for peer in peers:
            neighbors.setdefault(key, set()).add(peer)
            neighbors.setdefault(peer, set()).add(key)
    previous = {r['id']: r for r in existing}
    for row in rows:
        key = row['id']
        for peer in sorted(neighbors.get(key, ())):
            if peer in previous and physical_setup(row, items) == physical_setup(previous[peer], items):
                yield row, previous[peer]
        previous[key] = row


def candidates(rows, existing, items, evidence):
    return ((a, b) for a, b in _neighbors(rows, existing, items)
            if compatible(evidence.get(a['id']), evidence.get(b['id'])))


def _grounded(requests, call, prompt, verdicts, workers, cache):
    from .catalogue_review import _compare, _PROOF
    if cache is None:
        return _compare(requests, call, prompt, verdicts, workers)
    paths = {k: cache.draft_path([prompt, _PROOF, verdicts, data], False) for k, data in requests}
    saved = {k: v for k, path in paths.items() if (v := cache.get_draft(path)) is not None}
    missing = _compare([(k, v) for k, v in requests if k not in saved], call, prompt, verdicts, workers)
    for k, value in missing.items():
        cache.put_draft(paths[k], value)
    return {**saved, **missing}


def compare(pairs, call, workers, cache=None):
    """Require a grounded comparison in both orders before treating a link as verified."""
    from .catalogue_review import _DIFFERENCE, _CONFIRM

    def cues(row):
        return [row['planningProfile']['inferred'][k] for k in ('setupCue', 'executionCue')]

    requests = [((a['id'], b['id']), dict(left=cues(a), right=cues(b))) for a, b in pairs]
    first = _grounded(requests, call, _DIFFERENCE, 'same different', workers, cache)
    reverse = [(key, dict(left=r['right'], right=r['left'])) for key, r in requests
               if first.get(key, {}).get('verdict') == 'same']
    second = _grounded(reverse, call, _CONFIRM, 'same different', workers, cache)
    return [dict(id=k[0], peer=k[1], first=first.get(k), second=second.get(k)) for k, _ in requests]


def same(proof):
    return all((proof.get(k) or {}).get('verdict') == 'same' for k in ('first', 'second'))


_CHECK = """Test the metadata claims on the left against the literal movement on the right.
A potential discrepancy is only a hypothesis. Require positive evidence for the conflict.
Reject a primary role if it is only incidental bracing during a different loaded action.
Intentional isometrics and stabilizing against substantial resistance can be primary.
Distinguish a fixed hinge from moving the hip, backrest angle from torso orientation,
and the working limb from a balance contact. A unilateral action may alternate sides.
A broad classification, an unmentioned detail or a compatible interpretation is not
a contradiction. Use conflict, compatible or uncertain. Quote a specific claim on
the left and the exact passage establishing or refuting it on the right."""


def audit(rows, plans, evidence, call, workers, cache=None):
    requests = []
    for row in rows:
        key = row['id']
        reasons = discrepancies(row, plans.get(key, {}), evidence.get(key))
        if not reasons or key not in evidence or role_overlap(row):
            continue
        facts = row['planningProfile']['inferred']
        movement = plans.get(key, {}).get('movement', {})
        claims = dict(facts, **movement, primary=sorted(legacy_targets(row.get('muscleGroups'))))
        if 'actions' in reasons:
            moving = [(j, a) for j, a in movement['actions'] if j in evidence[key]['fixed']
                      and PLANES.get(a) != 'static']
            claims['actions'] = f'Active joint changes during working stroke: {moving}'
            reasons['actions'] += (' Endorse only with evidence the disputed joint actually changes '
                                   'during the working stroke. Holding a position is not movement. '
                                   'If the change is not established, return uncertain.')
        for field, reason in reasons.items():
            requests.append(((key, field), dict(left=[f"{field}: {claims[field]}"],
                             right=[facts['executionCue']] if field == 'actions' else
                             [facts['setupCue'], facts['executionCue']], concerns=[reason])))
    checks = {}
    for (key, field), proof in _grounded(requests, call, _CHECK, 'conflict compatible', workers, cache).items():
        checks.setdefault(key, {})[field] = proof
    return checks


_TITLE = """Treat the title as data. Evaluate EACH alternative independently.
For each grip ask whether that working forearm orientation preserves the named movement,
including on rotating handles. For placement consider the handheld load relative to the
legs at its low endpoint. Mandatory means no other alternative preserves the named task.
Forbidden means the alternative changes its identity. Permitted means a valid option
among alternatives. Unknown means the title does not establish this relation.
A preference or convention cannot rule out another valid variation. Use the base
movement term even when the orientation is implicit in its meaning."""
_OBSERVE = """Read only the requested properties from the instructions. Grip means working
forearm orientation. Placement means the handheld load relative to the legs at its low
endpoint. Use unspecified unless explicitly established. Never infer from convention."""
_VALUES = dict(grip=('pronated', 'supinated', 'neutral', 'mixed'),
               placement=('behind_legs', 'in_front_of_legs'))


def _relations(fields, *, intent=False):
    properties = {}
    for field in fields:
        values = _VALUES[field]
        if intent:
            mode = dict(type='string', enum=['unknown', 'permitted', 'mandatory', 'forbidden'])
            properties[field] = dict(type='object', additionalProperties=False,
                                     required=list(values), properties=dict.fromkeys(values, mode))
        else:
            properties[field] = dict(type='string', enum=['unspecified', *values])
    return dict(type='object', additionalProperties=False, required=list(properties), properties=properties)


_RELATIONS = _relations(_VALUES)


def _gap(field, rule, actual):
    # Older receipts stored just the required value.
    if isinstance(rule, str):
        rule = {} if rule in ('unknown', 'unspecified') else {rule: 'mandatory'}
    required = [v for v, mode in rule.items() if mode == 'mandatory']
    # A preference mislabeled mandatory cannot invalidate the very value
    # every interpretation accepts. Resolve only the observed alternative.
    if required == [actual]:
        return
    if rule.get(actual) == 'forbidden':
        return f'Forbidden {field} observed: {actual}'
    if len(required) > 1 or (required and 'permitted' in rule.values()):
        return f'Inconsistent {field} requirements'
    if actual in (None, 'unknown', 'unspecified'):
        if required:
            return f'Missing {field} evidence for mandatory {required[0]}'
    elif required and actual != required[0]:
        return f'Mandatory {field} {required[0]}, observed {actual}'



def requirements(rows, items, report, client, workers, cache):
    from .mechanics import equipment_facts
    from .generator import _equipment_natural_aliases
    # Orientation is undefined for hands-free work. A movable bar can pass on
    # either side of the legs, even when both plans say simply "grip".
    candidates, rigid, names = [], set(), {}
    for row in rows:
        key = row['id']
        gear = equipment_facts(row, items)
        identity = report['physicalIdentities'].get(key, {})
        interface = report.get('movementPlans', {}).get(key, {}).get('equipment', {})
        if gear['coupling'] == 'rigid' and interface.get('contact') == 'grip':
            movement = report['movementPlans'][key]['movement']
            if (movement['position'] in ('standing', 'hinged') and
                    (movement['pattern'] in ('hinge', 'squat', 'lunge', 'step', 'carry')
                     or any(j in ('hip', 'knee') and a != 'stabilization'
                            for j, a in movement.get('actions', ())))):
                rigid.add(key)
        elif identity.get('position') != 'hanging' and interface.get('bearing') != 'hang':
            continue
        # Resolve the equipment prefix locally. Adding a support must not
        # change the base grip contract or require another title reading.
        name = row['name']
        if gear['coupling'] != 'rigid':
            prefixes = [alias + ' ' for item in row.get('requiredAccessoryEquipmentIds', ())
                        for alias in _equipment_natural_aliases(items[item])]
            prefix = max((x for x in prefixes if name.casefold().startswith(x)), key=len, default='')
            name = name[len(prefix):] or name
        names[key] = name
        candidates.append(row)
    # The interface determines applicability. Ask about load placement only
    # when a handheld rigid load can actually pass beside the legs.
    grouped = {}
    for key, name in names.items():
        fields = ('grip', 'placement') if key in rigid else ('grip',)
        grouped.setdefault(fields, {})[name] = dict(id=name, name=name)
    records, pending = {}, {}
    for fields, unique in grouped.items():
        titles = collect(unique.values(), client, workers, cache, prompt=_TITLE,
                         schema=_relations(fields, intent=True), title_only=True)
        for row in candidates:
            key = row['id']
            if ('placement' in fields) != (key in rigid):
                continue
            rules = titles.get(names[key])
            observed = {}
            records[key] = dict(title=names[key], required=rules, observed=observed)
            missing = []
            for field in fields:
                rule = (rules or {}).get(field, {})
                actual = report['physicalIdentities'].get(key, {}).get(field)
                if _gap(field, rule, actual):
                    missing.append(field)
                elif actual:
                    observed[field] = actual
            if missing:
                pending.setdefault(tuple(missing), []).append(row)
    for fields, group in pending.items():
        readings = collect(group, client, workers, cache, prompt=_OBSERVE, schema=_relations(fields))
        for key, reading in readings.items():
            records[key]['observed'].update({k: reading[k] for k in fields})
    return records


def requirement_gaps(record):
    if not record.get('required'):
        return ['Missing title requirements']
    observed = record.get('observed') or {}
    return [reason for field, rule in record['required'].items()
            if (reason := _gap(field, rule, observed.get(field)))]


def bind_stabilizers(rows, evidence):
    """Only concordant brace evidence can add advisory, non-training roles."""
    from .planning_profiles import _reconcile
    allowed = set(CHOICES['stabilizers'].split())
    for row in rows:
        profile = row.get('planningProfile') or {}
        if profile.get('review') != 'independent_pass':
            continue
        confirmed = set(evidence.get(row['id'], {}).get('confirmedBraces', ())) & allowed
        muscles = profile['derived']['muscles']
        confirmed.difference_update(muscles['primary'], muscles['secondary'])
        if confirmed:
            values = profile['inferred']
            values['stabilizers'] = sorted(confirmed.union(values.get('stabilizers', ())))
            _reconcile(profile)


def prepare(rows, existing, items, report, traces, client, call, workers, cache=None, previous=None):
    """Read new work and only the retained neighbors without matching evidence."""
    from .incremental import retained_identity
    pairs = list(_neighbors(rows, existing, items))
    peers = {b['id'] for _, b in pairs}
    evidence = report['physicalIdentities'] = {}
    pool = [r for r in rows if all((r.get('planningProfile') or {}).get('inferred', {}).get(k)
                                    for k in ('setupCue', 'executionCue'))]
    for row in existing:
        if row['id'] in peers:
            if saved := retained_identity(row, previous):
                evidence[row['id']] = saved
            else:
                pool.append(row)
    readings = collect(pool, client, workers, cache)
    evidence.update({k: project(v, traces.get(k)) for k, v in readings.items()})
    for row in [*rows, *existing]:
        if row['id'] in evidence:
            evidence[row['id']] = working_identity(row, evidence[row['id']])
    bind_stabilizers(rows, evidence)
    report['titleRequirements'] = requirements(rows, items, report, client, workers, cache)
    report['metadataChecks'] = audit(rows, report['movementPlans'], evidence, call, workers, cache)
    matching = [(a, b) for a, b in pairs if compatible(evidence.get(a['id']), evidence.get(b['id']))]
    report['identityChecks'] = compare(matching, call, workers, cache)


def links(report):
    """Only direct, corroborated links. Never infer transitive equivalence."""
    evidence = report.get('physicalIdentities', {})
    matches = {}
    for pair in report.get('identityChecks', ()):
        a, b = pair['id'], pair['peer']
        if same(pair) and compatible(evidence.get(a), evidence.get(b)):
            matches.setdefault(a, []).append(b)
            matches.setdefault(b, []).append(a)
    return matches


def signature(evidence):
    """Only complete working actions with matching setup can justify suppression."""
    required = ('pattern', 'position', 'laterality', 'support')
    if not evidence.get('actions') or not all(k in evidence for k in required):
        return None
    return (tuple(tuple(pair) for pair in evidence['actions']), tuple(evidence['contacts']),
            tuple(tuple(step) for step in evidence['strokes']),
            tuple(evidence.get(k) for k in (*required, 'bench', 'grip', 'stance', 'loadSite')))
