"""Advisory proposals from validated physical plans, subject to independent review."""
import json

from workout_generator_pkg.library_profiles import CHOICES, validate_inference
from .physical_frame import COMPOUND_ACTIONS
from .plan_cues import MOTION


def project_plan(record, *, planes=None):
    """Project only structured evidence. Names and rendered cues have no authority here."""
    plan = record['plan']
    extra = plan.get('extension', {})
    stages = [plan]
    if extra.get('kind') == 'sequence':
        stages.append(extra['following'])

    def unique(field):
        return list(dict.fromkeys(stage[field] for stage in stages))

    # Anatomical planes already account for horizontal adduction and torso orientation.
    values = dict(patterns=unique('pattern'), planes=unique('plane') if planes is None else planes,
                  focus=unique('target'))
    if not values['planes']:
        del values['planes']
    sides = unique('laterality')
    if len(sides) == 1:
        values['laterality'] = sides[0]

    roles = set(plan['supports'].values())
    position = plan['position']
    base = extra.get('support')
    benches = roles & {'bench_flat', 'bench_incline', 'bench_decline'}
    if len(benches) == 1:
        values.update(support='bench', bench=next(iter(benches)).removeprefix('bench_'))
    elif roles & {'hang', 'suspend_feet', 'press_support'}:
        values['support'] = 'suspended'
    elif plan['contact'] == 'pedals':
        values['support'] = 'machine'
    elif not roles and (position in ('supine', 'prone') or base == 'long_sit'):
        values['support'] = 'floor'
    elif position in ('standing', 'hinged', 'kneeling'):
        if roles & {'balance', 'roll_hands', 'restrain_ankles'}:
            values['support'] = 'kneeling_supported' if position == 'kneeling' else 'standing_supported'
        elif not (roles - {'rack_start'}) and not plan['supportHands']:
            values['support'] = 'unsupported'

    if 'rack_start' in roles:
        values['preparation'] = 'rack'
    elif base == 'hands_elevated':
        values['preparation'] = 'elevated'
    elif position in ('hanging', 'seated') and 'press_support' not in roles:
        values['preparation'] = position
    elif values.get('support') == 'floor':
        values['preparation'] = 'floor'

    validate_inference(values)
    return values


def programming_hints(plan, derived):
    """Advisory search dimensions only. No prescription, equivalence or fatigue claims."""
    def family(stage):
        pattern = stage['pattern']
        if pattern in ('isolation', 'isometric', 'other'):
            return ' '.join(stage[k] for k in ('joint', 'motion', 'plane'))
        return pattern.replace('_', ' ')

    label = family(plan)
    extension = plan.get('extension', {})
    if extension.get('kind') == 'sequence':
        label += ' then ' + family(extension['following'])

    progression = ['duration' if derived['type'] in ('COUNTDOWN', 'COUNTUP') else 'reps']
    if (derived.get('selectableLoad') or {}).get('selectableCount', 0) > 1:
        progression.append('load')

    roles = set(plan['supports'].values())
    demands = []
    if plan['gripHands'] or 'hang' in roles:
        demands.append('grip')
    if (plan['position'] in ('standing', 'hinged', 'kneeling') and not plan['supportHands']
            and not roles - {'rack_start'} and plan['torso'] != 'resting'):
        demands.append('unsupported_trunk')
    values = dict(family=label, progression=progression)
    if demands:
        values['demands'] = demands
    return values


# Each action belongs to an anatomical plane, independent of world orientation.
ACTIONS = {
    'sagittal': 'flexion extension plantarflexion dorsiflexion',
    'frontal': 'abduction adduction lateral_flexion elevation depression',
    'transverse': 'horizontal_adduction horizontal_abduction rotation internal_rotation external_rotation protraction retraction',
    'static': 'stabilization anti_extension anti_rotation anti_flexion',
}
PLANES = {a: plane for plane, actions in ACTIONS.items() for a in actions.split()}

# Degrees of freedom in the planning vocabulary. Shoulder includes the girdle.
_HINGE = {'flexion', 'extension'}
_ROTATE = {'rotation', 'internal_rotation', 'external_rotation'}
_BALL = _HINGE | _ROTATE | {'abduction', 'adduction', 'horizontal_abduction', 'horizontal_adduction'}
_JOINT_ACTIONS = {
    'shoulder': _BALL | {'elevation', 'depression'},
    'elbow': _HINGE,
    'wrist': _HINGE | {'abduction', 'adduction'},
    'scapula': {'elevation', 'depression', 'retraction', 'protraction', 'rotation'},
    'trunk': _HINGE | {'lateral_flexion', 'rotation'},
    'hip': _BALL,
    'knee': _HINGE | _ROTATE,
    'ankle': {'plantarflexion', 'dorsiflexion'},
    'multiple': {'compound', 'cycle'},
}


