"""Prespecified transfer cases. No outcome or expected finding is sent to the validator."""


def challenges():
    rows = []

    def add(key, name, muscles, setup, action, joint, change, reason, gear=None):
        control = dict(name=name, gear=gear or [], primary=muscles.split(),
                       tracking='WEIGHT' if gear else 'BODY_WEIGHT', setupCue=setup,
                       executionCue=action, jointAction=joint)
        rows.append(dict(key=key, principle='equipment_transfer' if gear else 'family_transfer',
                         control=control, change=change, reason=reason))

    add('a1', 'Lateral Shuffle', 'BACK_GLUTEAL FRONT_QUADRICEPS',
        'Start standing with feet apart and knees slightly bent.',
        'Push sideways off the trailing leg, step the leading foot out and bring the other foot across the floor to follow.',
        'Alternate lateral hip abduction and adduction with knee flexion.',
        dict(setupCue='Stand with both feet fixed to the floor throughout the movement.'),
        'Both feet must stay fixed despite the required lateral steps.')
    add('a2', 'Carioca Crossover Steps', 'FRONT_ADDUCTORS BACK_GLUTEAL',
        'Stand upright with clear floor space to the side.',
        'Travel sideways by crossing the trailing foot in front and then behind on alternate steps.',
        'Alternate hip adduction and abduction with pelvic rotation.',
        dict(executionCue='Keep both feet planted without crossing and rotate the pelvis in place.'),
        'The cue rules out the defining crossover steps and sideways travel.')
    add('a3', 'Prone Reverse Snow Angels', 'BACK_DELTOIDS BACK_UPPER_BACK',
        'Lie face down, arms by the sides and hands just above the floor.',
        'Sweep both arms in a wide arc toward overhead and back, keeping the hands off the floor.',
        'Shoulder abduction then adduction with scapular rotation.',
        dict(setupCue='Lie face up, arms by the sides and hands just above the floor.'),
        'Face-up setup contradicts the prone orientation.')
    add('a4', 'Forearm Wall Slides', 'FRONT_DELTOIDS BACK_TRAPEZIUS',
        'Stand facing a wall with both forearms against it and elbows bent.',
        'Slide both forearms upward along the wall and back down while maintaining contact.',
        'Shoulder elevation with scapular upward rotation then controlled lowering.',
        dict(setupCue='Stand facing away from the wall two arm lengths from it and keep feet planted.'),
        'The wall is out of reach throughout the specified slide.')
    add('a5', 'Finger Tendon Glides', 'FRONT_FOREARM BACK_FOREARM',
        'Sit with forearm supported, wrist neutral and fingers straight.',
        'Bend the fingers into a hook, close the fist, then open the hand fully.',
        'Finger flexion then extension with the wrist held still.',
        dict(executionCue='Keep the fingers straight and still throughout and bend only the wrist.'),
        'The execution prevents the required finger movement.')
    for site, support, role in [('rack', 'Squat Rack', 'a rack upright'), ('ring', 'Rings', 'one suspended ring')]:
        for task, name, target, action, joint in [
                ('curl', 'Single-Arm Cable Curl', 'FRONT_BICEPS', 'Curl the right hand toward the shoulder with elbow at the side, then lower.', 'Elbow flexion then extension.'),
                ('raise', 'Single-Arm Cable Lateral Raise', 'FRONT_DELTOIDS', 'Raise the right arm out to the side to shoulder level, then lower.', 'Shoulder abduction then adduction.')]:
            setup = f'Stand beside the low pulley. Lightly grip {role} with the left hand for balance.'
            add(site + task, name + ' with ' + site.title() + ' Support', target,
                setup + ' Hold the single cable handle in the right hand.', action, joint,
                dict(setupCue=setup + ' Keep both hands on the rope attachment throughout, without releasing the support.'),
                'A separate left hand support plus two required rope grips exceed two hands.',
                ['Cable', support])
    return rows
