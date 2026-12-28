"""Qualitative load paths in body coordinates (+forward, +left, +up).

A direction describes a component, not a measured angle. We never infer a
moment magnitude, or extrapolate an instantaneous dead point over a full rep.
"""
from dataclasses import asdict, dataclass
import re

from .mechanics import SECOND_LINE, equipment_facts
from .movement_contract import _facts

VECTORS = {
    'forward': (1, 0, 0), 'back': (-1, 0, 0), 'left': (0, 1, 0),
    'right': (0, -1, 0), 'up': (0, 0, 1), 'down': (0, 0, -1),
}
DIRECTIONS = {
    'forward': r'forward(?:s)?|ahead|anterior(?:ly)?|in front',
    'back': r'back(?:ward)?s?|behind|posterior(?:ly)?|rearward',
    'up': r'up(?:ward)?s?|above|overhead|vertically higher',
    'down': r'down(?:ward)?s?|below|beneath|vertically lower',
    'left': r'(?:to (?:the |your )?)?left', 'right': r'(?:to (?:the |your )?)?right',
}


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def _cross(a, b):
    return tuple(a[i-2] * b[i-1] - a[i-1] * b[i-2] for i in range(3))


@dataclass(frozen=True)
class LoadPath:
    source: str
    contact: str
    mode: str
    force: str | None
    travel: str | None
    joint: str | None
    axis: str | None
    lever: str | None = None

    def work(self):
        if self.mode not in ('effort', 'eccentric') or not (self.force and self.travel):
            return 'unknown'
        power = _dot(VECTORS[self.force], VECTORS[self.travel])
        return 'assists' if power > 0 else 'opposes' if power < 0 else 'unresolved'

    def moment(self):
        if not self.force:
            return 'unknown'
        force = VECTORS[self.force]
        if self.axis == 'vertical' and abs(force[2]) == 1:
            return 'zero_about_axis'
        if not self.lever:
            return 'unknown'
        radius = VECTORS[self.lever]
        torque = _cross(radius, force)
        if not any(torque):
            return 'zero_at_posture'
        if not self.travel:
            return 'present'
        rotation = _cross(radius, VECTORS[self.travel])
        sign = _dot(torque, rotation)
        return 'assists' if sign > 0 else 'opposes' if sign < 0 else 'unresolved'


def _direction(text):
    hits = {key for key, pattern in DIRECTIONS.items() if re.search(rf'\b(?:{pattern})\b', text)}
    return next(iter(hits)) if len(hits) == 1 else None


def _anchor(setup):
    """Use explicit pulley position first. A facing direction alone is insufficient."""
    positions = set()
    # An explicit line of pull is more informative than pulley height alone.
    line = re.search(r'\b(?:cable|tension|line) pulls? (?:the (?:hand|handle) )?([^.,;]*)', setup)
    if line and (direction := _direction(line[1])):
        return direction
    for match in re.finditer(r'\b(?:pulley|anchor|cable outlet|cable origin|cable (?:attached|anchored|fixed))\b([^.,;]*)', setup):
        clause = re.split(r' and (?=(?:grip|hold|keep|stand|sit|place|face|pull|push|bend)\b)', match[1])[0]
        # Do not mistake the side of a working hand for the line of pull.
        clause = re.sub(r'\b(?:left|right) (?=hand|shoulder|ankle|arm|elbow)', '', clause)
        if re.search(r'\b(?:behind|in front|ahead|above|below|beneath|overhead|to (?:your |the )?(?:left|right))\b', clause):
            direction = _direction(clause)
            if not direction:
                return None
            positions.add(direction)
    if not positions and re.search(r'\b(?:face|facing) (?:the )?(?:pulley|cable|stack) (?:at|set at) (?:chest|elbow|shoulder) height', setup):
        return 'forward'
    if not positions and re.search(r'\b(?:face|facing) away from (?:the )?(?:pulley|cable|stack) (?:at|set at) (?:chest|elbow|shoulder) height', setup):
        return 'back'
    if not positions:
        if re.search(r'\b(?:high (?:pulley|cable)|(?:pulley|cable) (?:set |anchored )?high)\b', setup):
            positions.add('up')
        if re.search(r'\b(?:low (?:pulley|cable)|(?:pulley|cable) (?:set |anchored )?low)\b', setup):
            positions.add('down')
    return next(iter(positions)) if len(positions) == 1 else None