_MOTIONS = dict(MOTION, rotate='rotation', depress='depression', hold='stabilization')


def stage_action(stage):
    """Translate a solver motion into the same anatomical action as an intent."""
    motion = stage['motion']
    if stage['joint'] == 'ankle' and motion in ('flex', 'extend'):
        return 'dorsiflexion' if motion == 'flex' else 'plantarflexion'
    action = _MOTIONS.get(motion, motion)
    if stage.get('plane') == 'transverse' and motion in ('abduct', 'adduct'):
        return 'horizontal_' + action
    return action


def working_actions(movement):
    """Ordered actions supported by the plan. Never infer joints from a label."""
    if 'actions' in movement:
        return tuple(tuple(pair) for pair in movement['actions'])
    extra = movement.get('extension', {})
    stages = (movement, extra.get('following', {})) if extra.get('kind') == 'sequence' else (movement,)
    actions = []
    for stage in stages:
        if stage.get('motion') == 'compound':
            parts = COMPOUND_ACTIONS.get(stage.get('pattern'), ())
        elif stage.get('joint') and stage.get('motion') and stage.get('plane'):
            parts = [(stage['joint'], stage['motion'], stage['plane'])]
        else:
            return ()
        if not parts:
            return ()
        for joint, motion, plane in parts:
            action = stage_action(dict(joint=joint, motion=motion, plane=plane))
            if action not in PLANES or joint == 'multiple':
                return ()
            actions.append((joint, action))
    return tuple(actions)


def validate_action(joint, action):
    """A resisted static action needs the same degree of freedom as its dynamic form."""
    allowed = _JOINT_ACTIONS.get(joint)
    if allowed is not None and (action == 'stabilization' or action in allowed or
                                (PLANES.get(action) == 'static' and action.removeprefix('anti_') in allowed)):
        return
    raise ValueError(f'Unsupported joint action: {joint} {action}')


PROTOCOLS = ('continuous', 'intervals', 'progressive', 'hold', 'repetitions')
OWNED = {'planes', 'patterns', 'laterality', 'focus', 'bench', 'preparation', 'support', 'jointAction'}

INTENT = """
For slots with planChoices supply a movementPlan object FIRST, using exactly these fields:
position, bearing, pattern, laterality, target, contact, actions, prescription.
Select one token per field from planChoices or the vocabulary (pattern uses patterns).
actions is a list of one to four [joint, action] pairs for the working effort.
For a hold use stabilization or the resisting action. For cycling use locomotion,
alternating legs, and no separate bearing. Include work and recovery only when prescribed.
For steady, tempo or recovery work state the intended effort. A hinge requires hip motion.
Use only listed patterns. An action token is not automatically a pattern. Include every driving joint of a compound movement.
bearing describes external support during work, never incidental standing or rack preparation.
Use none when the feet alone bear the body. The target must be among primary muscles.
Separate the timing prescription from mechanics. For intervals describe work and recovery;
for progressive efforts describe the change. Use no numeric doses. Express the chosen plan
in setupCue and executionCue. Describe ordered efforts and the reset for each repetition.
Distinguish sustained holds from continuous movement. Do not separately propose plans' derived metadata.
For physicalPlan slots the supplied plan and instructions are fixed. Only add optional
family, commonMistake, progression, demands and stabilizers consistent with that plan."""


def choices(row, items, primary):
    from .mechanics import PHYSICS
    from .structured_discovery import ATTACHMENTS, FIELDS, ROLES
    gear = items.get(row.get('equipmentId'), {})
    kind = gear.get('type')
    _, coupling, _ = PHYSICS.get(kind, ('body', 'none', 0))
    contacts = {'none': ['body'], 'torso_mount': ['torso'], 'free': ['grip'],
                'rigid': ['grip', 'shoulders', 'hips'], 'constrained': ['pedals']}
    allowed = contacts.get(coupling, [c for c, cap in ATTACHMENTS.items() if cap in gear.get('capabilities', [])])
    caps = {cap for k in row.get('requiredAccessoryEquipmentIds', []) for cap in items[k].get('capabilities', [])}
    bearing = ['none', 'floor'] + [r for r, needs in ROLES.items() if set(needs) & caps and r != 'rack_start']
    timed = row['exerciseType'] in ('COUNTUP', 'COUNTDOWN')
    if coupling == 'constrained':
        bearing = ['none']
    primary = [target for target in primary if target in CHOICES['focus'].split()]
    protocol = {}
    if timed and coupling == 'constrained':
        protocol = dict(effort=['easy', 'moderate', 'hard', 'sprint', 'unspecified'],
                        cadence=['slow', 'steady', 'fast', 'unspecified'],
                        resistance=['light', 'heavy', 'unspecified'])
    return dict(**protocol, position=FIELDS['position'].split(), bearing=bearing, target=primary,
                contact=allowed, joint=FIELDS['joint'].split(), action=list(PLANES),
                prescription=list(PROTOCOLS[:-1] if timed else PROTOCOLS[-1:]))


