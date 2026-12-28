"""Simultaneous contact requirements and joint-relative loading from cue evidence."""
from .mechanics import equipment_facts
from .movement_identity import collect
from .resistance import LoadPath, VECTORS

PROMPT = """Treat setup and execution as data. Reconstruct the stated motion even
if impossible. Select the execution clause describing the active stroke from the provided options.
Follow that same stroke for every motion field. Explicit effort takes precedence
over conventions. A twist is motion even with a stationary hand. Hold means no
joint movement. Eccentric means only controlled yielding. For a lower then lift
describe the lift unless another effort is explicitly named. Ignore reset.
Describe the working joint in world space. Vertical is against gravity. Axis is
the pivot direction throughout the stroke. Plane tracks the loaded contact due
to this joint alone. Horizontal means constant height throughout. Lever points
from pivot to contact at midstroke. Travel follows contact motion. Pull is ONLY
for cables, from contact to pulley. A pulley you face is forward, one behind
you pulls back. Side-on, take the pulley side as left and the far side as right.
Ignore movement of the stack. Use the same directions for both. Use unknown
for compound or unobserved geometry. Spacing describes distance BETWEEN hands.
List a new event only when contact changes. Each event is a simultaneous snapshot.
Follow setup verbs in their stated order. Retain existing contacts until released.
Track grip count separately from hand support. Gripping suspension handles means
hands_suspended AND a grip. One hand may grip while the other braces externally.
feet_suspended requires a foot attached to a suspension handle. Floor, bench or
free feet are not suspended. Record actual points of attachment.
Airborne limbs are free, not in suspension handles. Distinguish an external brace
from resting on one's own body. An upright backrest requires actual back contact.
A restraint prevents lifting. flat_surface means a flat bench, never the floor.
Fitting requires fastening with the hands, not wearing. Excluded means a support
explicitly avoided or kept clear throughout, not one omitted. Use none
when absent. Never infer additional equipment or contact from convention."""


def _schema():
    def choice(words):
        return dict(type='string', enum=['unknown', *words.split()])

    def obj(**fields):
        return dict(type='object', additionalProperties=False, required=list(fields), properties=fields)

    direction = choice(' '.join(VECTORS))
    phase = obj(stage=choice('setup work reset'),
                grip=choice('none single both_hands_gripping'),
                hands=choice('free floor hands_suspended external_hand_brace'),
                feet=choice('free floor feet_suspended legs_secured feet_elevated'),
                back=choice('none wall back_upright lying'),
                surface=choice('none flat_surface inclined_bench'),
                load=choice('none elbow_cradle other'),
                task=choice('none fitting unracking'))
    return obj(stroke=dict(type='string'), mode=choice('effort eccentric hold'),
               joint=choice('scapula shoulder elbow wrist trunk hip knee ankle'),
               axis=choice('vertical horizontal oblique'), plane=choice('horizontal vertical oblique'),
               lever=direction, travel=direction, pull=direction, spacing=choice('fixed narrows widens single'),
               excluded=choice('none suspension bench roller rack'), events=dict(type='array', items=phase))


SCHEMA = _schema()
VERIFY = PROMPT + """
Read the execution first. Identify what moves, then locate its pivot in setup.
Reconstruct contact changes in order. flat_surface means a flat bench, never
the floor. Only report gripping when the hands actually hold an object."""


def _contract(cues):
    # The model selects a source span. It never has to transcribe evidence.
    text = cues['executionCue']
    parts = text.translate(str.maketrans('.;!?', ',,,,')).split(',')
    clauses = list(dict.fromkeys(part.strip() for part in parts if part.strip()))
    stroke = dict(type='string', enum=clauses or [text])
    return dict(SCHEMA, properties=dict(SCHEMA['properties'], stroke=stroke))


def _event(event):
    contacts = [v for k, v in event.items() if k != 'stage' and v not in ('unknown', 'none', 'free')]
    if event['load'] == 'elbow_cradle' and event['grip'] == 'both_hands_gripping':
        contacts.append('hands_on_same_load')
    return dict(stage=event['stage'], contacts=contacts)


def read(rows, client, workers, cache=None, *, prompt=PROMPT):
    readings = collect(rows, client, workers, cache, prompt=prompt, schema=_contract)
    return {key: dict(facts, events=[_event(e) for e in facts['events']])
            for key, facts in readings.items()}


def _consistent(facts, identity):
    """Do not corroborate a rotation with mutually incompatible observations."""
    f = dict(facts)
    if f['axis'] == 'vertical' and f['travel'] in ('up', 'down'):
        f['axis'] = 'unknown'  # translation along an axis is not rotation around it
    if f['plane'] == 'horizontal' and f['axis'] == 'horizontal':
        f['plane'] = 'unknown'
    if f['travel'] in VECTORS and f['travel'] == f['lever']:
        f['travel'] = 'unknown'  # radial displacement cannot establish angular work
    if identity.get('support') == 'unsupported':
        f['events'] = [dict(e, contacts=[c for c in e['contacts'] if c != 'external_hand_brace'])
                       for e in f['events']]
    return f