def _travel(action):
    # Extract the displacement of the contact, not a joint name, posture or return.
    for match in re.finditer(
            r'\b(?:pull|push|move|press|drive|draw|curl|lift|raise|slide|sweep|extend|bring|lower) '
            r'(?:(?:the|your|one|both|working|left|right|cable|single|free|loaded) )*'
            r'(?:handle|rope|hand|grip|weight|arm|fist|foot|ankle|heel|bar|dumbbell|load)s?\b'
            r'([^.,;]*)', action):
        clause = re.split(r'\b(?:from|while|until|without|keeping|with|by|then|before|and)\b', match[1])[0]
        direction = _direction(clause)
        if direction:
            return direction
    # Intransitive direction cues are common when the implement is already held.
    match = re.search(r'\b(?:pull|push|press|drive|curl|draw|move) (?:straight |directly )?'
                      r'(upwards?|downwards?|forward|backward|up|down|back)\b', action)
    return _direction(match[1]) if match else None


def _mode(action, joint, contact):
    if re.search(r'\b(?:assisted|assistance|counterbalance|unload)\b', action):
        return 'assistance'
    if re.search(r'\b(?:eccentric(?:ally)?|negative|yielding|lower under control|resist the return|'
                 r'control the descent|controlled lowering|slowly lower|let the|allow the)\b', action):
        return 'eccentric'
    if re.search(r'\b(?:isometric|static|hold still|without moving)\b', action + ' ' + joint):
        return 'brace'
    if contact == 'torso' and re.search(r'\b(?:brace|braced|stabilize|anti rotation|resist rotation)\b', action + ' ' + joint):
        return 'brace'
    return 'effort'


def _geometry(setup, joint, phase):
    axis = phase.get('axis')
    driver = phase.get('joint')
    if re.search(r'\b(?:stand|standing|upright|sit tall)\b', setup) and not re.search(
            r'\b(?:lean|incline|hinge|bent over|tilt)\b', setup):
        if re.search(r'\b(?:trunk|torso|spinal) (?:axial )?rotation|rotate (?:the |your )?(?:trunk|torso)', joint):
            driver, axis = 'trunk', 'vertical'
        if (re.search(r'\b(?:internal|external) rotation', joint)
                and re.search(r'\b(?:shoulder|glenohumeral)\b', joint)
                and re.search(r'\b(?:elbow.{0,18}at (?:the |your )?side|upper arm (?:vertical|at (?:the |your )?side))', setup)):
            driver, axis = 'shoulder', 'vertical'
    lever = None
    if 'elbow' in joint and re.search(r'\b(?:fixed elbow|elbow fixed|upper arm (?:still|vertical|at the side))', setup):
        match = re.search(r'\bforearm (?:is |points? |pointing |extended )?([^.,;]*)', setup)
        if match:
            lever = _direction(match[1])
            driver = 'elbow'
    return driver, axis, lever


def _interfaces(setup, action, caps, contacts):
    reasons = []
    combined = setup + ' ' + action
    for interface, pattern, capability in (
            ('single handle', r'\b(?:single|rigid|d shaped|d) (?:cable )?handle\b', 'SINGLE_HANDLE_ATTACHMENT'),
            ('rope', r'\brope\b', 'ROPE_ATTACHMENT')):
        if re.search(pattern, combined) and capability not in caps and not re.search(
                r'\b(?:optional|instead of|or|without|no)\b', setup):
            reasons.append(f'The specified {interface} is not available on the linked cable.')
    if (contacts.get('supportHands') == 'both' and contacts.get('timing') == 'simultaneous'
            and re.search(r'\b(?:cable assistance|assisted by (?:the )?cable|cable assists)\b', combined)
            and not caps.intersection({'ASSISTANCE_BELT', 'BODY_HARNESS', 'ANKLE_STRAP_ATTACHMENT'})):
        reasons.append('Both hands support the body. The cable lacks a separate body connection for assistance.')
    if (re.search(r'\b(?:both hands|two hands|each hand)\b.{0,24}\b(?:rope|handle|cable)\b', setup)
            and re.search(r'\b(?:grip|hold|grasp|steady|brace)\b.{0,32}\b(?:rack|ring|rail|bench|upright)\b', setup)
            and re.search(r'\b(?:without releasing|simultaneously|throughout|at the same time)\b', setup)
            and not re.search(r'\b(?:release|switch|alternate)\b', setup)):
        reasons.append('Two hands operating the cable leave no hand for the separate simultaneous support.')
    return reasons


