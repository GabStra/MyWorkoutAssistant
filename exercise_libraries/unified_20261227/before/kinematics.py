"""Qualitative contact and joint constraints. No exercise names or labels as inputs."""
from dataclasses import dataclass
import re

from .physical_frame import CONTACTS, components


@dataclass(frozen=True)
class CableGeometry:
    """Ordered endpoint heights, with horizontal offset independent of height."""
    pulley: int
    contact: int

    def vertical(self):
        dz = self.pulley - self.contact
        return 'up' if dz > 0 else 'down' if dz < 0 else None

    def project(self, anchor):
        axes = components(anchor)
        if not axes or not self.vertical() or set(axes) & {'up', 'down'}:
            return anchor
        return [*axes, self.vertical()]


def cable_geometry(setup):
    # A relative height is evidence, not a length. Do not locate a cuff or
    # floor-level endpoint from a pulley setting alone.
    if re.search(r'\b(?:not|instead|between|either)\b', setup):
        return None
    low = re.search(r'\b(?:low|bottom|floor[- ]level) (?:cable|pulley|anchor)\b', setup)
    high = re.search(r'\b(?:high|top|overhead) (?:cable|pulley|anchor)\b', setup)
    if bool(low) == bool(high):
        return None
    if re.search(r'\b(?:lying|lie|prone|supine|ankle|floor|overhead reach|arms? overhead)\b', setup):
        return None
    if re.search(r'\b(?:stand(?:ing)?|seated|sit|kneel(?:ing)?)\b', setup) and re.search(
            r'\b(?:hand|hands|thigh|hips?|waist|knee|chest|shoulder)\b', setup):
        return CableGeometry(-1 if low else 1, 0)
    return None


def normalize_reading(description, observed):
    """Complete only an absent axis. Never overwrite opposite or unknown evidence."""
    if not isinstance(observed, dict):
        return observed
    contact = observed.get('contact')
    if not isinstance(contact, str) or contact not in CONTACTS or CONTACTS[contact].source != 'anchor':
        return observed
    geometry = cable_geometry(description['setupCue'].casefold())
    if not geometry or 'anchor' not in observed:
        return observed
    return dict(observed, anchor=geometry.project(observed['anchor']))


def contact_checks(plan, setup, execution, rigid):
    reasons = []
    # A rigid object preserves inter-hand distance regardless of world orientation.
    if rigid and plan['gripHands'] == 2:
        spread = re.search(r'\b(?:spread|separate|bring together|move apart)\b.{0,24}\b(?:arms|hands)\b'
                           r'|\b(?:arms|hands)\b.{0,24}\b(?:apart|together)\b', execution)
        diverge = plan['joint'] == 'shoulder' and plan['motion'] in ('abduct', 'adduct')
        if spread or (diverge and re.search(r'\b(?:straight|slightly bent|locked|extended)\b', setup)):
            reasons.append('A rigid two-hand contact cannot change its span during the motion')
    if plan['contact'] == 'shoulders' and not re.search(
            r'\b(?:shoulders?|upper back|traps|front rack|back of the neck)\b', setup):
        reasons.append('Shoulder support for the load is not established')
    if plan['contact'] == 'grip' and re.search(
            r'\b(?:across|resting on|supported by) (?:the |your )?(?:upper back|shoulders|traps)\b', setup):
        reasons.append('Load rests on the torso while the plan assigns its weight to the hands')
    return reasons


def reach_checks(setup, execution):
    """Flag contacts requiring an unmentioned change of posture or support."""
    reasons = []
    upright = re.search(r'\b(?:stand(?:ing)? (?:tall|upright|straight)|torso (?:vertical|upright))\b', setup)
    shelf = re.search(r'\b(?:elbows?|forearms?)\b.{0,25}\b(?:on|against|by|atop) (?:the |your )?(?:thighs?|knees?)\b', setup)
    flexed = re.search(r'\b(?:lean|hinge|bend|bent|raised|elevated|prop|lifted|seated|sit)\w*\b', setup)
    if upright and shelf and not flexed:
        reasons.append('Upright stance does not establish a reachable forearm support on the thigh')
    # Straightening a two-link chain increases the shoulder-hand or hip-foot
    # separation. A fixed endpoint pair cannot accommodate that increase.
    for proximal, pivot, distal in [('shoulders?', 'elbows?', 'hands?'), ('hips?', 'knees?', 'feet|foot')]:
        def fixed(part):
            return re.search(rf'\b(?:{part})\b (?:are |remain |held )?(?:fixed|immobile|stationary|planted)\b', setup)
        if fixed(proximal) and fixed(distal) and re.search(
                rf'\b(?:bend|flex|straighten|extend) (?:the |your )?{pivot}\b', execution):
            reasons.append('Two fixed endpoints prevent the intervening joint from changing angle')
    return reasons


def coordination_checks(plan, setup, execution, claim):
    """Compare simultaneous joint claims only when the supporting chain is identified."""
    reasons = []
    if plan['mode'] != 'effort' or plan['travel'] != 'up':
        return reasons
    fixed_foot = re.search(r'\b(?:feet|foot|heels?)\b', setup + ' ' + execution)
    extension = re.search(r'\b(?:hip|knee)\b.{0,24}\bextension\b', claim)
    if fixed_foot and extension and re.search(r'\b(?:with|while|and) (?:ankle )?dorsiflexion\b', claim):
        if not re.search(r'\b(?:descent|lowering|return|then|alternat\w*)\b', claim):
            reasons.append('Check ankle direction against the simultaneous rising leg extension')
    # A trailing limb swinging back under an upright pelvis moves into flexion.
    returns = re.search(r'\b(?:return|step|bring)\b.{0,32}\b(?:standing|start|forward|together)\b', execution)
    trailing = re.search(r'\b(?:backward|backwards|behind|step back|rear foot|back foot)\b', setup + ' ' + execution)
    rear_extension = re.search(r'\bhip extension (?:of |in )?(?:the )?(?:rear|trailing|back) (?:leg|limb)\b'
                               r'|\b(?:rear|trailing|back) hip extension\b', claim)
    if returns and trailing and rear_extension and not re.search(r'\b(?:stationary|stay|remain|planted)\b', execution):
        reasons.append('Verify trailing hip direction as the limb returns forward under the pelvis')
    return reasons


def questions(plan, description, rigid=None):
    setup, execution, claim = (description.get(k, '').casefold() for k in ('setupCue', 'executionCue', 'jointAction'))
    if rigid is None:
        rigid = bool(re.search(r'\b(?:barbell|rigid bar|straight bar)\b', setup))
    return (contact_checks(plan, setup, execution, rigid)
            + reach_checks(setup, execution)
            + coordination_checks(plan, setup, execution, claim))