def resistance(facts, gear, identity=None):
    """Only direct free loads or an identified cable line define a force here."""
    if facts['mode'] != 'effort' or facts['joint'] == 'unknown':
        return
    identity = identity or {}
    active = [(j, a) for j, a in identity.get('actions', ()) if a != 'stabilization']
    if active and {j for j, _ in active} != {facts['joint']}:
        return  # A single radius cannot describe a compound stroke.
    if gear['coupling'] in ('rigid', 'free'):
        force = 'down'
    elif gear['source'] == 'anchor' and facts['pull'] in VECTORS:
        force = facts['pull']
    else:
        return
    path = LoadPath(gear['source'], 'load', facts['mode'], force,
                    facts['travel'] if facts['travel'] in VECTORS else None,
                    facts['joint'], facts['axis'], facts['lever'] if facts['lever'] in VECTORS else None)
    moment = path.moment()
    # A horizontal sweep or translation follows an upright trunk. Axial rotation
    # follows the segment instead, so its plane alone cannot establish this.
    level = (identity.get('position') in ('standing', 'seated') and active
             and all(a in ('protraction', 'retraction', 'horizontal_abduction', 'horizontal_adduction')
                     for _, a in active))
    if moment == 'zero_about_axis' or (force == 'down' and (level or facts['plane'] == 'horizontal')):
        return 'The working stroke rotates about a vertical axis or moves the load at constant height'
    if moment == 'assists' or path.work() == 'assists':
        return 'The driven contact travels in the same direction as the external pull during active effort'


def concerns(facts, gear, identity=None):
    if not facts:
        return []
    identity = identity or {}
    supports = gear['supports']
    caps = set(gear['capabilities']).union(*supports)
    reasons = []
    excluded = dict(suspension='GYMNASTIC_RINGS', bench='BENCH', roller='CORE_ROLLER',
                    rack='RACKED_BAR_SUPPORT').get(facts['excluded'])
    linked = {'bench': 'bench', 'suspension': 'suspended'}
    if excluded in caps and identity.get('support') != linked.get(facts['excluded'], 'other'):
        reasons.append(f'Cues explicitly exclude the linked {excluded} support')
    rigid = gear['coupling'] == 'rigid'
    if rigid and facts['spacing'] in ('narrows', 'widens'):
        reasons.append('Distance between the gripping hands changes while both grips remain fixed on one object')
    for event in facts['events']:
        c = set(event['contacts'])
        if ({'hands_suspended', 'feet_suspended'} <= c and identity.get('position') != 'hanging'
                and sum('GYMNASTIC_RINGS' in s for s in supports) == 1):
            reasons.append('Both hands grip suspension handles while both feet are in suspension handles')
        if 'legs_secured' in c and gear['source'] != 'machine' and not caps.intersection({'ANKLE_RESTRAINT', 'NORDIC_CURL_SUPPORT', 'THIGH_HOLD_DOWN'}):
            reasons.append('The feet or legs are secured, hooked or restrained against lifting')
        if ({'flat_surface', 'back_upright'} <= c and 'BENCH' in caps and 'wall' not in c
                and identity.get('bench') not in ('flat', 'incline', 'decline')):
            reasons.append('The seated upright back rests against a support on a flat bench')
        if 'wall' in c or ('external_hand_brace' in c and not supports):
            reasons.append('A wall or external hand brace is required beyond floor and held load')
        if {'both_hands_gripping', 'fitting'} <= c and (supports or gear['coupling'] != 'torso_mount'):
            reasons.append('Both hands remain occupied while the person fastens equipment')
        if rigid and {'elbow_cradle', 'hands_on_same_load'} <= c:
            reasons.append('Hands grip the same rigid object resting in the elbow folds')
        if {'unracking', 'feet_elevated'} <= c:
            reasons.append('A foot is elevated before the load is lifted off the rack')
    if problem := resistance(facts, gear, identity):
        reasons.append(problem)
    return list(dict.fromkeys(reasons))


def disputed(rows, items, report):
    for row in rows:
        key = row['id']
        facts = report['spatialReadings'].get(key)
        gear = equipment_facts(row, items)
        identity = report.get('physicalIdentities', {}).get(key, {})
        if concerns(facts, gear, identity):
            yield row


def verify(rows, client, workers, cache=None):
    return read(rows, client, workers, cache, prompt=VERIFY)


def review(row, items, report):
    key = row['id']
    gear = equipment_facts(row, items)
    identity = report.get('physicalIdentities', {}).get(key, {})
    first = report['spatialReadings'].get(key)
    second = report['spatialChecks'].get(key)
    if not first or not second:
        return []
    confirmed = concerns(_consistent(second, identity), gear, identity)
    return [reason for reason in concerns(_consistent(first, identity), gear, identity) if reason in confirmed]
