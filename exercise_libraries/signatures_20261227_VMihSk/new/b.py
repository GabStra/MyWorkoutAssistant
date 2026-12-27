import json,collections
rows=json.load(open('blind.json'))
notes="""Kneeling wheel travel and braced return match the abdominal task.
Palms on the bench and elbow motion describe a supported dip.
The hands support the body while the legs extend in front.
? A shoulder-width grip alone does not establish a supinated grip, although it allows one.
mechanics: A forearm plank resists spinal extension, not flexion. The linked vest is also absent from both cues.
The lean-back option and elbow drive support an inclined ring row.
equipment: A vertical dead hang requires a fixed overhead grip. The rack only establishes racked-bar support, and no separate bar is linked.
duplicate: Both this and row 1 kneel, roll the wheel out under a braced spine and pull it back.
Ankle fixation and the knee-driven lowering and return match Nordic support.
metadata: In a straight suspended vertical pull the lumbar extensors only stabilize, yet appear as a secondary pulling muscle.
? A high raise toward the bar could include pelvic curl, but hip flexion and pelvic motion are unspecified.
mechanics: The press to straight elbows brings the upper arms forward from behind the torso. Shoulder extension belongs to the descent, not elbow extension.
A high ring position allows an inclined plank press.
The still, straight-arm ring support is consistent with the timed hold.
The rack and upper-back load match the squat.
Hip hinge and elbow drive support a loaded row.
The bar starts over the feet and rises through coordinated hip and knee extension.
mechanics: The supine press up combines elbow extension with shoulder flexion or horizontal adduction. Shoulder extension on the press reverses that pairing.
Upper back support, hip loading and extension match a thrust.
The rack supplies the starting bar, followed by a split stance and descent.
A rack can present the bar at shoulder height for an overhead press.
Near-static knees and a bar close to the legs describe a hinge.
metadata: The rope travels toward the forehead under retraction, with no horizontal pressing phase despite the press tag.
Side-on low cable abduction is consistent with the prescribed raise.
Side tension opposes the square torso during the forward reach.
A low rope between the legs resists hip extension.
A handle can be held offset with a low rear line while stepping back.
A low anterior cable resists the return from a hinge.
The rope and fixed upper arms allow a neutral-grip curl.
An offset low handle permits elbow extension with the upper arm held still.
Two hands can rotate together in one direction per side against a single line.
metadata: A single weight curled with a supinated arm toward one shoulder is unilateral, yet marked bilateral.
? The hand and working foot are specified separately without confirming that they are opposite.
One vertical weight at the chest suits a bilateral squat.
Both hands can share one weight for overhead elbow extension.
equipment: The cue needs two dumbbells simultaneously under the hands but links the single dumbbell.
equipment: The supporting hand is explicitly on a bench, but no bench is linked.
metadata: The supine floor provides trunk support despite the unsupported_trunk demand.
Standing abduction against one dumbbell matches the lateral raise.
One shoulder-level weight travels overhead with elbow extension.
? The stated horizontal adduction is transverse, but the sagittal label may refer to the elbow motion.
Both weights row from a fixed hinge.
Raising the heels against hanging weights loads plantarflexion.
Chest-held weights add resistance to the short spinal curl.
The pair supplies the two handles for a timed loaded walk.
metadata: The torso rests on the floor during the bilateral press despite the unsupported_trunk demand.
Two weights moving laterally in the frontal plane match shoulder abduction.
The pair rises overhead through shoulder and elbow movement.
Horizontal abduction in a hinge matches the fly.
? The motion is a step-up, but the bench has no confirmed standing or stepping rating.
A wide stance and soft knees distinguish this loaded hinge.
Alternating forward steps under two weights describe walking lunges.
Floor seating with straight legs and upright overhead pressing matches the title.
? Rack preparation is not described or linked, although the weights could start in a shoulder rack position.
identity: Maintaining steady cadence throughout directly conflicts with the named cadence pyramid.
High resistance and seated hip and knee drive describe a climb.
Building speed against light resistance supports a fast cycling effort.
? A fixed riding posture is possible, but the cue does not show how the pedals resist a sustained static quadriceps effort.
? Smooth pedaling does not establish a descending interval sequence, which might be supplied separately.
? Alternating effort describes intervals without establishing any pyramid progression.
An easy steady pedal stroke is compatible with recovery.
? Increasing resistance describes only one side of a pyramid, with no descending steps specified.
An even effort and constant cadence fit a steady ride.
The title gives the work and recovery timing and the cue alternates effort.
mechanics: A braced wheel rollout resisting lumbar sag is anti-extension. The profile instead prescribes spinal extension and flexion and tags anti-rotation.
The linked vest and bench support the loaded dip.
metadata: Explicit hip flexion with a stable torso makes hip flexors the drivers. Only trunk stabilizers are listed, and the torso vest does not load the moving legs.
? An inverted row requires a suitable low bar or elevated feet. The pull-up station height and foot support are unspecified.
metadata: Lumbar extensors stabilize the suspended torso rather than assisting the specified elbow flexion and shoulder extension.
identity: Standing inside a rack does not supply the support promised by the title. No contact with the rack is described.
A securely worn vest loads the straight-arm ring support and dip.
The weighted plank lowers between rings and returns to a press.
? Feet off the floor permit a horizontal lever row, but no torso angle differentiates this from a vertical ring pull.""".splitlines()
assert len(notes)==len(rows)
data=[]
for i,(r,t) in enumerate(zip(rows,notes),1):
 assert r['n']==i
 if t.startswith('? '):v,c,t='uncertain','uncertain',t[2:]
 elif ': ' in t:c,t=t.split(': ',1);v='issue'
 else:v,c='ok','none'
 data.append(dict(n=i,verdict=v,category=c,reason=t,duplicateOf=1 if c=='duplicate' else None))
print(collections.Counter(d['verdict'] for d in data),[(d['n'],r['name']) for d,r in zip(data,rows) if d['verdict']=='issue'])
json.dump(data,open('b.json','w'),indent=2)