def assess(row, gear, prior):
    facts = _facts(row)
    setup, action, joint = (re.sub(r'[-_]+', ' ', (facts.get(k) or '').casefold())
                            for k in ('setupCue', 'executionCue', 'jointAction'))
    phase = (prior.get('physicalModel') or {}).get('phase') or {}
    contacts = prior.get('contactConstraints') or {}
    source = gear['source']
    coupling = gear['coupling']
    contact = {'line': 'attachment', 'free': 'grip', 'rigid': 'implement',
               'torso_mount': 'torso'}.get(coupling, 'unknown')
    first = re.split(r'\b(?:then|return to|on the return|before returning)\b', action)[0]
    mode = _mode(first, joint, contact)
    if re.search(r'\b(?:cable assistance|assisted by (?:the )?cable|counterweight|counterbalance)\b', setup):
        mode = 'assistance'
    driver, axis, lever = _geometry(setup, joint, phase)
    force = _anchor(setup) if source == 'anchor' else 'down' if source == 'gravity' else None
    travel = _travel(first) if contact in ('attachment', 'grip', 'implement') else None
    path = LoadPath(source, contact, mode, force, travel, driver, axis, lever)
    reasons = []
    if source == 'anchor':
        reasons.extend(_interfaces(setup, action, set(gear['capabilities']), contacts))
        if mode == 'effort' and path.work() == 'assists' and re.search(
                r'\b(?:against|resist\w*|tension|concentric|drive|press|pull|push|curl)\b', first):
            reasons.append(f'Cable tension and handle travel both point {force}. The cable assists the stated effort.')
    if (source == 'gravity' and path.moment() == 'zero_about_axis'
            and driver in ('trunk', 'shoulder', 'hip') and re.search(r'\b(?:rotation|rotate|rotates)\b', joint)
            and not re.search(r'\b(?:pivoting bar|anchored|wedged|landmine|leaning|reclined)\b', setup)
            and not any('no moment' in reason for reason in prior['reasons'])
            and (phase.get('mode') in ('dynamic', 'brace') or re.search(r'against (?:the )?(?:vest|weight|gravity)', joint))):
        reasons.append(f'Gravity acts parallel to the vertical {driver} axis and cannot supply the specified rotational torque.')
    if contact == 'torso' and mode == 'effort':
        supported = (contacts.get('torso') == 'supported' and
                     re.search(r'\b(?:chest supported|lie face down|back supported|torso rests|chest rests)\b', setup))
        if (supported and phase.get('segment') in ('thigh', 'shin', 'forearm', 'foot')
                and phase.get('mode') == 'dynamic' and not re.search(r'\b(?:raise|lift) (?:the |your )?(?:torso|chest|hips)', action)):
            reasons.append('The support bears the vest while a separate limb moves. No direct resistance reaches that limb.')
    if (source == 'gravity' and mode == 'effort' and path.work() == 'assists'
            and re.search(r'\b(?:against gravity|against (?:the )?weight|resisted by gravity)\b', first)):
        reasons.append('Gravity assists the downward displacement described as resisted by the weight.')
    return path, reasons


def _one_line(facts, prior, gear):
    # Only resolve a count dispute if authored contacts and independent evidence agree.
    setup = (facts.get('setupCue') or '').casefold()
    contacts = prior.get('contactConstraints') or {}
    proposal = prior.get('proposal') or {}
    requirements = (prior.get('contract') or {}).get('requirements') or {}
    return (gear['coupling'] == 'line' and bool(gear['supports'])
            and 'SINGLE_HANDLE_ATTACHMENT' in gear['capabilities']
            and (prior.get('checks') or {}).get('compatible') is True
            and contacts.get('workingArm') == 'one' and contacts.get('assistance') == 'hand'
            and proposal.get('hands') == 'one' and proposal.get('quantity') == 'one'
            and 'two_lines' not in requirements.get('connections', [])
            and (prior.get('profile') or {}).get('independentLoads') == 'one'
            and re.search(r'\b(?:single|one) (?:cable )?handle\b', setup) is not None
            and not re.search(r'\b(?:both hands|two (?:lines|handles|cables)|each hand)\b',
                              setup + ' ' + (facts.get('executionCue') or '').casefold()))


def apply(rows, items, results):
    output = []
    for row, prior in zip(rows, results, strict=True):
        if row['id'] != prior['id']:
            raise ValueError('Mismatched resistance evidence')
        gear = equipment_facts(row, items)
        path, reasons = assess(row, gear, prior)
        result = dict(prior, resistance=dict(**asdict(path), work=path.work(), moment=path.moment(), findings=reasons))
        if (prior['status'] == 'REVIEW' and SECOND_LINE in prior['reasons']
                and _one_line(_facts(row), prior, gear)):
            result['reasons'] = [r for r in prior['reasons'] if r != SECOND_LINE]
            result['resistance']['resolution'] = 'One hand steadies the body, the other controls one cable.'
            if not result['reasons'] and not reasons:
                result['status'] = 'PASS'
        if reasons:
            result['reasons'] = list(dict.fromkeys(result['reasons'] + reasons))
            if prior['status'] == 'PASS':
                result['status'] = 'REVIEW'
        output.append(result)
    return output
