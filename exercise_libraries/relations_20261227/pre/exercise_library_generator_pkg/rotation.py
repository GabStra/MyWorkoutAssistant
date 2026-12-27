"""Transverse trunk torque from a side cable with the load held out in front."""
from .physical_frame import LoadFrame
from .resistance import LoadPath

# A moving trunk and a fixed trunk can oppose the same external moment.
MODES = {'rotation': ('effort', 'rotate', 'moving'),
         'anti_rotation': ('brace', 'hold', 'braced')}
GRIPS = {'handle': (1, 'unilateral', 'the handle in your {anchor} hand'),
         'rope': (2, 'bilateral', 'a rope end in each hand')}
BASES = {'standing': 'Stand tall', 'kneeling': 'Kneel tall'}


def _interfaces(primary):
    from .structured_discovery import ATTACHMENTS
    if not primary or primary['type'] != 'PLATELOADEDCABLE':
        return ()
    capabilities = primary.get('capabilities', ())
    if 'ADJUSTABLE_PULLEY' not in capabilities:
        return ()
    return tuple(c for c in GRIPS if ATTACHMENTS[c] in capabilities)


def proposals(primary, supports):
    # Mirror sides share one task. The side is fixed only for cue consistency.
    for contact in _interfaces(primary):
        grips, laterality, _ = GRIPS[contact]
        for position in BASES:
            for pattern, (mode, motion, torso) in MODES.items():
                plan = dict(pattern=pattern, mode=mode, motion=motion, torso=torso,
                            joint='trunk', target='obliques', plane='transverse', axis='vertical',
                            position=position, lever='offset', anchor='left', contact=contact,
                            gripHands=grips, laterality=laterality, supportHands=0, supports={},
                            demand='MODERATE', percentage=None)
                yield dict(plan, travel=LoadFrame.parse(plan).travel(mode))


def validate(plan, primary):
    if plan['contact'] not in _interfaces(primary):
        raise ValueError('Trunk torque requires a handheld cable at adjustable chest height')
    if (plan['position'] not in BASES or plan['supports'] or plan['supportHands'] or 'extension' in plan
            or (plan['gripHands'], plan['laterality']) != GRIPS[plan['contact']][:2]):
        raise ValueError('Incompatible base or grip for the forward reach')
    if MODES.get(plan['pattern']) != (plan['mode'], plan['motion'], plan['torso']):
        raise ValueError('Trunk action must match the rotational task')
    if (plan['joint'] != 'trunk' or plan['plane'] != 'transverse' or plan['axis'] != 'vertical'
            or plan['lever'] != 'offset' or plan['anchor'] not in ('left', 'right')):
        raise ValueError('A forward reach needs lateral tension about the vertical trunk axis')
    frame = LoadFrame.parse(plan)
    if plan['travel'] != frame.travel(plan['mode']):
        raise ValueError('Load must travel away from the pulley or stay fixed during a brace')
    moving = plan['mode'] == 'effort'
    # At neutral the forward radius and lateral force give a vertical moment.
    path = LoadPath('anchor', frame.contact, plan['mode'], frame.force[0],
                    plan['travel'] if moving else None, plan['joint'], plan['axis'], lever='forward')
    if path.moment() != ('opposes' if moving else 'present'):
        raise ValueError('Cable must oppose rotation or exert a sustained turning moment')


def cues(plan, primary):
    validate(plan, primary)
    grip = GRIPS[plan['contact']][2].format(anchor=plan['anchor'])
    setup = (f"{BASES[plan['position']]} with torso neutral and pulley at chest height to your {plan['anchor']}. "
             f"Hold {grip} at arm's length straight ahead with the cable taut.")
    if plan['mode'] == 'brace':
        return (setup, 'Hold the load still at chest height. Keep hips and shoulders square as the cable pulls sideways.',
                'Isometric trunk anti-rotation in the transverse plane.')
    side = plan['travel']
    return (setup, f'Keep hips square. Rotate your trunk slightly {side} to move the load {side} at chest height, '
            'then return slowly to neutral without bending your elbows.',
            f'Transverse trunk rotation to the {side} and controlled return.')
