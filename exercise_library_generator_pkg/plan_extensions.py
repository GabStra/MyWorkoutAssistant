"""Compose additional tasks by contact, support geometry and compatible effort endpoints."""
from .constraint_space import UPPER, links
from .physical_frame import LoadFrame, OPPOSITE, components


PULLEY_ENDPOINTS = {'up': 'HIGH_PULLEY', 'down': 'LOW_PULLEY'}


def _stage(action, single):
    return dict(joint=action.joint, motion=action.motion, plane=action.plane, target=action.target,
                pattern=action.pattern, travel=action.direction, laterality='unilateral' if single else 'bilateral')


def _handoffs(plan):
    """Where can the existing grip end its effort without regripping or relocating?"""
    if plan['pattern'] in ('squat', 'lunge'):
        yield 'shoulder'
        yield 'thigh'
    elif plan['pattern'] == 'hinge':
        yield 'thigh'
    elif plan['joint'] == 'elbow' and plan['motion'] == 'flex':
        yield 'shoulder'


def _start(action):
    if action.pattern == 'vertical_press':
        return 'shoulder'
    if (action.joint, action.motion) in (('elbow', 'flex'), ('scapula', 'elevate')):
        return 'thigh'


def variants(plan, primary):
    """Bound combinations by shared geometry. Each extension is one atomic change."""
    if plan['mode'] != 'effort' or plan['supports'] or plan['supportHands']:
        return
    kind = primary['type'] if primary else None
    free = kind in ('DUMBBELL', 'DUMBBELLS', 'BARBELL')
    line = kind == 'PLATELOADEDCABLE'
    if not (free or line) or plan['contact'] not in ('grip', 'handle', 'rope', 'bar'):
        return
    single = plan['gripHands'] == 1
    if kind == 'DUMBBELL' and not single:
        return
    if plan['position'] == 'standing' and free and plan['travel'] == 'up':
        for point in _handoffs(plan):
            # A rigid bar cannot pass through a split leg or rotate two
            # independent grips from the thighs to an overhead rack.
            if kind == 'BARBELL' and (point == 'shoulder' or plan['laterality'] != 'bilateral'):
                continue
            if plan['pattern'] == 'hinge' and plan['laterality'] != 'bilateral':
                continue
            for action in UPPER:
                if _start(action) == point and action.direction == 'up':
                    yield dict(kind='sequence', handoff=point, following=_stage(action, single))
    if (line and plan['position'] in ('standing', 'kneeling') and plan['anchor'] in ('forward', 'back')
            and plan['pattern'] in ('row', 'horizontal_press') and plan['contact'] == 'handle'
            and 'ADJUSTABLE_PULLEY' in primary.get('capabilities', [])):
        for vertical, endpoint in PULLEY_ENDPOINTS.items():
            if endpoint not in primary['capabilities']:
                continue
            yield dict(kind='diagonal', anchor=[plan['anchor'], vertical],
                       travel=[plan['travel'], OPPOSITE[vertical]])
    if (single and plan['laterality'] == 'unilateral' and plan['position'] == 'standing'
            and plan['pattern'] in ('hinge', 'squat', 'lunge') and free):
        for side in ('same', 'opposite'):
            yield dict(kind='offset', loadSide=side)
    if plan['position'] == 'kneeling' and plan['pattern'] in (
            'vertical_press', 'horizontal_press', 'row', 'vertical_pull', 'straight_arm_pull'):
        if single:
            for side in ('same', 'opposite'):
                yield dict(kind='base', support='half_kneeling', loadSide=side)