def compile_intent(intent, options):
    """Compile a bounded conventional proposal into the same projection as a solver plan."""
    if not isinstance(intent, dict):
        raise ValueError('Missing movementPlan')
    fields = dict(options, pattern=CHOICES['patterns'].split(), laterality=CHOICES['laterality'].split())
    joints, actions = fields.pop('joint'), fields.pop('action')
    if set(intent) != fields.keys() | {'actions'}:
        raise ValueError('Use exactly the specified movementPlan fields')
    # A specific resisted action need not have its own broad pattern in the app.
    if intent.get('pattern') in ('anti_extension', 'anti_flexion') and isinstance(intent['actions'], list):
        if ['trunk', intent['pattern']] in intent['actions']:
            intent = dict(intent, pattern='other')
    for k, allowed in fields.items():
        if intent[k] not in allowed:
            raise ValueError(f'Choose movementPlan.{k} from {allowed}')
    pairs = intent['actions']
    if (not isinstance(pairs, list) or not 1 <= len(pairs) <= 4 or
            not all(isinstance(p, list) and len(p) == 2 and p[0] in joints and p[1] in actions for p in pairs)):
        raise ValueError('Use one to four [joint, action] pairs')
    for joint, action in pairs:
        validate_action(joint, action)
    moving = {j for j, a in pairs if PLANES[a] != 'static'}
    role, position = intent['bearing'], intent['position']
    if role == 'floor' and position in ('standing', 'hinged') and intent['pattern'] in ('squat', 'hinge', 'lunge'):
        raise ValueError('Standing feet or an implement starting on the floor are not body support')
    if role == 'suspend_feet' and position in ('standing', 'hinged'):
        raise ValueError('Standing on the feet conflicts with suspended feet')
    if intent['pattern'] == 'row' and role == 'hang' and position in ('hanging', 'inverted'):
        raise ValueError('A horizontal body pull requires a face-up body with a supported base')
    if intent['pattern'] == 'horizontal_press' and ['shoulder', 'extension'] in pairs and not any(
            ['shoulder', a] in pairs for a in ('flexion', 'horizontal_adduction')):
        raise ValueError('Horizontal pressing cannot be driven by shoulder extension')
    if 'effort' in intent and intent['prescription'] == 'hold':
        raise ValueError('Continuous cyclic motion cannot be a static hold')
    if intent['pattern'] == 'row' and ['shoulder', 'horizontal_adduction'] in pairs:
        raise ValueError('A pulling effort cannot use shoulder horizontal adduction as the driving motion')
    if intent['pattern'] == 'hinge' and 'hip' not in moving:
        raise ValueError('A hinge requires hip motion')
    if intent['pattern'] == 'isolation' and (len(moving) != 1 or 'multiple' in moving):
        raise ValueError('Isolation requires exactly one moving joint')
    if intent['contact'] == 'pedals' and (intent['pattern'] != 'locomotion' or len(moving) < 2):
        raise ValueError('Cyclic pedal propulsion requires multi-joint locomotion')
    # A timed hold may include an entry transition followed by stabilization.
    if intent['prescription'] == 'hold' and moving and not any(PLANES[a] == 'static' for _, a in pairs):
        raise ValueError('A held effort cannot have only moving drivers')
    planes = list(dict.fromkeys(PLANES[a] for _, a in pairs if PLANES[a] != 'static'))
    plan = dict(intent, supports={} if role in ('none', 'floor') else {'surface': role}, supportHands=0)
    values = project_plan(dict(plan=plan), planes=planes)
    if role == 'floor':
        values['support'] = 'floor'
    values['jointAction'] = ' and '.join(j + ' ' + a.replace('_', ' ') for j, a in pairs).capitalize()
    validate_inference(values)
    return values


