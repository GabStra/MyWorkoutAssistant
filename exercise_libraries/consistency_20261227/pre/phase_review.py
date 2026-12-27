"""Check ordered movement claims against execution cues and the typed load path."""
import re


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


def observed_conflicts(row, decision, trace):
    """Compare explicit claims with the corresponding loaded phase, never the return by default."""
    from .movement_contract import _facts
    from .physical_evidence import SUPPORT, target_conflict

    facts = _facts(row)
    setup, execution, joint = ((facts.get(k) or '').casefold().replace('-', ' ')
                               for k in ('setupCue', 'executionCue', 'jointAction'))
    phase = (decision.get('physicalModel') or {}).get('phase') or {}
    contacts = set(trace['contacts'])
    steps = trace['phases']
    positions = {s['position'] for s in [trace, *steps]}
    actions = {s['action'] for s in steps}
    targets = set(row.get('muscleGroups') or [])
    patterns = set(facts.get('patterns') or [])
    if (positions == {'supine'} and phase.get('torso') in ('floor', 'back_pad')
            and 'unsupported_trunk' in (facts.get('demands') or [])
            and not re.search(r'\b(?:upper back|hips elevated|bridge|arch off)\b', setup + ' ' + execution)):
        yield SUPPORT
    if positions == {'hanging'}:
        if ('pull' in actions and 'BACK_LOWER_BACK' in targets and not joint
                and not re.search(r'lumbar|spine|spinal|trunk extension', joint + ' ' + execution)):
            yield 'The suspended pull lists the lower back as primary without any loaded trunk motion.'
        if (phase.get('joint') == 'hip' and targets and targets <= {'FRONT_ABS', 'FRONT_OBLIQUES'}
                and re.search(r'(torso|trunk) (steady|still|fixed)', execution)
                and not re.search(r'pelvi|spinal|curl', execution)):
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
    if pushing and positions <= {'plank', 'supine'} and 'chest' in {m for s in steps for m in s['drivers']}:
        claim = (decision.get('reconciliation') or {}).get('evidence', {}).get('claim') or {}
        coupled = any((claim.get('elbow_' + k), claim.get('shoulder_' + k))
                      in {('flex', 'adduct'), ('extend', 'abduct')} for k in ('first', 'return'))
        if coupled or re.search(r'\belbow flexion (?:with|and) (?:horizontal shoulder|shoulder horizontal) adduction\b', joint):
            yield 'The chest press pairs horizontal shoulder adduction with elbow extension, not elbow flexion.'
        if re.search(r'shoulders? extend(?:s)? to press', joint):
            yield 'Shoulder extension conflicts with pressing away from the chest in this position.'
    if (any(s['action'] == 'pull' and s['elbows'] == 'bent' for s in steps)
            and re.search(r'elbows? extend\w*[^.;]*(?:pull|draw)\w*', joint)
            and not re.search(r'\b(?:then|return|lower|flex\w*)\b', joint)):
        yield 'The pull ends with bent elbows but its joint claim describes elbow extension.'
