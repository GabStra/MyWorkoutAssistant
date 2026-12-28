"""Questions about linked equipment. Missing ratings are not contraindications."""
import re
from typing import Literal


# Normalize the surface independently of which body part bears weight on it.
_BENCH = r'(?:(?:the|a|an|low|high|flat|stable|steady|padded|adjustable|stepping|exercise|weight) ){0,4}bench\b'
_ON = r'on (?:top of |(?:the )?(?:end|edge) of )?' + _BENCH


def optional_bench(cues):
    """Only an explicit alternative to the sole bench reference can remove a requirement."""
    if len(re.findall(r'\bbench\b', cues)) != 1:
        return False
    free = r'(?:thigh|knee|floor|ground|wall)'
    either = r' or (?:on )?(?:the )?(?:(?:edge|end) of )?'
    return bool(re.search(rf'\b(?:{free}{either}{_BENCH}|bench{either}(?:your |the )?{free})\b', cues))


def _bench_role(text, profile) -> Literal['platform', 'brace', 'uncertain', 'none']:
    """Distinguish stepping onto a platform from steadying a limb."""
    if re.search(r'\bstep(?:s|ping)? (?:back )?(?:up|down|onto)\b|\bstand(?:ing)? (?:tall )?' + _ON, text):
        return 'platform'
    foot = r'(?:foot|feet|instep|leg) (?:fully |flat |resting (?:lightly )?)?' + _ON
    if not re.search(r'\b' + foot, text):
        # Indirect references can hide a loaded step. Ask about the rating
        # without asserting that an ambiguous contact is a standing platform.
        if re.search(r'\b(?:hands?|palms?|forearms?) ' + _ON, text):
            return 'brace'
        if (re.search(r'\bbench\b', text) and re.search(r'\b(?:foot|feet|legs?|soles?|heels?|stance)\b', text)
                and re.search(r'\b(?:platform|stepping|steps|standing loads?)\b|\b(?:onto|atop|on top of) ' + _BENCH, text)):
            return 'uncertain'
        return 'none'
    if (re.search(r'\b(?:rear|back|trailing) ' + foot, text)
            and re.search(r'\b(?:front|lead) foot (?:planted|grounded|flat(?! on )|flat on (?:the )?(?:floor|ground))\b'
                          r'|\bthrough (?:the |your )?(?:front|lead) foot\b', text)):
        return 'brace'
    if (re.search(r'\b(?:hands|palms|forearms) on (?:the )?(?:floor|ground)\b', text)
            or (profile.get('position') in ('prone', 'quadruped') and 'hands' in profile.get('contacts', []))):
        return 'brace'
    if re.search(r'\b(?:stand|standing|balanced?|stepping|step|climb|ascend)\b', text):
        return 'platform'
    return 'uncertain'


def _inversion(name, cues, profile) -> bool:
    if profile.get('position') == 'inverted' or re.search(
            r'\b(?:inversion|invert(?:ed|ing)?|upside down|head (?:down|below (?:the )?hips))\b', cues):
        return True
    if re.search(r'\b(?:inversion|upside down)\b', name):
        return True
    # A relative direction in the label need not describe the body's orientation.
    if not re.search(r'\binverted\b', name):
        return False
    grounded = re.search(r'\b(?:feet|heels) (?:on (?:the )?(?:floor|ground)|grounded)\b', cues)
    suspended = (profile.get('position') == 'suspended'
                 and re.search(r'\b(?:beneath|underneath|under)\b', cues)
                 and re.search(r'\b(?:chest|sternum|torso) (?:to|towards?)\b', cues))
    return not (grounded or suspended)


def unverified_interfaces(row, items, reasons):
    """Missing specifications on a linked surface differ from a missing surface."""
    from .movement_contract import _missing_capability

    caps = items.get(row.get('equipmentId'), {}).get('capabilities') or ()
    supports = [items.get(key, {}).get('capabilities') or ()
                for key in row.get('requiredAccessoryEquipmentIds') or ()]
    if 'CARDIO_STATIONARY' in caps and _missing_capability('foot_fixture') in reasons:
        yield _missing_capability('foot_fixture')
    if (any(cap.endswith('BENCH') for group in supports for cap in group)
            and _missing_capability('platform') in reasons):
        yield _missing_capability('platform')


