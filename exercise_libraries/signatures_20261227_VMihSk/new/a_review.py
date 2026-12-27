import json
from collections import Counter
rows=json.load(open('blind.json'))
notes="""Kneeling wheel return and braced trunk fit the linked roller.
Bench edge supports the hands through elbow flexion and extension.
Straight-arm bench support allows the described static leg lift.
?Grip width alone does not establish a supinated grip or distinguish this clearly from the overhand pull.
equipment|The required vest is absent from both setup and execution. Trunk sag would also be extension, not flexion.
Leaning back under the rings and pulling the chest in supports a row.
identity|The upright hang and downward elbow drive describe a vertical pull, with no inverted setup. The rack alone also lacks a specified hanging bar.
duplicate|Both entries kneel at the same wheel, roll forward with a braced trunk and return.
Secured ankles and an extended hip allow the controlled knee pivot.
metadata|The free vertical hang offers no substantive lower-back extension load to justify listing lumbar muscles as secondary movers.
Raising legs all the way toward the bar can recruit the abdominals through pelvic curl.
Shoulder extension on descent and elbow extension on ascent are both present in the dip.
A straight inclined plank allows a ring press at the stated height.
Static ring support matches locked arms and the timed hold.
Racked back load and combined knee and hip action fit the squat.
?The lower back stabilizes a static hinge. Its primary ranking beside rowing muscles is debatable.
Loaded bar over the feet and simultaneous hip and knee extension are consistent.
mechanics|Shoulder action is reversed. Pressing from the floor toward the ceiling involves flexion or horizontal adduction, not shoulder extension.
Upper back rests on the linked bench while the hips extend against the bar.
Stepping back into a split stance and bending the lead leg fit a lunge.
Front shoulder start and overhead lockout match the linked bar and rack.
Soft knees and a bar tracking down the legs fit the hinge.
metadata|The rope moves toward the face with scapular retraction. No horizontal press occurs.
A low adjustable pulley and single handle support the unilateral raise.
The side pull challenges rotation while the arms press forward.
Low rope between the legs resists hip extension.
A low line from behind and a front handhold permit a reverse step with clearance.
A forward low line resists a bilateral hinge.
The available rope and low pulley support a neutral-grip curl.
A single handle and fixed upper arm permit elbow extension.
Both hands can guide one handle through a directional rotation.
metadata|A single supinated dumbbell grip and one fixed upper arm describe unilateral movement despite bilateral tagging.
?The loaded hand is not related to the working foot, so the claimed opposite-side loading is unclear.
A vertical chest hold allows a two-legged squat.
Both hands on one dumbbell fit simultaneous elbow extension.
equipment|Each hand needs its own dumbbell, but only the single implement is linked.
equipment|The cue requires bench support under one hand and no bench is linked.
metadata|The floor supports the supine torso despite the unsupported-trunk demand. Offset loading can still challenge rotation.
?Side abduction targets the middle deltoid. The front and rear body-map labels do not establish how it is encoded.
One shoulder-level load and unilateral overhead motion correspond.
metadata|The stated horizontal shoulder adduction is transverse, absent from the sagittal-only plane list.
A static torso hinge and two hanging loads support the paired row.
Plantarflexion against two held weights fits the calf raise.
The chest-level load can travel with the torso during spinal flexion.
A timed two-hand loaded walk is possible, with a static hold as an option.
metadata|The paired press is fully supine on the floor, conflicting with unsupported trunk.
Both arms abduct in the frontal plane against separate loads.
Paired loads travel from shoulders to overhead with both elbows extending.
Hinged bilateral horizontal abduction matches the rear-delt focus.
?The surface is linked, but suitability of the adjustable bench for standing under load is not established.
Wide stance and soft knees support the stated wide hip hinge.
Forward alternating steps and front-foot drive fit walking lunges.
Floor seating with straight legs and no back support matches the overhead movement.
metadata|Rack preparation is unexplained for a seated incline bench setup with hand-held weights. The listed plane also omits horizontal adduction.
?Steady cadence throughout does not specify the cadence changes of a pyramid. It might mean steady within each stage.
Heavy seated pedaling uses both legs cyclically.
Rapid light-resistance turns match the sprint work phase.
?The cue never specifies how to resist motion at a stationary crank. The saddle could carry most of the load.
?Smooth pedaling is viable, but no descending variable is given for the named intervals.
?Hard and easy phases describe intervals without specifying a pyramid progression.
Smooth light pedaling at stable cadence fits recovery.
Stepwise resistance changes distinguish this effort from a steady ride.
Constant effort and cadence match the steady ride.
Timed hard and easy phases agree with the work and recovery named in the title.
mechanics|The cue resists trunk sag during a symmetrical rollout, while the profile prescribes spinal extension and flexion and labels anti-rotation.
Both hands support the torso at the linked edge while the vest adds load.
metadata|The cue explicitly moves only the hips with a stable trunk, while the targets list only abdominal stabilizers and omit hip flexors.
?A straight hang under a station bar does not establish foot support or lever position for an inverted row. Available bar height is unclear.
metadata|A hanging shoulder and elbow pull does not materially load lumbar extension as a secondary mover.
identity|Standing inside a rack without contacting it provides no rack support during the squat.
The vested ring support descends and returns to an elbow lockout.
The vested plank and between-ring descent fit the suspended press.
identity|A straight free hang with feet off the floor describes a vertical pull. There is no horizontal lever or foot support establishing a row.""".splitlines()
assert len(notes)==len(rows),(len(notes),len(rows))
out=[]
for n,(r,s) in enumerate(zip(rows,notes),1):
 assert r['n']==n
 if s.startswith('?'): v,c,s='uncertain','uncertain',s[1:]
 elif '|' in s: v='issue';c,s=s.split('|')
 else:v,c='ok','none'
 out.append(dict(n=n,verdict=v,category=c,reason=s,duplicateOf=1 if c=='duplicate' else None))
print(Counter(r['verdict'] for r in out))
print([(r['n'],rows[r['n']-1]['name']) for r in out if r['verdict']!='ok'])
json.dump(out,open('a.json','w'),indent=2)
