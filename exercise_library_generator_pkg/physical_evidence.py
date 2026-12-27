"""Resolve disputed physical roles from the original definition and ordered motion."""
from dataclasses import asdict, dataclass
import re
from typing import Literal

# Shared with the producers so persisted decisions and live observations use the same keys.
HAND_PATH = 'The original action requires separate hand paths'
STANCE = 'The named stance and the described foot placement disagree about straddling the load'
PAD = 'A pad supports the trunk despite the unsupported-trunk demand.'
SUPPORT = 'External support under the torso conflicts with the unsupported-trunk demand.'
HANDS = {'none': 0, 'one': 1, 'both': 2}


def hand_conflict(support, other):
    return f'The same phase requires {support} supporting and {other} additional gripping hands.'


def target_conflict(driver):
    return f'Only trunk muscles are primary targets for a loaded {driver} action. Verify the prime mover.'


@dataclass(frozen=True)
class Claim:
    segment: str
    role: Literal['driver', 'brace', 'support', 'load', 'fixed_grip', 'paired_grip', 'roll',
                  'clearance', 'continuous_support', 'worn_brace', 'single_line', 'moving_bar']
    contact: str
    phases: tuple[int, ...]
    sources: tuple[str, ...]


def claims(row, result, source, trace):
    """Bind each corroborated role to the phases and contacts that establish it."""
    phase = (result.get('physicalModel') or {}).get('phase') or {}
    profile = result.get('profile') or {}
    hands = result.get('contactConstraints') or {}
    contacts = result.get('contacts') or {}
    contract = result.get('contract') or {}
    facts = (row.get('planningProfile') or {}).get('inferred') or {}
    cues = ' '.join(facts.get(k) or '' for k in ('setupCue', 'executionCue', 'jointAction')).strip().lower()
    steps = trace['phases']
    if not steps or not phase:
        return
    positions = {s['position'] for s in [trace, *steps]}
    surfaces = set(trace['contacts'])
    torso = phase.get('torso')
    indices = tuple(range(len(steps)))
    actions = {p['action'] for p in trace['phases']}
    reconciliation = result.get('reconciliation') or {}
    reading = reconciliation.get('evidence', {}).get('contacts') or {}

    if not row.get('id') or (source or {}).get('id') != row['id']:
        source = {}
    observed = source.get('observations') or {}
    origin = source.get('profile') or {}
    attachment = origin.get('attachment')
    held_pair = (attachment == 'hands' and observed.get('objects') == 'two'
                 and observed.get('security') == 'held' and profile.get('location') == 'hands'
                 and torso in ('floor', 'back_pad') and surfaces == {'free_load'})
    if (held_pair and reading.get('supportHands') == 'zero' and reading.get('connection') == 'grip'
            and phase.get('handFixed') is False and phase.get('objectCount') == 2):
        yield Claim('hands', 'load', 'free_load', indices,
                    ('mechanics.observations', 'profile.location', 'reconciliation.evidence.contacts',
                     'movementTrace.trace', 'physicalModel.phase'))

    if (reading.get('workingHands') == 'both' and reading.get('supportHands') == 'zero'
            and reading.get('supportSite') in ('trunk', 'feet') and reading.get('connection') == 'grip'
            and 'free_load' in surfaces and not surfaces.intersection({'hand_floor', 'unknown'})
            and phase.get('handFixed') is False and phase.get('objectCount') == 2):
        yield Claim('hands', 'paired_grip', 'free_load', indices,
                    ('reconciliation.evidence.contacts', 'movementTrace.trace', 'physicalModel.phase'))

    compatible = contacts.get('identity') == 'matches' and (result.get('checks') or {}).get('compatible') is True
    requirements = contract.get('requirements') or {}
    if compatible:
        # A translating hand-held bar and a stationary hanging support have
        # different roles. Never discard an independently described second bar.
        if (phase.get('coupling') == 'rigid' and phase.get('objectMotion') in ('lift', 'translate')
                and profile.get('location') == 'hands' and contacts.get('control') == 'shared'
                and 'free_bar' in surfaces and not surfaces & {'fixed_hang_bar', 'unknown'}
                and not positions & {'hanging', 'supported', 'unknown'}
                and not re.search(r'\b(?:hang\w*|suspend\w*|fixed|pull[ -]?up|second|another) (?:from |under |a |the )*bar\b', cues)):
            yield Claim('hands', 'moving_bar', 'free_bar', indices,
                        ('physicalModel.phase', 'profile.location', 'contacts.control', 'movementTrace.trace'))
        if (phase.get('coupling') == 'line' and 'cable_grip' in surfaces and cues
                and not surfaces.intersection({'two_lines', 'two_handles', 'unknown'})
                and profile.get('independentLoads') == 'one' and contacts.get('control') == 'one_hand'
                and requirements.get('hand_loads') == 'single' and 'two_lines' not in requirements.get('connections', [])
                and not re.search(r'\b(?:two|dual|both|separate|independent)\b.{0,16}\b(?:lines|cables|handles)\b', cues)):
            yield Claim('hands', 'single_line', 'cable_grip', indices,
                        ('physicalModel.phase', 'movementTrace.trace', 'profile.independentLoads',
                         'contacts.control', 'contract.requirements'))
        if (contacts.get('roller') == 'hands' and profile.get('pivot') == 'knees'
                and phase.get('objectMotion') == 'roll' and phase.get('handSupport') == 'implement'
                and hands.get('supportHands') == 'both' and 'kneeling' in positions
                and 'foot_fixture' not in surfaces and not actions.intersection({'jump', 'step', 'cycle'})):
            yield Claim('hands', 'roll', 'implement', indices,
                        ('contacts.roller', 'profile.pivot', 'physicalModel.phase', 'contactConstraints', 'movementTrace.trace'))
        if positions == {'supine'} and phase.get('torso') == 'back_pad' and 'bench' in surfaces:
            if contacts.get('clearance') == 'normal' and profile.get('clearance') == 'open':
                yield Claim('load', 'clearance', 'bench', indices,
                            ('contacts.clearance', 'profile.clearance', 'physicalModel.phase', 'movementTrace.trace'))
            if (contacts.get('impact') == 'absent' and (hands.get('torso') == 'supported'
                    or (observed.get('impact') == 'continuous' and 'foot_floor' in surfaces
                        and not re.search(r'\b(?:jump|land|hop|bounce)\w*\b', cues)))
                    and not actions.intersection({'jump', 'step', 'unknown'}) and 'platform' not in surfaces):
                yield Claim('trunk', 'continuous_support', 'bench', indices,
                            ('contacts.impact', 'contactConstraints.torso' if hands.get('torso') == 'supported'
                             else 'mechanics.observations.impact', 'physicalModel.phase', 'movementTrace.trace'))
        if (phase.get('coupling') == 'torso_mount' and phase.get('torso') == 'free'
                and profile.get('purpose') in ('conditioning', 'stabilization')
                and reading.get('trunkTask') == 'bracing' and reading.get('supportSite') == 'hands'
                and hands.get('torso') == 'free' and 'worn' in surfaces):
            yield Claim('trunk', 'worn_brace', 'worn', indices,
                        ('profile.purpose', 'reconciliation.evidence.contacts', 'contactConstraints.torso',
                         'physicalModel.phase', 'movementTrace.trace'))

    if not cues or not torso or 'unknown' in positions | surfaces | actions | {torso}:
        return

    # A contact under one end of the trunk can coexist with active stabilization.
    trunk = {'abs', 'obliques', 'lower_back'}
    braced = all(trunk.intersection(s.get('braces', ())) for s in steps)
    partial = (re.search(r'\b(?:upper|lower) back\b', cues)
               and (profile.get('translation') == 'vertical'
                    or re.search(r'\b(?:hollow|brac\w*|ribs drawn|tuck\w*)\b', cues)))
    free = torso == 'free' and not surfaces.intersection({'back_pad', 'chest_pad', 'bench'})
    full = re.search(r'\b(?:fully supported|entire back|whole back|full back support)\b', cues)
    if braced and not full and (free or (partial and torso in ('floor', 'back_pad') and 'back_pad' in surfaces)):
        yield Claim('trunk', 'brace', torso, indices, ('physicalModel.phase.torso', 'movementTrace.trace.phases',
                                                        'planningProfile.inferred'))

    # A limb action does not exclude simultaneous dynamic work at the trunk.
    targets = {m.partition('_')[2].lower() for m in row.get('muscleGroups', [])}
    if (targets and targets <= trunk and profile.get('posture') == 'articulating'
            and re.search(r'\b(?:pelvic tilt|curl\w* (?:the )?pelvis|trunk (?:flexion|rotation))\b', cues)):
        active = tuple(i for i, s in enumerate(steps) if s['action'] != 'hold' and targets <= set(s.get('drivers', ())))
        if active:
            yield Claim(
                'trunk', 'driver', torso, active, ('profile.posture', 'movementTrace.trace.phases', 'planningProfile.inferred'))

    # Load-bearing contact is distinct from hands steadying an implement.
    site = re.search(r'\b(?:across|on|over) (?:the |your )?(hips|pelvis|thighs?)\b', cues)
    mounted = (site and attachment == site[1] and 'back_pad' in surfaces and profile.get('pivot') == 'feet'
               and not surfaces.intersection({'hand_floor', 'bench', 'parallel_support', 'rings'}))
    if (site and profile.get('location') == ('thigh' if site[1].startswith('thigh') else 'pelvis')
            and profile.get('retention') == 'stabilized'
            and ((requirements.get('hand_loads') == 'none' and phase.get('handFixed') is False)
                 or (mounted and (phase.get('handFixed') is False or origin.get('retention') == 'mounted')))
            and phase.get('coupling') in ('free', 'rigid') and phase.get('objectCount') == 1
            and hands.get('workingArm') == 'neither'
            and not re.search(r'\b(?:hands?|palms?|grip\w*|hold\w*|grasp\w*)\b', cues)):
        yield Claim(profile['location'], 'load', phase['coupling'], indices,
                    ('profile.location', 'mechanics.profile.attachment' if mounted else 'contract.requirements', 'physicalModel.phase',
                     'contactConstraints.workingArm', 'planningProfile.inferred'))

    if not compatible:
        return
    stance_cue = re.search(r'\b(?:feet|foot|stance|straddl\w*|stagger\w*)\b', row.get('name', '').lower() + ' ' + cues)
    if (positions == {'seated'} and profile.get('support') == 'surface' and torso == 'free'
            and phase.get('coupling') == 'free' and phase.get('objectCount') == 2
            and not stance_cue):
        yield Claim('pelvis', 'support', 'seat', indices,
                    ('profile.support', 'physicalModel.phase', 'movementTrace.trace'))
    if (positions == {dict(back_pad='supine', chest_pad='prone').get(torso)} and 'bench' in surfaces
            and profile.get('support') == 'surface' and hands.get('torso') == 'supported'
            and not stance_cue):
        yield Claim('trunk', 'support', torso, indices,
                    ('profile.support', 'contactConstraints.torso', 'physicalModel.phase', 'movementTrace.trace'))

    # Elbow excursion is not hand separation. Preserve confirmed grip changes.
    other = source.get('reassessment') or {}
    if (row.get('id') and source.get('id') == other.get('id') == row['id']
            and phase.get('coupling') == 'rigid' and phase.get('objectCount') == 1 and 'free_bar' in surfaces
            and phase.get('segment') == 'upper_arm' and contacts.get('control') == 'shared'
            and profile.get('sharedGrip') == 'yes' and (result.get('proposal') or {}).get('grip') == 'fixed'
            and other.get('status') == 'PASS' and not source.get('repeatedReasons')
            and all((v.get('initialProfile') or {}).get('grip') == 'fixed' for v in (source, other))
            and {(v.get('observations') or {}).get('spacing') for v in (source, other)} == {'wider', 'narrower'}
            and all(s['action'] in ('pull', 'push', 'lower') for s in steps)
            and {s.get('elbows') for s in (trace, *steps)} == {'bent', 'straight'}
            and not re.search(r'\b(?:apart|together|converg\w*|spread\w*|slide\w*|narrow\w*|widen\w*)\b', cues)):
        yield Claim('hands', 'fixed_grip', 'free_bar', indices,
                    ('mechanics.initialProfile', 'mechanics.reassessment', 'contacts.control',
                     'profile.sharedGrip', 'movementTrace.trace', 'proposal.grip'))


