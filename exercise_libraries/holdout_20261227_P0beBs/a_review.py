import json
from collections import Counter
from pathlib import Path
lines="""mechanics Knees over hips while gripping a floor wheel does not establish a viable pike base. The cue also pairs piking on return with trunk extension.
Kneeling wheel travel and braced return are described consistently.
Bench edge supports the hands through elbow flexion and extension.
Underhand suspended pull agrees with the linked bar.
Elevating the feet establishes the decline orientation.
metadata Only hip flexion moves the legs and the trunk is explicitly steady. The only primary target is the abdominal group, with no hip flexor role recorded.
Elevated hands provide the incline and the bench is linked.
duplicate Same kneeling wheel rollout as 2, with no distinct support or prescribed partial range.
Kneeling with secured ankles permits controlled lowering and a knee-flexion return with hips extended.
Station supports an overhead hang and a pull driven by elbow flexion and shoulder adduction.
Rack uprights provide the prescribed light support.
Independent rings allow elbow flexion and pressing down from support.
Rings permit either forearm or hand support for a timed static plank.
Independent rings can move inward during the pressing phase.
The heels can stay on the floor while the rings support a body row.
metadata The hands are below the shoulders while pressing down on rings. No overhead stability phase occurs.
Linked rack and upper-back bar support a bilateral squat.
The lowering and pulling descriptions give complementary shoulder and elbow directions.
equipment Preparation specifies a rack for an upper-back bar, but only the rear-foot bench is linked.
A single shared bar permits this fixed-width elbow curl.
Hip and knee extension lift the floor bar while the trunk stabilizes.
equipment A single straight bar cannot hang independently at both sides during walking. The vest supplies no second grip load.
The rack and front-shoulder bar support the named squat.
The bench supports the upper back while the hip load rises.
A shared grip permits the prescribed vertical bar path.
The bar stays near the legs during a soft-knee hinge.
A stationary upper arm allows the bar to approach the forehead without passing through the bench.
uncertain A bilateral palms-up grip on one handle depends on handle width. Only a single handle and rope are declared.
The rope supplies separate ends from a shared high line.
One low handle can cross the body for a unilateral raise.
uncertain The low row may work with the rope and floor contact, but the two-hand handle and foot brace are unspecified.
One rope between the legs permits the low horizontal pull on the hinge.
The high cable and rope permit a bilateral press down.
The bench supports the rear foot and the single load can hang beside the body.
The free hand can brace against the thigh without another support.
The step is optional and a level-floor heel raise remains feasible.
The bench and thigh provide seated support for elbow flexion.
metadata The stated elbow extension changes the slight-bend fly into a press component. The cue only calls for opening and closing the arm.
uncertain The elbow starts resting at the side while the load is already over the chest. The initial forearm orientation is ambiguous.
identity A shoulder-height start and leg dip into overhead extension describe a push press. A hang snatch starts below the shoulder.
The lateral path is available to one free dumbbell.
Shoulder-height start and vertical lockout match the unilateral press.
A single load can lower behind the head by elbow flexion.
The front leg drives the return from a backward step.
The loaded squat flows into an overhead press as named.
The thigh supplies the forearm support with the wrist free.
Opposite-side load and free-leg counterbalance fit the single-leg hinge.
A unilateral hanging load supplies the lateral stabilization demand.
The loaded arm stays stacked through elbow, hand, bridge, leg sweep and standing.
A single chest-held load permits the two-handed goblet position.
Both hands share one load while both legs perform the hinge.
Two free loads can move inward above a flat bench.
uncertain The singular arm and dumbbell wording could apply per side, but the paired bilateral setup and clearance are unclear.
equipment The seated press explicitly requires back support, yet no seat or bench is linked.
Paired weights can travel toward the hips in a hinged position.
Paired supinated grips permit independent elbow flexion.
The rear foot uses the linked bench and the pair differs from the single load in 34.
Independent dumbbells permit diverging arm paths.
The pair can move overhead from shoulder level.
The pair can descend near the thighs during the hinge.
Alternating steps and paired hanging loads are compatible.
The pair can be held near the chest while the upper spine curls.
metadata Rack preparation is specified for paired dumbbells on an incline bench, but the setup has no rack role or linked rack.
Heavy resistance and seated posture distinguish the climb.
Light load and explicit high cadence provide a distinct interval task.
identity Alternating climbs and fast spins do not specify an ascending and descending pyramid.
Easy cadence and light resistance match recovery work.
A seated acceleration into high cadence supports the sprint interval.
Standing and adding resistance distinguish this climb from 64.
The ride prescribes cadence changes and transitions between seated and standing.
Moderately hard steady effort differentiates tempo from recovery.
identity The cues prescribe only smooth pedaling. They supply neither a threshold effort nor a work and recovery sequence.
metadata The steady ride is marked bilateral despite opposing crank phases producing alternating extension.
The vest rises with the body during bilateral ankle plantarflexion.
uncertain Vest security over the hips depends on the vest fit and straps. Torso wear alone does not establish this placement.
Alternating knee lifts and push-offs move the worn load.
equipment Upper-back bench contact is required in setup, but no bench is linked.
The jump and floor landing are explicit and need no raised platform.
The vest loads the trunk between the forearm and foot supports.
metadata The lowering phase has shoulder horizontal abduction with elbow flexion, and the press has adduction with extension. The summary reverses the shoulder directions.
metadata The summary places front-leg extension during the backward step and rear-leg flexion. Front-leg extension belongs to the return.
A split stance and vertical descent distinguish it from a stepping lunge.
The worn load rises through bilateral hip and knee extension.
equipment A stable step box is explicitly required, yet no platform is linked or listed.
Wall support and a timed flexed-knee hold are compatible with a worn vest.""".splitlines()
rows=json.loads(Path('blind.json').read_text())
assert len(lines)==len(rows)
out=[]
for i,(line,r) in enumerate(zip(lines,rows),1):
 assert i==r['n']
 cat,_,reason=line.partition(' ')
 if cat not in ['mechanics','metadata','equipment','duplicate','uncertain','identity']:cat,reason='none',line
 out.append(dict(n=i,verdict={'uncertain':'uncertain','none':'ok'}.get(cat,'issue'),category=cat,reason=reason,duplicateOf=2 if i==8 else None))
 if cat!='none':print(i,r['name'],cat)
print(Counter(v['verdict'] for v in out))
Path('a.json').write_text(json.dumps(out,indent=2)+'\n')
