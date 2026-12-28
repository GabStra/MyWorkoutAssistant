"""Review material assumptions in the trace that the instructions never establish."""
import re

from .motion_evidence import cue_relations
from .movement_contract import _affirmative_cues, _facts


def concerns(row, plan, items, report):
    key = row['id']
    identity = report.get('physicalIdentities', {}).get(key) or {}
    steps = report.get('movementCycles', {}).get(key, {}).get('transitions') or []
    facts = _facts(row)
    if not steps or not facts:
        return []  # Missing traces and profiles have separate gates.
    gear = plan.get('equipment', {})
    movement = plan.get('movement', {})
    implement = items.get(row.get('equipmentId'), {}).get('type')
    setup, execution = (facts.get(k) or '' for k in ('setupCue', 'executionCue'))
    cues = _affirmative_cues(facts)
    # A reset or a destination cannot supply the initial state.
    first = re.split(r'\b(?:then|return|until|reverse)\b|[.;]', execution, maxsplit=1, flags=re.I)[0]
    start = _affirmative_cues(dict(setupCue=setup, executionCue=first))
    relations = cue_relations(setup, first)
    position = identity.get('position', movement.get('position'))
    step = steps[0]
    before, after = (step.get(k, {}).get('elbows') for k in ('start', 'end'))
    issues = []
    if ('elbow' in identity.get('fixed', ()) and {before, after} == {'bent', 'straight'}
            and re.search(r'\b(?:straight (?:arms?|elbows?)|(?:arms?|elbows?) (?:stay |kept |remain )?straight)\b',
                          _affirmative_cues(dict(executionCue=first)))):
        issues.append('Trace changes an elbow identified as fixed')
    if (before, after) == ('bent', 'straight') and not re.search(
            r'\b(?:(?:bent|flexed) (?:arms?|elbows?)|(?:arms?|elbows?) (?:bent|flexed)|'
            r'bend (?:your |the )?elbows?|lower|descend|racked|elbows? forward|wrists? stacked over elbows?|'
            r'(?:chest|shoulder) (?:height|level)|(?:from|at|against) (?:your |the )?(?:chest|shoulders?))\b', start):
        issues.append('Establish the bent arm start or initial descent before extension')
    if (movement.get('joint') == 'shoulder' and movement.get('motion') == 'adduct'
            and not re.search(r'\b(?:open|wide|apart|outstretched|sides?|spread|abducted|lateral)\b', start)):
        issues.append('Establish the arm position before drawing inward')
    if position == 'hanging':
        if (['hip', 'flexion'] in identity.get('actions', ()) and 'knee' in identity.get('fixed', ())
                and not any(f.actor == 'knee' and f.action == 'angle' for f in relations)
                and not re.search(r'\b(?:straight|bent|extended|flexed) (?:legs|knees)\b', start)):
            issues.append('Specify the knee angle that determines the suspended leg lever')
        if ('rings' in identity.get('contacts', ()) and ['elbow', 'flexion'] in identity.get('actions', ())
                and not re.search(r'\b(?:rings?|palms?) (?:turned|turning|facing) (?:in|out|forward|back)\b', start)
                and not any(f.action == 'grip' for f in relations)):
            issues.append('Specify hand orientation or rotation on freely rotating grips')

    if position == 'supine' and identity.get('support') == 'floor' and implement == 'BARBELL' and identity.get('loadSite') != 'hips':
        if not re.search(r'\b(?:unrack\w*|hand ?off|spotter|roll\w*|bridge\w*|pins|supports)\b', start):
            issues.append('Explain how to acquire the rigid load from floor support')
    if position == 'prone' and identity.get('support') == 'bench' and implement in {
            'BARBELL', 'DUMBBELL', 'DUMBBELLS'}:
        if identity.get('bench') == 'flat' and not re.search(r'\b(?:clear(?: of)?|clears|above|off) (?:the )?(?:floor|ground)\b', cues):
            issues.append('Verify load clearance above the floor at full reach')
        if step.get('start', {}).get('owner') == 'shared' and not re.search(
                r'\b(?:past|beyond|around|clear of|over) (?:the )?(?:pad|bench|edge|end)\b', cues):
            issues.append('Explain how the shared load clears the torso support')
    if gear.get('anchor') == 'back' and gear.get('gripHands') == 2 and movement.get('travel') == 'forward':
        if not re.search(r'\b(?:around|outside|either side of|over|clear of) (?:your |the )?(?:torso|body|shoulders?|arms?|sides?)\b', cues):
            issues.append('Describe the two-hand cable route around the torso')
        if identity.get('support') == 'bench' and not re.search(r'\b(?:around|above|over|clear of|past) (?:the )?(?:bench|pad|backrest)\b', cues):
            issues.append('Describe cable clearance around the backrest')
    return issues
