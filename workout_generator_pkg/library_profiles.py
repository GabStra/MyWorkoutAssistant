"""Definition-bound planning evidence. Inferences are not authoritative exercise facts."""
import hashlib
import json
import re

from .exercise_naming import contains_programming
from .muscle_roles import AGGREGATE_MUSCLE_TAGS, anatomical_muscle_roles

VERSION = 1
CHOICES = {
    'patterns': 'squat hinge lunge step horizontal_press vertical_press row vertical_pull straight_arm_pull '
                'carry rotation anti_rotation flexion extension isolation locomotion isometric other',
    'planes': 'sagittal frontal transverse',
    'support': 'unsupported bench floor machine suspended standing_supported kneeling_supported',
    'laterality': 'bilateral unilateral alternating',
    'demands': 'axial_loading unsupported_trunk eccentric_emphasis grip balance overhead_stability',
    'stabilizers': ' '.join(AGGREGATE_MUSCLE_TAGS),
    'focus': ' '.join(AGGREGATE_MUSCLE_TAGS),
    'progression': 'load reps duration distance leverage range_of_motion assistance',
    'bench': 'flat incline decline upright',
    'preparation': 'rack floor elevated seated hanging',
}
MULTIPLE = {'patterns', 'planes', 'demands', 'stabilizers', 'progression', 'focus'}
TEXT = {'family', 'jointAction', 'setupCue', 'executionCue', 'commonMistake'}
FIELDS = TEXT | CHOICES.keys()


def validate_inference(values):
    if not isinstance(values, dict) or values.keys() - FIELDS:
        raise ValueError('Unexpected planning profile fields')
    for key, value in values.items():
        if key in TEXT:
            if (not isinstance(value, str) or not value.strip() or len(value) > 160
                    or re.search(r'[\r\n]|https?://|\d', value) or contains_programming(value)):
                raise ValueError(f'Invalid qualitative planning field: {key}')
        else:
            items = value if key in MULTIPLE else [value]
            if (not isinstance(items, list) or not items or
                    not all(isinstance(v, str) and v in CHOICES[key].split() for v in items)
                    or len(items) != len(set(items))):
                raise ValueError(f'Invalid planning choice: {key}')


def binding(definition, inventory):
    fields = ('id', 'name', 'exerciseType', 'exerciseCategory', 'bodyWeightPercentage',
              'equipmentId', 'requiredAccessoryEquipmentIds', 'muscleGroups', 'secondaryMuscleGroups',
              'exerciseFamilyId')
    identity = {k: definition.get(k) for k in fields}
    resources = [definition.get('equipmentId'), *(definition.get('requiredAccessoryEquipmentIds') or [])]
    data = [VERSION, identity, [inventory.get(k) for k in resources if k]]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sourced_fields(evidence):
    execution = evidence.get('reviewedExecution', {})
    fields = set()
    if 'limbMode' in execution:
        fields.add('laterality')
    for setup in execution.get('setupConfiguration', []):
        for dimension, field in (('backrestMode', 'bench'), ('preparationSupport', 'preparation')):
            if dimension in setup['state']:
                fields.add(field)
    return fields


def validate_profile(profile, definition, inventory):
    if (not isinstance(profile, dict) or profile.get('version') != VERSION
            or profile.get('binding') != binding(definition, inventory)):
        raise ValueError('Stale planning profile; refresh the library before use')
    validate_inference(profile.get('inferred'))
    known = sourced_fields(profile.get('sourced', {}))
    if (known & profile['inferred'].keys() or
            profile.get('unresolved') != sorted(FIELDS - profile['inferred'].keys() - known)):
        raise ValueError('Inconsistent planning evidence status')
    if profile.get('review') not in ('evidence_only', 'independent_pass'):
        raise ValueError('Unknown planning profile review method')
    if profile['inferred'] and profile['review'] != 'independent_pass':
        raise ValueError('Unreviewed movement inferences cannot be published')


def muscle_participation(definition):
    anatomy = anatomical_muscle_roles(definition)
    return dict(primary=sorted(k for k, role in anatomy.items() if role['direct']),
                secondary=sorted(k for k, role in anatomy.items() if role['indirect']))


def planner_context(definition):
    """Expose only qualitative hints, never imported credit, source or capability claims."""
    profile = definition.get('planningProfile')
    if not profile:
        return None
    values = profile['inferred']
    validate_inference(values)
    return {'inferredOnly': values, 'review': profile['review'],
            'anatomicalParticipation': muscle_participation(definition),
            'authority': 'Advisory only. Missing fields unknown. Do not assign credits, loads, '
                         'setup facts, eligibility or equivalent variants from these hints.'}
