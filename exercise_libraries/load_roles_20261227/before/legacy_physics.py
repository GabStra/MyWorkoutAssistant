"""Partial physical reconstructions. Missing dimensions never imply equivalence."""
from collections import defaultdict
import re

from workout_generator_pkg.library_profiles import binding, validate_profile
from .physical_frame import CONTACTS, components

FIELDS = ('position', 'laterality', 'bench', 'pulley', 'travel', 'pattern', 'plane')
CONFIDENCE = ('draft', 'reviewed_inference', 'explicit', 'validated_plan')


def plan_values(plan):
    extra = plan.get('extension', {})
    anchor = components(extra.get('anchor', plan['anchor']))
    travel = components(extra.get('travel', plan['travel']))
    values = {k: plan[k] for k in ('position', 'laterality', 'plane', 'pattern')}
    if travel:
        values['travel'] = list(travel)
    if CONTACTS[plan['contact']].source == 'anchor':
        if 'up' in anchor or 'down' in anchor:
            values['pulley'] = 'high' if 'up' in anchor else 'low'
    angles = {r[6:] for r in plan['supports'].values() if r.startswith('bench_')}
    if len(angles) == 1:
        values['bench'] = angles.pop()
    return values


def _resolve(observations):
    if not observations:
        return dict(confidence='unknown', value=None, evidence=[])
    best = max(observations, key=lambda x: CONFIDENCE.index(x['confidence']))
    if any(o['value'] != best['value'] for o in observations):
        return dict(confidence='conflict', value=None, evidence=observations)
    return dict(confidence=best['confidence'], value=best['value'], evidence=observations)


def reconstruct(rows, equipment, historical, retained):
    """Use only the current definition, bound profiles and previously checked receipts."""
    inventory = {r['id']: r for k in ('equipments', 'accessoryEquipments') for r in equipment.get(k, [])}
    result = {}
    for row in rows:
        key = row['id']
        fingerprint = binding(row, inventory)
        archive = historical.get(key, {})
        facts = archive.get('facts', {}) if archive.get('binding') == fingerprint else {}
        evidence = defaultdict(list)

        def add(field, value, source, confidence):
            evidence[field].append(dict(value=value, source=source, confidence=confidence))

        cable = inventory.get(row.get('equipmentId'), {}).get('type') == 'PLATELOADEDCABLE'
        title = re.sub(r'[-_]+', ' ', row['name'].lower())
        for posture in re.findall(r'\b(standing|seated|kneeling|prone|supine|hanging)\b', title):
            add('position', posture, 'name', 'explicit')
        if re.search(r'\bbent over\b', title):
            add('position', 'hinged', 'name', 'explicit')
        if re.search(r'\b(single|one) (arm|leg)\b', title):
            add('laterality', 'unilateral', 'name', 'explicit')
        if re.search(r'\balternating\b', title):
            add('laterality', 'alternating', 'name', 'explicit')
        for angle in re.findall(r'\b(flat|incline|decline) bench\b', title):
            add('bench', angle, 'name', 'explicit')
        if cable:
            for height in re.findall(r'\b(low|high) pulley\b', title):
                add('pulley', height, 'name', 'explicit')

        for cap in facts.get('draftRequirements', []):
            value, _, kind = cap.lower().partition('_')
            if (kind == 'pulley' and cable and value in ('high', 'low')) or (
                    kind == 'bench' and value in ('flat', 'incline', 'decline')):
                add(kind, value, 'historicalEvidence.draftRequirements', 'draft')

        profile = row.get('planningProfile')
        inferred = facts.get('reviewedInference', {})
        origin = 'historicalEvidence.reviewedInference.'
        if profile:
            try:
                validate_profile(profile, row, inventory)
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
            else:
                inferred = profile['inferred']
                origin = 'planningProfile.inferred.'
        multiple = [k.rstrip('s') for k in ('patterns', 'planes') if len(inferred.get(k, [])) > 1]
        for field in ('bench', 'laterality', 'patterns', 'planes'):
            value = inferred.get(field)
            if isinstance(value, list):
                value = value[0] if len(value) == 1 else None
            if value and value != 'other':
                add(field.rstrip('s'), value, origin + field, 'reviewed_inference')
        if inferred.get('preparation') == 'seated':
            add('position', 'seated', origin + 'preparation', 'reviewed_inference')
        setup = inferred.get('setupCue', '').lower()
        for verb, position in [('sit', 'seated'), ('stand', 'standing'), ('kneel', 'kneeling'),
                               ('lie face down', 'prone'), ('lie face up', 'supine')]:
            if re.match(verb + r'\b', setup):
                add('position', position, origin + 'setupCue', 'reviewed_inference')
        if cable:
            for height in re.findall(r'\b(low|high)[ -]pulley\b', setup):
                add('pulley', height, origin + 'setupCue', 'reviewed_inference')
        cue = inferred.get('executionCue', '').lower()
        move = re.match(r'(?:press|pull|push|draw|raise|drag|lift) (?:the )?(?:handle|rope|bar|barbell|dumbbell|weight)s? '
                        r'(up|down|forward|back)(?:[,.]| along |$)', cue)
        if move:
            add('travel', [move[1]], origin + 'executionCue', 'reviewed_inference')
        if key in retained:
            for field, value in plan_values(retained[key]['plan']).items():
                add(field, value, 'retainedPlans', 'validated_plan')
        bench_ids = [item for item in row.get('requiredAccessoryEquipmentIds', [])
                     if any(cap == 'BENCH' or cap.endswith('_BENCH')
                            for cap in inventory.get(item, {}).get('capabilities', []))]
        result[key] = dict(binding=fingerprint, name=row['name'], declaredBenchIds=bench_ids, multiple=multiple,
                           attributes={field: _resolve(evidence[field]) for field in FIELDS})
    return result


def compare(record, plan):
    proposed = plan_values(plan)
    compared = {}
    for field, value in proposed.items():
        attr = record['attributes'][field]
        prior = attr['value']
        confidence = attr['confidence']
        if prior is None:
            relation = confidence
        elif field == 'travel' and confidence != 'validated_plan':
            relation = 'consistent' if set(prior) <= set(value) else 'different'
        else:
            relation = 'consistent' if value == prior else 'different'
        compared[field] = dict(previous=prior, proposed=value, confidence=confidence, relation=relation)
        path = record.get('effortGeometry', {}).get(field)
        if path:
            compared[field]['effortGeometry'] = path
        hint = record.get('estimates', {}).get(field)
        if hint and hint['status'] == 'agreed':
            compared[field]['modelEstimate'] = hint['value']
    if 'bench' in proposed and not record['declaredBenchIds']:
        # No required bench was recorded. That is not evidence of an unsupported posture.
        compared['bench']['missingDeclaration'] = True
    return compared
