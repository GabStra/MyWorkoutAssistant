"""Check ordered movement claims against execution cues and the typed load path."""
import re

from .motion_evidence import Motion


def phase_conflicts(facts, decision):
    setup, execution, joint = ((facts.get(k) or '').casefold().replace('-', ' ')
                               for k in ('setupCue', 'executionCue', 'jointAction'))
    # Do not infer simultaneity from a list of actions spanning the whole repetition.
    for phase in re.split(r'\b(?:then|followed by|before|after|subsequently)\b|[.;]', joint):
        if (re.search(r'\b(?:knees?|hips?)\b.{0,24}\bextend(?:s|ing)?\b|\b(?:hip|knee) extension\b', phase)
                and re.search(r'\b(?:simultaneous(?:ly)?|concurrent(?:ly)?|at the same time)\b.{0,22}\bdorsiflex\w*', phase)
                and re.search(r'\b(?:stand|rise|drive through|push through)\b', execution)):
            yield 'Check simultaneous ankle dorsiflexion during the stated leg extension on ascent.'
        if (re.search(r'\b(?:catch|receive|land)\w*\b.{0,32}\b(?:with|in|during) (?:full |triple )extension\b', phase)
                and re.search(r'\b(?:drop|pull|dip|sink) under\b', execution)):
            yield 'The joint summary assigns extension to receiving the load while the body drops under it.'

    parts = re.split(r'\b(?:reverse|retrace)\b', execution, maxsplit=1)
    standing = r'\b(?:stand(?:ing)?|upright stance|fully upright)\b'
    if (len(parts) == 2 and re.search(standing, joint) and not re.search(standing, parts[0])
            and re.search(r'\b(?:to|into) (?:a |the )?(?:kneel\w*|lunge|seated|sitting|half kneeling)\b', parts[0])):
        yield 'The execution reverses from an intermediate position before the stated standing endpoint.'
    if (facts.get('laterality') == 'alternating'
            and re.search(r'\b(?:return|finish|end)\b.{0,16}\b(?:split|staggered) stance\b', execution)
            and not re.search(r'\b(?:switch|alternate|swap|together|change sides)\b', execution)):
        yield 'The repetition ends in a split stance without explaining the required change of sides.'

    path = decision.get('resistance') or {}
    if (path.get('source') == 'anchor' and path.get('mode') == 'effort' and not path.get('travel')
            and re.search(r'\b(?:supine|on (?:your |the )?back)\b', setup)
            and re.search(r'\b(?:hold|grip)\b.{0,32}\b(?:near|at|by|against) (?:the |your )?(?:head|shoulders|chest)\b', setup)
            and re.search(r'\b(?:lift|curl|raise)\w* (?:the |your )?(?:pelvis|hips|legs|knees)\b', execution)
            and not re.search(r'\b(?:pull|press|reach|move|draw|sit up|(?:lift|curl|raise)\w* (?:the |your )?(?:torso|shoulders|chest))\b', execution)):
        yield 'The lower body moves while the cable is held at the supported upper body. Verify resistance reaches the moving segment.'


