"""Stable review reasons shared by live checks and persisted audit replay."""
from enum import Enum


class Gap(str, Enum):
    """Missing evidence alone does not contradict a movement."""

    PROFILE = 'No valid movement profile after retry'
    MODEL = 'No physical model for this implement'
    COUNT = 'Number of independently loaded implements unresolved'
    SEAT = 'Verify transverse implement clearance past the seat'
    GRIP = 'Verify external load retention without a secure grip or mounting'
    STATIONARY = 'Stationary torso load may add stabilization but little direct resistance to moving segments'
    TORSO = 'Torso load displacement or stabilization unresolved'
    ROLLER = 'Foot retention on the rolling support is unconfirmed'
    SUPPORT_CONTACT = 'The named support is only a location in the setup. Verify which contact bears load.'
    SUPPORT = 'Movement or support requirements unresolved'
    CONSTRAINTS = 'Execution constraints unresolved'
    QUANTITY = 'Selected quantity is not established by the execution constraints'
    HANDS = 'Insufficient confirmed hands to control the load'
    RETENTION = 'Verify load retention throughout the motion'
    DISPLACEMENT = 'Direct resistance from the torso load is unconfirmed'
    CLEARANCE = 'Confirm load clearance past the support'
    PATH = 'A rigid two-hand arc beside a backed seat needs a verified clearance path'
    HAND_PATH = 'Independent hand path assessment incomplete.'
    SOURCE = 'Incomplete source profile'
    PROPOSAL = 'No compatible execution demonstrated'
    REVIEW = 'Independent execution review incomplete'
    PROPOSED_CLEARANCE = 'Proposed clearance not established'
    WEARABLE = 'Confirm resistance from the wearable through torso motion or bracing'
    CONTACTS = 'Contact assessment incomplete.'
    PHYSICAL = 'Physical phase extraction incomplete.'
    PHASE = 'Missing movement phase assessment.'
    LEVER = 'Missing wearable load assessment.'
    REQUIREMENTS = 'Missing physical requirements assessment.'
    HARDWARE = 'Required hardware remains unconfirmed.'
    DEFINITION = 'Missing independent definition assessment.'
    CONSISTENCY = 'Unresolved definition consistency review.'
    GEOMETRY = 'Missing posture and load assessment.'
    FIELDS = 'Incomplete field consistency review.'
    TRACE = 'Incomplete physical trace review.'


_GAPS = frozenset(Gap)


def reconcile(result, row=None, source=None):
    """Retire refuted premises and preserve unrelated findings."""
    from .physical_evidence import resolve

    if result['status'] == 'PASS':
        return
    reasons = result['reasons']
    claims = resolve(row or {}, result, source or {})
    if claims:
        result['physicalClaims'] = claims
        result['resolvedEvidence'] = {reason: f"{c['segment']} has role {c['role']} at {c['contact']}."
                                      for reason, c in claims.items()}
        result['reasons'] = reasons = [reason for reason in reasons if reason not in claims]
        if not reasons:
            result.update(status='PASS', findings=[], evidenceGaps=[])
            return
    questions = _GAPS.union(result.get('equipmentQuestions', []))
    if question := result.get('consistencyQuestion'):
        questions = questions.union([question])
    result['evidenceGaps'] = [r for r in reasons if r in questions]
    result['findings'] = [r for r in reasons if r not in questions]
