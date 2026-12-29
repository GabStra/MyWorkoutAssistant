"""Compile the solver's physical vocabulary into qualitative planning instructions."""
from workout_generator_pkg.library_profiles import validate_inference

from . import carry, rotation
from .physical_frame import COMPOUND_ACTIONS, FIXED_BASES, LoadFrame

POSTURE = {
    'standing': 'Stand', 'kneeling': 'Kneel', 'plank': 'Start in a plank on your hands',
    'hanging': 'Hang', 'seated': 'Sit', 'prone': 'Lie face down', 'supine': 'Lie face up',
    'hinged': 'Hinge forward from standing',
}
PULLEY = {'down': 'low', 'up': 'high', 'forward': 'in front', 'back': 'behind you',
          'left': 'on your left', 'right': 'on your right'}
DIRECTION = {'up': 'up', 'down': 'down', 'forward': 'forward', 'back': 'back',
             'left': 'to the left', 'right': 'to the right'}

# Joint actions are shared across implements, supports and unilateral variants.
COMPOUND_CUES = {
    'horizontal_press': 'Press away from your chest',
    'vertical_press': 'Press overhead',
    'row': 'Draw your elbows back toward your ribs',
    'vertical_pull': 'Draw your elbows down toward your sides',
    'squat': 'Bend at the hips and knees, then push through the floor to rise',
    'lunge': 'Bend both knees, then push through your front foot to rise',
}
MOTION = {'flex': 'flexion', 'extend': 'extension', 'abduct': 'abduction', 'adduct': 'adduction',
          'elevate': 'elevation', 'retract': 'retraction', 'protract': 'protraction'}
ACTIONS = {
    ('elbow', 'extend'): 'Straighten your elbows without moving your upper arms',
    ('elbow', 'flex'): 'Bend your elbows with your upper arms still',
    ('shoulder', 'flex'): 'Raise your arms in front of you from your thighs to shoulder height',
    ('shoulder', 'extend'): 'Draw your straight arms toward your sides',
    ('shoulder', 'abduct'): 'Raise your arms out to the sides with soft elbows',
    ('shoulder', 'adduct'): 'Bring your arms together over your chest with soft elbows',
    ('scapula', 'elevate'): 'Lift your shoulders toward your ears',
    ('scapula', 'retract'): 'Draw your shoulder blades together with straight arms',
    ('scapula', 'protract'): 'Reach through straight arms to spread your shoulder blades',
    ('wrist', 'flex'): 'Curl your palms toward your forearms',
    ('wrist', 'extend'): 'Lift the backs of your hands toward your forearms',
    ('ankle', 'extend'): 'Raise your heels by pressing through the balls of your feet',
    ('hip', 'abduct'): 'Move your right leg out to the side',
    ('hip', 'adduct'): 'Draw your right leg inward',
    ('hip', 'extend'): 'Move your working leg behind you without arching your back',
}
HOLDS = {
    'hip': ('with your thighs raised in front', 'Keep your hips flexed and your legs still', 'Hip flexion'),
    'knee': ('with your heels drawn back', 'Keep your knees bent and your thighs still', 'Knee flexion'),
    'trunk': ('', 'Brace your trunk and keep your spine neutral without moving', 'Neutral trunk'),
}