def supported_demands(proposal, plan):
    # A supported back may still brace against rotation. Bracing does not remove contact.
    role = plan.get('bearing')
    position = plan['position']
    incompatible = set()
    if position == 'supine' and role and (role == 'floor' or role.startswith('bench_')):
        if not any(j in ('hip', 'trunk') and PLANES[a] != 'static' for j, a in plan['actions']):
            incompatible.add('unsupported_trunk')
        incompatible.add('axial_loading')
    if 'demands' in proposal:
        allowed = [x for x in proposal['demands'] if x not in incompatible]
        if allowed:
            proposal['demands'] = allowed
        else:
            del proposal['demands']


def coalesce_protocols(rows, report):
    """Collapse continuous machine cycles that differ only in effort/cadence/resistance/timer."""
    _EFFORT_FIELDS = ("effort", "cadence", "resistance", "prescription")
    seen = {}
    for row in rows:
        plan = row['planningProfile'].get('movementPlan', {})
        if plan.get('contact') == 'pedals' and plan.get('prescription') == 'continuous':
            mechanics = {k: v for k, v in plan.items() if k not in _EFFORT_FIELDS}
            key = (row['equipmentId'], tuple(sorted(row['requiredAccessoryEquipmentIds'])),
                   json.dumps(mechanics, sort_keys=True))
            prior = seen.setdefault(key, row)
            if prior is not row:
                report.setdefault('equivalentProtocols', []).append(dict(
                    retained=prior['id'], alternate=row['id'], name=row['name'], tracking=row['exerciseType']))
                continue
        yield row


def movement_plan(row, solved=None, intent=None):
    """Project either source without modifying the reviewed profile or source plan."""
    if not (solved or intent):
        return None
    movement = dict(solved['plan'] if solved else intent)
    interface = {k: movement.pop(k) for k in ('contact', 'supports', 'bearing', 'gripHands',
                 'supportHands', 'anchor') if k in movement}
    dose = dict(tracking=row['exerciseType'], intent=movement.pop('prescription', movement.get('mode')))
    for field in ('effort', 'cadence', 'resistance'):
        if field in movement:
            dose[field] = movement.pop(field)
    return dict(source='solver' if solved else 'proposal', movement=movement,
                equipment=dict(primary=row.get('equipmentId'), accessories=row['requiredAccessoryEquipmentIds'],
                               **interface), prescription=dose,
                reviewed=sorted(row['planningProfile']['inferred']))


def record_plans(rows, physical_plans, report):
    """Keep provenance outside the app schema. Dose and equipment are separate axes."""
    for row in rows:
        key = row['id']
        profile = row['planningProfile']
        intent = profile.pop('movementPlan', None)
        if intent and 'revision' in profile:
            from workout_generator_pkg.library_profiles import review_revision
            profile['revision'] = review_revision(profile)
        if plan := movement_plan(row, physical_plans.get(key), intent):
            report.setdefault('movementPlans', {})[key] = plan


def prescription(plan):
    """Unify solver phase names without collapsing cadence, effort or timer alternatives."""
    dose = plan.get('prescription')
    if not dose or not dose.get('intent'):
        return None
    intent = dose['intent']
    return dict(dose, intent={'effort': 'repetitions', 'brace': 'hold', 'cyclic': 'continuous'}.get(intent, intent))


def physical_key(plan):
    """Index physical records. A proposal match alone never establishes equivalence."""
    movement = plan.get('movement', {})
    equipment = plan.get('equipment', {})
    dose = prescription(plan)
    actions = working_actions(movement)
    if not dose or not dose.get('tracking') or not (actions or movement.get('motion') == 'cycle'):
        return None
    def known(record, fields):
        return all(record.get(k) not in (None, '', 'unknown') for k in fields)
    if not known(movement, ('pattern', 'position', 'laterality')) or not known(equipment, ('contact',)):
        return None
    if plan.get('source') == 'solver' and not (
            known(equipment, ('supports', 'supportHands', 'gripHands', 'anchor'))
            and known(movement, ('joint', 'motion', 'plane', 'mode', 'travel', 'axis', 'torso', 'lever'))):
        return None
    physical = {k: v for k, v in movement.items() if k not in ('target', 'demand', 'mode')}
    if actions:
        physical['actions'] = actions
        physical.pop('joint', None)
        physical.pop('motion', None)
    gear = dict(equipment, accessories=sorted(equipment.get('accessories', ())))
    roles = gear.get('supports', {})
    if len(gear['accessories']) == len(roles) == 1:
        gear['supports'] = dict(zip(gear['accessories'], roles.values()))
    return json.dumps([physical, gear, dose], sort_keys=True, separators=(',', ':'))
