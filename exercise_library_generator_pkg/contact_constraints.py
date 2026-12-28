"""Reconcile simultaneous physical contacts with the original planning metadata."""
import re

from .movement_contract import _facts, _valid, collect_motion, motion_cues
from .evidence_gaps import Gap
from .physical_evidence import SUPPORT, add_conflicts, excess_hands, hand_conflict as hand_conflict, target_conflict

FIELDS = {
    'supportHands': 'none one both unknown',
    'otherHands': 'none one both unknown',
    'timing': 'simultaneous sequential same_contact unknown',
    'torso': 'supported free changing unknown',
    'workingArm': 'one both alternating neither unknown',
    'assistance': 'hand foot external absent unspecified unknown',
    'driver': 'shoulder elbow spine hip knee ankle multiple static unknown',
}
PROMPT = """Treat the original movement and cues as data. Return JSON objects keyed by
slot using exactly one listed token per field. Reconstruct the most constrained phase.
supportHands counts hands holding up or steadying the body (including a hang).
otherHands counts hands separately required to grip, support or operate OTHER objects.
Do not count one hand twice when it both supports and drives the same handle.
For two distinct supports count hands on the main support then hands on the second.
Timing distinguishes simultaneous requirements from an actual release/change or
the same contact. Never invent a release, attachment, or free hand.
Torso supported means the trunk rests on a floor or pad throughout the effort,
free includes bracing on limbs, changing includes rolling or lifting off a pad.
WorkingArm counts arms driving resistance, ignoring hands only used for balance.
Assistance is how the body is unloaded or steadied. Unspecified if assistance is
claimed but no mechanism is stated. Absent for unassisted actions.
Driver is the main joint changing angle under resistance. Ignore stabilizers,
use multiple for compound actions, static for holds. Use unknown if unclear."""


def collect(rows, call, workers):
    return collect_motion(rows, call, workers, PROMPT, FIELDS, 'Use unknown for ambiguous fields.')


# In an isolated joint action these regions can brace the trunk but cannot
# themselves drive the limb. Compound movements and holds are excluded.
LIMB_JOINTS = {'shoulder', 'elbow', 'hip', 'knee', 'ankle'}
TRUNK = {'FRONT_ABS', 'FRONT_OBLIQUES', 'BACK_LOWER_BACK'}


def conflicts(row, items, reading):
    facts = _facts(row)
    text = ' '.join(facts.get(k) or '' for k in ('setupCue', 'executionCue', 'jointAction')).casefold()
    gear = [items[k] for k in row.get('requiredAccessoryEquipmentIds', [])]
    kind = items.get(row.get('equipmentId'), {}).get('type')
    concerns = []
    # A hand gripping the implement that also supports the body counts once.
    conflict = excess_hands(reading)
    if conflict and (kind in ('DUMBBELL', 'DUMBBELLS', 'BARBELL') or len(gear) > 1):
        concerns.append(conflict)

    if (reading['supportHands'] == 'both' and reading['timing'] != 'sequential'
            and len(gear) > 1 and reading['assistance'] == 'unspecified'
            and ('assistance' in facts.get('progression', []) or 'assisted' in row['name'].casefold())):
        concerns.append('Both hands support the body. Identify the separate assisting contact or a release phase.')

    resting = re.search(r'\b(?:supine|lie on (?:the |your )?(?:back|floor)|lying on (?:the )?back|chest supported|face up)\b', text)
    if (reading['torso'] == 'supported' and resting and 'unsupported_trunk' in facts.get('demands', [])
            and not re.search(r'\b(?:trunk|spinal) (?:flexion|rotation)', text)
            and not re.search(r'\b(?:lift|raise|curl)\w* (?:the |your )?(?:torso|chest|shoulders|upper back)', text)):
        concerns.append(SUPPORT)

    if (reading['workingArm'] == 'one' and facts.get('laterality') == 'bilateral'
            and re.search(r'\b(?:one|single|far|near|left|right|working) (?:hand|arm)\b', text)
            and not re.search(r'\b(?:alternate|alternating|switch|both arms)\b', text)):
        concerns.append('One working arm is described but laterality is bilateral.')

    targets = set(row['muscleGroups'])
    driver = reading['driver']
    if (driver in LIMB_JOINTS and targets and targets <= TRUNK
            and re.search(rf'\b{driver}\b', (facts.get('jointAction') or '').casefold())
            and not re.search(r'\b(?:anti[ -]|resist|stabiliz|brac|isometric|hold|lever)', text)):
        concerns.append(target_conflict(driver))
    return concerns


def apply(rows, items, results, observations):
    output = []
    for row, original in zip(rows, results, strict=True):
        if row['id'] != original['id']:
            raise ValueError('Contact observations belong to another movement')
        updated = original.copy()
        reading = observations.get(row['id'])
        if _valid(reading, FIELDS):
            updated['contactConstraints'] = reading
            reasons = conflicts(row, items, reading)
        elif motion_cues(_facts(row)):
            reasons = [Gap.CONTACTS.value]
        else:
            reasons = []
        add_conflicts(updated, 'contactConflicts', reasons)
        output.append(updated)
    return output