def _setup(plan, primary, supports, frame):
    position = plan['position']
    parts = [POSTURE[position]]
    roles = plan['supports']
    if position in ('supine', 'prone') and not roles:
        parts.append('on the floor')
    if plan['pattern'] == 'lunge' or (plan['pattern'] == 'squat' and plan['laterality'] == 'unilateral'):
        parts.append('in a split stance with weight on the front foot')
    elif plan['torso'] == 'moving' and plan['laterality'] == 'unilateral' and position == 'standing':
        parts.append('on one leg')
    for slot, role in roles.items():
        caps = supports[slot]['roles'][role]
        surface = {'GYMNASTIC_RINGS': 'rings', 'PULL_UP_BAR': 'the pull-up bar',
                   'RACKED_BAR_SUPPORT': 'the rack', 'BENCH': 'the bench'}.get(caps)
        if role.startswith('bench_'):
            parts.append('on ' + {'bench_flat': 'a flat', 'bench_incline': 'an inclined',
                                  'bench_decline': 'a declined'}[role] + ' bench')
        elif role == 'hang' and surface:
            parts.append('from ' + surface + ' with both hands')
        elif role == 'balance' and surface:
            parts.append('with one hand lightly on ' + surface)
        elif role == 'restrain_ankles':
            parts.append('with ankles secured under the ankle restraint')
        elif role == 'roll_hands':
            parts.append('with both hands on the ab wheel on the floor ahead and your trunk extended')
        elif role == 'suspend_feet':
            parts.append('on the floor with both feet suspended in rings')
        elif role == 'rack_start':
            parts.append('after unracking the bar')
        else:
            raise ValueError('Unsupported contact role')
    if plan['motion'] == 'hold':
        parts.append(HOLDS[plan['joint']][0])
    contact = frame.contact
    if contact == 'torso':
        parts.append('wearing a weight vest')
    elif contact == 'shoulders':
        parts.append('with the barbell across your upper back')
    elif contact == 'pedals':
        parts.append('with both feet on the machine pedals')
    elif contact == 'grip':
        implement = {'DUMBBELL': 'one dumbbell', 'DUMBBELLS': 'two dumbbells',
                     'BARBELL': 'one barbell'}[primary['type']]
        hands = 'one hand' if frame.grips == 1 else 'both hands'
        parts.append('holding ' + implement + ' with ' + hands)
    elif frame.anchor:
        if contact == 'cuff':
            parts.append('with a cable cuff on your right ankle')
        else:
            hands = 'one hand' if frame.grips == 1 else 'both hands'
            parts.append(f'gripping the cable {contact} with {hands}')
        parts.append('and the pulley ' + PULLEY[plan['anchor']])
    elif contact != 'body':
        raise ValueError('Unsupported resistance interface')
    if frame.grips:
        start = {'horizontal_press': 'at chest level',
                 'vertical_press': ('in a front rack at shoulder level'
                                    if primary and primary['type'] == 'BARBELL' else 'at shoulder level'),
                 'vertical_pull': 'overhead',
                 'row': 'with arms hanging straight down' if position == 'hinged' else 'with arms reaching forward',
                 'straight_arm_pull': 'overhead'}.get(plan['pattern'])
        if plan['joint'] == 'elbow' and plan['motion'] == 'extend':
            start = 'with elbows bent' + (' overhead' if plan['travel'] == 'up' else '')
        if plan['joint'] == 'shoulder' and plan['plane'] == 'transverse':
            if plan['position'] in ('standing', 'seated', 'kneeling'):
                start = {'abduct': 'with arms reaching forward at chest height',
                         'adduct': 'with arms open to the side at chest height'}.get(plan['motion'], start)
            elif plan['position'] in ('hinged', 'prone') and plan['motion'] == 'abduct':
                start = 'with arms hanging below your shoulders'
            elif plan['position'] == 'supine' and plan['motion'] == 'adduct':
                start = 'with arms open wide to the sides with soft elbows'
        if plan['motion'] == 'retract':
            start = 'with arms hanging straight down' if position == 'hinged' else 'with arms reaching forward'
        if plan['joint'] == 'wrist':
            start = 'with forearms level and palms ' + ('up' if plan['motion'] == 'flex' else 'down')
        if plan['motion'] == 'protract':
            start = 'with arms extended in front of your chest'
        if start:
            if frame.grips == 1:
                start = start.replace('arms', 'arm').replace('palms', 'palm').replace('elbows', 'elbow')
            # Keep attachment height distinct from the pulley location.
            parts.insert(-1 if frame.anchor else len(parts), start)
    return ' '.join(filter(None, parts)) + '.'


def _compound(pattern):
    first, second = COMPOUND_ACTIONS[pattern]

    def label(action):
        joint, motion, plane = action
        direction = 'horizontal ' if plane == 'transverse' else ''
        return f'{joint} {direction}{MOTION[motion]}'

    start = first[0] if first[1:] == second[1:] else label(first)
    return (start + ' and ' + label(second)).capitalize(), COMPOUND_CUES[pattern]