def questions(row, items, profile=None):
    """Check physical support roles without inferring ratings from equipment type."""
    profile = profile or {}
    primary = items.get(row.get('equipmentId'), {})
    kind = primary.get('type')
    caps = set(primary.get('capabilities') or [])
    supports = [set(items.get(key, {}).get('capabilities') or [])
                for key in row.get('requiredAccessoryEquipmentIds', [])]
    inferred = (row.get('planningProfile') or {}).get('inferred') or {}
    name = re.sub(r'[^a-z0-9]+', ' ', (row.get('name') or '').casefold())
    cues = ' '.join(inferred.get(k) or '' for k in ('setupCue', 'executionCue', 'jointAction'))
    cues = re.sub(r'[^a-z0-9]+', ' ', cues.casefold())
    text = name + ' ' + cues
    results = []

    benches = [s for s in supports if any(cap.endswith('BENCH') for cap in s)]
    if (benches and _bench_role(text, profile) in ('platform', 'uncertain')
            and not any('STANDING_RATED_PLATFORM' in s for s in benches)):
        results.append('Verify bench height, traction and suitability for standing loads on one foot.')

    racks = [s for s in supports if 'RACKED_BAR_SUPPORT' in s]
    if (kind == 'BARBELL' and racks and re.search(r'\b(?:pins?|safety arms?|dead start|rack pulls?)\b', text)
            and not any('ADJUSTABLE_SAFETY_PINS' in s for s in racks)):
        results.append('Verify load-bearing rack stops at the required starting height.')

    if kind in ('DUMBBELL', 'DUMBBELLS'):
        contacts = set(profile.get('contacts', []))
        hand_support = (profile.get('position') in ('quadruped', 'prone')
                        and {'hands', 'feet'} <= contacts and not {'chest', 'seat'} & contacts)
        explicit = re.search(r'\b(?:hands|palms) (?:resting )?on (?:the )?(?:handles|weights|dumbbells)\b', text)
        if ('NONROLLING_HANDLES' not in caps and
                (explicit or (kind == 'DUMBBELLS' and hand_support and profile.get('attachment') == 'hands'))):
            results.append('Verify that handles bearing bodyweight resist rolling and tipping.')
        foot_load = (profile.get('attachment') == 'feet' and profile.get('moving') == 'legs')
        if foot_load or re.search(r'\b(?:anchor|secure|strap) (?:the )?(?:weight|load|dumbbell) (?:on|to|between) (?:the )?(?:forefoot|feet|foot)\b', text):
            if 'FOOT_LOAD_RETENTION' not in caps and not any('FOOT_LOAD_RETENTION' in s for s in supports):
                results.append('Verify how the free weight is retained on the foot throughout the motion.')

    if (kind == 'CARDIO_MACHINE' and re.search(r'\b(?:single|one) (?:leg|legged|foot)\b', text)
            and re.search(r'\b(?:bike|pedal\w*|cycling)\b', text) and 'PEDAL_RETENTION' not in caps):
        results.append('Verify pedal retention and clearance for the free leg during one-foot cycling.')
    if (kind == 'WEIGHTVEST' and 'INVERSION_RETENTION' not in caps
            and _inversion(name, cues, profile)):
        results.append('Verify that the garment and all removable loads stay secured during inversion.')

    rollers = [s for s in supports if 'CORE_ROLLER' in s]
    if rollers:
        if (re.search(r'\b(?:one|single) (?:hand|arm)\b', text)
                and not any('SINGLE_HAND_ROLLER' in s for s in rollers)):
            results.append('Verify that the roller can be controlled from a single grip without tipping.')
        if (re.search(r'\b(?:circles?|circular|multidirectional)\b', text)
                and not any('MULTIDIRECTIONAL_ROLLER' in s for s in rollers)):
            results.append('Confirm that the roller can steer through the specified path.')
        if 'kneel' in text and re.search(r'feet elevated|elevated feet', text):
            results.append('Clarify whether the knees bear weight or the elevated feet are the pivot.')

    if profile.get('position') == 'supine' and profile.get('moving') == 'pelvis':
        if kind == 'WEIGHTVEST':
            results.append('Confirm which part of the vest rises with the pelvis and which rests on the support.')
        if kind == 'PLATELOADEDCABLE' and profile.get('attachment') == 'hips':
            results.append('Verify secure pelvic contact and a downward line of pull throughout hip extension.')

    if (racks and kind == 'BARBELL' and row.get('exerciseType') == 'BODY_WEIGHT'
            and profile.get('position') == 'supine' and 'hands' in profile.get('contacts', [])
            and not any('SECURED_BAR_SUPPORT' in s for s in racks)):
        results.append('Verify bar retention under an angled bodyweight pull at the chosen rack height.')
    if (kind == 'BARBELL' and re.search(r'\bdeficit\b', text)
            and not any('STANDING_RATED_PLATFORM' in s for s in supports)):
        results.append('Verify a stable raised stance while the bar is loaded.')
    return results