def refuted(row, result, claim):
    """Match only the premise a role disproves. Other constraints remain binding."""
    from .evidence_gaps import Gap
    from .mechanics import MISSING_IMPACT_RATING, SECOND_LINE

    hands = result.get('contactConstraints') or {}
    if claim.role == 'moving_bar':
        from .movement_contract import _missing_capability
        yield _missing_capability('bar')
    elif claim.role == 'single_line':
        yield SECOND_LINE
    elif claim.role == 'paired_grip':
        yield hand_conflict(1, 2)
    elif claim.role == 'roll':
        yield Gap.ROLLER
    elif claim.role == 'clearance':
        yield Gap.SEAT
    elif claim.role == 'continuous_support':
        yield MISSING_IMPACT_RATING
    elif claim.role == 'worn_brace':
        yield Gap.WEARABLE
        yield Gap.STATIONARY
    elif claim.role == 'brace':
        yield SUPPORT
        yield PAD
        proof = (result.get('consistency') or {}).get('verification') or {}
        if proof.get('verdict') == 'conflict' and proof['left'] in ('unsupported_trunk', "demands: ['unsupported_trunk']"):
            yield proof['reason']
    elif claim.role == 'driver':
        yield target_conflict(hands.get('driver'))
    elif claim.role == 'load':
        support, other = (HANDS.get(hands.get(k), 0) for k in ('supportHands', 'otherHands'))
        if support + other > 2 and hands.get('timing') == 'simultaneous':
            yield hand_conflict(support, other)
    elif claim.role == 'support':
        yield STANCE
    elif claim.role == 'fixed_grip':
        yield HAND_PATH


def resolve(row, result, source):
    evidence = result.get('movementTrace') or {}
    trace = evidence.get('trace')
    if not trace or result['status'] == 'PASS':
        return {}
    if result['status'] == 'REJECT' and (result['reasons'] != [HAND_PATH] or result.get('unresolved') != [HAND_PATH]):
        return {}
    accepted = list(claims(row, result, source, trace))
    if 'verification' in evidence:
        if not evidence['verification']:
            return {}
        verified = set(claims(row, result, source, evidence['verification']))
        accepted = [c for c in accepted if c in verified]
    proofs = {}
    for claim in accepted:
        for reason in refuted(row, result, claim):
            if reason in result['reasons']:
                proofs[reason] = asdict(claim) | dict(phases=list(claim.phases), sources=list(claim.sources))
    return proofs