def _action(plan, frame):
    joint, motion = plan['joint'], plan['motion']
    if motion == 'hold':
        _, instruction, posture = HOLDS[joint]
        return instruction + '. Keep your torso steady.', posture + ' held isometrically.'
    if motion == 'cycle':
        return 'Alternate legs through smooth pedal strokes.', 'Alternating hip and knee flexion and extension.'
    if plan['mode'] != 'effort':
        raise ValueError('Unsupported movement phase')
    if motion == 'compound':
        action, verb = _compound(plan['pattern'])
    else:
        plane = 'horizontal ' if joint == 'shoulder' and plan['plane'] == 'transverse' else ''
        action = joint.capitalize() + ' ' + plane + MOTION[motion]
        if joint == 'ankle':
            action = 'Ankle plantar flexion'
        if 'restrain_ankles' in plan['supports'].values():
            if joint == 'knee':
                verb = 'Lean forward from the knees with hips straight, then flex the knees to pull yourself upright'
            else:
                verb = 'Hinge at the hips, then extend them to return upright'
        elif plan['pattern'] == 'hinge':
            if plan['laterality'] == 'unilateral':
                verb = 'Hinge at the hips with a soft standing knee and free leg reaching back, then stand'
            else:
                verb = 'Push your hips back with soft knees, then extend your hips to stand'
        elif joint == 'shoulder' and motion == 'abduct' and plan['plane'] == 'transverse':
            verb = 'Sweep your arms outward and back across the plane of your chest with soft elbows'
        elif plan['position'] == 'hanging':
            verb = 'With straight arms, draw your upper arms toward your torso to lift your body'
        elif joint == 'ankle' and motion == 'extend' and plan['laterality'] == 'unilateral':
            verb = 'Raise your heel by pressing through the ball of your foot'
        else:
            verb = ACTIONS[joint, motion]
    if frame.grips == 1 and plan['torso'] != 'moving':
        for plural in ('arms', 'elbows', 'hands', 'palms', 'backs', 'shoulders', 'blades'):
            verb = verb.replace(plural, plural[:-1])
        verb = (verb.replace('your arm together', 'your arm inward')
                .replace('with soft elbow', 'with a soft elbow')
                .replace('straight arm,', 'a straight arm,'))
    direction = DIRECTION[plan['travel']]
    endpoint = f'the {frame.contact}' if frame.anchor else 'the load'
    if plan['position'] == 'hanging':
        suffix = ', then lower yourself with control.'
    elif plan['torso'] == 'moving':
        suffix = ' under control.'
        if joint == 'ankle':
            suffix = (', then lower your heel with control.'
                      if plan['laterality'] == 'unilateral' else ', then lower your heels with control.')
        elif frame.anchor:
            suffix = f', drawing the cable {direction} as you rise.'
    else:
        suffix = f', moving {endpoint} {direction}, then return with control.'
    return verb + suffix, action + '.'


# Hand-and-knee support leaves the foot and loaded hand on the same side.
SUPPORTED_FOOT = 'right'
LOADED_HAND = 'right'


def expected_load_side(extra):
    if extra.get('support') == 'hand_knee':
        return 'same' if SUPPORTED_FOOT == LOADED_HAND else 'opposite'
    return extra.get('loadSide', 'none')


def _fixed_cues(plan, frame):
    """With a fixed hand the trunk, rather than a handheld load, travels up."""
    pattern = plan['pattern']
    if pattern == 'row':
        setup = 'Start face up beneath low rings, arms straight, one ring in each hand and heels on the floor.'
        effort = ('Keep your body straight and pull your chest up toward the rings, driving elbows back. '
                  'Lower to straight arms under control.')
    elif pattern == 'vertical_press':
        setup = 'Support yourself upright above the rings on straight arms, rings beside your hips and feet clear.'
        effort = ('Bend your elbows to lower your body within a comfortable range. '
                  'Press down through both rings to raise your torso to straight arms.')
    else:
        surface = 'a stable flat bench' if frame.hands else 'the floor'
        setup = f'Start in a straight plank with both hands on {surface} and toes on the floor.'
        effort = ('Bend your elbows to lower your chest. Keep your body straight and press through '
                  'both hands to raise your torso until your elbows are extended.')
    if frame.contact == 'torso':
        setup = 'Wear a secured weight vest. ' + setup
    return setup, effort, _compound(pattern)[0] + '.'


def compile_cues(plan, primary, supports, *, orientation=True, singular=True):
    """Only validated solver fields may supply instructions. Fail closed on new vocabulary."""
    frame = LoadFrame.parse(plan)
    if plan['travel'] != frame.travel(plan['mode']):
        raise ValueError('Inconsistent planned travel')
    try:
        if plan['pattern'] == 'carry':
            setup, execution, action = carry.cues(plan, primary)
        elif frame.contact in ('body', 'torso') and plan['pattern'] in FIXED_BASES:
            setup, execution, action = _fixed_cues(plan, frame)
        elif frame.contact == 'torso' and plan['mode'] == 'cyclic':
            setup = 'Stand tall wearing a secured weight vest with a clear path ahead.'
            execution = 'Walk forward with steady alternating steps while keeping your trunk upright.'
            action = 'Alternating hip and knee flexion and extension.'
        elif plan['pattern'] in rotation.MODES:
            setup, execution, action = rotation.cues(plan, primary)
        else:
            setup = _setup(plan, primary, supports, frame)
            execution, action = _action(plan, frame)
    except KeyError as exc:
        raise ValueError(f'Unsupported cue component {exc}') from exc
    if 'extension' in plan:
        from .plan_extensions import validate_extension
        validate_extension(plan, primary, supports)
        setup, execution, action = _extended_cues(plan, frame, setup, execution, action)
    if orientation:
        execution = oriented_action(plan, execution, singular=singular)
    cues = dict(setupCue=setup, executionCue=execution, jointAction=action)
    validate_inference(cues)
    return cues


