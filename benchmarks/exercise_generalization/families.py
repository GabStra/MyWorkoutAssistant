"""Conservative movement groups for measuring exposure, independent of validation.

Classify the named task first. Family metadata is often absent or describes
only one phase of a compound task. Never treat an unmatched label as a new
family. Broad groups deliberately pool variants that share mechanics.
"""
import re


# Specific actions precede ambiguous roots (e.g. wrist curl before curl).
# No exercise IDs, inventory identifiers, primary muscles or decisions.
_RULES = [
    ('cycling', r'cycling|bike|pedaling|pedalling|cycle ergometer'),
    ('agility_footwork', r'shuffles?|carioca|grapevine|(?:cross ?over|cross|agility|quick|skater) (?:steps?|stepping|footwork)|agility ladder|change of direction'),
    ('shoulder_mobility', r'(?:wall|scapular|forearm) slides?|(?:wall|floor|snow) angels?|scapular clocks?|shoulder (?:circles?|mobility)|arm circles?'),
    ('finger_motion', r'(?:finger|thumb|digit|digital) (?:flexion|extension|opposition|abduction|adduction|curls?|glides?|mobility)|tendon glid(?:es?|ing)|hook fist'),
    ('trunk_rotation', r'anti rotation|pallof|chop|wood ?chop(?:per)?s?|twist|windshield wiper|(?:torso|trunk|spinal|body|landmine) rotation'),
    ('trunk_stability', r'roll ?outs?|stir the pot|body saw|planks?|hollow|bird dog|dead bug|dragon flag|mountain climbers?|planche|suspension pike'),
    ('trunk_flexion', r'crunch(?:es)?|sit ?ups?|v ?up|toes to bar|(?:leg|knee|tuck) (?:raises?|tucks?|hold)|l sit|flutter kicks?|scissor kicks?|spinal flexion'),
    ('neck', r'neck (?:extension|flexion|rotation|lateral)|cervical'),
    ('trunk_lateral', r'side bends?|lateral flexion|windmill'),
    ('hip_rotation', r'hip (?:external |internal )?rotation|clamshells?'),
    ('hip_lateral', r'hip (?:abduction|adduction)|(?:side|lateral) leg raises?|fire hydrant'),
    ('hip_flexion', r'hip flex(?:or|ion)'),
    ('hip_extension', r'hip (?:thrusts?|extension)|(?:glute |hip )?bridges?|frog pumps?|donkey kicks?|glute kickbacks?|reverse hyper(?:extension)?'),
    ('shoulder_raise', r'(?:front|lateral|side|y|t|w|delt) raises?|shoulder (?:flexion|abduction)|rear delt swing'),
    ('hinge', r'dead ?lifts?|rdl|hip hinge|hinge|good mornings?|rack pulls?|pull through|back extension|hyperextension|superman|swings?'),
    ('knee_flexion', r'nordic|(?:leg|hamstring) curls?|knee flexion|glute ham raise'),
    ('knee_extension', r'(?:leg|knee) extensions?'),
    ('ankle', r'(?:calf|heel|toe|tibialis) raises?|dorsiflexion|plantar ?flexion|ankle (?:inversion|eversion)'),
    ('jump', r'jump(?:s|ing)?|hops?|depth drop|bounds?|plyometrics?'),
    ('squat_lunge', r'squats?|lunges?|steps? (?:up|down|over)s?|wall sit|thrusters?|knee dominant'),
    ('power_pull', r'clean(?:s)?|snatch(?:es)?|jerks?|high pulls?|upright row|olympic lift'),
    ('wrist_forearm', r'wrist|forearm|(?:radial|ulnar) deviation|pronation|supination'),
    ('elbow_extension', r'triceps?|elbow extension|push ?downs?|skull ?crushers?|(?:jm|tate) press'),
    ('elbow_flexion', r'curls?|elbow flexion'),
    ('scapular', r'shrugs?|scapular|serratus|retraction|protraction'),
    ('shoulder_rotation', r'(?:internal|external|shoulder) rotation|cuban press|halo'),
    ('straight_arm_pull', r'pull ?overs?|straight arm (?:pull|pull ?down)|shoulder extension'),
    ('horizontal_pull', r'rows?|bench pulls?|face pulls?|reverse fl(?:y|ies)|rear delt fl(?:y|ies)|pull apart|horizontal pull'),
    ('vertical_pull', r'pull ?ups?|chin ?ups?|pull ?downs?|vertical pull|muscle ?up'),
    ('shoulder_adduction', r'fl(?:y|ies|ye|yes)|cross ?overs?|iron cross|horizontal adduction'),
    ('dip_support', r'dips?|support hold'),
    ('press', r'press(?:es)?|overhead holds?|push ?ups?|(?:horizontal|vertical) push|handstand'),
    ('carry', r'carr(?:y|ies)|(?:farmer s?|farmers|loaded|suitcase) (?:walks?|holds?)|suitcase hold'),
    ('hang_lever', r'hangs?|lever|skin the cat'),
    ('locomotion', r'walks?|crawls?|sprints?|running|high knees|butt kicks?|inchworm|locomotion'),
    ('floor_transition', r'burpees?|get ups?|man maker'),
]
_PATTERNS = [(group, re.compile(r'\b(?:' + expr + r')\b')) for group, expr in _RULES]


def _group(label):
    if not isinstance(label, str):
        return None
    text = ' '.join(re.findall(r'[a-z0-9]+', label.casefold()))
    # These equipment nouns contain movement verbs.
    text = re.sub(r'\b(?:squat rack|pull ?up station|pull ?up bar|nordic curl setup)\b', ' ', text)
    return next((group for group, pattern in _PATTERNS if pattern.search(text)), None)


def family(row):
    """Return one broad group, or None when identity cannot be established."""
    facts = (row.get('planningProfile') or {}).get('inferred') or {}
    group = _group(row.get('name')) or _group(facts.get('family'))
    if group:
        return group
    patterns = facts.get('patterns') or []
    groups = {g for pattern in patterns if (g := _group(pattern))}
    return next(iter(groups)) if len(groups) == 1 else None
