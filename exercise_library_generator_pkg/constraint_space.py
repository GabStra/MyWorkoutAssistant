"""Compose joint actions with contact, posture, force and support constraints.

Directions are dominant components, not measurements of joint torque. This
conservative search space intentionally omits unknown load paths.
"""
from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import product

from .mechanics import PHYSICS
from .physical_frame import FIXED_BASES, OPPOSITE, world_direction


@dataclass(frozen=True)
class Action:
    joint: str
    motion: str
    plane: str
    target: str
    direction: str  # distal displacement relative to an upright torso
    pattern: str = 'isolation'
    spreads: bool = False


# Anatomical actions are independent of implements and support slots. A rigid
# grip can translate and rotate but cannot change the spacing between hands.
UPPER = (
    Action('shoulder', 'flex', 'sagittal', 'shoulders', 'up'),
    Action('shoulder', 'abduct', 'frontal', 'shoulders', 'up', spreads=True),
    Action('shoulder', 'adduct', 'transverse', 'chest', 'forward', spreads=True),
    Action('shoulder', 'abduct', 'transverse', 'shoulders', 'back', spreads=True),
    Action('shoulder', 'extend', 'sagittal', 'back', 'down', 'straight_arm_pull'),
    Action('scapula', 'elevate', 'frontal', 'traps', 'up'),
    Action('scapula', 'retract', 'transverse', 'back', 'back'),
    Action('scapula', 'protract', 'transverse', 'chest', 'forward'),
    Action('elbow', 'flex', 'sagittal', 'biceps', 'up'),
    Action('elbow', 'extend', 'sagittal', 'triceps', 'up'),
    Action('elbow', 'extend', 'sagittal', 'triceps', 'down'),
    Action('wrist', 'flex', 'sagittal', 'forearms', 'up'),
    Action('wrist', 'extend', 'sagittal', 'forearms', 'up'),
    Action('multiple', 'compound', 'transverse', 'chest', 'forward', 'horizontal_press'),
    Action('multiple', 'compound', 'sagittal', 'shoulders', 'up', 'vertical_press'),
    Action('multiple', 'compound', 'sagittal', 'back', 'back', 'row'),
    Action('multiple', 'compound', 'sagittal', 'back', 'down', 'vertical_pull'),
)
LOWER = (
    Action('multiple', 'compound', 'sagittal', 'quads', 'up', 'squat'),
    Action('multiple', 'compound', 'sagittal', 'glutes', 'up', 'lunge'),
    Action('hip', 'extend', 'sagittal', 'glutes', 'up', 'hinge'),
    Action('hip', 'extend', 'sagittal', 'hamstrings', 'up', 'hinge'),
    Action('ankle', 'extend', 'sagittal', 'calves', 'up'),
)


def links(supports, *roles):
    for slot, item in supports.items():
        for role in roles:
            if role in item['roles']:
                yield {slot: role}


def postures(supports):
    for position in ('standing', 'kneeling', 'hinged', 'supine'):
        yield position, {}
    for link in links(supports, 'bench_flat', 'bench_incline', 'bench_decline'):
        for position in ('seated', 'supine', 'prone'):
            yield position, link


def proposal(action, interface, position, support, *, hands=0, torso='braced',
             anchor='none', side='bilateral', mode='effort', percentage=None):
    tilted = position in ('hinged', 'prone', 'supine', 'plank')
    axis = 'vertical' if action.plane == 'transverse' and not tilted else 'horizontal'
    return dict(target=action.target, plane=action.plane, position=position,
                pattern=action.pattern, laterality=side, joint=action.joint, motion=action.motion,
                axis=axis, mode=mode, interface=interface, anchor=anchor, lever='offset',
                torso=torso, demand='MODERATE' if action.joint != 'multiple' else 'HIGH',
                supports=support, supportHands=hands, percentage=percentage)


def upper_paths(coupling, interfaces, supports, independent):
    for interface, (position, support), action in product(interfaces, postures(supports), UPPER):
        contact, n = interface.rsplit('_', 1)
        if contact not in ('grip', 'handle', 'rope', 'bar'):
            continue
        if coupling == 'rigid' and (n != '2' or position == 'prone'):
            continue
        if action.spreads and n == '2' and not independent:
            continue
        direction = world_direction(action.direction, position)
        if not direction or (coupling != 'line' and direction != 'up'):
            continue
        if position == 'seated' and action.direction == 'down' and action.pattern != 'vertical_pull':
            continue
        if (action.joint == 'scapula' and action.motion == 'elevate' and coupling != 'line'
                and set(support.values()) & {'bench_incline', 'bench_decline'}):
            continue
        if coupling == 'free' and position == 'prone' and 'bench_flat' in support.values():
            continue
        if (coupling == 'rigid' and position == 'kneeling' and action.pattern == 'isolation'
                and action.joint in ('shoulder', 'elbow', 'wrist', 'scapula') and action.motion != 'extend'):
            continue
        anchor = OPPOSITE[direction] if coupling == 'line' else 'none'
        side = 'unilateral' if n == '1' else 'bilateral'
        torso = 'resting' if position in ('supine', 'prone') else 'braced'
        if coupling == 'rigid' and action.pattern in ('horizontal_press', 'vertical_press') and (support or position == 'standing'):
            racks = [link for link in links(supports, 'rack_start') if not (link.keys() & support.keys())]
            if racks:
                for rack in racks:
                    yield proposal(action, interface, position, {**support, **rack}, anchor=anchor, torso=torso, side=side)
                continue
        yield proposal(action, interface, position, support, anchor=anchor, torso=torso, side=side)
        if n == '1' and not support and position in ('standing', 'hinged'):
            for link in links(supports, 'balance'):
                yield proposal(action, interface, position, link, anchor=anchor, side=side, hands=1)