def extra_plans(plans, primary, supports):
    for plan in plans:
        for extra in variants(plan, primary):
            yield dict(plan, extension=extra)
        if plan['supports'] or plan['supportHands'] or plan['mode'] != 'effort':
            continue
        if plan['position'] == 'kneeling' and plan['pattern'] in ('vertical_press', 'row', 'vertical_pull'):
            if plan['contact'] in ('handle', 'grip') and not (
                    primary['type'] == 'DUMBBELL' and plan['gripHands'] == 2):
                yield dict(plan, position='seated', extension=dict(kind='base', support='long_sit'))
        if (plan['position'] == 'hinged' and plan['gripHands'] == 1 and plan['contact'] == 'grip'
                and plan['joint'] in ('multiple', 'shoulder', 'scapula')):
            for link in links(supports, 'bench_flat'):
                yield dict(plan, supports=link, supportHands=1,
                           extension=dict(kind='base', support='hand_knee'))
    if primary is None or primary['type'] == 'WEIGHTVEST':
        for link in links(supports, 'bench_flat'):
            yield dict(target='abs', plane='sagittal', position='plank', pattern='isometric',
                       laterality='bilateral', joint='trunk', motion='hold', axis='horizontal',
                       mode='brace', anchor='none', lever='offset', torso='braced', demand='MODERATE',
                       supports=link, supportHands=2, percentage=None, contact='torso' if primary else 'body',
                       gripHands=0, travel='stationary', extension=dict(kind='base', support='hands_elevated'))


def validate_extension(plan, primary, supports):
    """Rebuild the admissible transition from its parent, never trust supplied extra fields."""
    extra = plan['extension']
    if not isinstance(extra, dict):
        raise ValueError('Malformed physical extension')
    parent = {k: v for k, v in plan.items() if k != 'extension'}
    support = extra.get('support')
    if support == 'long_sit':
        parent['position'] = 'kneeling'
    if support == 'hand_knee':
        parent.update(supports={}, supportHands=0)
    if support != 'hands_elevated':
        from .structured_discovery import enumerate_plans
        if parent not in enumerate_plans(primary, supports, expanded=False):
            raise ValueError('Physical extension lacks a valid parent plan')
    if not any(candidate == plan for candidate in extra_plans([parent], primary, supports)):
        raise ValueError('Incompatible effort transition, support or resistance path')
    if extra['kind'] == 'diagonal':
        frame = LoadFrame.parse(dict(plan, anchor=extra['anchor']))
        if frame.work(extra['travel']) != 'opposes':
            raise ValueError('Unresolved diagonal work')


def extension_errors(plan, observed, matches):
    """A single blind reading must establish both components and the ordered stages."""
    extra = plan.get('extension', {})
    kind = extra.get('kind')
    if kind == 'diagonal':
        if components(observed['anchor']) != components(extra['anchor']):
            return ['Missing or contradictory cable direction component']
        if not any(p['mode'] == 'effort' and components(p['travel']) == components(extra['travel'])
                   and matches(plan, p['actions']) for p in observed['phases']):
            return ['Missing diagonal travel during the working action']
    if kind == 'sequence':
        phases = observed['phases']
        efforts = [p for p in phases if p['mode'] == 'effort']
        if len(efforts) != 2:
            return ['Expected two distinct effort phases']
        if any(p['mode'] != 'brace' for p in phases[phases.index(efforts[0]) + 1:phases.index(efforts[1])]):
            return ['The load leaves the handoff before the second effort']
        for stage, phase in zip((plan, extra['following']), efforts):
            actions = {(a['joint'], a['motion']) for a in phase['actions']}
            if stage['pattern'] in ('squat', 'lunge') and not {('hip', 'extend'), ('knee', 'extend')} <= actions:
                return ['Missing hip and knee extension in the rising phase']
            if stage['pattern'] == 'vertical_press' and not (
                    ('elbow', 'extend') in actions and any(j == 'shoulder' and m in ('flex', 'abduct') for j, m in actions)):
                return ['Missing overhead shoulder and elbow effort']
            if (stage['travel'] not in components(phase['travel'])
                    or not matches(stage, phase['actions'])):
                return ['Working actions do not match the ordered effort phases']
    return []
