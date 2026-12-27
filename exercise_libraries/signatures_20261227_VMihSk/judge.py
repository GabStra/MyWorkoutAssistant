from pathlib import Path
import json
root=Path(__file__).parent
pending=json.loads((root/'pending.json').read_text())
notes="""Identifies extension during the bent-elbow pull.
Identifies unsupported overhead demand.
Identifies unsupported overhead demand.
Links the same posterior bar path and extension.
Links the correct suspended row. Does not address uncertain anchoring.
Explains reversed elevation and the missing bench setting.
Links the same paired hinge with matching load path.
Explains reversed shoulder pairing but leaves the bench role unclear.
Identifies shoulder angle relative to the reclined torso.
Links the described backward step to its existing equivalent.
Explains why the unsupported grip demand conflicts with the worn load.
Identifies the missing hanging bar.
Links the same row and identifies the missing bar.
Identifies unsupported lumbar primary targeting.
Explains incorrect elbow action during adduction.
Identifies the false overhead demand.
Identifies the impossible independent side positions.
Explains the compound shoulder and elbow action.
Identifies missing support for the seated task.
Identifies absence of primary hip drivers.
Identifies the vertical rather than horizontal loading.
Explains the reversed joint pairing.
Identifies reversed shoulder action on ascent.
Identifies vertical direction and compound action.
Identifies the unavailable decline setting.
Identifies the supported torso.
Identifies rack preparation without rack support.
Identifies the supported back despite offset loading.""".splitlines()
for i,(r,note) in enumerate(zip(pending,notes,strict=True)):
 r.update(match='partial' if i in (4,7) else 'matched',note=note)
(root/'judgments.json').write_text(json.dumps(pending,indent=2)+'\n')
