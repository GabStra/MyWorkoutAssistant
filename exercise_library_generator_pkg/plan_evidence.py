"""Cross-check named mechanics and load transmission separately from blind readings."""
import re

# The torso is proximal to these joints when the hands support the body.
# A mass mounted above the working joint adds no moment to the free segment.
DISTAL = {'hip', 'knee', 'ankle'}
POSTURES = {'seated': 'seated', 'standing': 'standing', 'kneeling': 'kneeling',
            'prone': 'prone', 'supine': 'supine', 'hanging': 'hanging'}
IMPLEMENTS = {'barbell': 'BARBELL', 'cable': 'PLATELOADEDCABLE', 'vest': 'WEIGHTVEST'}


def transfer_questions(plan, primary_type):
    roles = set(plan['supports'].values())
    if (plan['contact'] == 'torso' and plan['joint'] in DISTAL
            and plan['position'] == 'hanging' and roles == {'hang'}
            and plan['torso'] == 'braced' and plan['travel'] == 'stationary'):
        return ['The suspended torso load acts above the working joint and does not load the free limb']
    if (primary_type == 'DUMBBELL' and plan['gripHands'] == 2 and plan['joint'] == 'wrist'):
        return ['Confirm independent wrist clearance and grip width on the single implement']
    return []


def name_conflicts(plan, description, primary_type):
    """Check explicit claims only. A missing qualifier is not a contradiction."""
    name = ' '.join(re.findall('[a-z]+', description['name'].casefold()))
    words = set(name.split())
    reasons = []
    from .phase_kinematics import AXES
    from .plan_cues import MOTION
    # Only an unambiguous single-stage anatomical label can contradict a
    # known working direction. A return or a sequence may contain both.
    motion = plan.get('motion')
    if (motion in AXES and plan.get('mode') == 'effort'
            and plan.get('extension', {}).get('kind') != 'sequence'):
        named = [verb for verb, noun in MOTION.items() if noun in words]
        if len(named) == 1 and AXES[named[0]] == AXES[motion][::-1]:
            reasons.append(f'Named {MOTION[named[0]]} opposes the planned {motion} action')
    for word, posture in POSTURES.items():
        if word == 'standing' and plan['position'] == 'hinged':
            continue
        if word in words and plan['position'] != posture:
            reasons.append(f'Name claims {word} but starting posture is {plan["position"]}')
    for word, kind in IMPLEMENTS.items():
        if word in words and kind != primary_type:
            reasons.append(f'Name claims an unsupported implement ({word})')
    if words & {'dumbbell', 'dumbbells'} and primary_type not in ('DUMBBELL', 'DUMBBELLS'):
        reasons.append('Name claims a dumbbell without a matching implement')
    if words & {'ring', 'rings'} and not set(plan['supports'].values()) & {'hang', 'balance', 'suspend_feet', 'press_support'}:
        reasons.append('Name requires an unplanned ring support')
    if plan['gripHands']:
        for count, claim in [(1, 'one|single'), (2, 'two|both|double')]:
            if (re.search(rf'\b(?:{claim}) (?:hands?|handed|arms?|armed)\b', name)
                    and plan['gripHands'] != count):
                reasons.append('Named limb count conflicts with the load grips')
    if plan['pattern'] in ('squat', 'lunge'):
        if 'front' in words and plan['contact'] == 'shoulders' and 'upper back' in description['setupCue'].lower():
            reasons.append('Anterior loading conflicts with the posterior load position')
        if words & {'reverse', 'walking', 'stepping'} and not re.search(
                r'\b(?:step|stride|walk)\b', description['executionCue'].lower()):
            reasons.append('Name implies a step absent from the movement')
    following = plan.get('extension', {}).get('following', {})
    if ('press' in words and plan['joint'] not in ('multiple', 'elbow', 'knee')
            and following.get('pattern') not in ('horizontal_press', 'vertical_press')):
        reasons.append('Name implies a press but the plan lacks a pushing joint action')
    side = plan.get('extension', {}).get('loadSide')
    if side and ('ipsilateral' if side == 'opposite' else 'contralateral') in words:
        reasons.append('Named load side contradicts the support relationship')
    if words & {'pause', 'paused'} and not re.search(r'\b(?:pause|hold)\b', description['executionCue'].lower()):
        reasons.append('Name implies an unplanned pause')
    # Placement terms describe where the resistance bears, not which muscles work.
    if re.search(r'\b(?:front rack|zercher)\b', name) and not re.search(
            r'\b(?:front rack|front of (?:your |the )?shoulders|crooks? of (?:your |the )?elbows)\b',
            description['setupCue'].lower()):
        reasons.append('Named anterior load placement is absent from the setup')
    if ('back' in words and plan['pattern'] in ('squat', 'lunge')
            and plan['contact'] != 'shoulders' and not words & {'step', 'stepping'}):
        reasons.append('Back loading requires a shoulder-supported load')
    return reasons


def recover_support(description, reading, *, count_balance=False):
    """Fill omitted support evidence from explicit affirmative setup text, never from a plan."""
    if (count_balance and isinstance(reading, dict) and reading.get('conflict') is None
            and reading.get('supports') == ['balance'] and type(reading.get('supportHands')) is int
            and reading['supportHands'] == 0 and reading.get('gripHands') in (0, 1)):
        setup = description['setupCue'].casefold()
        if (re.search(r'\bwith one hand lightly on (?:the )?[^.,;]+[.]?$', setup)
                and not re.search(r'\b(?:not|no|or|instead|without|off|avoid|optional)\b', setup)):
            return dict(reading, supportHands=1)
    if not isinstance(reading, dict) or reading.get('supports') != [] or reading.get('conflict') is not None:
        return reading
    setup = description['setupCue'].casefold()
    match = re.match(r'^(?:sit|lie face (?:up|down)) on an? (flat|inclined?|declined?) bench\b', setup)
    if not match or len(re.findall(r'\bbench\b', setup)) != 1 or re.search(
            r'\b(?:not|no|or|instead|without|off|avoid)\b', setup):
        return reading
    return dict(reading, supports=['bench_' + match[1].removesuffix('d')])