def _extended_cues(plan, frame, setup, execution, action):
    extra = plan['extension']
    kind = extra['kind']
    if kind == 'sequence':
        next_stage = extra['following']
        point = extra['handoff']
        if plan['joint'] == 'elbow':
            setup = setup[:-1] + ' at thigh level.'
            first = 'Curl the load to shoulder height'
        else:
            placement = 'at shoulder height' if point == 'shoulder' else 'at thigh level'
            setup = setup[:-1] + ' ' + placement + '.'
            first = execution.removesuffix(' under control.')
        if next_stage['motion'] == 'compound':
            following, movement = _compound(next_stage['pattern'])
            second = movement.lower()
        else:
            following = next_stage['joint'] + ' ' + MOTION[next_stage['motion']]
            second = ('curl the load to shoulder height' if next_stage['joint'] == 'elbow'
                      else 'lift your shoulders toward your ears')
        execution = f'{first}, then {second}. Lower under control to the start.'
        action = action.rstrip('.') + ' followed by ' + following.lower() + '.'
    elif kind == 'diagonal':
        height = 'low' if 'down' in extra['anchor'] else 'high'
        setup = setup.replace('the pulley ', f'the {height} pulley ')
        vector = ' and '.join(extra['travel'])
        verb = 'Press from chest level' if plan['pattern'] == 'horizontal_press' else 'Draw your elbow toward your ribs'
        execution = f'{verb}, moving the handle {vector}. Reverse the diagonal path under control.'
    elif kind == 'offset':
        foot = 'front foot' if plan['pattern'] != 'hinge' else 'supporting foot'
        side = 'same side as' if extra['loadSide'] == 'same' else 'side opposite'
        setup = setup.replace('with one hand', f'on the {side} your {foot}')
        execution = execution[:-1] + ' without letting your torso twist.'
    elif kind == 'base':
        support = extra['support']
        if support == 'half_kneeling':
            side = 'right' if extra['loadSide'] == 'same' else 'left'
            setup = setup.replace('Kneel', 'Kneel on your left knee with your right foot forward')
            setup = setup.replace('with one hand', f'in your {side} hand')
        elif support == 'long_sit':
            setup = setup.replace('Sit ', 'Sit tall on the floor with legs extended, ')
        elif support == 'hand_knee':
            setup = (f'Hinge forward with left hand and knee on a flat bench, {SUPPORTED_FOOT} foot on the floor '
                     f'and one dumbbell hanging in your {LOADED_HAND} hand.')
        elif support == 'hands_elevated':
            setup = 'Start in a plank with both hands on a flat bench and toes on the floor'
            setup += ' wearing a weight vest.' if frame.contact == 'torso' else '.'
    return setup, execution, action


def oriented_action(plan, execution, *, singular=True):
    """Disambiguate the joint path from the motion of the object in world space."""
    extra = plan.get('extension', {})
    one = plan['gripHands'] == 1
    if singular and one and plan['laterality'] == 'unilateral':
        execution = execution.replace('to the sides', 'to the side').replace('toward your sides', 'toward your side')
    arm, elbow = ('arm', 'elbow') if one else ('arms', 'elbows')
    if extra.get('kind') == 'sequence':
        following = extra['following']
        if plan['pattern'] == 'hinge':
            start = 'Hinge with soft knees to lower the load, then extend your hips to stand.'
            if following['motion'] == 'elevate':
                return start + ' Shrug your shoulders up, then lower only your shoulders while standing.'
            if following['joint'] == 'elbow':
                return start + ' Curl to shoulder height, then straighten your elbows while standing.'
        return execution
    if plan['pattern'] == 'horizontal_press' and plan['gripHands']:
        travel = ' and '.join(extra.get('travel', [plan['travel']]))
        return (f'Press the load {travel} from chest level, drawing your upper {arm} across your chest as you extend '
                f'your {elbow}. Reverse the path under control.')
    if plan['joint'] == 'scapula' and plan['motion'] in ('protract', 'retract'):
        blade = 'blade' if one else 'blades'
        direction = ('away from' if plan['motion'] == 'protract' else 'toward') + ' your spine'
        return (f'Keep your {elbow} straight. Glide your shoulder {blade} {direction} to move the load '
                f"{plan['travel']}, then reverse without swinging your {arm}.")
    if plan['joint'] == 'shoulder' and plan['motion'] == 'abduct' and plan['plane'] == 'transverse':
        return (f'Keep a slight bend in your {elbow} fixed. Sweep your upper {arm} outward and back '
                'at chest height, then reverse under control.')
    return execution