def observed_conflicts(row, decision, trace, motion=None):
    """Compare explicit claims with the corresponding loaded phase, never the return by default."""
    from .movement_contract import _facts
    from .physical_evidence import SUPPORT, target_conflict

    facts = _facts(row)
    setup, execution, joint = ((facts.get(k) or '').casefold().replace('-', ' ')
                               for k in ('setupCue', 'executionCue', 'jointAction'))
    phase = (decision.get('physicalModel') or {}).get('phase') or {}
    hands = decision.get('contactConstraints') or {}
    requirements = (decision.get('contract') or {}).get('requirements') or {}
    profile = decision.get('profile') or {}
    motion = motion or Motion.read(trace, decision, joint)
    contacts = motion.contacts
    steps = trace['phases']
    positions, actions = set(motion.positions), set(motion.actions)
    targets = set(row.get('muscleGroups') or [])
    patterns = set(facts.get('patterns') or [])
    # Compare available grips with the declared simultaneous demand. An arm
    # count inferred from prose cannot create a second independent load.
    one_hand = (motion.working_arm == hands.get('otherHands') == 'one'
                and profile.get('sharedGrip') == 'unknown')
    if (facts.get('laterality') == 'bilateral' and motion.working_arm in ('one', 'both')
            and hands.get('supportHands') == 'none' and phase.get('segment') in ('hand', 'forearm', 'upper_arm')
            and hands.get('driver') in ('shoulder', 'elbow', 'wrist')
            and motion.coupling == 'free' and motion.available == 1
            and (requirements.get('hand_loads') == 'single'
                 or (profile.get('quantities') == 'one' and motion.working_arm == 'one'))
            and (one_hand or profile.get('sharedGrip') == 'no')
            and not re.search(r'\b(?:alternate\w*|switch\w*|both|each side|other side)\b', setup + ' ' + execution)):
        yield 'One non-shared hand load cannot supply simultaneous resistance to both working arms.'
    if ('horizontal_press' in patterns and 'pull' in actions and actions <= {'pull', 'lower', 'hold'}
            and phase.get('force') == 'ahead' and motion.coupling == 'line'
            and any('upper_back' in s['drivers'] for s in steps)
            and not re.search(r'\b(?:press|push)\w*\b', execution)):
        yield 'The recorded horizontal press conflicts with a pull toward the body against a front anchor.'
    # Being inside a structure establishes location, not a load-bearing contact.
    support = re.search(r'\b(\w+)[ -]supported\b', row.get('name', '').casefold())
    if (support and support[1] in (requirements.get('supports') or [])
            and re.search(rf'\b(?:in|inside|within|between|beside) (?:the |a )?{re.escape(support[1])}\b', setup)
            and hands.get('supportHands') == 'none' and hands.get('assistance') == 'absent'
            and hands.get('torso') == phase.get('torso') == 'free'
            and not re.search(r'\b(?:grip|grasp|lean|touch|rest|brace against|hold onto)\w*\b', setup + ' ' + execution)):
        from .evidence_gaps import Gap
        yield Gap.SUPPORT_CONTACT.value
    if (positions == {'plank'} and actions == {'hold'} and phase.get('mode') == 'brace'
            and motion.coupling in ('none', 'torso_mount') and 'foot_floor' in contacts
            and motion.support == 'floor' and hands.get('torso') == 'free'
            and re.search(r'\b(?:resist(?:s|ing)? (?:trunk |spinal )?(?:flexion|bend(?:ing)? (?:(?:the |your )?(?:trunk|torso|spine) )?forward)|(?:trunk|spinal) flexion resistance)\b', joint)
            and not re.search(r'\b(?:reverse|side|supine|face up|lateral)\b', setup + ' ' + joint)):
        yield 'The horizontal face-down hold resists trunk extension under gravity, not flexion.'
    if (motion.travel == 'roll' and (motion.support == 'implement' or
            (hands.get('supportHands') == 'both' and profile.get('pivot') == 'hands'
             and profile.get('retention') == 'grip' and 'hand_floor' not in contacts))
            and 'pull' in actions and not phase.get('handFixed')
            and re.search(r'\b(?:(?:spinal|lumbar|trunk) extension|extension (?:of|through) the spine|spine extends)\b', joint)
            and re.search(r'\b(?:avoid|without|prevent|keep\w*|stop)\b.{0,65}\b(?:sag\w*|droop\w*|dropping|sink\w*)\b', execution)
            and not re.search(r'\b(?:resist|avoid|prevent|without)\b', joint)):
        yield 'The rolling support requires resisting trunk sag, but the joint description prescribes spinal extension.'
    if (positions == {'supine'} and phase.get('torso') in ('floor', 'back_pad')
            and 'unsupported_trunk' in (facts.get('demands') or [])
            and not re.search(r'\b(?:upper back|hips elevated|bridge|arch off)\b', setup + ' ' + execution)):
        yield SUPPORT
    if positions == {'hanging'}:
        if ('pull' in actions and 'BACK_LOWER_BACK' in targets and not joint
                and not re.search(r'lumbar|spine|spinal|trunk extension', joint + ' ' + execution)):
            yield 'The suspended pull lists the lower back as primary without any loaded trunk motion.'
        if (phase.get('joint') == 'hip' and actions & {'raise', 'flex'} and targets and targets <= {'FRONT_ABS', 'FRONT_OBLIQUES'}
                and (re.search(r'(torso|trunk) (steady|still|fixed)', execution)
                     or (hands.get('driver') == 'hip' and motion.working_arm == 'neither'
                         and re.search(r'stabili\w*|steady|stable', execution + ' ' + joint)))
                and not re.search(r'pelvi|spinal|curl|trunk flexion', execution + ' ' + joint)):
            yield target_conflict('hip')
    if ('worn' in contacts and contacts <= {'worn', 'foot_floor'} and 'grip' in joint
            and re.search(r'\barms? (?:relaxed|loose)\b', setup)):
        yield 'Grip stabilization is assigned despite relaxed arms and only a torso-mounted load.'
    if (facts.get('bench') == 'incline' and phase.get('torso') == 'back_pad'
            and re.search(r'arms? hang\w* (?:straight )?down', setup)
            and re.search(r'shoulder held in (?:slight )?flexion', joint)):
        yield 'A vertically hanging arm lies behind the reclined torso, inconsistent with held shoulder flexion.'
    if ('free_bar' in contacts and 'carry' in patterns
            and re.search(r'\bbar(?:bell)? at (?:your |the )?sides\b', setup)):
        yield 'One rigid bar cannot occupy independent positions at both sides during the carry.'

    pushing = any(s['action'] == 'push' and s['elbows'] == 'straight' for s in steps)
    hand_support = (positions == {'supported'} and 'foot_floor' not in contacts
                    or re.search(r'hands .{0,32}behind (?:the |your )?hips', setup))
    if (hand_support and pushing and any(s['elbows'] == 'bent' for s in steps)
            and contacts & {'rings', 'bench', 'parallel_support'} and patterns & {'horizontal_press', 'isolation'}):
        yield 'Pressing the body up from hand supports moves both shoulder and elbow in a vertical compound press.'
    # A partial press can extend the elbows without reaching a straight-arm endpoint.
    if positions <= {'plank', 'supine'} and any(
            s['action'] == 'push' and 'chest' in s['drivers']
            and (s['elbows'] == 'straight' or 'triceps' in s['drivers']) for s in steps):
        coupled = any(pair in {('flex', 'adduct'), ('extend', 'abduct')} for pair in motion.joint_pairs)
        if coupled or re.search(r'\belbow flexion (?:with|and) (?:horizontal shoulder|shoulder horizontal) adduction\b', joint):
            yield 'The chest press pairs horizontal shoulder adduction with elbow extension, not elbow flexion.'
        # Elbow extension identifies the press half even if the summary starts on descent.
        reversed_press = ('extend', 'extend') in motion.joint_pairs
        if reversed_press or re.search(r'\bshoulders? extends? to press\b', joint):
            yield 'Shoulder extension conflicts with pressing away from the chest in this position.'
    if (any(s['action'] == 'pull' and s['elbows'] == 'bent' for s in steps)
            and re.search(r'elbows? extend\w*[^.;]*(?:pull|draw)\w*', joint)
            and not re.search(r'\b(?:then|return|lower|flex\w*)\b', joint)):
        yield 'The pull ends with bent elbows but its joint claim describes elbow extension.'