def axial_paths(coupling, interfaces, supports):
    # A hand load follows the trunk through the lower chain only when the
    # trunk travels. It never directly resists a distal swinging leg.
    body = coupling in ('none', 'torso_mount')
    for interface in interfaces:
        if coupling == 'rigid' and interface != 'grip_2':
            continue
        if coupling == 'line' and interface not in ('handle_1', 'rope_2', 'bar_2'):
            continue
        free_hand = not interface.endswith('_2')
        options = [({}, 0)] if coupling != 'none' else []
        if free_hand:
            options.extend((s, 1) for s in links(supports, 'balance'))
        if coupling == 'rigid':
            options.extend((s, 0) for s in links(supports, 'rack_start'))
        for action, (support, hands) in product(LOWER, options):
            sides = ['unilateral'] if action.pattern == 'lunge' else ['bilateral', 'unilateral']
            if coupling == 'rigid' and action.pattern != 'lunge':
                sides = ['bilateral']
            for side in sides:
                if action.joint == 'ankle' and side == 'unilateral' and not free_hand and not hands:
                    continue
                # Coarse effective-mass estimates by moving segments, not
                # measured loads. A balancing hand is not a suspension point.
                pct = 65 if action.joint == 'hip' else 95 if action.joint == 'ankle' else 85
                yield proposal(action, interface, 'standing', support, hands=hands, torso='moving',
                               anchor='down' if coupling == 'line' else 'none', side=side,
                               percentage=pct if body else None)


def supported_paths(interface, supports):
    for action in UPPER:
        for position, role, hands, percentage in FIXED_BASES.get(action.pattern, ()):
            for link in links(supports, role) if role else [{}]:
                if link or interface == 'torso_0':
                    yield proposal(action, interface, position, link, hands=hands,
                                   torso='moving', percentage=percentage)
    if interface == 'torso_0':
        gait = Action('multiple', 'cycle', 'sagittal', 'quads', 'up', 'locomotion')
        yield proposal(gait, interface, 'standing', {}, side='alternating', mode='cyclic')
    # Fixed hands reverse the moving segment. The trunk rises while the
    # hands remain at their suspension points.
    for link in links(supports, 'hang'):
        for action in UPPER:
            if action.direction == 'down' and action.target == 'back':
                yield proposal(action, interface, 'hanging', link, hands=2,
                               torso='moving', percentage=100)
        for joint, target in [('hip', 'abs')]:
            action = Action(joint, 'hold', 'sagittal', target, 'up', 'isometric')
            yield proposal(action, interface, 'hanging', link, hands=2, mode='brace')
    for link in links(supports, 'restrain_ankles'):
        for joint, motion, target in [('knee', 'flex', 'hamstrings'), ('hip', 'extend', 'glutes')]:
            action = Action(joint, motion, 'sagittal', target, 'up')
            yield proposal(action, interface, 'kneeling', link, torso='moving',
                           percentage=85 if joint == 'knee' else 65)
    for role, hands in [('roll_hands', 2), ('suspend_feet', 0)]:
        for link in links(supports, role):
            for position in (['kneeling', 'standing'] if hands else ['plank']):
                action = Action('trunk', 'hold', 'sagittal', 'abs', 'up', 'isometric')
                yield proposal(action, interface, position, link, hands=hands, mode='brace')


def proposals(primary, supports, vocabulary):
    coupling = PHYSICS[primary['type']][1] if primary else 'none'
    interfaces = vocabulary['interface']
    if coupling == 'constrained':
        action = Action('multiple', 'cycle', 'sagittal', 'quads', 'up', 'locomotion')
        for position in ('seated', 'standing'):
            yield proposal(action, 'pedals_0', position, {}, side='alternating', mode='cyclic')
        return
    if coupling in ('rigid', 'line', 'free'):
        independent = coupling == 'free' and PHYSICS[primary['type']][2] == 2
        yield from upper_paths(coupling, interfaces, supports, independent)
    if 'cuff_0' in interfaces:
        # A distal attachment transfers tension directly to the swinging limb.
        for motion, plane, target, anchor in (
                ('extend', 'sagittal', 'glutes', 'forward'),
                ('abduct', 'frontal', 'glutes', 'left'),
                ('adduct', 'frontal', 'adductors', 'right')):
            action = Action('hip', motion, plane, target, OPPOSITE[anchor])
            for support in [{}, *links(supports, 'balance')]:
                yield proposal(action, 'cuff_0', 'standing', support, hands=len(support),
                               side='unilateral', anchor=anchor)
    if coupling in ('none', 'torso_mount'):
        yield from supported_paths(interfaces[0], supports)
    yield from axial_paths(coupling, interfaces, supports)


def diverse(plans, limit=80):
    """Bound prompt size without exhausting it on one action or support."""
    groups = defaultdict(deque)
    for plan in plans:
        extra = plan.get('extension', {})
        groups[plan['pattern'], plan['joint'], plan['motion'], plan['target'],
               extra.get('kind'), extra.get('support')].append(plan)
    # Interleave the ends of each group so a large support catalogue does
    # not crowd later attachment types out of the bounded selection.
    for key, queue in groups.items():
        ordered = deque()
        while queue:
            ordered.append(queue.popleft())
            if queue:
                ordered.append(queue.pop())
        groups[key] = ordered
    while groups and limit:
        for key in list(groups):
            yield groups[key].popleft()
            if not groups[key]:
                del groups[key]
            limit -= 1
            if not limit:
                return
